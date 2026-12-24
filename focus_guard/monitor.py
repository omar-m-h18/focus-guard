"""Core monitoring orchestration shared by the CLI and GTK3 GUI."""

import os
import time

from focus_guard import signals, state
from focus_guard.detector import Detector
from focus_guard.matcher import Evaluator, RuleStore, Task

IDLE_THRESHOLD_MS = 30000


class Monitor:
    """Coordinates signal evaluation, grace-period tracking, snoozing, and persistence."""

    def __init__(
        self,
        task_keywords,
        grace_sec=30.0,
        rules_path=None,
        state_file=None,
        log_file=None,
        instance_kind=None,
    ):
        task = self._build_task(task_keywords)
        self.task_keywords = task_keywords
        self.task = task
        self.rules = RuleStore(path=rules_path)
        self.evaluator = Evaluator()
        self.detector = Detector(grace_sec=grace_sec)
        self.prev_alert = False
        self.prev_state = "on_task"
        self._state_file = state_file
        self._log_file = log_file
        self._instance_kind = instance_kind
        if instance_kind:
            state.set_instance_kind(instance_kind, state_file=self._state_file)
        self._own_pid = os.getpid()
        self._snooze_until = None
        self._snooze_resumed_pending = False
        self._log_heartbeat_sec = state.DEFAULT_LOG_HEARTBEAT_SEC
        self._last_log_signature = None
        self._last_log_now = None
        self._last_inactive_kind = None
        self._has_logged = False
        self._stopped_logged = False
        self.last_persist_error = None

    @staticmethod
    def _build_task(task_keywords):
        task = Task(task_keywords)
        if not task.tokens:
            raise ValueError("task_keywords must contain at least one keyword")
        return task

    def _reset_detector(self):
        self.detector = Detector(
            grace_sec=self.detector.grace_sec,
            recover_samples=self.detector.recover_samples,
            repeat_sec=self.detector.repeat_sec,
        )
        self.prev_alert = False
        self.prev_state = "on_task"
        self._last_log_signature = None
        self._last_log_now = None

    def _expire_snooze(self):
        self._snooze_until = None
        self._snooze_resumed_pending = True
        self._reset_detector()

    def set_task(self, task_keywords):
        """Validate and switch to a new goal, resetting drift state."""
        task = self._build_task(task_keywords)
        self.task_keywords = task_keywords
        self.task = task
        self._reset_detector()

    def set_grace(self, grace_sec):
        """Update the detector's grace threshold in seconds."""
        self.detector.set_grace(grace_sec)

    def start_snooze(self, seconds, now_mono=None):
        """Pause drift evaluation for *seconds* from *now_mono*."""
        now = time.monotonic() if now_mono is None else now_mono
        self._snooze_until = now + max(0.0, float(seconds))
        self._snooze_resumed_pending = False

    def cancel_snooze(self):
        """Cancel any active snooze immediately."""
        self._snooze_until = None
        self._snooze_resumed_pending = False
        self._reset_detector()

    def snooze_remaining(self, now_mono=None):
        """Return remaining snooze seconds, clearing an expired snooze."""
        if self._snooze_until is None:
            return 0.0
        now = time.monotonic() if now_mono is None else now_mono
        remaining = self._snooze_until - now
        if remaining <= 0.0:
            self._expire_snooze()
            return 0.0
        return remaining

    @staticmethod
    def _log_signature(sample, info):
        """Compact identity of state changes worth persisting to log.jsonl."""
        proc = (sample.get("proc") or "").strip()
        cls = (sample.get("cls") or "").strip()
        title = (sample.get("title") or "").strip()
        label = proc or title or cls
        reason = info.get("reason") or ""
        distraction = ""
        prefix = "Distraction detected: "
        if reason.startswith(prefix):
            distraction = reason[len(prefix):].strip()
        return (
            info.get("state"),
            bool(info.get("on_task")),
            label,
            distraction,
        )

    def _mark_inactive(self, kind, sample, reason, now):
        """Write a single inactive boundary marker for the current pause kind."""
        if self._last_inactive_kind == kind:
            return False
        if not self._has_logged:
            # Don't create a log file for a session with no evaluated activity.
            self._last_inactive_kind = kind
            return False
        info = {
            "state": kind,
            "on_task": False,
            "off_task_sec": 0.0,
            "reason": reason,
            "alert": False,
            "inactive": True,
        }
        try:
            state.append_log(sample or {}, info, log_file=self._log_file)
        except OSError as exc:
            self.last_persist_error = exc
            return False
        self._last_inactive_kind = kind
        self._last_log_signature = None
        self._last_log_now = now
        self._has_logged = True
        return True

    def _maybe_log_evaluated(self, sample, info, now):
        """Persist on state/app/reason transitions, alerts, or heartbeat."""
        signature = self._log_signature(sample, info)
        now = float(now)
        heartbeat_due = (
            self._last_log_now is None
            or (now - self._last_log_now) >= self._log_heartbeat_sec
        )
        if not (
            bool(info.get("alert"))
            or signature != self._last_log_signature
            or heartbeat_due
        ):
            return
        state.append_log(sample, info, log_file=self._log_file)
        self._last_log_signature = signature
        self._last_log_now = now
        self._last_inactive_kind = None
        self._has_logged = True

    def _evaluate_sample(self, sample, now, snooze_resumed=False):
        sample = sample or {}
        res = self.evaluator.evaluate(self.task, sample, self.rules)
        self.detector.resume(now * 1000.0)
        info = self.detector.update(
            now * 1000.0, res["on_task"], reason=res["reason"]
        )
        self.last_persist_error = None
        try:
            state.write_state(
                sample, info, status="running", state_file=self._state_file
            )
        except OSError as exc:
            self.last_persist_error = exc
        try:
            self._maybe_log_evaluated(sample, info, now)
        except OSError as exc:
            self.last_persist_error = exc
        trigger_alert = bool(info["alert"])
        state_changed = info["state"] != self.prev_state
        self.prev_alert = info["alert"]
        self.prev_state = info["state"]
        return {
            "kind": "evaluated",
            "eval": res,
            "info": info,
            "trigger_alert": trigger_alert,
            "state_changed": state_changed,
            "snooze_resumed": snooze_resumed,
        }

    def step(self, sample, now_mono=None, ignore_own_pid=True) -> dict:
        """Process one collected sample and return an outcome dictionary."""
        now = time.monotonic() if now_mono is None else now_mono
        if ignore_own_pid and sample and sample.get("pid") == self._own_pid:
            self.prev_alert = False
            return {"kind": "self_window"}

        snooze_resumed = self._snooze_resumed_pending
        self._snooze_resumed_pending = False
        if self._snooze_until is not None:
            if now < self._snooze_until:
                self.prev_alert = False
                self._mark_inactive(
                    "snoozed",
                    sample,
                    "Monitoring paused (break)",
                    now,
                )
                return {
                    "kind": "snoozed",
                    "remaining_sec": self._snooze_until - now,
                }
            self._expire_snooze()
            snooze_resumed = True
            self._snooze_resumed_pending = False

        if not signals.has_active_window(sample):
            self.prev_alert = False
            self.detector.pause(now * 1000.0)
            self._mark_inactive(
                "no_window",
                sample,
                "Monitoring paused (no active window)",
                now,
            )
            return {"kind": "no_window", "snooze_resumed": snooze_resumed}

        if (
            sample.get("idle_ms") is not None
            and sample.get("idle_ms") > IDLE_THRESHOLD_MS
        ):
            self.prev_alert = False
            self.detector.pause(now * 1000.0)
            self._mark_inactive(
                "idle",
                sample,
                "Monitoring paused (idle)",
                now,
            )
            return {"kind": "idle", "snooze_resumed": snooze_resumed}

        return self._evaluate_sample(sample, now, snooze_resumed=snooze_resumed)

    def reevaluate(self, sample, reset_to_on_task=False, now_mono=None) -> dict:
        """Re-evaluate *sample* against current rules, optionally resetting strayed state."""
        now = time.monotonic() if now_mono is None else now_mono
        if reset_to_on_task and self.detector.state == "strayed":
            self._reset_detector()
        return self._evaluate_sample(sample, now, snooze_resumed=False)

    def mark_stopped(self):
        """Persist stopped status and close the log interval if activity was logged."""
        if self._has_logged and not self._stopped_logged:
            if self._mark_inactive(
                "stopped",
                None,
                "Monitoring stopped",
                time.monotonic(),
            ):
                self._stopped_logged = True
        try:
            state.mark_stopped(state_file=self._state_file)
        except OSError as exc:
            self.last_persist_error = exc
        if self._instance_kind:
            state.clear_instance_kind(state_file=self._state_file)
