"""Unit tests for focus_guard.nudge (pure copy and episode state)."""

import unittest

from focus_guard import nudge


class TestFormatting(unittest.TestCase):
    def test_format_off_task(self):
        cases = [
            (0, "0s"),
            (8, "8s"),
            (59.9, "59s"),
            (60, "1m"),
            (72, "1m 12s"),
            (125, "2m 5s"),
            (-5, "0s"),
            (None, "0s"),
            ("bad", "0s"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(nudge.format_off_task(value), expected)

    def test_format_break_minutes(self):
        cases = [
            (120, 2),
            (300, 5),
            (900, 15),
            (30, 1),
            (None, 5),
            (0, 1),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(nudge.format_break_minutes(value), expected)

    def test_truncate_text_collapses_whitespace_and_ellipsizes(self):
        self.assertEqual(nudge.truncate_text("  a\n  b\tc ", 10), "a b c")
        self.assertEqual(nudge.truncate_text("abcdef", 4), "abc…")
        self.assertEqual(nudge.truncate_text("abcd", 4), "abcd")
        self.assertEqual(nudge.truncate_text(None, 4), "")


class TestSampleLabels(unittest.TestCase):
    def test_clean_app_name(self):
        self.assertEqual(nudge.clean_app_name({"proc": "chrome.exe"}), "chrome")
        self.assertEqual(nudge.clean_app_name({"proc": "", "cls": "firefox"}), "firefox")
        self.assertEqual(nudge.clean_app_name({"proc": "Code.EXE"}), "Code")
        self.assertEqual(nudge.clean_app_name({}), "Unknown app")
        self.assertEqual(nudge.clean_app_name(None), "Unknown app")

    def test_site_from_url(self):
        cases = [
            ("https://www.youtube.com/watch?v=1", "youtube.com"),
            ("http://reddit.com/r/x", "reddit.com"),
            ("HTTPS://WWW.Example.COM/Path?q=1", "example.com"),
            ("https://user@docs.example.com/x#top", "docs.example.com"),
            ("", ""),
            (None, ""),
        ]
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(nudge.site_from_url({"url": url}), expected)

    def test_sample_app_label(self):
        self.assertEqual(
            nudge.sample_app_label(
                {"proc": "firefox", "url": "https://www.youtube.com/watch?v=1"}
            ),
            "youtube.com in firefox",
        )
        self.assertEqual(
            nudge.sample_app_label({"proc": "firefox", "url": None}),
            "firefox",
        )
        self.assertEqual(
            nudge.sample_app_label(
                {"proc": "youtube.com", "url": "https://youtube.com"}
            ),
            "youtube.com",
        )
        self.assertEqual(
            nudge.sample_app_label({"proc": "", "cls": "notepad.exe"}), "notepad"
        )


class TestBuildNudgeCopy(unittest.TestCase):
    SAMPLE = {
        "proc": "firefox",
        "cls": "firefox",
        "title": "Cat Videos - YouTube — Mozilla Firefox",
        "url": "https://www.youtube.com/watch?v=123",
    }

    def test_first_alert_copy(self):
        copy = nudge.build_nudge_copy(
            self.SAMPLE,
            "python terminal",
            "Distraction detected: youtube",
            72.0,
            alert_count=1,
            break_seconds=300,
        )
        self.assertEqual(copy.header, "Off task for 1m 12s")
        self.assertEqual(copy.goal, "Goal: python terminal")
        self.assertEqual(copy.app_label, "youtube.com in firefox")
        self.assertEqual(copy.why, "Distraction detected: youtube")
        self.assertEqual(
            copy.window_title, "Cat Videos - YouTube — Mozilla Firefox"
        )
        self.assertEqual(copy.back_label, "Back to task")
        self.assertEqual(copy.trust_label, "Trust this app")
        self.assertTrue(copy.trust_enabled)
        self.assertEqual(copy.trust_hint, "")
        self.assertEqual(copy.break_label, "Take a 5m break")
        self.assertEqual(copy.toast_title, "Focus Guard — You've drifted")
        self.assertEqual(
            copy.toast_body,
            "youtube.com in firefox · off for 1m 12s"
            " · Distraction detected: youtube",
        )
        self.assertEqual(copy.toast_snooze_label, "Snooze 5m")

    def test_keyword_blocked_copy_disables_trust_with_hint(self):
        copy = nudge.build_nudge_copy(
            self.SAMPLE,
            "python terminal",
            "Distraction detected: youtube",
            72.0,
            blocked_keyword="youtube",
        )
        self.assertFalse(copy.trust_enabled)
        self.assertEqual(copy.trust_label, "Trust this app")
        self.assertIn("youtube", copy.trust_hint)
        self.assertIn("can't override", copy.trust_hint)

    def test_repeat_alert_and_break_duration_copy(self):
        copy = nudge.build_nudge_copy(
            self.SAMPLE,
            "python terminal",
            "Distraction detected: youtube",
            125.0,
            alert_count=2,
            break_seconds=900,
        )
        self.assertEqual(copy.header, "Still off task · 2m 5s")
        self.assertEqual(copy.break_label, "Take a 15m break")
        self.assertEqual(copy.toast_title, "Focus Guard — Still off task")
        self.assertEqual(
            copy.toast_body,
            "Still off task for 2m 5s · youtube.com in firefox"
            " · Distraction detected: youtube",
        )
        self.assertEqual(copy.toast_snooze_label, "Snooze 15m")

    def test_long_reason_title_and_missing_defaults(self):
        sample = {
            "proc": "chrome.exe",
            "title": "A" * 100,
            "url": None,
        }
        reason = "B" * 100
        copy = nudge.build_nudge_copy(
            sample, "C" * 100, reason, 30, alert_count=1, break_seconds=120
        )
        self.assertEqual(copy.why, reason)
        self.assertEqual(len(copy.window_title), 70)
        self.assertTrue(copy.window_title.endswith("…"))
        self.assertTrue(copy.goal.endswith("…"))
        self.assertIn("…", copy.toast_body)
        self.assertEqual(copy.break_label, "Take a 2m break")

        empty = nudge.build_nudge_copy({}, "", "", 0)
        self.assertEqual(empty.app_label, "Unknown app")
        self.assertEqual(empty.window_title, "")
        self.assertEqual(empty.why, "Off task")
        self.assertEqual(empty.goal, "Goal: your goal")


class TestNudgeEpisode(unittest.TestCase):
    def test_alert_dismiss_and_repeat_lifecycle(self):
        ep = nudge.NudgeEpisode()
        self.assertFalse(ep.visible)
        self.assertFalse(ep.dismissed)

        ep.on_alert()
        self.assertTrue(ep.visible)
        self.assertFalse(ep.dismissed)

        ep.on_dismiss()
        self.assertFalse(ep.visible)
        self.assertTrue(ep.dismissed)

        # Further off-task samples stay hidden until the next alert.
        ep.on_strayed()
        self.assertFalse(ep.visible)

        # A repeat alert re-shows the card and clears the dismissal.
        ep.on_alert()
        self.assertTrue(ep.visible)
        self.assertFalse(ep.dismissed)

    def test_on_task_clear_and_hidden_during_recovery(self):
        ep = nudge.NudgeEpisode()
        ep.on_alert()
        ep.on_on_task()
        self.assertFalse(ep.visible)

        # Bouncing off-task again before a new alert still shows if not dismissed.
        ep.on_strayed()
        self.assertTrue(ep.visible)

        ep.on_dismiss()
        ep.clear()
        self.assertFalse(ep.visible)
        self.assertFalse(ep.dismissed)
        ep.on_strayed()
        self.assertTrue(ep.visible)


if __name__ == "__main__":
    unittest.main()
