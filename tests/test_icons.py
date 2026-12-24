"""Unit tests for focus_guard.icons and the bundled shield asset family."""

import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from focus_guard import icons


class TestIconLookup(unittest.TestCase):
    def test_state_icon_names(self):
        cases = {
            "fg-on": "focus-guard-on",
            "fg-grace": "focus-guard-grace",
            "fg-strayed": "focus-guard-strayed",
            "fg-paused": "focus-guard-paused",
            "fg-snoozed": "focus-guard-snoozed",
            "unknown": "focus-guard",
        }
        for badge, expected in cases.items():
            with self.subTest(badge=badge):
                self.assertEqual(icons.state_icon_name(badge), expected)

    def test_asset_dirs_prefer_meipass_then_repo_then_system(self):
        with mock.patch.object(sys, "_MEIPASS", "/tmp/bundle", create=True):
            dirs = icons.asset_dirs()
        self.assertEqual(dirs[0], os.path.join("/tmp/bundle", "assets"))
        self.assertEqual(dirs[-1], "/usr/share/focus-guard/assets")
        self.assertEqual(len(dirs), len(set(dirs)))

        saved = getattr(sys, "_MEIPASS", None)
        if hasattr(sys, "_MEIPASS"):
            delattr(sys, "_MEIPASS")
        try:
            with mock.patch.object(sys, "_MEIPASS", None, create=True):
                dirs = icons.asset_dirs()
        finally:
            if saved is not None:
                sys._MEIPASS = saved
        self.assertTrue(dirs[0].endswith(os.path.join("assets")))
        self.assertNotIn("/tmp/bundle/assets", dirs)

    def test_base_and_state_icon_paths_resolve_in_asset_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            icons_dir = os.path.join(tmp, "icons")
            os.makedirs(icons_dir)
            base = os.path.join(tmp, "focus-guard.svg")
            state = os.path.join(icons_dir, "focus-guard-strayed.svg")
            for path in (base, state):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("<svg/>")
            with mock.patch.object(icons, "asset_dirs", return_value=[tmp]), mock.patch.object(
                icons, "_SYSTEM_ICON_DIR", os.path.join(tmp, "system-icons")
            ):
                self.assertEqual(icons.base_icon_path(), base)
                self.assertEqual(
                    icons.state_icon_path("fg-strayed"), state
                )
                self.assertIsNone(icons.state_icon_path("fg-on"))
                self.assertEqual(icons.state_icon_path("unknown"), base)

    def test_missing_assets_return_none(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            icons, "asset_dirs", return_value=[tmp]
        ), mock.patch.object(icons, "_SYSTEM_ICON_DIR", tmp):
            self.assertIsNone(icons.base_icon_path())
            self.assertIsNone(icons.state_icon_path("fg-on"))


class TestBundledAssets(unittest.TestCase):
    def test_state_icon_family_exists_and_is_valid_svg(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        expected_colors = {
            "focus-guard-on.svg": "#1f7a34",
            "focus-guard-grace.svg": "#f2cc60",
            "focus-guard-strayed.svg": "#cf222e",
            "focus-guard-paused.svg": "#6e7781",
            "focus-guard-snoozed.svg": "#0969da",
        }
        for filename, color in expected_colors.items():
            path = os.path.join(repo_root, "assets", "icons", filename)
            with self.subTest(filename=filename):
                self.assertTrue(os.path.isfile(path))
                with open(path, encoding="utf-8") as fh:
                    xml_text = fh.read()
                self.assertIn(f'fill="{color}"', xml_text)
                ET.fromstring(xml_text)
        base = os.path.join(repo_root, "assets", "focus-guard.svg")
        self.assertTrue(os.path.isfile(base))
        with open(base, encoding="utf-8") as fh:
            ET.fromstring(fh.read())


if __name__ == "__main__":
    unittest.main()
