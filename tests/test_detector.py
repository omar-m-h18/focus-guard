"""Unit tests for focus_guard.detector."""

import unittest

from focus_guard.detector import Detector


class TestDetector(unittest.TestCase):
    def test_stays_on_task_for_on_task_samples(self):
        det = Detector()
        for i in range(10):
            info = det.update(i * 1000, 1.0)
            self.assertEqual(info["state"], "on_task")
            self.assertFalse(info["alert"])
            self.assertLess(info["D"], 0.5)

    def test_enters_strayed_only_after_d_above_enter_for_hyst_seconds(self):
        det = Detector(enter=0.80, exit=0.60, hyst=5.0, hyst_samples=3,
                       evidence_enter=0.5, alpha=0.5, tau=60.0)
        # t=0: D = 0.5*0.5 + 0.5*1.0 = 0.75 (< 0.80), above_since not set
        info = det.update(0, 0.0)
        self.assertEqual(info["state"], "on_task")
        self.assertFalse(info["alert"])

        # t=1000: D = 0.875 (>= 0.80), above_since = 1000
        for t in (1000, 2000, 3000, 4000, 5000):
            info = det.update(t, 0.0)
            self.assertEqual(info["state"], "on_task")
            self.assertFalse(info["alert"])

        # t=6000: (6000 - 1000) / 1000.0 == 5.0 >= hyst
        info = det.update(6000, 0.0)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

        # Next strayed sample must NOT fire another alert
        info = det.update(7000, 0.0)
        self.assertEqual(info["state"], "strayed")
        self.assertFalse(info["alert"])

    def test_alert_waits_for_evidence_enter_and_is_one_shot(self):
        det = Detector(enter=0.80, exit=0.60, hyst=0.0, hyst_samples=3,
                       evidence_enter=1.5, alpha=0.0, tau=60.0)
        # Sample 1: D=1.0, hyst=0.0 -> strayed immediately, but E=1.0 < 1.5
        info1 = det.update(0, 0.0)
        self.assertEqual(info1["state"], "strayed")
        self.assertLess(info1["E"], 1.5)
        self.assertFalse(info1["alert"])

        # Sample 2: E crosses 1.5 -> one-shot alert fires
        info2 = det.update(1000, 0.0)
        self.assertEqual(info2["state"], "strayed")
        self.assertGreaterEqual(info2["E"], 1.5)
        self.assertTrue(info2["alert"])

        # Sample 3: still strayed & high E, alert stays False
        info3 = det.update(2000, 0.0)
        self.assertEqual(info3["state"], "strayed")
        self.assertFalse(info3["alert"])

    def test_exits_strayed_only_after_consecutive_hyst_samples_and_rearms(self):
        det = Detector(enter=0.80, exit=0.60, hyst=2.0, hyst_samples=3,
                       evidence_enter=0.5, alpha=0.0, tau=60.0)
        # Enter strayed (hyst=2.0s) and fire first alert
        self.assertEqual(det.update(0, 0.0)["state"], "on_task")
        self.assertEqual(det.update(1000, 0.0)["state"], "on_task")
        info = det.update(2000, 0.0)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

        # Two on-task samples (D=0.0 <= 0.60) -> still strayed (< 3 samples)
        self.assertEqual(det.update(3000, 1.0)["state"], "strayed")
        self.assertEqual(det.update(4000, 1.0)["state"], "strayed")

        # Interruption with off-task sample resets consecutive below_count
        self.assertEqual(det.update(5000, 0.0)["state"], "strayed")

        # Now 3 consecutive samples <= exit are needed
        self.assertEqual(det.update(6000, 1.0)["state"], "strayed")
        self.assertEqual(det.update(7000, 1.0)["state"], "strayed")
        info = det.update(8000, 1.0)
        self.assertEqual(info["state"], "on_task")
        self.assertFalse(info["alert"])

        # Straying again re-arms and fires alert once more
        self.assertEqual(det.update(9000, 0.0)["state"], "on_task")
        self.assertEqual(det.update(10000, 0.0)["state"], "on_task")
        rearm_info = det.update(11000, 0.0)
        self.assertEqual(rearm_info["state"], "strayed")
        self.assertTrue(rearm_info["alert"])

    def test_gap_greater_than_hyst_ms_resets_above_since(self):
        det = Detector(enter=0.80, exit=0.60, hyst=5.0, hyst_samples=3,
                       evidence_enter=0.5, alpha=0.0, tau=60.0)
        # t=0: D=1.0 >= 0.80 -> above_since = 0
        self.assertEqual(det.update(0, 0.0)["state"], "on_task")
        # t=2000: gap 2000 <= 5000 -> above_since remains 0
        self.assertEqual(det.update(2000, 0.0)["state"], "on_task")
        # Jump to t=7001: gap 5001 > 5000 -> resets above_since to 7001, stays on_task
        info = det.update(7001, 0.0)
        self.assertEqual(info["state"], "on_task")
        # At t=12001 (5.0s after 7001), transitions to strayed
        info = det.update(12001, 0.0)
        self.assertEqual(info["state"], "strayed")
        self.assertTrue(info["alert"])

    def test_gap_greater_than_hyst_ms_resets_below_count(self):
        det = Detector(enter=0.80, exit=0.60, hyst=5.0, hyst_samples=3,
                       evidence_enter=0.5, alpha=0.0, tau=60.0)
        det.update(0, 0.0)
        det.update(5000, 0.0)
        self.assertEqual(det.state, "strayed")

        # 2 consecutive samples below exit
        self.assertEqual(det.update(6000, 1.0)["state"], "strayed")
        self.assertEqual(det.update(7000, 1.0)["state"], "strayed")

        # Gap > 5000 ms resets below_count to 0 before incrementing to 1
        self.assertEqual(det.update(12001, 1.0)["state"], "strayed")
        # Needs 2 more consecutive samples to reach 3
        self.assertEqual(det.update(13001, 1.0)["state"], "strayed")
        self.assertEqual(det.update(14001, 1.0)["state"], "on_task")


if __name__ == "__main__":
    unittest.main()
