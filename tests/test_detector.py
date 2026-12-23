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

        # Gap > grace_sec * 1000 ms resets _on_count and stale strayed/alert state
        det.update(13001, True)
        self.assertEqual(det._on_count, 1)
        self.assertEqual(det.state, "strayed")
        # Jump 5001 ms -> resets state to on_task, clears alerts, and resets _on_count before incrementing to 1
        info = det.update(18002, True)
        self.assertEqual(det._on_count, 1)
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["alert_count"], 0)
        self.assertIsNone(det._last_alert_t)
        self.assertFalse(det._alerted)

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
        self.assertFalse(info["recovering"])

        # Off-task while off_task_sec < grace_sec -> state="on_task", phase="grace"
        for t in (1000, 4000, 8000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "on_task")
            self.assertEqual(info["phase"], "grace")
            self.assertEqual(info["grace_sec"], 8.0)
            self.assertFalse(info["recovering"])

        # At off_task_sec >= grace_sec (9000 - 1000 = 8.0s) -> state="strayed", phase="strayed"
        info = det.update(9000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["phase"], "strayed")
        self.assertEqual(info["grace_sec"], 8.0)
        self.assertFalse(info["recovering"])

        # Partial recovery (1 of 2 samples) keeps state="strayed", phase="strayed", recovering=True
        info = det.update(10000, True, reason="editor")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["phase"], "strayed")
        self.assertTrue(info["recovering"])

        # Complete recovery (2 of 2 samples) -> state="on_task", phase="on_task", recovering=False
        info = det.update(11000, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["phase"], "on_task")
        self.assertFalse(info["recovering"])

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
        det.update(10000, False, reason="browser")
        info = det.update(14000, False, reason="browser")
        self.assertFalse(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        # At t=15000 (10s since first alert) -> repeat alert, urgency="critical"
        info = det.update(15000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 2)
        self.assertEqual(info["urgency"], "critical")

        # At t=35000 (20s since second alert, 2x backoff) -> third alert, urgency="critical"
        for t in (20000, 25000, 30000, 34000):
            info = det.update(t, False, reason="browser")
            self.assertFalse(info["alert"])
        info = det.update(35000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 3)
        self.assertEqual(info["urgency"], "critical")

        # Recover to on_task -> resets _alert_count and urgency
        det.update(36000, True, reason="editor")
        info = det.update(37000, True, reason="editor")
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

        for t in range(10000, 65000, 5000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "strayed")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 1)
            self.assertEqual(info["urgency"], "normal")

    def test_repeat_alert_does_not_fire_on_task_during_partial_recovery(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=10.0)
        det.update(0, False, reason="browser")
        info = det.update(5000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        # Keep sampling within grace_sec so no gap reset occurs before repeat_sec elapses
        info = det.update(10000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertFalse(info["alert"])

        # Partial recovery at >= repeat_sec after first alert must not fire repeat or escalate
        info = det.update(15000, True, reason="editor")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["on_task"])
        self.assertFalse(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

        # Returning off-task while still strayed and >= repeat_sec fires the repeat alert
        info = det.update(16000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 2)
        self.assertEqual(info["urgency"], "critical")

    def test_gap_reset_clears_stale_strayed_and_alert_state(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=10.0)
        det.update(0, False, reason="browser")
        info = det.update(5000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)

        # After a gap > grace_sec * 1000 ms, an off-task sample starts a fresh grace period
        # instead of immediately firing a repeat alert with off_task_sec=0.0
        info = det.update(25000, False, reason="browser")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["phase"], "grace")
        self.assertEqual(info["off_task_sec"], 0.0)
        self.assertFalse(info["alert"])
        self.assertEqual(info["alert_count"], 0)
        self.assertEqual(info["urgency"], "normal")

        # Staying off-task for full grace_sec transitions to strayed with a fresh normal alert
        info = det.update(30000, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertEqual(info["off_task_sec"], 5.0)
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

    def test_grace_zero_allows_one_second_polling_jitter_without_gap_reset(self):
        det = Detector(grace_sec=0.0, recover_samples=2, repeat_sec=10.0)
        info = det.update(0, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)

        # ~1s ticks with jitter (1050ms, 1200ms, 1500ms <= 2000ms) must not gap-reset
        for t in (1050, 2250, 3750, 5000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "strayed")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 1)

        # Partial recovery + jittery second on_task sample recovers normally
        info = det.update(6200, True, reason="editor")
        self.assertEqual(info["state"], "strayed")
        info = det.update(7400, True, reason="editor")
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["alert_count"], 0)

        # Real gap (> 2000ms) still resets state even before repeat_sec elapses
        det.update(8400, False, reason="browser")
        info = det.update(10500, False, reason="browser")
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)
        self.assertEqual(info["urgency"], "normal")

    def test_repeat_alert_backoff_and_max_alerts_cap(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=10.0)
        det.update(0, False, reason="browser")

        # 1st alert at t=5000
        info = det.update(5000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)

        # 2nd alert after 1x repeat_sec (10s) at t=15000
        det.update(10000, False, reason="browser")
        info = det.update(15000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 2)

        # 3rd alert requires 2x repeat_sec (20s) -> not at t=25000 or t=34000, fires at t=35000
        for t in (20000, 25000, 30000, 34000):
            info = det.update(t, False, reason="browser")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 2)
        info = det.update(35000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 3)

        # 4th alert requires 4x repeat_sec (40s) -> fires at t=75000
        for t in range(40000, 75000, 5000):
            info = det.update(t, False, reason="browser")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 3)
        info = det.update(74000, False, reason="browser")
        self.assertFalse(info["alert"])
        info = det.update(75000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 4)

        # Capped at max_alerts=4 for the rest of the stray episode
        for t in range(80000, 140000, 5000):
            info = det.update(t, False, reason="browser")
            self.assertEqual(info["state"], "strayed")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 4)

    def test_custom_max_alerts_and_episode_reset(self):
        det = Detector(grace_sec=5.0, recover_samples=2, repeat_sec=10.0, max_alerts=2)
        det.update(0, False, reason="browser")
        self.assertTrue(det.update(5000, False, reason="browser")["alert"])
        det.update(10000, False, reason="browser")
        info = det.update(15000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 2)

        # No 3rd alert even after > 2x repeat_sec
        for t in range(20000, 50000, 5000):
            info = det.update(t, False, reason="browser")
            self.assertFalse(info["alert"])
            self.assertEqual(info["alert_count"], 2)

        # Recovery resets cap for the next stray episode
        det.update(51000, True, reason="editor")
        self.assertEqual(det.update(52000, True, reason="editor")["state"], "on_task")
        det.update(53000, False, reason="browser")
        info = det.update(58000, False, reason="browser")
        self.assertTrue(info["alert"])
        self.assertEqual(info["alert_count"], 1)

    def test_pause_excludes_idle_time_and_preserves_grace(self):
        det = Detector(grace_sec=8.0)
        det.update(0, False)
        det.update(4000, False)
        self.assertTrue(det.pause(4000))
        self.assertFalse(det.pause(5000))

        # 100s pause: only the 4s already accrued counts toward grace.
        self.assertTrue(det.resume(104000))
        self.assertFalse(det.resume(105000))
        info = det.update(104000, False)
        self.assertEqual(info["state"], "on_task")
        self.assertEqual(info["off_task_sec"], 4.0)
        self.assertFalse(info["alert"])

        info = det.update(108000, False)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])
        self.assertEqual(info["off_task_sec"], 8.0)

    def test_pause_preserves_strayed_state_and_repeat_schedule(self):
        det = Detector(grace_sec=8.0, repeat_sec=5.0)
        det.update(0, False)
        first = det.update(8000, False)
        self.assertTrue(first["alert"])
        det.update(9000, False)
        det.pause(9000)
        det.resume(109000)

        resumed = det.update(109000, False)
        self.assertEqual(resumed["state"], "strayed")
        self.assertFalse(resumed["alert"])
        self.assertEqual(resumed["off_task_sec"], 9.0)
        self.assertEqual(resumed["alert_count"], 1)

        # Last alert shifted to 108000; only active time counts toward repeat.
        self.assertFalse(det.update(112000, False)["alert"])
        repeated = det.update(113000, False)
        self.assertTrue(repeated["alert"])
        self.assertEqual(repeated["alert_count"], 2)

    def test_update_after_pause_auto_resumes(self):
        det = Detector(grace_sec=8.0)
        det.update(0, True)
        det.pause(1000)
        info = det.update(100000, True)
        self.assertEqual(info["state"], "on_task")
        self.assertIsNone(det._paused_at)


if __name__ == "__main__":
    unittest.main()
