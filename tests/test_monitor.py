"""Unit tests for focus_guard.monitor."""

import json
import os
import tempfile
import unittest
from unittest import mock

from focus_guard import state
from focus_guard.monitor import IDLE_THRESHOLD_MS, Monitor
from focus_guard.state import read_state


def _sample(
    win_id="0x1234",
    title="main.py - editor",
    cls="code",
    proc="code",
    pid=999999,
    idle_ms=100,
):
    return {
        "win_id": win_id,
        "title": title,
        "cls": cls,
        "pid": pid,
        "proc": proc,
        "cwd": "/tmp",
        "url": None,
        "idle_ms": idle_ms,
    }


class TestMonitor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rules_path = os.path.join(self.tmp.name, "rules.json")
        self.state_file = os.path.join(self.tmp.name, "state.json")
        self.log_file = os.path.join(self.tmp.name, "log.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_monitor(self, task="coding python", grace_sec=10.0):
        return Monitor(
            task,
            grace_sec=grace_sec,
            rules_path=self.rules_path,
            state_file=self.state_file,
            log_file=self.log_file,
        )

    def test_init_rejects_empty_task_keywords(self):
        for bad in ("", "   ", [], None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Monitor(
                        bad,
                        rules_path=self.rules_path,
                        state_file=self.state_file,
                        log_file=self.log_file,
                    )

    def test_self_window_filtering(self):
        mon = self._make_monitor()
        own_sample = _sample(pid=os.getpid())
        res = mon.step(own_sample, now_mono=10.0)
        self.assertEqual(res, {"kind": "self_window"})
        self.assertFalse(os.path.exists(self.state_file))
        self.assertFalse(os.path.exists(self.log_file))

        # Explicit ignore_own_pid=False evaluates the sample normally
        res2 = mon.step(own_sample, now_mono=11.0, ignore_own_pid=False)
        self.assertEqual(res2["kind"], "evaluated")

    def test_no_window_and_idle(self):
        mon = self._make_monitor()
        self.assertEqual(
            mon.step(None, now_mono=1.0),
            {"kind": "no_window", "snooze_resumed": False},
        )
        self.assertEqual(
            mon.step({"win_id": "0x0"}, now_mono=2.0),
            {"kind": "no_window", "snooze_resumed": False},
        )
        self.assertEqual(
            mon.step(_sample(idle_ms=IDLE_THRESHOLD_MS + 1), now_mono=3.0),
            {"kind": "idle", "snooze_resumed": False},
        )
        # Exactly at threshold is not idle
        res = mon.step(_sample(idle_ms=IDLE_THRESHOLD_MS), now_mono=4.0)
        self.assertEqual(res["kind"], "evaluated")

    def test_evaluated_persistence_edge_alert_and_state_changes(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        on_sample = _sample(title="monitor.py", proc="code", cls="code")
        off_sample = _sample(
            title="YouTube - Cat Videos", proc="firefox", cls="firefox"
        )

        # Initial on-task sample
        r1 = mon.step(on_sample, now_mono=100.0)
        self.assertEqual(r1["kind"], "evaluated")
        self.assertTrue(r1["eval"]["on_task"])
        self.assertEqual(r1["info"]["state"], "on_task")
        self.assertFalse(r1["trigger_alert"])
        self.assertFalse(r1["state_changed"])
        self.assertFalse(r1["snooze_resumed"])

        # Off-task within grace period
        r2 = mon.step(off_sample, now_mono=105.0)
        self.assertEqual(r2["info"]["state"], "on_task")
        self.assertEqual(r2["info"]["phase"], "grace")
        self.assertFalse(r2["trigger_alert"])
        self.assertFalse(r2["state_changed"])

        # Reach grace_sec (10.0s from 105.0 -> 115.0) -> strayed + edge alert
        r3 = mon.step(off_sample, now_mono=115.0)
        self.assertEqual(r3["info"]["state"], "strayed")
        self.assertTrue(r3["trigger_alert"])
        self.assertTrue(r3["state_changed"])

        # Subsequent strayed sample -> no duplicate alert or state change
        r4 = mon.step(off_sample, now_mono=116.0)
        self.assertEqual(r4["info"]["state"], "strayed")
        self.assertFalse(r4["trigger_alert"])
        self.assertFalse(r4["state_changed"])

        # Two consecutive on-task samples recover to on_task
        r5 = mon.step(on_sample, now_mono=117.0)
        self.assertEqual(r5["info"]["state"], "strayed")
        self.assertFalse(r5["state_changed"])
        r6 = mon.step(on_sample, now_mono=118.0)
        self.assertEqual(r6["info"]["state"], "on_task")
        self.assertTrue(r6["state_changed"])
        self.assertFalse(r6["trigger_alert"])

        # Verify state.json and log.jsonl contents
        state_data, err = read_state(self.state_file)
        self.assertIsNone(err)
        self.assertEqual(state_data["status"], "running")
        self.assertEqual(state_data["state"], "on_task")
        self.assertTrue(state_data["on_task"])

        with open(self.log_file, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f]
        # Sparse transition logging: initial on-task, grace off-task, strayed
        # alert, recovering on-task, recovered on-task = 5 records.
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[2]["alert"])
        self.assertEqual(lines[2]["state"], "strayed")
        self.assertEqual(lines[3]["state"], "strayed")
        self.assertTrue(lines[3]["on_task"])

        # mark_stopped persists stopped status and closes the interval once.
        mon.mark_stopped()
        stopped_data, err = read_state(self.state_file)
        self.assertIsNone(err)
        self.assertEqual(stopped_data["status"], "stopped")
        with open(self.log_file, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f]
        self.assertEqual(len(records), 6)
        self.assertTrue(records[-1].get("inactive"))
        self.assertEqual(records[-1]["state"], "stopped")
        mon.mark_stopped()
        with open(self.log_file, "r", encoding="utf-8") as f:
            self.assertEqual(len([json.loads(line) for line in f]), 6)

    def test_set_task_validation_and_reset(self):
        mon = self._make_monitor(task="coding python", grace_sec=15.0)
        mon.set_grace(12.0)
        self.assertEqual(mon.detector.grace_sec, 12.0)

        off_sample = _sample(
            title="YouTube", proc="firefox", cls="firefox"
        )
        mon.step(off_sample, now_mono=10.0)
        strayed = mon.step(off_sample, now_mono=22.0)
        self.assertEqual(strayed["info"]["state"], "strayed")
        self.assertTrue(mon.prev_alert)
        self.assertEqual(mon.prev_state, "strayed")

        # Empty task rejected without mutating existing task/state
        with self.assertRaises(ValueError):
            mon.set_task("   ")
        self.assertEqual(mon.task_keywords, "coding python")
        self.assertEqual(mon.detector.state, "strayed")

        # Valid new task resets detector & flags while preserving grace_sec
        mon.set_task("writing docs")
        self.assertEqual(mon.task_keywords, "writing docs")
        self.assertIn("writing", mon.task.tokens)
        self.assertEqual(mon.detector.state, "on_task")
        self.assertEqual(mon.detector.grace_sec, 12.0)
        self.assertFalse(mon.prev_alert)
        self.assertEqual(mon.prev_state, "on_task")

    def test_snooze_and_auto_resume_fresh_grace_window(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        off_sample = _sample(
            title="YouTube", proc="firefox", cls="firefox"
        )

        # Drift and stray before snoozing
        mon.step(off_sample, now_mono=10.0)
        res = mon.step(off_sample, now_mono=20.0)
        self.assertEqual(res["info"]["state"], "strayed")

        # Snooze for 30s at t=25
        mon.start_snooze(30.0, now_mono=25.0)
        self.assertEqual(mon.snooze_remaining(now_mono=35.0), 20.0)

        snoozed = mon.step(off_sample, now_mono=40.0)
        self.assertEqual(snoozed, {"kind": "snoozed", "remaining_sec": 15.0})

        # Snooze expires at t=55.0 -> fresh grace window, no immediate alert
        resumed = mon.step(off_sample, now_mono=55.0)
        self.assertEqual(resumed["kind"], "evaluated")
        self.assertTrue(resumed["snooze_resumed"])
        self.assertEqual(resumed["info"]["state"], "on_task")
        self.assertEqual(resumed["info"]["phase"], "grace")
        self.assertEqual(resumed["info"]["off_task_sec"], 0.0)
        self.assertFalse(resumed["trigger_alert"])

        # Must stay off-task for full 10.0s after resume to stray again
        mid = mon.step(off_sample, now_mono=64.0)
        self.assertEqual(mid["info"]["state"], "on_task")
        self.assertFalse(mid["snooze_resumed"])
        strayed_again = mon.step(off_sample, now_mono=65.0)
        self.assertEqual(strayed_again["info"]["state"], "strayed")
        self.assertTrue(strayed_again["trigger_alert"])

    def test_snooze_remaining_expiry_and_cancel(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")

        mon.start_snooze(10.0, now_mono=100.0)
        self.assertEqual(mon.snooze_remaining(now_mono=104.0), 6.0)
        mon.cancel_snooze()
        self.assertEqual(mon.snooze_remaining(now_mono=104.0), 0.0)
        self.assertEqual(mon.step(off_sample, now_mono=105.0)["kind"], "evaluated")

        # snooze_remaining clearing expired snooze preserves snooze_resumed on next step
        mon.start_snooze(10.0, now_mono=110.0)
        self.assertEqual(mon.snooze_remaining(now_mono=125.0), 0.0)
        self.assertIsNone(mon._snooze_until)
        res = mon.step(off_sample, now_mono=126.0)
        self.assertTrue(res["snooze_resumed"])
        self.assertEqual(res["info"]["state"], "on_task")

    def test_reevaluate_after_trust_app(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        browser_sample = _sample(
            title="News Feed", proc="firefox", cls="firefox"
        )

        # Stray on untrusted browser
        mon.step(browser_sample, now_mono=10.0)
        strayed = mon.step(browser_sample, now_mono=20.0)
        self.assertEqual(strayed["info"]["state"], "strayed")

        # Trust app and reevaluate with reset_to_on_task=True
        mon.rules.trust_app("firefox")
        res = mon.reevaluate(
            browser_sample, reset_to_on_task=True, now_mono=21.0
        )
        self.assertEqual(res["kind"], "evaluated")
        self.assertTrue(res["eval"]["on_task"])
        self.assertEqual(res["info"]["state"], "on_task")
        self.assertFalse(res["trigger_alert"])

        # Without reset_to_on_task, detector requires recover_samples=2
        mon.rules.remove_rule("trusted_apps", "firefox")
        mon.step(browser_sample, now_mono=22.0)
        mon.step(browser_sample, now_mono=32.0)
        self.assertEqual(mon.detector.state, "strayed")
        mon.rules.trust_app("firefox")
        r1 = mon.reevaluate(
            browser_sample, reset_to_on_task=False, now_mono=33.0
        )
        self.assertEqual(r1["info"]["state"], "strayed")
        r2 = mon.reevaluate(
            browser_sample, reset_to_on_task=False, now_mono=34.0
        )
        self.assertEqual(r2["info"]["state"], "on_task")
        self.assertTrue(r2["state_changed"])

    def test_repeat_alert_not_dropped_after_skip_or_repeat_interval(self):
        mon = self._make_monitor(task="coding python", grace_sec=15.0)
        mon.detector.repeat_sec = 10.0
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")
        own_sample = _sample(pid=os.getpid())

        # Enter strayed -> first alert sets prev_alert=True
        mon.step(off_sample, now_mono=0.0)
        first = mon.step(off_sample, now_mono=15.0)
        self.assertTrue(first["trigger_alert"])
        self.assertTrue(mon.prev_alert)

        # Skip on self_window resets prev_alert without losing detector state
        self.assertEqual(mon.step(own_sample, now_mono=18.0), {"kind": "self_window"})
        self.assertFalse(mon.prev_alert)

        # Repeat alert at t=25.0 (10s after t=15.0) still fires
        repeat = mon.step(off_sample, now_mono=25.0)
        self.assertTrue(repeat["info"]["alert"])
        self.assertTrue(repeat["trigger_alert"])

        # Keep polling within grace_sec, then trigger 2x-backed-off repeat at t=45.0
        mon.step(off_sample, now_mono=35.0)
        repeat2 = mon.step(off_sample, now_mono=45.0)
        self.assertTrue(repeat2["info"]["alert"])
        self.assertTrue(repeat2["trigger_alert"])

    def test_cancel_snooze_resets_detector_off_task_window(self):
        mon = self._make_monitor(task="coding python", grace_sec=20.0)
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")

        # Accumulate 10s off-task before snoozing
        mon.step(off_sample, now_mono=100.0)
        pre = mon.step(off_sample, now_mono=110.0)
        self.assertEqual(pre["info"]["off_task_sec"], 10.0)

        # Snooze for 60s, then cancel early after 15s (still within grace_sec gap)
        mon.start_snooze(60.0, now_mono=110.0)
        self.assertEqual(
            mon.step(off_sample, now_mono=120.0),
            {"kind": "snoozed", "remaining_sec": 50.0},
        )
        mon.cancel_snooze()

        # Resuming after cancel_snooze starts a fresh grace period (off_task_sec == 0.0)
        res = mon.step(off_sample, now_mono=125.0)
        self.assertEqual(res["info"]["state"], "on_task")
        self.assertEqual(res["info"]["off_task_sec"], 0.0)
        self.assertFalse(res["trigger_alert"])

    def test_idle_pause_preserves_grace_countdown_across_long_pause(self):
        mon = self._make_monitor(task="coding python", grace_sec=60.0)
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")
        idle_sample = _sample(
            title="YouTube",
            proc="firefox",
            cls="firefox",
            idle_ms=IDLE_THRESHOLD_MS + 1,
        )

        # 20s off-task, then a 380s idle pause (well beyond grace_sec=60s).
        mon.step(off_sample, now_mono=100.0)
        r_pre = mon.step(off_sample, now_mono=120.0)
        self.assertEqual(r_pre["info"]["off_task_sec"], 20.0)
        self.assertEqual(
            mon.step(idle_sample, now_mono=120.0),
            {"kind": "idle", "snooze_resumed": False},
        )

        # Pause time is excluded: the 20s grace countdown survives.
        r_after_idle = mon.step(off_sample, now_mono=500.0)
        self.assertEqual(r_after_idle["info"]["state"], "on_task")
        self.assertEqual(r_after_idle["info"]["off_task_sec"], 20.0)
        self.assertFalse(r_after_idle["trigger_alert"])

        # Remaining 40s off-task still triggers strayed + alert on schedule.
        r_stray = mon.step(off_sample, now_mono=540.0)
        self.assertEqual(r_stray["info"]["state"], "strayed")
        self.assertTrue(r_stray["trigger_alert"])
        self.assertEqual(r_stray["info"]["off_task_sec"], 60.0)

    def test_no_window_flicker_and_long_pause_preserve_strayed_state(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")

        # A single 0x0/no-window flicker cannot restart the grace clock.
        mon.step(off_sample, now_mono=100.0)
        mon.step(off_sample, now_mono=108.0)
        self.assertEqual(
            mon.step({"win_id": "0x0"}, now_mono=109.0),
            {"kind": "no_window", "snooze_resumed": False},
        )
        r_resumed = mon.step(off_sample, now_mono=110.0)
        self.assertEqual(r_resumed["info"]["state"], "on_task")
        self.assertEqual(r_resumed["info"]["off_task_sec"], 9.0)
        r_stray = mon.step(off_sample, now_mono=111.0)
        self.assertEqual(r_stray["info"]["state"], "strayed")
        self.assertTrue(r_stray["trigger_alert"])

        # Long no-window pause preserves strayed state and alert backoff.
        mon2 = self._make_monitor(task="coding python", grace_sec=10.0)
        mon2.detector.repeat_sec = 5.0
        mon2.step(off_sample, now_mono=100.0)
        first = mon2.step(off_sample, now_mono=110.0)
        self.assertTrue(first["trigger_alert"])
        self.assertEqual(first["info"]["state"], "strayed")
        mon2.step(off_sample, now_mono=111.0)
        self.assertEqual(
            mon2.step({"win_id": "0x0"}, now_mono=112.0),
            {"kind": "no_window", "snooze_resumed": False},
        )
        resumed = mon2.step(off_sample, now_mono=500.0)
        self.assertEqual(resumed["info"]["state"], "strayed")
        self.assertFalse(resumed["trigger_alert"])
        self.assertEqual(resumed["info"]["alert_count"], 1)
        # Only 2s (pause excluded) of the 5s repeat interval elapsed.
        self.assertTrue(mon2.step(off_sample, now_mono=504.0)["trigger_alert"])
        self.assertEqual(mon2.detector.state, "strayed")

    def test_recovery_after_pause_keeps_recovering_samples(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")
        on_sample = _sample(title="main.py", proc="code")
        mon.step(off_sample, now_mono=100.0)
        mon.step(off_sample, now_mono=110.0)
        self.assertEqual(mon.detector.state, "strayed")
        mon.step({"win_id": "0x0"}, now_mono=111.0)

        first_on = mon.step(on_sample, now_mono=400.0)
        self.assertEqual(first_on["info"]["state"], "strayed")
        self.assertTrue(first_on["info"]["recovering"])
        second_on = mon.step(on_sample, now_mono=401.0)
        self.assertEqual(second_on["info"]["state"], "on_task")
        self.assertTrue(second_on["state_changed"])
        self.assertFalse(second_on["trigger_alert"])

    def test_heartbeat_logs_only_when_due_or_state_changes(self):
        mon = self._make_monitor(task="coding python", grace_sec=60.0)
        on_sample = _sample(title="main.py", proc="code")
        mon.step(on_sample, now_mono=100.0)
        mon.step(on_sample, now_mono=105.0)
        mon.step(on_sample, now_mono=114.0)
        with open(self.log_file, "r", encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 1)
        # Heartbeat default is 15s: 100 -> 115 logs another snapshot.
        mon.step(on_sample, now_mono=115.0)
        with open(self.log_file, "r", encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 2)
        # A state/app transition logs immediately without waiting for heartbeat.
        off_sample = _sample(title="YouTube", proc="firefox", cls="firefox")
        mon.step(off_sample, now_mono=116.0)
        with open(self.log_file, "r", encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 3)

    def test_inactive_markers_once_per_pause_kind(self):
        mon = self._make_monitor(task="coding python", grace_sec=60.0)
        on_sample = _sample(title="main.py", proc="code")
        idle_sample = _sample(
            title="main.py", proc="code", idle_ms=IDLE_THRESHOLD_MS + 1
        )
        mon.step(on_sample, now_mono=100.0)
        mon.step(idle_sample, now_mono=105.0)
        mon.step(idle_sample, now_mono=106.0)
        mon.step({"win_id": "0x0"}, now_mono=110.0)
        mon.step(on_sample, now_mono=200.0)
        with open(self.log_file, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f]
        states = [rec["state"] for rec in records]
        self.assertEqual(states, ["on_task", "idle", "no_window", "on_task"])
        self.assertTrue(records[1].get("inactive"))
        self.assertTrue(records[2].get("inactive"))
        self.assertNotIn("inactive", records[0])
        self.assertNotIn("inactive", records[3])

    def test_inactive_marker_only_after_evaluated_activity(self):
        mon = self._make_monitor(task="coding python", grace_sec=60.0)
        mon.step({"win_id": "0x0"}, now_mono=100.0)
        self.assertFalse(os.path.exists(self.log_file))
        mon.step(_sample(idle_ms=IDLE_THRESHOLD_MS + 1), now_mono=105.0)
        self.assertFalse(os.path.exists(self.log_file))
        mon.mark_stopped()
        self.assertFalse(os.path.exists(self.log_file))

    def test_snoozed_marker_written_once_during_break(self):
        mon = self._make_monitor(task="coding python", grace_sec=60.0)
        on_sample = _sample(title="main.py", proc="code")
        mon.step(on_sample, now_mono=100.0)
        mon.start_snooze(50.0, now_mono=100.0)
        mon.step(on_sample, now_mono=110.0)
        mon.step(on_sample, now_mono=120.0)
        mon.step(on_sample, now_mono=151.0)
        with open(self.log_file, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f]
        states = [rec["state"] for rec in records]
        self.assertEqual(states, ["on_task", "snoozed", "on_task"])
        self.assertTrue(records[1].get("inactive"))
        self.assertTrue(records[1]["reason"].startswith("Monitoring paused"))

    def test_write_state_failure_records_error_and_monitoring_continues(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        on_sample = _sample(title="main.py", proc="code")
        with mock.patch(
            "focus_guard.state.write_state",
            side_effect=OSError("read-only"),
        ):
            res = mon.step(on_sample, now_mono=100.0)
        self.assertEqual(res["kind"], "evaluated")
        self.assertTrue(res["eval"]["on_task"])
        self.assertIsInstance(mon.last_persist_error, OSError)

        res2 = mon.step(on_sample, now_mono=101.0)
        self.assertEqual(res2["kind"], "evaluated")
        self.assertIsNone(mon.last_persist_error)

    def test_append_log_failure_records_error_for_evaluated_and_inactive(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        on_sample = _sample(title="main.py", proc="code")
        with mock.patch(
            "focus_guard.state.append_log",
            side_effect=OSError("disk full"),
        ):
            res = mon.step(on_sample, now_mono=100.0)
            self.assertEqual(res["kind"], "evaluated")
            self.assertIsInstance(mon.last_persist_error, OSError)

        # First successful log resets tracking; an inactive marker failure
        # is also recorded without breaking the state machine.
        mon.step(on_sample, now_mono=101.0)
        self.assertIsNone(mon.last_persist_error)
        with mock.patch(
            "focus_guard.state.append_log",
            side_effect=OSError("disk full"),
        ):
            res = mon.step({"win_id": "0x0"}, now_mono=102.0)
        self.assertEqual(res["kind"], "no_window")
        self.assertIsInstance(mon.last_persist_error, OSError)

    def test_mark_stopped_swallows_oserror_and_records_it(self):
        mon = self._make_monitor(task="coding python", grace_sec=10.0)
        mon.step(_sample(title="main.py", proc="code"), now_mono=100.0)
        with mock.patch(
            "focus_guard.state.mark_stopped",
            side_effect=OSError("read-only"),
        ):
            mon.mark_stopped()
        self.assertIsInstance(mon.last_persist_error, OSError)

    def test_instance_kind_marker_written_and_cleared(self):
        mon = Monitor(
            "coding python",
            grace_sec=10.0,
            rules_path=self.rules_path,
            state_file=self.state_file,
            log_file=self.log_file,
            instance_kind="cli",
        )
        self.assertEqual(state.get_instance_kind(self.state_file), "cli")
        mon.mark_stopped()
        self.assertEqual(state.get_instance_kind(self.state_file), "")

    def test_reset_detector_preserves_recover_samples_and_repeat_sec(self):
        mon = self._make_monitor(task="coding python", grace_sec=12.0)
        mon.detector.recover_samples = 4
        mon.detector.repeat_sec = 45.0

        mon.set_task("writing docs")
        self.assertEqual(mon.detector.grace_sec, 12.0)
        self.assertEqual(mon.detector.recover_samples, 4)
        self.assertEqual(mon.detector.repeat_sec, 45.0)

        mon.cancel_snooze()
        self.assertEqual(mon.detector.grace_sec, 12.0)
        self.assertEqual(mon.detector.recover_samples, 4)
        self.assertEqual(mon.detector.repeat_sec, 45.0)


if __name__ == "__main__":
    unittest.main()
