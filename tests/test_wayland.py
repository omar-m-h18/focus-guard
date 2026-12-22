"""Unit tests for focus_guard.wayland session detection."""

import unittest
from unittest import mock

from focus_guard import wayland


class TestWaylandDetection(unittest.TestCase):
    def test_env_wayland_cases(self):
        cases = [
            {"XDG_SESSION_TYPE": "wayland"},
            {"XDG_SESSION_TYPE": " wayLAND "},
            {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"},
            {"WAYLAND_DISPLAY": "wayland-0"},
            {"WAYLAND_DISPLAY": " wayland-1 "},
            {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"},
        ]
        for env in cases:
            with self.subTest(env=env):
                self.assertTrue(wayland.is_wayland_env(env))

    def test_env_x11_cases(self):
        cases = [
            {},
            {"XDG_SESSION_TYPE": "x11"},
            {"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "wayland-0"},
            {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"},
            {"XDG_SESSION_TYPE": "", "WAYLAND_DISPLAY": ""},
            {"WAYLAND_DISPLAY": "   "},
            {"XDG_SESSION_TYPE": None, "WAYLAND_DISPLAY": None},
        ]
        for env in cases:
            with self.subTest(env=env):
                self.assertFalse(wayland.is_wayland_env(env))

    def test_session_uses_os_environ(self):
        with mock.patch.object(wayland.sys, "platform", "linux"):
            with mock.patch.dict(
                wayland.os.environ,
                {"XDG_SESSION_TYPE": "wayland"},
                clear=True,
            ):
                self.assertTrue(wayland.is_wayland_session())
            with mock.patch.dict(
                wayland.os.environ,
                {"XDG_SESSION_TYPE": "x11"},
                clear=True,
            ):
                self.assertFalse(wayland.is_wayland_session())

    def test_session_is_false_on_windows(self):
        with mock.patch.object(wayland.sys, "platform", "win32"):
            self.assertFalse(
                wayland.is_wayland_session({"XDG_SESSION_TYPE": "wayland"})
            )

    def test_message_is_plain_language(self):
        self.assertIn("X11/Xorg session", wayland.X11_REQUIRED_MESSAGE)
        self.assertIn("Log out and pick 'Xorg'", wayland.X11_REQUIRED_MESSAGE)


if __name__ == "__main__":
    unittest.main()
