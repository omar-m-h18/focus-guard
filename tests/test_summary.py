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
        self.assertEqual(rep_1d["focus_pct"], 66.7)
        self.assertEqual(rep_1d["alerts"], 0)

        rep_7d = summary.summarize(records, days=7, now_ts=now)
        self.assertEqual(rep_7d["days"], 7)
        self.assertEqual(rep_7d["samples"], 4)
        self.assertEqual(rep_7d["on_task_samples"], 2)
        self.assertEqual(rep_7d["off_task_samples"], 2)
        self.assertEqual(rep_7d["focus_pct"], 50.0)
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
        # First streak: 1.0 + 3.0 + 0.0 + 5.0 = 9.0; second streak: 2.0 + 2.0 = 4.0
        self.assertEqual(rep["focused_sec"], 13.0)
        self.assertEqual(rep["off_task_sec"], 10.0)
        self.assertEqual(rep["longest_streak_sec"], 9.0)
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


if __name__ == "__main__":
    unittest.main()
