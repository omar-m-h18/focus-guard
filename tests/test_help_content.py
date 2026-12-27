"""Tests for pure help/changelog/diagnostics content modules."""

import os
import tempfile
import unittest

from focus_guard import __version__, changelog, diagnostics, help_content


class TestHelpContent(unittest.TestCase):
    def test_tutorial_has_six_pages_with_content(self):
        self.assertEqual(len(help_content.TUTORIAL_PAGES), 6)
        self.assertGreaterEqual(help_content.TUTORIAL_VERSION, 1)
        for page in help_content.TUTORIAL_PAGES:
            self.assertTrue(page.title.strip())
            self.assertTrue(page.body.strip())

    def test_final_page_says_where_to_find_help(self):
        text = help_content.TUTORIAL_PAGES[-1].body
        self.assertIn("Help", text)
        self.assertIn("F1", text)

    def test_faq_items_non_empty_and_cover_expected_topics(self):
        self.assertGreaterEqual(len(help_content.FAQ_ITEMS), 8)
        text = "\n".join(
            f"{item.question}\n{item.answer}" for item in help_content.FAQ_ITEMS
        )
        for needle in (
            "Trust this app",
            "Pause",
            "Break",
            "internet",
            "Where is my data",
            "Wayland",
            "F1",
        ):
            self.assertIn(needle, text)
        for item in help_content.FAQ_ITEMS:
            self.assertTrue(item.question.strip())
            self.assertTrue(item.answer.strip())

    def test_shortcuts_include_documented_bindings(self):
        keys = {s.keys for s in help_content.SHORTCUTS}
        for expected in (
            "Ctrl+P",
            "Ctrl+B",
            "Ctrl+M",
            "Ctrl+L",
            "Ctrl+Shift+N",
            "Ctrl+Q",
            "F1",
            "Esc",
        ):
            self.assertIn(expected, keys)
        for shortcut in help_content.SHORTCUTS:
            self.assertTrue(shortcut.action.strip())

    def test_help_urls_are_https(self):
        for name in ("docs", "changelog", "releases", "issues", "repo", "license"):
            self.assertTrue(help_content.HELP_URLS[name].startswith("https://"))
        self.assertEqual(
            help_content.HELP_URLS["changelog"], help_content.CHANGELOG_URL
        )


class TestDiagnostics(unittest.TestCase):
    def test_app_version_matches_package_version(self):
        self.assertEqual(diagnostics.app_version(), __version__)

    def test_build_diagnostics_redacts_private_content(self):
        text = diagnostics.build_diagnostics(
            version="9.9.9",
            platform_name="TestOS 1.0",
            ui="GTK 3",
            data_dir_path="/tmp/fg-data",
        )
        self.assertIn("Focus Guard 9.9.9", text)
        self.assertIn("Platform: TestOS 1.0", text)
        self.assertIn("UI: GTK 3", text)
        self.assertIn("Data folder: /tmp/fg-data", text)
        for forbidden in ("window", "rule", "log", "http://", "https://", "token"):
            self.assertNotIn(forbidden, text.lower())

    def test_platform_label_default_and_override(self):
        self.assertEqual(diagnostics.platform_label("Linux 6.1"), "Linux 6.1")
        self.assertTrue(diagnostics.platform_label().strip())


class TestAutostartDiagnostics(unittest.TestCase):
    def test_linux_autostart_path_and_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = diagnostics.linux_autostart_path(home=tmp)
            self.assertEqual(
                path,
                os.path.join(tmp, ".config", "autostart", "focus-guard.desktop"),
            )
            self.assertFalse(
                diagnostics.autostart_enabled(platform_name="linux", home=tmp)
            )
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[Desktop Entry]\n")
            self.assertTrue(
                diagnostics.autostart_enabled(platform_name="linux", home=tmp)
            )

    def test_windows_override_and_status_text(self):
        self.assertTrue(
            diagnostics.autostart_enabled(
                platform_name="win32", windows_run_enabled=True
            )
        )
        self.assertFalse(
            diagnostics.autostart_enabled(
                platform_name="win32", windows_run_enabled=False
            )
        )
        self.assertTrue(
            diagnostics.autostart_status_text(True).startswith("Autostart: On")
        )
        self.assertTrue(
            diagnostics.autostart_status_text(False).startswith("Autostart: Off")
        )


class TestInAppChangelog(unittest.TestCase):
    def test_entries_cover_versions_and_are_reverse_chronological(self):
        versions = [entry.version for entry in changelog.CHANGELOG_ENTRIES]
        self.assertEqual(versions[0], "0.5.2")
        released = versions
        self.assertIn("0.5.1", versions)
        self.assertIn("0.5.0", versions)
        self.assertIn("0.4.1", versions)
        self.assertIn("0.4.0", versions)
        self.assertIn("0.3.1", versions)
        self.assertIn("0.2.0", versions)
        self.assertIn("0.1.0", versions)
        self.assertEqual(
            released,
            sorted(released, key=lambda v: tuple(map(int, v.split("."))), reverse=True),
        )
        for entry in changelog.CHANGELOG_ENTRIES:
            self.assertTrue(entry.date)
            self.assertTrue(entry.highlights)
            for item in entry.highlights:
                self.assertTrue(item.strip())


if __name__ == "__main__":
    unittest.main()
