"""Unit tests for focus_guard.settings persistence and validation."""

import json
import math
import os
import tempfile
import unittest
from unittest import mock

from focus_guard import settings
from focus_guard.session import DEFAULT_TASK


class TestSettings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmpdir = tmp.name
        self.path = os.path.join(self.tmpdir, "nested", "settings.json")

    def test_missing_file_returns_defaults(self):
        self.assertEqual(settings.load_settings(self.path), settings.DEFAULTS)
        self.assertIsNot(settings.load_settings(self.path), settings.DEFAULTS)

    def test_roundtrip_save_and_load(self):
        data = {
            "task": "rust cargo terminal",
            "grace_sec": 45.0,
            "break_minutes": 15,
            "sound": False,
            "notify": False,
            "show_nudge_card": False,
            "first_run_hint_dismissed": True,
            "tutorial_completed_version": 1,
            "close_to_tray": False,
            "locale": "ar",
        }
        settings.save_settings(data, self.path)
        self.assertEqual(settings.load_settings(self.path), data)
        with open(self.path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw, data)

    def test_save_creates_missing_directory_and_cleans_temp_file(self):
        settings.save_settings({"task": "python coding"}, self.path)
        self.assertTrue(os.path.exists(self.path))
        parent = os.path.dirname(self.path)
        leftovers = [
            name for name in os.listdir(parent) if name.startswith(".state.")
        ]
        self.assertEqual(leftovers, [])

    def test_default_path_resolved_from_module_constant(self):
        original = settings.DEFAULT_SETTINGS_FILE
        self.addCleanup(setattr, settings, "DEFAULT_SETTINGS_FILE", original)
        settings.DEFAULT_SETTINGS_FILE = self.path
        settings.save_settings({"task": "writing notes"})
        self.assertEqual(settings.load_settings()["task"], "writing notes")

    def test_update_settings_merges_and_persists(self):
        settings.save_settings({"task": "python coding", "sound": False}, self.path)
        updated = settings.update_settings(self.path, grace_sec=15, notify=False)
        self.assertEqual(updated["task"], "python coding")
        self.assertEqual(updated["grace_sec"], 15.0)
        self.assertFalse(updated["sound"])
        self.assertFalse(updated["notify"])
        self.assertEqual(settings.load_settings(self.path), updated)

        updated_again = settings.update_settings(self.path, break_minutes=2)
        self.assertTrue(updated_again["notify"] is False)
        self.assertEqual(updated_again["break_minutes"], 2)
        self.assertEqual(settings.load_settings(self.path)["break_minutes"], 2)

    def test_corrupt_json_non_object_and_unreadable_fallback_to_defaults(self):
        flat_path = os.path.join(self.tmpdir, "settings.json")
        for content in ("{not json", "", "[]", '"text"', "42"):
            with self.subTest(content=content):
                with open(flat_path, "w", encoding="utf-8") as f:
                    f.write(content)
                self.assertEqual(settings.load_settings(flat_path), settings.DEFAULTS)

        dir_path = os.path.join(self.tmpdir, "a-directory")
        os.makedirs(dir_path)
        self.assertEqual(settings.load_settings(dir_path), settings.DEFAULTS)

    def test_corrupt_and_non_object_json_are_quarantined(self):
        for i, content in enumerate(("{not json", "", "[]", "null", "42")):
            with self.subTest(content=content):
                path = os.path.join(self.tmpdir, f"settings-{i}.json")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
                with mock.patch(
                    "focus_guard.state.time.strftime",
                    return_value="20261222T000000Z",
                ):
                    loaded = settings.load_settings(path)
                self.assertEqual(loaded, settings.DEFAULTS)
                self.assertFalse(os.path.exists(path))
                backup = f"{path}.corrupt-20261222T000000Z"
                self.assertTrue(os.path.exists(backup))
                with open(backup, "r", encoding="utf-8") as f:
                    self.assertEqual(f.read(), content)

                settings.save_settings({"task": "python coding"}, path)
                with open(backup, "r", encoding="utf-8") as f:
                    self.assertEqual(f.read(), content)

    def test_valid_json_with_invalid_values_is_not_quarantined(self):
        path = os.path.join(self.tmpdir, "settings-invalid-values.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"grace_sec": -5, "notify": "yes"}, f)
        self.assertEqual(settings.load_settings(path), settings.DEFAULTS)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(
            [n for n in os.listdir(self.tmpdir) if ".corrupt-" in n], []
        )

    def test_save_replace_failure_propagates_without_leaving_temp(self):
        with (
            mock.patch(
                "focus_guard.state.os.replace", side_effect=OSError("disk full")
            ),
            self.assertRaises(OSError),
        ):
            settings.save_settings({"task": "python coding"}, self.path)
        parent = os.path.dirname(self.path)
        self.assertEqual(os.listdir(parent), [])

    def test_invalid_values_fall_back_to_defaults(self):
        flat_path = os.path.join(self.tmpdir, "settings.json")
        invalid_payloads = [
            {"task": ""},
            {"task": "---"},
            {"task": 123},
            {"grace_sec": "30"},
            {"grace_sec": True},
            {"grace_sec": -1},
            {"grace_sec": float("nan")},
            {"grace_sec": float("inf")},
            {"break_minutes": 0},
            {"break_minutes": 7},
            {"break_minutes": True},
            {"break_minutes": 5.0},
            {"sound": 1},
            {"notify": "yes"},
            {"show_nudge_card": 0},
            {"first_run_hint_dismissed": "false"},
            {"locale": ""},
            {"locale": "   "},
            {"locale": 5},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with open(flat_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                loaded = settings.load_settings(flat_path)
                self.assertEqual(loaded, settings.DEFAULTS)

    def test_valid_partial_values_merge_and_unknown_keys_are_ignored(self):
        flat_path = os.path.join(self.tmpdir, "settings.json")
        with open(flat_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "task": "writing docs",
                    "grace_sec": 60,
                    "break_minutes": 2,
                    "sound": False,
                    "notify": False,
                    "show_nudge_card": False,
                    "first_run_hint_dismissed": True,
                    "locale": " ar ",
                    "unknown": "ignored",
                },
                f,
            )
        loaded = settings.load_settings(flat_path)
        self.assertEqual(loaded["task"], "writing docs")
        self.assertEqual(loaded["grace_sec"], 60.0)
        self.assertIsInstance(loaded["grace_sec"], float)
        self.assertEqual(loaded["break_minutes"], 2)
        self.assertIs(loaded["sound"], False)
        self.assertIs(loaded["notify"], False)
        self.assertIs(loaded["show_nudge_card"], False)
        self.assertIs(loaded["first_run_hint_dismissed"], True)
        self.assertEqual(loaded["locale"], "ar")
        self.assertNotIn("unknown", loaded)

    def test_save_normalizes_invalid_and_unknown_fields(self):
        settings.save_settings(
            {
                "task": DEFAULT_TASK,
                "grace_sec": -5,
                "break_minutes": 7,
                "sound": "off",
                "extra": True,
            },
            self.path,
        )
        with open(self.path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw, settings.DEFAULTS)

    def test_update_with_invalid_change_resets_that_key_to_default(self):
        settings.save_settings({"task": "python coding", "grace_sec": 15}, self.path)
        updated = settings.update_settings(self.path, grace_sec=math.nan)
        self.assertEqual(updated["grace_sec"], 30.0)
        self.assertEqual(updated["task"], "python coding")

    def test_defaults_cover_contract_keys(self):
        self.assertEqual(
            set(settings.DEFAULTS),
            {
                "task",
                "grace_sec",
                "break_minutes",
                "sound",
                "notify",
                "show_nudge_card",
                "first_run_hint_dismissed",
                "tutorial_completed_version",
                "close_to_tray",
                "locale",
            },
        )
        self.assertEqual(settings.DEFAULTS["task"], DEFAULT_TASK)
        self.assertEqual(settings.DEFAULTS["break_minutes"], 5)
        self.assertGreaterEqual(settings.DEFAULTS["grace_sec"], 0)

    def test_tutorial_completed_version_validation(self):
        self.assertEqual(settings.DEFAULTS["tutorial_completed_version"], 0)
        self.assertEqual(
            settings.load_settings(self.path)["tutorial_completed_version"], 0
        )
        for bad in (-1, True, "2", 1.5, None):
            settings.save_settings({"tutorial_completed_version": bad}, self.path)
            self.assertEqual(
                settings.load_settings(self.path)["tutorial_completed_version"],
                0,
            )
        settings.save_settings({"tutorial_completed_version": 1}, self.path)
        self.assertEqual(
            settings.load_settings(self.path)["tutorial_completed_version"], 1
        )

    def test_close_to_tray_validation(self):
        self.assertTrue(settings.DEFAULTS["close_to_tray"])
        self.assertTrue(settings.load_settings(self.path)["close_to_tray"])
        for bad in ("false", 0, 1, None, []):
            settings.save_settings({"close_to_tray": bad}, self.path)
            self.assertTrue(settings.load_settings(self.path)["close_to_tray"])
        settings.update_settings(self.path, close_to_tray=False)
        self.assertFalse(settings.load_settings(self.path)["close_to_tray"])


if __name__ == "__main__":
    unittest.main()
