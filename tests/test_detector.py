"""Unit tests for focus_guard.detector."""

import unittest

from focus_guard.detector import Detector


class TestDetector(unittest.TestCase):
    def test_stays_on_task_continuously(self):
        det = Detector(grace_sec=8.0, recover_samples=2)
        for i in range(10):
            info = det.update(i * 1000, True, reason="terminal")
            self.assertEqual(info["state"], "on_task")
            self.assertTrue(info["on_task"])
            self.assertEqual(info["off_task_sec"], 0.0)
            self.assertFalse(info["alert"])
            self.assertEqual(info["reason"], "terminal")

    def test_brief_off_task_does_not_stray_and_resets_on_return(self):
        det = Detector(grace_sec=8.0, recover_samples=2)
        # Off-task for 5s (< 8s grace_sec)
        for t in (0, 2000, 5000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "on_task")
            self.assertFalse(info["on_task"])
            self.assertFalse(info["alert"])
        self.assertEqual(info["off_task_sec"], 5.0)

        # Return on_task resets _off_since and off_task_sec
        info = det.update(6000, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertTrue(info["on_task"])
        self.assertEqual(info["off_task_sec"], 0.0)
        self.assertFalse(info["alert"])
        self.assertIsNone(det._off_since)

        # Another 5s off-task still stays on_task (not cumulative across on_task)
        det.update(7000, False, reason="browser")
        info = det.update(12000, False, reason="browser")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["off_task_sec"], 5.0)
        self.assertFalse(info["alert"])

    def test_off_task_reaches_grace_sec_strays_and_alerts_once(self):
        det = Detector(grace_sec=8.0, recover_samples=2)
        for t in (0, 4000, 7000):
            info = det.update(t, False, reason="distraction")
            self.assertEqual(info["state"], "on_task")
            self.assertFalse(info["alert"])

        # t=8000: 8.0s >= grace_sec -> transitions to strayed and fires one-shot alert
        info = det.update(8000, False, reason="distraction")
        self.assertEqual(info["state"], "strayed")
        self.assertFalse(info["on_task"])
        self.assertEqual(info["off_task_sec"], 8.0)
        self.assertTrue(info["alert"])
        self.assertEqual(info["reason"], "distraction")

        # Subsequent strayed samples keep state="strayed" and alert=False
        info = det.update(9000, False, reason="distraction")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["off_task_sec"], 9.0)
        self.assertFalse(info["alert"])

    def test_recover_samples_returns_to_on_task_and_rearms_alert(self):
        det = Detector(grace_sec=5.0, recover_samples=2)
        det.update(0, False)
        info = det.update(5000, False)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

        # 1 on_task sample is not enough (< recover_samples=2)
        info = det.update(6000, True)
        self.assertEqual(info["state"], "strayed")
        self.assertFalse(info["alert"])

        # Interruption with off_task resets _on_count
        info = det.update(7000, False)
        self.assertEqual(info["state"], "strayed")
        self.assertFalse(info["alert"])
        self.assertEqual(det._on_count, 0)

        # Now 2 consecutive on_task samples recover to on_task
        self.assertEqual(det.update(8000, True)["state"], "strayed")
        info = det.update(9000, True)
        self.assertEqual(info["state"], "on_task")
        self.assertFalse(info["alert"])

        # Straying again re-arms and fires a new one-shot alert
        det.update(10000, False)
        rearm = det.update(15000, False)
        self.assertEqual(rearm["state"], "strayed")
        self.assertTrue(rearm["alert"])

    def test_gap_reset_resets_off_since_and_on_count(self):
        # Gap > grace_sec * 1000 ms resets _off_since
        det = Detector(grace_sec=5.0, recover_samples=2)
        det.update(0, False)
        det.update(2000, False)
        # Jump 5001 ms (> 5000 ms) -> resets _off_since to 7001
        info = det.update(7001, False)
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["off_task_sec"], 0.0)
        self.assertFalse(info["alert"])
        # Needs full 5.0s from 7001 to stray
        self.assertEqual(det.update(11001, False)["state"], "on_task")
        info = det.update(12001, False)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

        # Gap > grace_sec * 1000 ms resets _on_count while recovering
        det.update(13001, True)
        self.assertEqual(det._on_count, 1)
        self.assertEqual(det.state, "strayed")
        # Jump 5001 ms -> resets _on_count to 0 before incrementing to 1
        info = det.update(18002, True)
        self.assertEqual(det._on_count, 1)
        self.assertEqual(info["state"], "strayed")
        # Next consecutive sample reaches recover_samples=2
        info = det.update(19002, True)
        self.assertEqual(info["state"], "on_task")

    def test_default_grace_sec_and_set_grace_live(self):
        det = Detector()
        self.assertEqual(det.grace_sec, 30.0)

        det.update(0, False)
        info = det.update(20000, False)
        self.assertEqual(info["state"], "on_task")
        self.assertFalse(info["alert"])

        det.set_grace(60.0)
        self.assertEqual(det.grace_sec, 60.0)

        # At 35s off-task, old 30s default would have strayed; live 60s stays on_task
        info = det.update(35000, False)
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["off_task_sec"], 35.0)
        self.assertFalse(info["alert"])

        # At 60s off-task, transitions to strayed and alerts
        info = det.update(60000, False)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

        # Negative grace_sec clamps to 0.0
        det.set_grace(-5.0)
        self.assertEqual(det.grace_sec, 0.0)

    def test_phase_transitions_and_grace_sec_in_dict(self):
        det = Detector(grace_sec=8.0, recover_samples=2)

        # Initial on_task -> phase="on_task", grace_sec=8.0
        info = det.update(0, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["phase"], "on_task")
        self.assertEqual(info["grace_sec"], 8.0)

        # Off-task while off_task_sec < grace_sec -> state="on_task", phase="grace"
        for t in (1000, 4000, 8000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "on_task")
            self.assertEqual(info["phase"], "grace")
            self.assertEqual(info["grace_sec"], 8.0)

        # At off_task_sec >= grace_sec (9000 - 1000 = 8.0s) -> state="strayed", phase="strayed"
        info = det.update(9000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["phase"], "strayed")
        self.assertEqual(info["grace_sec"], 8.0)

        # Partial recovery (1 of 2 samples) keeps state="strayed", phase="strayed"
        info = det.update(10000, True, reason="editor")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["phase"], "strayed")

        # Complete recovery (2 of 2 samples) -> state="on_task", phase="on_task"
        info = det.update(11000, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["phase"], "on_task")

        # Live set_grace updates grace_sec in returned dict
        det.set_grace(12.0)
        info = det.update(12000, False, reason="browser")
        self.assertEqual(info["phase"], "grace")
        self.assertEqual(info["grace_sec"], 12.0)

    def test_repeat_alerts_escalate_urgency_and_reset_on_recovery(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=10.0)
        det.update(0, False, reason="browser")

        # First alert at t=5000 -> alert_count=1, urgency="normal"
        info = det.update(5000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        # Before repeat_sec (10s) -> no alert, urgency remains "normal"
        info = det.update(14000, False, reason="browser")
        self.assertFalse(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        # At t=15000 (10s since first alert) -> repeat alert, urgency="critical"
        info = det.update(15000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 2)
        self.assertEqual(info["urgency"], "critical")

        # At t=25000 (10s since second alert) -> third alert, urgency="critical"
        info = det.update(25000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 3)
        self.assertEqual(info["urgency"], "critical")

        # Recover to on_task -> resets _alert_count and urgency
        det.update(26000, True, reason="editor")
        info = det.update(27000, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["alert_count"], 0)
        self.assertEqual(info["urgency"], "normal")

    def test_repeat_sec_zero_disables_repeats(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=0)
        det.update(0, False, reason="browser")

        info = det.update(5000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        for t in (10000, 60000, 300000):
            info = det.update(t, False, reason="browser")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 1)
            self.assertEqual(info["urgency"], "normal")


if __name__ == "__main__":
    unittest.main()
