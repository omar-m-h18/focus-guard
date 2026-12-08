"""Unit tests for focus_guard.summary."""

import json
import os
import tempfile
import unittest
from unittest import mock

from focus_guard import summary


class TestReadLogRecords(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_file = os.path.join(self.tmp.name, "log.jsonl")
        self.rotated_file = f"{self.log_file}.1"

    def test_reads_rotated_then_current_and_skips_bad_lines(self):
        with open(self.rotated_file, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": 100.0, "proc": "code", "on_task": True}) + "\n")
            f.write("\n")
            f.write("{malformed json\n")
            f.write(json.dumps(["not", "a", "dict"]) + "\n")
            f.write(json.dumps({"ts": 101.0, "proc": "firefox", "on_task": False}) + "\n")

        with open(self.log_file, "w", encoding="utf-8") as f:
            f.write("   \n")
            f.write("42\n")
            f.write(json.dumps({"ts": 102.0, "proc": "code", "on_task": True}) + "\n")

        records = summary.read_log_records(self.log_file)
        self.assertEqual([r["ts"] for r in records], [100.0, 101.0, 102.0])

        only_current = summary.read_log_records(self.log_file, include_rotated=False)
        self.assertEqual([r["ts"] for r in only_current], [102.0])

    def test_missing_files_and_default_log_path(self):
        self.assertEqual(summary.read_log_records(self.log_file), [])
        with mock.patch.object(summary.state, "DEFAULT_LOG_FILE", self.log_file):
            with open(self.log_file, "w", encoding="utf-8") as f:
                f.write(json.dumps({"ts": 50.0, "on_task": True}) + "\n")
            records = summary.read_log_records()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["ts"], 50.0)


class TestSummarize(unittest.TestCase):
    def test_24h_vs_7d_windows_and_unsorted_records(self):
        now = 1_700_000_000.0
        records = [
            {"ts": now - 3 * 86400.0, "proc": "steam", "on_task": False, "alert": True},
            {"ts": now - 10 * 86400.0, "proc": "vlc", "on_task": False, "alert": True},
            {"ts": now - 100.0, "proc": "code", "on_task": True},
            {"ts": now - 102.0, "proc": "code", "on_task": True},
            {"ts": now - 99.0, "proc": "firefox", "on_task": False},
            {"ts": "not-a-timestamp", "proc": "bad", "on_task": True},
            {"ts": True, "proc": "bool-ts", "on_task": True},
        ]

        rep_1d = summary.summarize(records, days=1, now_ts=now)
        self.assertEqual(rep_1d["days"], 1)
        self.assertEqual(rep_1d["samples"], 3)
        self.assertEqual(rep_1d["on_task_samples"], 2)
        self.assertEqual(rep_1d["off_task_samples"], 1)
        self.assertEqual(rep_1d["focus_pct"], 75.0)
        self.assertEqual(rep_1d["alerts"], 0)

        rep_7d = summary.summarize(records, days=7, now_ts=now)
        self.assertEqual(rep_7d["days"], 7)
        self.assertEqual(rep_7d["samples"], 4)
        self.assertEqual(rep_7d["on_task_samples"], 2)
        self.assertEqual(rep_7d["off_task_samples"], 2)
        self.assertEqual(rep_7d["focus_pct"], 77.8)
        self.assertEqual(rep_7d["alerts"], 1)

    def test_max_gap_streak_alerts_and_top_lists(self):
        now = 1_000.0
        records = [
            {"ts": 100.0, "proc": "code", "state": "on_task"},
            {"ts": 103.0, "proc": "code", "on_task": True},
            {"ts": 103.0, "proc": "code", "on_task": True},
            {"ts": 150.0, "proc": "code", "on_task": True},  # gap capped at 5.0
            {"ts": 152.0, "proc": "firefox", "on_task": False, "alert": True},
            {"ts": 154.0, "proc": "firefox", "on_task": False, "alert": False},
            {"ts": 156.0, "proc": None, "title": "YouTube", "on_task": False, "alert": True},
            {"ts": 158.0, "proc": "slack", "on_task": False},
            {"ts": 160.0, "proc": "discord", "on_task": False},
            {"ts": 162.0, "proc": "code", "on_task": True},
            {"ts": 164.0, "proc": "code", "on_task": True},
        ]

        rep = summary.summarize(records, days=1, now_ts=now, max_gap_sec=5.0)
        # Streak 1 (100..103): 1.0 + 3.0 + 0.0 = 4.0; gap > 5s resets streak;
        # Streak 2 (150): 5.0; Streak 3 (162..164): 4.0
        self.assertEqual(rep["focused_sec"], 13.0)
        self.assertEqual(rep["off_task_sec"], 10.0)
        self.assertEqual(rep["longest_streak_sec"], 5.0)
        self.assertEqual(rep["alerts"], 2)
        self.assertEqual(len(rep["top_distractions"]), 3)
        self.assertEqual(rep["top_distractions"][0], ["firefox", 2])
        self.assertIn(["YouTube", 1], rep["top_distractions"])
        self.assertEqual(
            set(rep["top_distraction_secs"].keys()),
            {label for label, _ in rep["top_distractions"]},
        )
        self.assertEqual(rep["top_distraction_secs"]["firefox"], 4.0)
        self.assertEqual(rep["top_distraction_secs"]["YouTube"], 2.0)
        self.assertEqual(rep["top_apps"][0], ["code", 6])
        self.assertEqual(rep["top_apps"][1], ["firefox", 2])

    def test_empty_records(self):
        rep = summary.summarize([], days=1, now_ts=1000.0)
        self.assertEqual(
            rep,
            {
                "days": 1,
                "samples": 0,
                "on_task_samples": 0,
                "off_task_samples": 0,
                "focus_pct": 0.0,
                "focused_sec": 0.0,
                "off_task_sec": 0.0,
                "longest_streak_sec": 0.0,
                "alerts": 0,
                "top_distractions": [],
                "top_distraction_secs": {},
                "top_apps": [],
            },
        )

    def test_rejects_nan_and_inf_timestamps(self):
        now = 1_000.0
        records = [
            {"ts": float("nan"), "proc": "code", "on_task": True},
            {"ts": float("inf"), "proc": "code", "on_task": True},
            {"ts": float("-inf"), "proc": "code", "on_task": True},
            {"ts": 999.0, "proc": "code", "on_task": True},
        ]
        rep = summary.summarize(records, days=1, now_ts=now)
        self.assertEqual(rep["samples"], 1)
        self.assertEqual(rep["focused_sec"], 1.0)

    def test_streak_resets_on_gap_and_first_dt_respects_max_gap(self):
        records = [
            {"ts": 100.0, "proc": "code", "on_task": True},
            {"ts": 104.0, "proc": "code", "on_task": True},
            {"ts": 120.0, "proc": "code", "on_task": True},
            {"ts": 122.0, "proc": "code", "on_task": True},
        ]
        rep = summary.summarize(records, days=1, now_ts=200.0, max_gap_sec=5.0)
        # First streak: 1.0 + 4.0 = 5.0; gap (16.0 > 5.0) resets; second: 5.0 + 2.0 = 7.0
        self.assertEqual(rep["longest_streak_sec"], 7.0)

        single = [{"ts": 100.0, "proc": "code", "on_task": True}]
        self.assertEqual(
            summary.summarize(single, days=1, now_ts=200.0, max_gap_sec=0.5)["focused_sec"],
            0.5,
        )
        self.assertEqual(
            summary.summarize(single, days=1, now_ts=200.0, max_gap_sec=0.0)["focused_sec"],
            0.0,
        )

    def test_focus_pct_uses_time_ratio_and_falls_back_to_sample_ratio(self):
        # 1 on-task sample after a >5s gap (5.0s) vs 2 quick off-task samples (1.0s + 1.0s = 2.0s)
        records = [
            {"ts": 100.0, "proc": "firefox", "on_task": False},
            {"ts": 101.0, "proc": "firefox", "on_task": False},
            {"ts": 120.0, "proc": "code", "on_task": True},
        ]
        rep = summary.summarize(records, days=1, now_ts=200.0, max_gap_sec=5.0)
        self.assertEqual(rep["focused_sec"], 5.0)
        self.assertEqual(rep["off_task_sec"], 2.0)
        # Time-based: 5 / 7 * 100 = 71.4% (not 1/3 = 33.3%)
        self.assertEqual(rep["focus_pct"], 71.4)

        # When total time is 0 (e.g. max_gap_sec=0.0), fall back to sample ratio (1/3 = 33.3%)
        rep_zero = summary.summarize(records, days=1, now_ts=200.0, max_gap_sec=0.0)
        self.assertEqual(rep_zero["focused_sec"], 0.0)
        self.assertEqual(rep_zero["off_task_sec"], 0.0)
        self.assertEqual(rep_zero["focus_pct"], 33.3)

    def test_top_distractions_sorted_by_duration_not_count(self):
        # "slack" has 2 samples totaling 2.0s; "firefox" has 1 sample totaling 5.0s
        records = [
            {"ts": 100.0, "proc": "slack", "on_task": False},
            {"ts": 101.0, "proc": "slack", "on_task": False},
            {"ts": 120.0, "proc": "firefox", "on_task": False},
        ]
        rep = summary.summarize(records, days=1, now_ts=200.0, max_gap_sec=5.0)
        self.assertEqual(rep["top_distractions"], [["firefox", 1], ["slack", 2]])
        self.assertEqual(rep["top_distraction_secs"], {"firefox": 5.0, "slack": 2.0})

    def test_record_label_enriches_distraction_keyword_when_proc_present(self):
        self.assertEqual(
            summary._record_label(
                {"proc": "firefox", "title": "YouTube", "reason": "Distraction detected: youtube"}
            ),
            "firefox · youtube",
        )
        self.assertEqual(
            summary._record_label(
                {"proc": "firefox", "title": "Docs", "reason": "Distraction detected:   "}
            ),
            "firefox",
        )
        self.assertEqual(
            summary._record_label(
                {"proc": "firefox", "title": "Docs", "reason": "Off task"}
            ),
            "firefox",
        )
        self.assertEqual(
            summary._record_label(
                {"proc": None, "title": "YouTube", "reason": "Distraction detected: youtube"}
            ),
            "YouTube",
        )
        self.assertEqual(
            summary._record_label({"proc": "", "title": "", "reason": "Distraction detected: youtube"}),
            "unknown",
        )

        records = [
            {
                "ts": 100.0,
                "proc": "firefox",
                "title": "YouTube",
                "on_task": False,
                "reason": "Distraction detected: youtube",
            },
            {
                "ts": 104.0,
                "proc": "firefox",
                "title": "Reddit",
                "on_task": False,
                "reason": "Distraction detected: reddit",
            },
        ]
        rep = summary.summarize(records, days=1, now_ts=200.0, max_gap_sec=5.0)
        self.assertEqual(
            rep["top_distractions"],
            [["firefox · reddit", 1], ["firefox · youtube", 1]],
        )
        self.assertEqual(
            rep["top_distraction_secs"],
            {"firefox · reddit": 4.0, "firefox · youtube": 1.0},
        )


class TestFormatSummary(unittest.TestCase):
    def test_empty_report(self):
        rep = summary.summarize([], days=1, now_ts=1000.0)
        self.assertEqual(summary.format_summary(rep), "No activity recorded in this period.")

    def test_populated_report(self):
        rep = {
            "days": 7,
            "samples": 12,
            "on_task_samples": 9,
            "off_task_samples": 3,
            "focus_pct": 75.0,
            "focused_sec": 3665.0,
            "off_task_sec": 125.0,
            "longest_streak_sec": 1800.0,
            "alerts": 2,
            "top_distractions": [["firefox", 2], ["YouTube", 1]],
            "top_apps": [["code", 9], ["firefox", 2], ["YouTube", 1]],
        }
        text = summary.format_summary(rep)
        self.assertIn("last 7 days", text)
        self.assertIn("75.0%", text)
        self.assertIn("1h 1m 5s", text)
        self.assertIn("2m 5s", text)
        self.assertIn("30m", text)
        self.assertIn("2", text)
        self.assertIn("firefox (2)", text)
        self.assertIn("YouTube (1)", text)

        override_text = summary.format_summary(rep, days=1)
        self.assertIn("last 1 day", override_text)

    def test_populated_report_with_top_distraction_secs(self):
        rep = {
            "days": 1,
            "samples": 5,
            "on_task_samples": 2,
            "off_task_samples": 3,
            "focus_pct": 40.0,
            "focused_sec": 60.0,
            "off_task_sec": 170.0,
            "longest_streak_sec": 60.0,
            "alerts": 1,
            "top_distractions": [["youtube", 2], ["firefox", 1], ["reddit", 1]],
            "top_distraction_secs": {"youtube": 45.0, "firefox": 125.0},
            "top_apps": [["code", 2], ["youtube", 2], ["firefox", 1]],
        }
        text = summary.format_summary(rep)
        self.assertIn("youtube (45s), firefox (2m 5s), reddit (1)", text)

    def test_focus_pct_none_and_non_finite_days(self):
        rep = {
            "days": float("nan"),
            "samples": 3,
            "focus_pct": None,
            "focused_sec": 10.0,
            "off_task_sec": 5.0,
            "longest_streak_sec": 10.0,
            "alerts": 0,
            "top_distractions": [],
        }
        text = summary.format_summary(rep)
        self.assertIn("all recorded activity", text)
        self.assertIn("0.0%", text)


if __name__ == "__main__":
    unittest.main()
