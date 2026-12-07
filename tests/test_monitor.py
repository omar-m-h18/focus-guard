"""Unit tests for focus_guard.monitor."""

import json
import os
import tempfile
import unittest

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
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[2]["alert"])
        self.assertFalse(lines[3]["alert"])

        # mark_stopped persists stopped status
        mon.mark_stopped()
        stopped_data, err = read_state(self.state_file)
        self.assertIsNone(err)
        self.assertEqual(stopped_data["status"], "stopped")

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


if __name__ == "__main__":
    unittest.main()
