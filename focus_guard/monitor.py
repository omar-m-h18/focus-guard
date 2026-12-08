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
        self._own_pid = os.getpid()
        self._snooze_until = None
        self._snooze_resumed_pending = False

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

    def _evaluate_sample(self, sample, now, snooze_resumed=False):
        sample = sample or {}
        res = self.evaluator.evaluate(self.task, sample, self.rules)
        info = self.detector.update(
            now * 1000.0, res["on_task"], reason=res["reason"]
        )
        state.write_state(
            sample, info, status="running", state_file=self._state_file
        )
        state.append_log(sample, info, log_file=self._log_file)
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
                return {
                    "kind": "snoozed",
                    "remaining_sec": self._snooze_until - now,
                }
            self._expire_snooze()
            snooze_resumed = True
            self._snooze_resumed_pending = False

        if not signals.has_active_window(sample):
            self._reset_detector()
            return {"kind": "no_window", "snooze_resumed": snooze_resumed}

        if (
            sample.get("idle_ms") is not None
            and sample.get("idle_ms") > IDLE_THRESHOLD_MS
        ):
            self._reset_detector()
            return {"kind": "idle", "snooze_resumed": snooze_resumed}

        return self._evaluate_sample(sample, now, snooze_resumed=snooze_resumed)

    def reevaluate(self, sample, reset_to_on_task=False, now_mono=None) -> dict:
        """Re-evaluate *sample* against current rules, optionally resetting strayed state."""
        now = time.monotonic() if now_mono is None else now_mono
        if reset_to_on_task and self.detector.state == "strayed":
            self._reset_detector()
        return self._evaluate_sample(sample, now, snooze_resumed=False)

    def mark_stopped(self):
        """Persist stopped status to the configured state file."""
        state.mark_stopped(state_file=self._state_file)
