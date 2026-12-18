"""Unit tests for focus_guard.notifier."""

import gc
import subprocess
import sys
import threading
import types
import unittest
import weakref
from unittest.mock import MagicMock, patch

from focus_guard import notifier


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestNotify(unittest.TestCase):
    def test_notify_success_uses_list_args(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.notify("Focus Guard", "Back to task")

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["notify-send", "-u", "normal", "--", "Focus Guard", "Back to task"],
            capture_output=True,
            timeout=2.0,
            check=False,
        )
        self.assertIsInstance(m_run.call_args.args[0], list)

    def test_notify_urgency_explicit_and_invalid_fallback(self):
        cp = MagicMock(returncode=0)
        cases = [
            ("critical", "critical"),
            ("low", "low"),
            ("normal", "normal"),
            ("urgent", "normal"),
            (None, "normal"),
            (["critical"], "normal"),
        ]
        for requested, expected in cases:
            with self.subTest(requested=requested):
                with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
                     patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
                    ok = notifier.notify("Focus Guard", "Body", urgency=requested)
                self.assertTrue(ok)
                m_run.assert_called_once_with(
                    ["notify-send", "-u", expected, "--", "Focus Guard", "Body"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )

    def test_notify_leading_dash_title_and_message_safe(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.notify("-u", "--expire-time=0")

        self.assertTrue(ok)
        cmd = m_run.call_args.args[0]
        self.assertEqual(cmd, ["notify-send", "-u", "normal", "--", "-u", "--expire-time=0"])
        self.assertEqual(cmd.index("--"), 3)

    def test_notify_nonzero_returncode(self):
        cp = MagicMock(returncode=1)
        with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp):
            self.assertFalse(notifier.notify("Title", "Body"))

    def test_notify_missing_binary(self):
        with patch("focus_guard.notifier.shutil.which", return_value=None), \
             patch("focus_guard.notifier.subprocess.run") as m_run:
            self.assertFalse(notifier.notify("Title", "Body"))
        m_run.assert_not_called()

    def test_notify_timeout_and_exception(self):
        with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
             patch(
                 "focus_guard.notifier.subprocess.run",
                 side_effect=subprocess.TimeoutExpired(cmd=["notify-send"], timeout=2.0),
             ):
            self.assertFalse(notifier.notify("Title", "Body"))

        with patch("focus_guard.notifier.shutil.which", return_value="/usr/bin/notify-send"), \
             patch("focus_guard.notifier.subprocess.run", side_effect=OSError("exec fail")):
            self.assertFalse(notifier.notify("Title", "Body"))


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestBell(unittest.TestCase):
    @staticmethod
    def _which_map(available):
        return lambda cmd: f"/usr/bin/{cmd}" if cmd in available else None

    def test_bell_paplay_success_uses_list_args(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.bell()

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["paplay", notifier._BELL],
            capture_output=True,
            timeout=2.0,
            check=False,
        )
        self.assertIsInstance(m_run.call_args.args[0], list)

    def test_bell_uses_fallback_sound_when_primary_missing(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay"})), \
             patch("focus_guard.notifier.os.path.exists", side_effect=lambda p: p == notifier._BELL_FALLBACK), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.bell()

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["paplay", notifier._BELL_FALLBACK],
            capture_output=True,
            timeout=2.0,
            check=False,
        )

    def test_bell_pw_play_fallback_when_paplay_absent(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"pw-play", "canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.bell()

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["pw-play", notifier._BELL],
            capture_output=True,
            timeout=2.0,
            check=False,
        )

    def test_bell_canberra_fallback_when_players_absent(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.bell()

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["canberra-gtk-play", "-i", "bell"],
            capture_output=True,
            timeout=2.0,
            check=False,
        )

    def test_bell_canberra_fallback_when_sound_files_absent(self):
        cp = MagicMock(returncode=0)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play", "canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=False), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            ok = notifier.bell()

        self.assertTrue(ok)
        m_run.assert_called_once_with(
            ["canberra-gtk-play", "-i", "bell"],
            capture_output=True,
            timeout=2.0,
            check=False,
        )

    def test_bell_all_backends_fail_nonzero(self):
        cp = MagicMock(returncode=2)
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play", "canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run", return_value=cp) as m_run:
            self.assertFalse(notifier.bell())

        cmds = [call.args[0] for call in m_run.call_args_list]
        self.assertEqual(
            cmds,
            [
                ["paplay", notifier._BELL],
                ["pw-play", notifier._BELL],
                ["canberra-gtk-play", "-i", "bell"],
            ],
        )

    def test_bell_missing_all_binaries(self):
        with patch("focus_guard.notifier.shutil.which", return_value=None), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run") as m_run:
            self.assertFalse(notifier.bell())
        m_run.assert_not_called()

    def test_bell_missing_sound_files_and_canberra(self):
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=False) as m_exists, \
             patch("focus_guard.notifier.subprocess.run") as m_run:
            self.assertFalse(notifier.bell())
        self.assertEqual(
            [c.args[0] for c in m_exists.call_args_list],
            [notifier._BELL, notifier._BELL_FALLBACK],
        )
        m_run.assert_not_called()

    def test_bell_timeout_and_exception(self):
        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play", "canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch(
                 "focus_guard.notifier.subprocess.run",
                 side_effect=subprocess.TimeoutExpired(cmd=["paplay"], timeout=2.0),
             ):
            self.assertFalse(notifier.bell())

        with patch("focus_guard.notifier.shutil.which", side_effect=self._which_map({"paplay", "pw-play", "canberra-gtk-play"})), \
             patch("focus_guard.notifier.os.path.exists", return_value=True), \
             patch("focus_guard.notifier.subprocess.run", side_effect=OSError("audio fail")):
            self.assertFalse(notifier.bell())


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestNotifyActionable(unittest.TestCase):
    def setUp(self):
        notifier._ACTIVE_NOTIFICATIONS.clear()

    def tearDown(self):
        notifier._ACTIVE_NOTIFICATIONS.clear()

    @staticmethod
    def _make_fake_gi(notification, is_initted=False):
        notify_mod = MagicMock()
        notify_mod.is_initted.return_value = is_initted
        notify_mod.Urgency.LOW = "LOW"
        notify_mod.Urgency.NORMAL = "NORMAL"
        notify_mod.Urgency.CRITICAL = "CRITICAL"
        notify_mod.Notification.new.return_value = notification

        gi_mod = types.ModuleType("gi")
        gi_mod.require_version = MagicMock()
        gi_repo = types.ModuleType("gi.repository")
        gi_repo.Notify = notify_mod
        gi_mod.repository = gi_repo
        return gi_mod, gi_repo, notify_mod

    def test_notify_actionable_registers_actions_and_invokes_callbacks(self):
        notification = MagicMock()
        gi_mod, gi_repo, notify_mod = self._make_fake_gi(notification)
        trust_cb = MagicMock()
        snooze_cb = MagicMock()

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            ok = notifier.notify_actionable(
                "Focus Guard",
                "Off-task app",
                on_trust=trust_cb,
                on_snooze=snooze_cb,
                urgency="critical",
            )

        self.assertTrue(ok)
        gi_mod.require_version.assert_called_once_with("Notify", "0.7")
        notify_mod.init.assert_called_once_with("focus-guard")
        notify_mod.Notification.new.assert_called_once_with(
            "Focus Guard", "Off-task app", "focus-guard"
        )
        notification.set_urgency.assert_called_once_with("CRITICAL")
        notification.show.assert_called_once_with()

        actions = {c.args[0]: c.args for c in notification.add_action.call_args_list}
        self.assertEqual(set(actions), {"trust", "snooze"})
        self.assertEqual(actions["trust"][1], "Trust this app")
        self.assertEqual(actions["snooze"][1], "Snooze 5m")

        actions["trust"][2](notification, "trust")
        actions["snooze"][2](notification, "snooze")
        trust_cb.assert_called_once_with()
        snooze_cb.assert_called_once_with()

    def test_notify_actionable_custom_snooze_label(self):
        notification = MagicMock()
        gi_mod, gi_repo, _ = self._make_fake_gi(notification)

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            ok = notifier.notify_actionable(
                "Focus Guard",
                "Off-task app",
                on_snooze=lambda: None,
                snooze_label="Snooze 15m",
            )

        self.assertTrue(ok)
        actions = {c.args[0]: c.args for c in notification.add_action.call_args_list}
        self.assertEqual(actions["snooze"][1], "Snooze 15m")

    def test_notify_actionable_urgency_mapping_and_invalid_fallback(self):
        cases = [
            ("low", "LOW"),
            ("normal", "NORMAL"),
            ("critical", "CRITICAL"),
            ("invalid", "NORMAL"),
            (None, "NORMAL"),
        ]
        for requested, expected in cases:
            with self.subTest(requested=requested):
                notification = MagicMock()
                gi_mod, gi_repo, _ = self._make_fake_gi(notification)
                with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
                    ok = notifier.notify_actionable("Title", "Body", urgency=requested)
                self.assertTrue(ok)
                notification.set_urgency.assert_called_once_with(expected)
                notification.add_action.assert_not_called()

    def test_notify_actionable_falls_back_to_notify_on_exception(self):
        notification = MagicMock()
        notification.show.side_effect = RuntimeError("dbus unavailable")
        gi_mod, gi_repo, _ = self._make_fake_gi(notification)

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}), \
             patch("focus_guard.notifier.notify", return_value=True) as m_notify:
            ok = notifier.notify_actionable("Title", "Body", urgency="bogus")

        self.assertTrue(ok)
        self.assertNotIn(notification, notifier._ACTIVE_NOTIFICATIONS)
        m_notify.assert_called_once_with("Title", "Body", urgency="normal")

    def test_notify_actionable_retains_strong_reference_until_closed(self):
        class DummyNotification:
            def __init__(self):
                self.signals = {}

            def add_action(self, *_args):
                pass

            def connect(self, signal, callback):
                self.signals[signal] = callback

            def show(self):
                return True

        signals = {}

        def make_notification(*_args):
            notif = DummyNotification()
            notif.signals = signals
            return notif

        gi_mod = types.ModuleType("gi")
        gi_mod.require_version = lambda *_args: None
        gi_repo = types.ModuleType("gi.repository")
        gi_repo.Notify = types.SimpleNamespace(
            init=lambda *_args: None,
            Notification=types.SimpleNamespace(new=make_notification),
        )
        gi_mod.repository = gi_repo

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            ok = notifier.notify_actionable("Title", "Body", on_trust=lambda: None)

        self.assertTrue(ok)
        self.assertEqual(len(notifier._ACTIVE_NOTIFICATIONS), 1)
        notif_ref = weakref.ref(next(iter(notifier._ACTIVE_NOTIFICATIONS)))
        gc.collect()
        self.assertIsNotNone(notif_ref())

        signals["closed"](notif_ref())
        self.assertEqual(len(notifier._ACTIVE_NOTIFICATIONS), 0)
        gc.collect()
        self.assertIsNone(notif_ref())

    def test_notify_actionable_falls_back_to_notify_when_show_returns_false(self):
        for fallback_result in (True, False):
            with self.subTest(fallback_result=fallback_result):
                notification = MagicMock()
                notification.show.return_value = False
                gi_mod, gi_repo, _ = self._make_fake_gi(notification)

                with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}), \
                     patch("focus_guard.notifier.notify", return_value=fallback_result) as m_notify:
                    ok = notifier.notify_actionable("Title", "Body", urgency="bogus")

                self.assertEqual(ok, fallback_result)
                self.assertNotIn(notification, notifier._ACTIVE_NOTIFICATIONS)
                m_notify.assert_called_once_with("Title", "Body", urgency="normal")

    def test_notify_actionable_skips_init_when_already_initted(self):
        notification = MagicMock()
        gi_mod, gi_repo, notify_mod = self._make_fake_gi(notification, is_initted=True)

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            ok = notifier.notify_actionable("Title", "Body")

        self.assertTrue(ok)
        notify_mod.is_initted.assert_called_once_with()
        notify_mod.init.assert_not_called()

    def test_notify_actionable_skips_active_tracking_without_connect(self):
        class DummyNoConnect:
            def show(self):
                return True

        notif = DummyNoConnect()
        gi_mod = types.ModuleType("gi")
        gi_mod.require_version = lambda *_args: None
        gi_repo = types.ModuleType("gi.repository")
        gi_repo.Notify = types.SimpleNamespace(
            is_initted=lambda: True,
            init=lambda *_args: None,
            Notification=types.SimpleNamespace(new=lambda *_args: notif),
        )
        gi_mod.repository = gi_repo

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            ok = notifier.notify_actionable("Title", "Body")

        self.assertTrue(ok)
        self.assertEqual(len(notifier._ACTIVE_NOTIFICATIONS), 0)

    def test_active_notifications_lock_protects_concurrent_add_and_close(self):
        class DummyNotification:
            def __init__(self):
                self.closed_cb = None

            def connect(self, signal, callback):
                if signal == "closed":
                    self.closed_cb = callback

            def show(self):
                if self.closed_cb is not None:
                    self.closed_cb(self)
                return True

        gi_mod = types.ModuleType("gi")
        gi_mod.require_version = lambda *_args: None
        gi_repo = types.ModuleType("gi.repository")
        gi_repo.Notify = types.SimpleNamespace(
            is_initted=lambda: True,
            init=lambda *_args: None,
            Notification=types.SimpleNamespace(new=lambda *_args: DummyNotification()),
        )
        gi_mod.repository = gi_repo

        errors = []

        def worker():
            try:
                for _ in range(50):
                    notifier.notify_actionable("Title", "Body")
            except Exception as exc:
                errors.append(exc)

        with patch.dict(sys.modules, {"gi": gi_mod, "gi.repository": gi_repo}):
            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(notifier._ACTIVE_NOTIFICATIONS), 0)


if __name__ == "__main__":
    unittest.main()
