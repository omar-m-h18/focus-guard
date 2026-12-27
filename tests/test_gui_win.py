"""Headless unit tests for focus_guard.gui_win (PySide6 Windows GUI).

Skips cleanly when PySide6 is not installed (e.g. standard Linux CI/dev),
and runs under QT_QPA_PLATFORM=offscreen when PySide6 is available.
"""

import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    from PySide6 import QtCore, QtWidgets
    from focus_guard import gui_win, session, state

    _PYSIDE6_ERROR = None
except ImportError as exc:
    QtCore = None
    QtWidgets = None
    gui_win = None
    state = None
    _PYSIDE6_ERROR = exc


def setUpModule():
    if _PYSIDE6_ERROR is not None:
        raise unittest.SkipTest(f"PySide6 not installed: {_PYSIDE6_ERROR}")


def _pump_until(qt_app, predicate, timeout=2.0):
    """Process Qt events until *predicate()* is truthy or *timeout* elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qt_app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qt_app.processEvents()
    return bool(predicate())


class TestWinApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance()
        if cls.qt_app is None:
            cls.qt_app = QtWidgets.QApplication([])
        cls.qt_app.setQuitOnLastWindowClosed(False)

    def _make_app(
        self,
        task_keywords="python coding",
        interval=60.0,
        sound=False,
        notify_enabled=True,
        grace_sec=30.0,
        tray_available=False,
        nudge_enabled=True,
        settings=None,
        settings_path=None,
        start_minimized=False,
    ):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)

        collect_patch = mock.patch(
            "focus_guard.gui_win.signals.collect",
            return_value={
                "win_id": "0x0",
                "title": None,
                "cls": None,
                "pid": None,
                "proc": None,
                "cwd": None,
                "url": None,
                "idle_ms": None,
            },
        )
        collect_patch.start()
        self.addCleanup(collect_patch.stop)

        rules_path = os.path.join(tmpdir.name, "rules.json")
        state_file = os.path.join(tmpdir.name, "state.json")
        log_file = os.path.join(tmpdir.name, "log.jsonl")

        app = gui_win.WinApp(
            task_keywords,
            interval,
            sound=sound,
            notify_enabled=notify_enabled,
            grace_sec=grace_sec,
            rules_path=rules_path,
            state_file=state_file,
            log_file=log_file,
            tray_available=tray_available,
            nudge_enabled=nudge_enabled,
            settings=settings,
            settings_path=settings_path,
            start_minimized=start_minimized,
        )

        def _cleanup():
            app.shutdown()
            app.win.close()
            app.win.deleteLater()
            self.qt_app.processEvents()

        self.addCleanup(_cleanup)
        return app, tmpdir.name

    def test_creation_and_main_validation(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        self.assertEqual(app.task_keywords, "python coding")
        self.assertEqual(app.win.windowTitle(), "Focus Guard 0.5.2 — Ready")
        self.assertEqual(app.hero_state.text(), "READY")
        self.assertEqual(app.apply_btn.text(), "Set &Goal")
        self.assertEqual(app.pause_btn.text(), "&Pause monitoring")
        self.assertEqual(app.snooze_btn.text(), "&Break 5m")
        self.assertFalse(app.trust_btn.isEnabled())
        self.assertFalse(app.flag_btn.isEnabled())

        self.assertEqual(gui_win.main(["--interval", "0"]), 1)
        self.assertEqual(gui_win.main(["--task", "!!!"]), 1)

    def test_main_rejects_invalid_grace_before_lock_or_app(self):
        for bad in ("-1", "nan", "inf", "-inf"):
            with self.subTest(grace=bad):
                err = io.StringIO()
                with (
                    mock.patch.object(gui_win.state, "acquire_lock") as lock_mock,
                    mock.patch.object(gui_win, "WinApp") as app_cls,
                    contextlib.redirect_stderr(err),
                ):
                    rc = gui_win.main(["--task", "python", f"--grace={bad}"])
                self.assertEqual(rc, 1)
                self.assertIn("--grace must be a finite number >= 0", err.getvalue())
                lock_mock.assert_not_called()
                app_cls.assert_not_called()

    def test_custom_grace_display_and_invalid_grace_normalization(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=10.0)
        self.assertEqual(app.grace_combo.currentText(), "10s")
        self.assertEqual(app.grace_combo.count(), 5)
        self.assertEqual(app.grace_combo.currentData(), 10.0)
        self.assertEqual(app.grace_sec, 10.0)
        self.assertEqual(app.detector.grace_sec, 10.0)

        app.grace_combo.setCurrentIndex(1)  # 30s preset
        self.assertEqual(app.grace_sec, 30.0)
        self.assertEqual(app.detector.grace_sec, 30.0)
        self.assertEqual(app.feedback.text(), "Alert delay set to 30s")

        for bad in (float("nan"), float("inf"), float("-inf"), -5.0):
            with self.subTest(grace=bad):
                bad_app, _ = self._make_app(
                    task_keywords="python coding", grace_sec=bad
                )
                self.assertEqual(bad_app.grace_sec, 30.0)
                self.assertEqual(bad_app.detector.grace_sec, 30.0)
                self.assertEqual(bad_app.grace_combo.currentText(), "30s")

    def test_unchanged_goal_does_not_reset_detector_or_grace(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=60.0)
        off_sample = {
            "win_id": "0x1",
            "title": "YouTube",
            "cls": "firefox",
            "pid": 44,
            "proc": "firefox",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app.monitor.step(off_sample, now_mono=100.0)
        app.monitor.step(off_sample, now_mono=120.0)
        detector = app.detector
        off_since = detector._off_since
        generation = app._generation

        app.task_entry.setText("  python coding  ")
        app._apply_task()
        self.assertEqual(app.feedback.text(), "Goal unchanged: python coding")
        self.assertIs(app.detector, detector)
        self.assertEqual(app.detector._off_since, off_since)
        self.assertEqual(app.detector.grace_sec, 60.0)
        self.assertEqual(app._generation, generation)

    def test_shortcuts_select_goal_and_clean_escape_hides_to_tray(self):
        app, _ = self._make_app(task_keywords="python coding", tray_available=True)
        app.task_entry.setText("rust cargo")
        app._accel_focus_goal()
        self.assertEqual(app.task_entry.selectedText(), "rust cargo")

        # Restore clean text, then Escape should hide to tray (not consume in field).
        app.task_entry.setText("python coding")
        self.assertTrue(app.win.isVisible())
        app._accel_escape()
        self.qt_app.processEvents()
        self.assertFalse(app.win.isVisible())

    def test_minimized_start_hides_with_tray_and_falls_back_without_tray(self):
        app, _ = self._make_app(tray_available=True, start_minimized=True)
        self.assertIsNotNone(app._tray)
        self.assertFalse(app.win.isVisible())
        self.assertEqual(
            app.feedback.text(),
            "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.",
        )
        self.assertTrue(app._sample_timer.isActive())
        self.assertFalse(app._stopped)

        app._on_tray_activated(QtWidgets.QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(app.win.isVisible())
        self.assertEqual(app._tray_show_action.text(), "Hide Window")

        app_no_tray, _ = self._make_app(
            tray_available=False, start_minimized=True
        )
        self.assertIsNone(app_no_tray._tray)
        self.assertTrue(app_no_tray.win.isVisible())

    def test_show_request_presents_minimized_window_and_ignores_stale(self):
        app, tmpdir = self._make_app(tray_available=True, start_minimized=True)
        app._activation_timer.stop()
        request_path = os.path.join(tmpdir, "show.request")
        with mock.patch.object(
            gui_win.state, "DEFAULT_SHOW_REQUEST_FILE", request_path
        ):
            self.assertFalse(app.win.isVisible())
            gui_win.state.request_show()
            app._poll_show_request()
            self.qt_app.processEvents()
            self.assertTrue(app.win.isVisible())

            app._hide_to_tray()
            self.qt_app.processEvents()
            self.assertFalse(app.win.isVisible())
            with open(request_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"pid": 1, "ts": app._started_at - 60.0},
                    f,
                )
            app._poll_show_request()
            self.qt_app.processEvents()
            self.assertFalse(app.win.isVisible())
            self.assertFalse(os.path.exists(request_path))

    def test_main_when_lock_held_requests_show_and_returns_0(self):
        loaded = dict(gui_win.settings_store.DEFAULTS)
        err = io.StringIO()
        with (
            mock.patch.object(
                gui_win.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui_win.state, "acquire_lock", return_value=None),
            mock.patch.object(gui_win.state, "get_instance_kind", return_value="gui"),
            mock.patch.object(gui_win.state, "request_show") as request_mock,
            mock.patch.object(gui_win, "WinApp") as app_cls,
            contextlib.redirect_stderr(err),
        ):
            rc = gui_win.main(["--task", "python"])
        self.assertEqual(rc, 0)
        request_mock.assert_called_once_with()
        app_cls.assert_not_called()
        self.assertEqual(err.getvalue(), "")

        err2 = io.StringIO()
        with (
            mock.patch.object(
                gui_win.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui_win.state, "acquire_lock", return_value=None),
            mock.patch.object(gui_win.state, "get_instance_kind", return_value=""),
            mock.patch.object(
                gui_win.state, "request_show", side_effect=OSError("read-only")
            ),
            mock.patch.object(gui_win, "WinApp") as app_cls,
            contextlib.redirect_stderr(err2),
        ):
            rc = gui_win.main(["--task", "python"])
        self.assertEqual(rc, 1)
        app_cls.assert_not_called()
        self.assertIn("another instance is already running", err2.getvalue())

        # Lock held by the CLI: report clearly and do not write a show request.
        err3 = io.StringIO()
        with (
            mock.patch.object(
                gui_win.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui_win.state, "acquire_lock", return_value=None),
            mock.patch.object(gui_win.state, "get_instance_kind", return_value="cli"),
            mock.patch.object(gui_win.state, "request_show") as request_mock,
            mock.patch.object(gui_win, "WinApp") as app_cls,
            contextlib.redirect_stderr(err3),
        ):
            rc = gui_win.main(["--task", "python"])
        self.assertEqual(rc, 1)
        request_mock.assert_not_called()
        app_cls.assert_not_called()
        self.assertIn("CLI monitor (focus-guard start)", err3.getvalue())

    def test_settings_persistence_restores_and_saves(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings_path = os.path.join(tmp.name, "settings.json")
        loaded = dict(gui_win.settings_store.DEFAULTS)
        loaded.update(
            {
                "task": "python coding",
                "grace_sec": 45.0,
                "break_minutes": 2,
                "sound": False,
                "notify": False,
                "show_nudge_card": False,
                "first_run_hint_dismissed": True,
                "locale": "ar",
            }
        )
        gui_win.settings_store.save_settings(loaded, settings_path)
        app, _ = self._make_app(
            task_keywords="python coding",
            grace_sec=45.0,
            sound=False,
            notify_enabled=False,
            nudge_enabled=False,
            settings=loaded,
            settings_path=settings_path,
        )
        self.assertEqual(app.grace_combo.currentText(), "45s")
        self.assertEqual(app.snooze_combo.currentText(), "2m")
        self.assertFalse(app.notify_chk.isChecked())
        self.assertFalse(app.nudge_chk.isChecked())
        self.assertFalse(app.sound_chk.isChecked())

        app.task_entry.setText("rust cargo")
        app._apply_task()
        self.assertEqual(
            gui_win.settings_store.load_settings(settings_path)["task"],
            "rust cargo",
        )

        app.grace_combo.setCurrentIndex(3)  # 60s
        app.snooze_combo.setCurrentIndex(2)  # 15m
        app.notify_chk.setChecked(True)
        app.nudge_chk.setChecked(True)
        app.sound_chk.setChecked(True)
        saved = gui_win.settings_store.load_settings(settings_path)
        self.assertEqual(saved["task"], "rust cargo")
        self.assertEqual(saved["grace_sec"], 60.0)
        self.assertEqual(saved["break_minutes"], 15)
        self.assertIs(saved["notify"], True)
        self.assertIs(saved["show_nudge_card"], True)
        self.assertIs(saved["sound"], True)
        self.assertIs(saved["first_run_hint_dismissed"], True)
        self.assertEqual(saved["locale"], "ar")

    def test_main_uses_saved_settings_and_cli_overrides(self):
        loaded = dict(gui_win.settings_store.DEFAULTS)
        loaded.update(
            {
                "task": "writing docs",
                "grace_sec": 45.0,
                "sound": False,
                "notify": False,
                "break_minutes": 2,
            }
        )
        settings_path = gui_win.settings_store.DEFAULT_SETTINGS_FILE
        lock_obj = object()
        with mock.patch.object(
            gui_win.settings_store, "load_settings", return_value=loaded
        ):
            qt_app = mock.MagicMock()
            qt_app.exec.return_value = 0
            with (
                mock.patch.object(
                    gui_win.state, "acquire_lock", return_value=lock_obj
                ),
                mock.patch.object(gui_win.state, "release_lock"),
                mock.patch.object(
                    gui_win.QtWidgets.QApplication, "instance", return_value=qt_app
                ),
                mock.patch.object(
                    gui_win.QtWidgets.QSystemTrayIcon,
                    "isSystemTrayAvailable",
                    return_value=True,
                ),
                mock.patch.object(gui_win.sys, "platform", "linux"),
                mock.patch.object(gui_win, "WinApp") as win_app_cls,
            ):
                rc = gui_win.main([])
            self.assertEqual(rc, 0)
            win_app_cls.assert_called_once_with(
                "writing docs",
                1.0,
                sound=False,
                notify_enabled=False,
                grace_sec=45.0,
                tray_available=True,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=False,
            )

            qt_app2 = mock.MagicMock()
            qt_app2.exec.return_value = 0
            with (
                mock.patch.object(
                    gui_win.state, "acquire_lock", return_value=lock_obj
                ),
                mock.patch.object(gui_win.state, "release_lock"),
                mock.patch.object(
                    gui_win.QtWidgets.QApplication, "instance", return_value=qt_app2
                ),
                mock.patch.object(
                    gui_win.QtWidgets.QSystemTrayIcon,
                    "isSystemTrayAvailable",
                    return_value=True,
                ),
                mock.patch.object(gui_win.sys, "platform", "linux"),
                mock.patch.object(gui_win, "WinApp") as win_app_cls,
            ):
                rc = gui_win.main(
                    ["--task", "python", "--grace", "12", "--sound", "--minimized"]
                )
            self.assertEqual(rc, 0)
            win_app_cls.assert_called_once_with(
                "python",
                1.0,
                sound=True,
                notify_enabled=False,
                grace_sec=12.0,
                tray_available=True,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=True,
            )

    def test_updates_button_opens_installer_download_and_falls_back(self):
        app, _ = self._make_app()
        self.assertIn("latest Windows installer", app.updates_btn.toolTip())
        with (
            mock.patch.object(gui_win, "is_portable_windows_build", return_value=False),
            mock.patch.object(
                gui_win.QtGui.QDesktopServices, "openUrl", return_value=True
            ) as open_url,
        ):
            app.updates_btn.click()
        open_url.assert_called_once()
        self.assertEqual(
            open_url.call_args.args[0].toString(), session.WINDOWS_INSTALLER_URL
        )
        self.assertIn("latest installer", app.feedback.text())

        # Primary download link fails -> fall back to the Releases page.
        with (
            mock.patch.object(gui_win, "is_portable_windows_build", return_value=False),
            mock.patch.object(
                gui_win.QtGui.QDesktopServices,
                "openUrl",
                side_effect=[False, True],
            ) as open_url,
        ):
            app.updates_btn.click()
        self.assertEqual(
            [call.args[0].toString() for call in open_url.call_args_list],
            [session.WINDOWS_INSTALLER_URL, session.RELEASES_URL],
        )
        self.assertIn("Releases page", app.feedback.text())

        with (
            mock.patch.object(gui_win, "is_portable_windows_build", return_value=False),
            mock.patch.object(
                gui_win.QtGui.QDesktopServices, "openUrl", return_value=False
            ),
        ):
            app.updates_btn.click()
        self.assertIn("Could not open browser", app.feedback.text())

    def test_updates_button_portable_build_downloads_zip(self):
        app, _ = self._make_app()
        with (
            mock.patch.object(gui_win, "is_portable_windows_build", return_value=True),
            mock.patch.object(
                gui_win.QtGui.QDesktopServices, "openUrl", return_value=True
            ) as open_url,
        ):
            self.assertTrue(app._on_open_updates())
        open_url.assert_called_once()
        self.assertEqual(
            open_url.call_args.args[0].toString(), session.WINDOWS_PORTABLE_URL
        )
        self.assertIn("portable ZIP", app.feedback.text())

    def test_portable_build_detection_helper(self):
        install_dir = os.path.join(tempfile.gettempdir(), "installed-fg")
        installed_exe = os.path.join(install_dir, "focus-guard-gui.exe")
        portable_exe = os.path.join(
            tempfile.gettempdir(), "portable-fg", "focus-guard-gui.exe"
        )
        self.assertFalse(
            gui_win.is_portable_windows_build(
                executable=installed_exe,
                frozen=True,
                install_locations=[install_dir],
            )
        )
        self.assertTrue(
            gui_win.is_portable_windows_build(
                executable=portable_exe,
                frozen=True,
                install_locations=[install_dir],
            )
        )
        self.assertFalse(
            gui_win.is_portable_windows_build(
                executable=portable_exe,
                frozen=False,
                install_locations=[install_dir],
            )
        )
        self.assertTrue(
            gui_win.is_portable_windows_build(
                executable=portable_exe,
                frozen=True,
                install_locations=[],
            )
        )

    def test_session_end_exits_cleanly_instead_of_hiding_to_tray(self):
        app, _ = self._make_app(tray_available=True)
        app.win.show()
        self.qt_app.processEvents()
        self.assertTrue(app.win.isVisible())
        self.assertFalse(app._quitting)

        with mock.patch.object(QtWidgets.QApplication, "quit") as quit_mock:
            app._on_commit_data_request()

        quit_mock.assert_called_once_with()
        self.assertTrue(app._quitting)
        self.assertTrue(app._stopped)
        self.assertIsNone(app._tray)
        self.qt_app.processEvents()
        self.assertFalse(app.win.isVisible())

    def test_goal_dirty_apply_and_presets(self):
        app, _ = self._make_app(task_keywords="python coding")

        app.task_entry.setText("rust cargo")
        self.assertTrue(app._goal_dirty)
        self.assertEqual(app.apply_btn.text(), "Set &Goal *")
        self.assertTrue(app.feedback.text().startswith("Unapplied goal edit"))

        app.apply_btn.click()
        self.assertEqual(app.task_keywords, "rust cargo")
        self.assertFalse(app._goal_dirty)
        self.assertEqual(app.apply_btn.text(), "Set &Goal")
        self.assertEqual(app.hero_state.text(), "ON TASK")
        self.assertIn("Task updated: rust cargo", app.feedback.text())

        # Empty/stopword-only goal is rejected cleanly
        app.task_entry.setText("   ")
        app._apply_task()
        self.assertEqual(app.feedback.text(), "Enter at least one keyword")
        self.assertEqual(app.task_keywords, "rust cargo")

        # Quick-start preset applies immediately
        app._apply_preset("writing docs notes")
        self.assertEqual(app.task_keywords, "writing docs notes")
        self.assertFalse(app._goal_dirty)

    def test_pause_and_snooze_transitions(self):
        app, _ = self._make_app(task_keywords="python coding")

        # Pause and resume
        app.pause_btn.setChecked(True)
        self.assertTrue(app._paused)
        self.assertEqual(app.pause_btn.text(), "&Resume monitoring")
        self.assertEqual(app.hero_state.text(), "PAUSED")
        self.assertEqual(app.win.windowTitle(), "Focus Guard 0.5.2 — Paused")

        app.pause_btn.setChecked(False)
        self.assertFalse(app._paused)
        self.assertEqual(app.pause_btn.text(), "&Pause monitoring")
        self.assertEqual(app.hero_state.text(), "ON TASK")

        # Change snooze duration to 15m and start break
        app.snooze_combo.setCurrentIndex(2)
        self.assertEqual(app.snooze_btn.text(), "&Break 15m")
        app.snooze_btn.click()
        self.assertGreater(app.monitor.snooze_remaining(), 0.0)
        self.assertEqual(app.snooze_btn.text(), "End &Break")
        self.assertTrue(app.hero_state.text().startswith("SNOOZED"))
        self.assertEqual(app.win.windowTitle(), "Focus Guard 0.5.2 — Snoozed")

        # Pause during snooze, then unpause -> stays snoozed
        app.pause_btn.setChecked(True)
        self.assertEqual(app.hero_state.text(), "PAUSED")
        app.pause_btn.setChecked(False)
        self.assertEqual(app.hero_state.text(), "SNOOZED")
        self.assertEqual(app.snooze_btn.text(), "End &Break")

        # Cancel snooze
        app.snooze_btn.click()
        self.assertEqual(app.monitor.snooze_remaining(), 0.0)
        self.assertEqual(app.hero_state.text(), "ON TASK")
        self.assertEqual(app.snooze_btn.text(), "&Break 15m")

    def test_trust_and_flag_buttons(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        sample = {
            "win_id": "0x123",
            "title": "Notes - Draft",
            "cls": "Notepad",
            "pid": 42,
            "proc": "notepad.exe",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertTrue(app.trust_btn.isEnabled())
        self.assertTrue(app.flag_btn.isEnabled())
        self.assertIn('Trust "notepad.exe"', app.trust_btn.text())
        self.assertIn('Flag "notepad.exe"', app.flag_btn.text())

        # Trust moves app into trusted_apps and updates status to ON TASK
        app.trust_btn.click()
        self.assertIn("notepad.exe", app.rules.list_rules()["trusted_apps"])
        self.assertIn("(Trusted ✓)", app.trust_btn.text())
        self.assertEqual(app.hero_state.text(), "ON TASK")

        # Flag removes from trusted_apps and adds to flagged_apps
        app.flag_btn.click()
        all_rules = app.rules.list_rules()
        self.assertNotIn("notepad.exe", all_rules["trusted_apps"])
        self.assertIn("notepad.exe", all_rules["flagged_apps"])
        self.assertIn("(Flagged)", app.flag_btn.text())
        self.assertIn(app.hero_state.text(), ("OFF TASK", "DISTRACTED"))

    def test_trust_and_flag_undo_restore_rules(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        sample = {
            "win_id": "0x123",
            "title": "Notes - Draft",
            "cls": "Notepad",
            "pid": 42,
            "proc": "notepad.exe",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertTrue(app.undo_btn.isHidden())
        self.assertIsNone(app._rule_undo)

        app.trust_btn.click()
        self.assertIn("notepad.exe", app.rules.list_rules()["trusted_apps"])
        self.assertFalse(app.undo_btn.isHidden())
        self.assertIn("Undo: Trust 'notepad.exe'", app.undo_btn.toolTip())
        self.assertIn(
            "Trust 'notepad.exe'", app.undo_btn.accessibleDescription()
        )

        app.undo_btn.click()
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])
        self.assertTrue(app.undo_btn.isHidden())
        self.assertIsNone(app._rule_undo)
        self.assertEqual(app.feedback.text(), "Undone: Trust 'notepad.exe'")

        app.flag_btn.click()
        self.assertIn("notepad.exe", app.rules.list_rules()["flagged_apps"])
        self.assertFalse(app.undo_btn.isHidden())
        self.assertTrue(app._accel_undo_rule())
        rules = app.rules.list_rules()
        self.assertEqual(rules["flagged_apps"], [])
        self.assertEqual(rules["trusted_apps"], [])
        self.assertEqual(app.feedback.text(), "Undone: Flag 'notepad.exe'")

        self.assertFalse(app._on_undo_rule())
        self.assertEqual(app.feedback.text(), "Nothing to undo")

    def test_trust_keyword_button_grants_keyword_and_undo_restores(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        self.assertTrue(app.trust_keyword_btn.isHidden())
        app._on_trust_keyword()
        self.assertEqual(app.feedback.text(), "No blocking keyword to trust")

        sample = {
            "win_id": "0x125",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "pid": 77,
            "proc": "firefox",
            "cwd": None,
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertFalse(app.trust_keyword_btn.isHidden())
        self.assertEqual(
            app.trust_keyword_btn.text(), 'Trust &keyword "youtube"'
        )
        self.assertEqual(
            app.trust_keyword_btn.accessibleName(), "Trust keyword youtube"
        )
        self.assertIn("Trust keyword", app.trust_btn.toolTip())

        app.trust_keyword_btn.click()
        rules = app.rules.list_rules()
        self.assertIn("youtube", rules["trusted_keywords"])
        self.assertEqual(rules["flagged_keywords"], [])
        self.assertEqual(app.feedback.text(), "Trusted keyword 'youtube'")
        self.assertTrue(app.trust_keyword_btn.isHidden())
        self.assertTrue(app.trust_btn.isEnabled())
        self.assertEqual(app.hero_state.text(), "ON TASK")
        self.assertFalse(app.undo_btn.isHidden())
        self.assertIn("Trust keyword 'youtube'", app.undo_btn.toolTip())

        self.assertTrue(app._on_undo_rule())
        self.assertEqual(app.rules.list_rules()["trusted_keywords"], [])
        self.assertEqual(
            app.feedback.text(), "Undone: Trust keyword 'youtube'"
        )

    def test_trust_keyword_replaces_flagged_keyword(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        app.rules.flag_keyword("forum")
        sample = {
            "win_id": "0x126",
            "title": "Off Topic Forum",
            "cls": "firefox",
            "pid": 77,
            "proc": "firefox",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertFalse(app.trust_keyword_btn.isHidden())
        self.assertEqual(
            app.trust_keyword_btn.text(), 'Trust &keyword "forum"'
        )
        app.trust_keyword_btn.click()
        rules = app.rules.list_rules()
        self.assertEqual(rules["flagged_keywords"], [])
        self.assertIn("forum", rules["trusted_keywords"])

    def test_trust_browser_does_not_override_builtin_distraction(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        sample = {
            "win_id": "0x124",
            "title": "YouTube - Funny Video",
            "cls": "Chrome_WidgetWin_1",
            "pid": 42,
            "proc": "chrome.exe",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertFalse(app.trust_btn.isEnabled())
        self.assertIn("(blocked)", app.trust_btn.text())
        self.assertIn("youtube", app.trust_btn.toolTip())
        self.assertIn("keyword", app.trust_btn.accessibleDescription())
        app.trust_btn.click()
        app._on_trust_app()
        app._on_trust_app("chrome.exe")
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])
        self.assertIn("Blocked by keyword 'youtube'", app.feedback.text())
        self.assertIn(app.hero_state.text(), ("OFF TASK", "DISTRACTED"))
        self.assertIn("Distraction detected: youtube", app.why_label.text())

        app.rules.trust_keyword("youtube")
        app._reevaluate_last_sample(reset_to_on_task=True)
        self.assertTrue(app.trust_btn.isEnabled())
        self.assertNotIn("(blocked)", app.trust_btn.text())

    def test_flagged_keyword_block_disables_trust_and_flagged_app_stays_trustable(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        app.rules.flag_keyword("forum")
        app._on_sample(
            app._generation,
            {
                "win_id": "0x125",
                "title": "Off Topic Forum",
                "cls": "firefox",
                "pid": 43,
                "proc": "firefox",
                "cwd": None,
                "url": None,
                "idle_ms": 100,
            },
        )
        self.assertFalse(app.trust_btn.isEnabled())
        self.assertIn("(blocked)", app.trust_btn.text())
        self.assertIn("forum", app.trust_btn.toolTip())
        app._on_trust_app()
        rules = app.rules.list_rules()
        self.assertEqual(rules["trusted_apps"], [])
        self.assertEqual(rules["flagged_keywords"], ["forum"])

        app2, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        app2.rules.flag_app("firefox")
        app2._on_sample(
            app2._generation,
            {
                "win_id": "0x126",
                "title": "Mozilla Firefox",
                "cls": "firefox",
                "pid": 44,
                "proc": "firefox",
                "cwd": None,
                "url": None,
                "idle_ms": 100,
            },
        )
        self.assertTrue(app2.trust_btn.isEnabled())
        self.assertNotIn("(blocked)", app2.trust_btn.text())
        app2.trust_btn.click()
        rules2 = app2.rules.list_rules()
        self.assertIn("firefox", rules2["trusted_apps"])
        self.assertEqual(rules2["flagged_apps"], [])

    def test_compact_hud_mode(self):
        app, _ = self._make_app()
        self.assertFalse(app._compact)
        self.assertFalse(app.preset_widget.isHidden())
        self.assertFalse(app.fb_widget.isHidden())
        self.assertFalse(app.expander_widget.isHidden())
        self.assertFalse(app.hint_card.isHidden())

        app.compact_btn.setChecked(True)
        self.assertTrue(app._compact)
        self.assertTrue(app.preset_widget.isHidden())
        self.assertTrue(app.fb_widget.isHidden())
        self.assertTrue(app.expander_widget.isHidden())
        self.assertTrue(app.hint_card.isHidden())

        app._accel_toggle_compact()
        self.assertFalse(app._compact)
        self.assertFalse(app.compact_btn.isChecked())
        self.assertFalse(app.preset_widget.isHidden())
        self.assertFalse(app.fb_widget.isHidden())
        self.assertFalse(app.expander_widget.isHidden())
        self.assertFalse(app.hint_card.isHidden())

    def test_first_run_hint_copy_dismissal_and_persistence(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings_path = os.path.join(tmp.name, "settings.json")
        loaded = dict(gui_win.settings_store.DEFAULTS)
        app, _ = self._make_app(settings=loaded, settings_path=settings_path)
        self.assertTrue(app.hint_card.isVisible())
        self.assertTrue(app.hint_card.accessibleName())
        self.assertTrue(app.hint_card.accessibleDescription())
        self.assertEqual(app.hint_dismiss_btn.text(), "Got it")
        self.assertEqual(app.hint_dismiss_btn.toolTip(), "Dismiss these first-run tips")
        self.assertEqual(app.hint_dismiss_btn.accessibleName(), "Got it")
        self.assertTrue(app.hint_dismiss_btn.accessibleDescription())
        self.assertNotEqual(
            app.hint_dismiss_btn.focusPolicy(),
            QtCore.Qt.FocusPolicy.NoFocus,
        )
        widget = app.hint_dismiss_btn.nextInFocusChain()
        for _ in range(20):
            if widget.focusPolicy() != QtCore.Qt.FocusPolicy.NoFocus:
                break
            widget = widget.nextInFocusChain()
        self.assertIs(widget, app.task_entry)

        labels = [
            lbl.text() for lbl in app.hint_card.findChildren(QtWidgets.QLabel)
        ]
        self.assertIn("Three things to know", labels)
        self.assertIn(
            "1. Type what you're working on, or pick a preset below — "
            "you can change it anytime.",
            labels,
        )
        self.assertIn(
            "2. Closing this window keeps Focus Guard running in the system "
            "tray. Use Quit (or Ctrl+Q) to stop it.",
            labels,
        )
        self.assertIn(
            "3. When it says you drifted, the 'Why?' line explains exactly "
            "what matched.",
            labels,
        )

        app.hint_dismiss_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(app.hint_card.isVisible())
        self.assertTrue(app.hint_card.isHidden())
        saved = gui_win.settings_store.load_settings(settings_path)
        self.assertIs(saved["first_run_hint_dismissed"], True)

        app.compact_btn.setChecked(True)
        app.compact_btn.setChecked(False)
        self.assertFalse(app.hint_card.isVisible())

        reloaded = gui_win.settings_store.load_settings(settings_path)
        restarted, _ = self._make_app(
            settings=reloaded, settings_path=settings_path
        )
        self.assertTrue(restarted.hint_card.isHidden())
        self.assertFalse(restarted.hint_card.isVisible())

    def test_first_run_hint_can_be_reshown_from_settings(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings_path = os.path.join(tmp.name, "settings.json")
        loaded = dict(gui_win.settings_store.DEFAULTS)
        app, _ = self._make_app(settings=loaded, settings_path=settings_path)
        app.hint_dismiss_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(app.hint_card.isHidden())

        reloaded = gui_win.settings_store.load_settings(settings_path)
        restarted, _ = self._make_app(
            settings=reloaded, settings_path=settings_path
        )
        self.assertTrue(restarted.hint_card.isHidden())
        self.assertEqual(restarted.show_hint_btn.text(), "Show first-run t&ips")
        self.assertEqual(
            restarted.show_hint_btn.accessibleName(), "Show first-run tips"
        )
        self.assertTrue(restarted.show_hint_btn.accessibleDescription())

        restarted.show_hint_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(restarted.hint_card.isHidden())
        self.assertTrue(restarted.hint_card.isVisible())
        self.assertFalse(
            gui_win.settings_store.load_settings(settings_path)[
                "first_run_hint_dismissed"
            ]
        )
        self.assertEqual(restarted.feedback.text(), "First-run tips shown")

        restarted.compact_btn.setChecked(True)
        self.qt_app.processEvents()
        self.assertTrue(restarted.hint_card.isHidden())
        restarted.show_hint_btn.click()
        self.qt_app.processEvents()
        self.assertTrue(restarted.hint_card.isHidden())
        restarted.compact_btn.setChecked(False)
        self.qt_app.processEvents()
        self.assertFalse(restarted.hint_card.isHidden())

    def test_manage_rules_labels_validation_and_status(self):
        app, _ = self._make_app()
        app.rules.trust_app("gimp")

        def fake_rules_exec(dlg):
            combo = dlg.findChild(QtWidgets.QComboBox)
            entry = dlg.findChild(QtWidgets.QLineEdit)
            add_btn = next(
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "&Add rule"
            )
            type_lbl = next(
                l for l in dlg.findChildren(QtWidgets.QLabel) if l.text() == "Rule &type:"
            )
            value_lbl = next(
                l for l in dlg.findChildren(QtWidgets.QLabel) if l.text() == "Rule &value:"
            )
            self.assertIs(type_lbl.buddy(), combo)
            self.assertIs(value_lbl.buddy(), entry)
            self.assertEqual(combo.accessibleName(), "Rule type")
            self.assertEqual(entry.accessibleName(), "Rule value")
            self.assertEqual(add_btn.accessibleName(), "Add rule")
            status = next(
                l
                for l in dlg.findChildren(QtWidgets.QLabel)
                if l.accessibleName() == "Rules status"
            )
            self.assertTrue(status.accessibleDescription())

            add_btn.click()
            self.assertEqual(status.text(), "Enter a rule value")
            self.assertEqual(app.feedback.text(), "Enter a rule value")
            self.assertEqual(app.rules.list_rules()["trusted_apps"], ["gimp"])

            entry.setText("pytest")
            combo.setCurrentIndex(2)  # Trust keyword
            add_btn.click()
            self.assertEqual(status.text(), "Added rule: pytest")
            self.assertEqual(app.feedback.text(), "Added rule: pytest")
            self.assertEqual(entry.text(), "")
            self.assertIn("pytest", app.rules.list_rules()["trusted_keywords"])

            rm_btns = [
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "Remove"
            ]
            names = {b.accessibleName() for b in rm_btns}
            self.assertIn("Remove trusted app: gimp", names)
            self.assertIn("Remove trusted keyword: pytest", names)
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_rules_exec):
            app._on_manage_rules()

    def test_manage_rules_focus_and_scroll_after_rebuild(self):
        app, _ = self._make_app()
        for i in range(20):
            app.rules.trust_app(f"app{i:02d}")
        results = {}

        def fake_rules_exec(dlg):
            dlg.show()
            self.qt_app.processEvents()
            scroll = dlg.findChild(QtWidgets.QScrollArea)
            bar = scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            bar.setValue(40)
            self.qt_app.processEvents()
            results["started"] = bar.value()
            self.assertGreater(results["started"], 0)

            rm_btns = [
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "Remove"
            ]
            rm_btns[5].click()
            self.qt_app.sendPostedEvents(
                None, QtCore.QEvent.Type.DeferredDelete
            )
            _pump_until(
                self.qt_app,
                lambda: bar.value() == results["started"]
                and len(
                    [
                        b
                        for b in dlg.findChildren(QtWidgets.QPushButton)
                        if b.text() == "Remove"
                    ]
                )
                == 19,
            )
            results["scroll"] = bar.value()
            new_rm = [
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "Remove"
            ]
            results["focused"] = new_rm[5].hasFocus() or (
                dlg.focusWidget() is new_rm[5]
            )
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_rules_exec):
            app._on_manage_rules()
        self.assertEqual(results["scroll"], results["started"])
        self.assertTrue(results["focused"])

    def test_manage_rules_focus_falls_back_to_entry_when_last_removed(self):
        app, _ = self._make_app()
        app.rules.trust_app("gimp")
        results = {}

        def fake_rules_exec(dlg):
            dlg.show()
            self.qt_app.processEvents()
            entry = dlg.findChild(QtWidgets.QLineEdit)
            rm_btn = next(
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "Remove"
            )
            rm_btn.click()
            self.qt_app.processEvents()
            status = next(
                l
                for l in dlg.findChildren(QtWidgets.QLabel)
                if l.accessibleName() == "Rules status"
            )
            results["entry_focus"] = entry.hasFocus() or (
                dlg.focusWidget() is entry
            )
            results["status"] = status.text()
            results["feedback"] = app.feedback.text()
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_rules_exec):
            app._on_manage_rules()
        self.assertTrue(results["entry_focus"])
        self.assertEqual(results["status"], "Removed rule: gimp")
        self.assertEqual(results["feedback"], "Removed rule: gimp")
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])

    def test_manage_rules_and_daily_summary_dialogs(self):
        app, tmpdir = self._make_app()
        log_file = os.path.join(tmpdir, "log.jsonl")
        state.append_log(
            {"title": "main.py", "proc": "code.exe", "idle_ms": 0},
            {"on_task": True, "state": "on_task", "alert": False, "reason": "matched"},
            log_file=log_file,
        )

        # Manage rules dialog: add a rule, verify persistence, then remove it
        def fake_rules_exec(dlg):
            self.assertEqual(dlg.windowTitle(), "Manage Rules")
            entry = dlg.findChild(QtWidgets.QLineEdit)
            self.assertIsNotNone(entry)
            add_btn = next(
                b for b in dlg.findChildren(QtWidgets.QPushButton) if b.text() == "&Add rule"
            )
            entry.setText("slack.exe")
            add_btn.click()
            self.assertIn("slack.exe", app.rules.list_rules()["trusted_apps"])

            rm_btns = [
                b for b in dlg.findChildren(QtWidgets.QPushButton) if b.text() == "Remove"
            ]
            self.assertEqual(len(rm_btns), 1)
            rm_btns[0].click()
            self.assertNotIn("slack.exe", app.rules.list_rules()["trusted_apps"])
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_rules_exec):
            app._on_manage_rules()

        # Daily summary dialog: verify title and formatted summary labels
        def fake_summary_exec(dlg):
            self.assertEqual(dlg.windowTitle(), "Focus Summary")
            texts = [lbl.text() for lbl in dlg.findChildren(QtWidgets.QLabel)]
            self.assertGreaterEqual(len(texts), 2)
            joined = "\n".join(texts)
            self.assertIn("Focus rate", joined)
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_summary_exec):
            app._on_show_summary()

    def test_system_tray_minimize_and_restore(self):
        app, _ = self._make_app(tray_available=True)
        self.assertIsNotNone(app._tray)
        self.assertTrue(app.win.isVisible())

        # Closing window minimizes to tray instead of quitting
        app.win.close()
        self.assertFalse(app.win.isVisible())
        self.assertFalse(app._stopped)
        self.assertEqual(
            app.feedback.text(),
            "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.",
        )
        self.assertEqual(app._tray_show_action.text(), "Show Window")

        # Tray click restores window
        app._on_tray_activated(QtWidgets.QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(app.win.isVisible())
        self.assertEqual(app._tray_show_action.text(), "Hide Window")

    def test_thread_safe_notification_callback_signals(self):
        app, _ = self._make_app(
            task_keywords="python coding",
            notify_enabled=True,
            grace_sec=0.0,
            nudge_enabled=False,
        )
        app.rules.flag_app("youtube.exe")

        shown = threading.Event()
        captured = {}

        def fake_notify_actionable(
            title,
            message,
            on_trust=None,
            on_snooze=None,
            urgency="normal",
            snooze_label="Snooze 5m",
        ):
            captured["title"] = title
            captured["message"] = message
            captured["on_trust"] = on_trust
            captured["on_snooze"] = on_snooze
            captured["urgency"] = urgency
            captured["snooze_label"] = snooze_label
            shown.set()
            return True

        with mock.patch(
            "focus_guard.gui_win.notify_actionable",
            side_effect=fake_notify_actionable,
        ):
            app._on_sample(
                app._generation,
                {
                    "win_id": "0x999",
                    "title": "YouTube",
                    "cls": "Chrome_WidgetWin_1",
                    "pid": 88,
                    "proc": "youtube.exe",
                    "cwd": None,
                    "url": None,
                    "idle_ms": 0,
                },
            )
            self.assertTrue(shown.wait(timeout=2.0))

        # Simulate background COM MTA thread invoking toast callbacks
        t_trust = threading.Thread(target=captured["on_trust"], daemon=True)
        t_trust.start()
        t_trust.join(timeout=1.0)
        self.assertTrue(
            _pump_until(
                self.qt_app,
                lambda: "youtube.exe" in app.rules.list_rules()["trusted_apps"],
            )
        )

        t_snooze = threading.Thread(target=captured["on_snooze"], daemon=True)
        t_snooze.start()
        t_snooze.join(timeout=1.0)
        self.assertTrue(
            _pump_until(self.qt_app, lambda: app.monitor.snooze_remaining() > 0.0)
        )

        # Notification failure on alert thread surfaces feedback on GUI thread
        err_done = threading.Event()

        def failing_notify(*_args, **_kwargs):
            err_done.set()
            return False

        with mock.patch(
            "focus_guard.gui_win.notify_actionable", side_effect=failing_notify
        ):
            app._alert_q.put_nowait(("Alert msg", True, False, "normal", "youtube.exe"))
            self.assertTrue(err_done.wait(timeout=2.0))

        self.assertTrue(
            _pump_until(
                self.qt_app,
                lambda: "Desktop notification unavailable" in app.feedback.text(),
            )
        )

    def test_brand_icon_family_is_used_with_fallback(self):
        app, _ = self._make_app()
        base_path = gui_win.icons.base_icon_path()
        self.assertTrue(base_path)
        base_icon = gui_win._load_brand_icon(base_path)
        self.assertIsNotNone(base_icon)
        self.assertEqual(
            app.win.windowIcon().cacheKey(), base_icon.cacheKey()
        )
        for badge_cls in ("fg-on", "fg-grace", "fg-strayed", "fg-paused", "fg-snoozed"):
            with self.subTest(badge_cls=badge_cls):
                state_path = gui_win.icons.state_icon_path(badge_cls)
                self.assertTrue(state_path)
                state_icon = gui_win._load_brand_icon(state_path)
                self.assertIsNotNone(state_icon)
                self.assertEqual(
                    app._icon_for_style(badge_cls).cacheKey(),
                    state_icon.cacheKey(),
                )
        with mock.patch.object(
            gui_win.icons, "state_icon_path", return_value=None
        ):
            fallback_icon = app._icon_for_style("fg-on")
        self.assertIsNotNone(fallback_icon)
        self.assertNotEqual(fallback_icon.cacheKey(), base_icon.cacheKey())

    def test_preset_active_state_matches_applied_goal(self):
        app, _ = self._make_app(task_keywords="python code terminal")
        active = {
            label: btn.property("fgActive")
            for label, _goal, btn in app.preset_buttons
        }
        self.assertEqual(active["Coding"], "true")
        self.assertEqual(active["Writing"], "false")
        coding_btn = app.preset_buttons[0][2]
        self.assertEqual(
            coding_btn.toolTip(), "Current goal preset: python code terminal"
        )

        app._apply_preset("writing docs notes")
        active = {
            label: btn.property("fgActive")
            for label, _goal, btn in app.preset_buttons
        }
        self.assertEqual(active, {
            "Coding": "false",
            "Writing": "true",
            "Studying": "false",
            "Terminal": "false",
        })
        self.assertIn("Current goal preset", app.preset_buttons[1][2].accessibleDescription())

        app.task_entry.setText("rust cargo")
        app._apply_task()
        self.assertTrue(
            all(
                btn.property("fgActive") == "false"
                for _label, _goal, btn in app.preset_buttons
            )
        )

    def test_windows_accessibility_parity_and_minimum_size(self):
        app, _ = self._make_app()
        named = [
            app.win,
            app.hint_card,
            app.hint_dismiss_btn,
            app.task_entry,
            app.compact_btn,
            app.hero_state,
            app.grace_bar,
            app.alert_banner,
            app.why_label,
            app.window_label,
            app.session_label,
            app.pause_btn,
            app.snooze_combo,
            app.settings_btn,
            app.grace_combo,
            app.feedback,
            app.expander_btn,
            app.text,
        ]
        for widget in named:
            with self.subTest(widget=type(widget).__name__):
                self.assertTrue(widget.accessibleName())
        described = [
            app.hint_card,
            app.hint_dismiss_btn,
            app.task_entry,
            app.apply_btn,
            app.compact_btn,
            app.grace_bar,
            app.pause_btn,
            app.snooze_btn,
            app.snooze_combo,
            app.trust_btn,
            app.flag_btn,
            app.trust_keyword_btn,
            app.summary_btn,
            app.manage_btn,
            app.updates_btn,
            app.settings_btn,
            app.notify_chk,
            app.nudge_chk,
            app.sound_chk,
            app.grace_combo,
            app.expander_btn,
            app.text,
            app.clear_btn,
        ]
        for widget in described:
            with self.subTest(widget=type(widget).__name__):
                self.assertTrue(widget.accessibleDescription())
        for _label, _goal, btn in app.preset_buttons:
            self.assertTrue(btn.accessibleName().startswith("Preset: "))
            self.assertTrue(btn.accessibleDescription())
        self.assertGreaterEqual(app.win.minimumSize().width(), 640)
        self.assertGreaterEqual(app.win.minimumSize().height(), 440)
        self.assertIn('QPushButton[fgActive="true"]', gui_win._WINDOW_QSS)
        self.assertIn("palette(highlight)", gui_win._WINDOW_QSS)

    def test_nudge_card_shows_dismisses_and_falls_back_to_toast(self):
        app, _ = self._make_app(
            task_keywords="python coding",
            notify_enabled=True,
            sound=False,
            grace_sec=0.0,
            nudge_enabled=True,
        )
        sample = {
            "win_id": "0x999",
            "title": "YouTube",
            "cls": "Chrome_WidgetWin_1",
            "pid": 88,
            "proc": "chrome.exe",
            "cwd": None,
            "url": "https://www.youtube.com/watch?v=1",
            "idle_ms": 0,
        }
        app._on_sample(app._generation, sample)
        self.qt_app.processEvents()
        nudge = app._nudge
        self.assertIsNotNone(nudge)
        self.assertTrue(nudge.isVisible())
        self.assertIn("Off task for", nudge._header.text())
        self.assertIn("youtube.com in chrome", nudge._app.text())
        self.assertEqual(nudge._break_btn.text(), "Take a 5m break")
        self.assertFalse(nudge._trust_btn.isEnabled())
        self.assertIn("youtube", nudge._trust_btn.toolTip())
        self.assertEqual(nudge._trust_btn.accessibleName(), "Trust this app (blocked)")
        self.assertFalse(
            bool(
                nudge.windowFlags()
                & QtCore.Qt.WindowType.WindowDoesNotAcceptFocus
            )
        )
        self.assertTrue(
            nudge.testAttribute(
                QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating
            )
        )
        for btn in (nudge._back_btn, nudge._trust_btn, nudge._break_btn):
            self.assertTrue(btn.accessibleName())
            self.assertTrue(btn.accessibleDescription())
        self.assertTrue(app._alert_q.empty())

        # Back to task dismisses the card and hides it.
        nudge._back_btn.click()
        self.qt_app.processEvents()
        self.assertFalse(nudge.isVisible())

        # Next sample stays hidden after dismissal.
        app._on_sample(app._generation, sample)
        self.qt_app.processEvents()
        self.assertFalse(nudge.isVisible())

        # Changing break duration updates the card button label.
        app.snooze_combo.setCurrentIndex(2)
        app._nudge_episode.on_strayed()
        app._nudge_episode.dismissed = False
        app._apply_visual_state(
            hero_text="DISTRACTED",
            why_text="Distraction detected: youtube",
            title_state="Distracted",
            badge_cls="fg-strayed",
            tray_tip="Focus Guard — Distracted",
            show_banner=True,
            banner_text="ALERT",
        )
        app._on_sample(app._generation, sample)
        self.qt_app.processEvents()
        self.assertTrue(nudge.isVisible())
        self.assertEqual(nudge._break_btn.text(), "Take a 15m break")

        # Break button starts snooze and hides the card.
        nudge._break_btn.click()
        self.qt_app.processEvents()
        self.assertGreater(app.monitor.snooze_remaining(), 0.0)
        self.assertFalse(nudge.isVisible())

        # With the nudge card disabled the toast fallback fires with the
        # upgraded copy and selected snooze duration.  The alert worker
        # thread consumes _alert_q, so assert on the delivered notification.
        app.monitor.cancel_snooze()
        app._nudge_episode.clear()
        app.nudge_enabled = False
        alerts = []
        shown = threading.Event()

        def fake_notify_actionable(
            title,
            msg,
            on_trust=None,
            on_snooze=None,
            urgency="normal",
            snooze_label="Snooze 5m",
        ):
            alerts.append((title, msg, urgency, snooze_label))
            shown.set()
            return True

        with mock.patch(
            "focus_guard.gui_win.notify_actionable",
            side_effect=fake_notify_actionable,
        ):
            app._apply_evaluated_outcome(
                sample,
                {
                    "eval": {
                        "on_task": False,
                        "reason": "Distraction detected: youtube",
                    },
                    "info": {
                        "on_task": False,
                        "state": "strayed",
                        "phase": "strayed",
                        "off_task_sec": 65.0,
                        "grace_sec": 30.0,
                        "alert": True,
                        "alert_count": 1,
                        "urgency": "normal",
                    },
                    "trigger_alert": True,
                    "state_changed": False,
                },
                now_mono=100.0,
            )
            self.assertTrue(shown.wait(timeout=2.0))
        self.assertEqual(alerts[0][0], "Focus Guard — You've drifted")
        self.assertIn("youtube.com in chrome", alerts[0][1])
        self.assertIn("off for 1m 5s", alerts[0][1])
        self.assertEqual(alerts[0][3], "Snooze 15m")

        # Failed nudge presentation also falls back to the toast.
        app.nudge_enabled = True
        app._present_nudge = lambda _copy: False
        app._nudge_episode.on_alert()
        fallback_shown = threading.Event()

        def fake_fallback_notify(*_args, **_kwargs):
            fallback_shown.set()
            return True

        with mock.patch(
            "focus_guard.gui_win.notify_actionable",
            side_effect=fake_fallback_notify,
        ):
            app._apply_evaluated_outcome(
                sample,
                {
                    "eval": {
                        "on_task": False,
                        "reason": "Distraction detected: youtube",
                    },
                    "info": {
                        "on_task": False,
                        "state": "strayed",
                        "phase": "strayed",
                        "off_task_sec": 65.0,
                        "grace_sec": 30.0,
                        "alert": True,
                        "alert_count": 1,
                        "urgency": "normal",
                    },
                    "trigger_alert": True,
                    "state_changed": False,
                },
                now_mono=101.0,
            )
            self.assertTrue(fallback_shown.wait(timeout=2.0))

    def test_persist_errors_keep_live_setting_and_warn(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings_path = os.path.join(tmp.name, "settings.json")
        app, _ = self._make_app(
            task_keywords="python coding",
            settings=dict(gui_win.settings_store.DEFAULTS),
            settings_path=settings_path,
        )
        with mock.patch.object(
            gui_win.settings_store,
            "update_settings",
            side_effect=OSError("disk full"),
        ):
            app.notify_chk.setChecked(False)
        self.assertFalse(app.notify_enabled)
        self.assertIs(app._settings["notify"], False)
        self.assertIn("Couldn't save settings", app.feedback.text())
        self.assertIn("this session only", app.feedback.text())

        with mock.patch.object(
            gui_win.settings_store,
            "update_settings",
            side_effect=OSError("disk full"),
        ):
            app.task_entry.setText("rust cargo")
            app._apply_task()
        self.assertEqual(app.task_keywords, "rust cargo")
        self.assertIn("Couldn't save settings", app.feedback.text())

    def test_rule_save_errors_are_reported_without_crashing(self):
        app, _ = self._make_app(task_keywords="python coding", grace_sec=30.0)
        app._last_sample = {
            "win_id": "0x1",
            "title": "Docs",
            "cls": "firefox",
            "pid": 44,
            "proc": "firefox",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        app._update_app_buttons()
        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            app._on_trust_app()
        self.assertIn("Couldn't save rules", app.feedback.text())
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])

        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            app._on_flag_app()
        self.assertIn("Couldn't save rules", app.feedback.text())
        self.assertEqual(app.rules.list_rules()["flagged_apps"], [])

        app.rules.trust_app("gimp")

        def fake_rules_exec(dlg):
            entry = dlg.findChild(QtWidgets.QLineEdit)
            add_btn = next(
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "&Add rule"
            )
            entry.setText("pytest")
            with mock.patch.object(
                app.rules, "save", side_effect=OSError("read-only")
            ):
                add_btn.click()
            self.assertIn("Couldn't save rules", app.feedback.text())
            self.assertNotIn("pytest", app.rules.list_rules()["trusted_apps"])

            rm_btns = [
                b
                for b in dlg.findChildren(QtWidgets.QPushButton)
                if b.text() == "Remove"
            ]
            self.assertTrue(rm_btns)
            with mock.patch.object(
                app.rules, "save", side_effect=OSError("read-only")
            ):
                rm_btns[0].click()
            self.assertIn("Couldn't save rules", app.feedback.text())
            self.assertIn("gimp", app.rules.list_rules()["trusted_apps"])
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_rules_exec):
            app._on_manage_rules()

    def test_monitor_persist_error_warning_is_throttled(self):
        app, _ = self._make_app(
            task_keywords="python coding", grace_sec=60.0, nudge_enabled=False
        )
        sample = {
            "win_id": "0x1",
            "title": "python coding",
            "cls": "Alacritty",
            "pid": 44,
            "proc": "python",
            "cwd": None,
            "url": None,
            "idle_ms": 100,
        }
        with mock.patch(
            "focus_guard.state.write_state",
            side_effect=OSError("disk full"),
        ):
            app._on_sample(app._generation, sample)
            self.assertIn("Couldn't save Focus Guard data", app.feedback.text())
            app.feedback.setText("sentinel")
            app._on_sample(app._generation, sample)
            self.assertEqual(app.feedback.text(), "sentinel")
            app._last_persist_warning_ts -= 61.0
            app._on_sample(app._generation, sample)
            self.assertIn("Couldn't save Focus Guard data", app.feedback.text())

    def test_main_window_mnemonics_are_unique_and_match_gtk(self):
        app, _ = self._make_app()
        controls = [
            app.apply_btn,
            app.compact_btn,
            app.pause_btn,
            app.snooze_btn,
            app.trust_btn,
            app.flag_btn,
            app.trust_keyword_btn,
            app.summary_btn,
            app.manage_btn,
            app.updates_btn,
            app.settings_btn,
            app.notify_chk,
            app.nudge_chk,
            app.sound_chk,
            app.show_hint_btn,
            app.expander_btn,
            app.clear_btn,
            app.quit_btn,
            app.close_to_tray_chk,
        ]
        seen = {}
        for widget in controls:
            text = widget.text()
            self.assertEqual(text.count("&"), 1, text)
            letter = text[text.index("&") + 1].lower()
            self.assertNotIn(letter, seen, f"{letter}: {text} vs {seen.get(letter)}")
            seen[letter] = text
        self.assertEqual(
            set(seen), set("gcpbtfymusnaovilqek")
        )

        labels = {
            lbl.text(): lbl for lbl in app.win.findChildren(QtWidgets.QLabel)
        }
        goal_lbl = labels["&What are you working on:"]
        self.assertIs(goal_lbl.buddy(), app.task_entry)
        grace_lbl = labels["Alert &delay:"]
        self.assertIs(grace_lbl.buddy(), app.grace_combo)

        app.task_entry.setText("rust cargo")
        self.qt_app.processEvents()
        self.assertEqual(app.apply_btn.text(), "Set &Goal *")
        app.task_entry.setText("python coding")
        self.qt_app.processEvents()
        self.assertEqual(app.apply_btn.text(), "Set &Goal")

        app.pause_btn.setChecked(True)
        self.qt_app.processEvents()
        self.assertEqual(app.pause_btn.text(), "&Resume monitoring")
        self.assertNotIn(
            app.pause_btn.text()[app.pause_btn.text().index("&") + 1].lower(),
            set(seen) - {"p"},
        )
        app.pause_btn.setChecked(False)
        self.qt_app.processEvents()
        self.assertEqual(app.pause_btn.text(), "&Pause monitoring")

        app._on_snooze_clicked()
        self.assertEqual(app.snooze_btn.text(), "End &Break")
        app._on_snooze_clicked()
        self.assertEqual(app.snooze_btn.text(), "&Break 5m")

    def test_nudge_shortcut_focus_and_escape_precedence(self):
        app, _ = self._make_app(
            task_keywords="python coding",
            grace_sec=0.0,
            tray_available=True,
            nudge_enabled=True,
        )
        sample = {
            "win_id": "0x10",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "pid": 77,
            "proc": "firefox",
            "cwd": None,
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.qt_app.processEvents()
        nudge = app._nudge
        self.assertIsNotNone(nudge)
        self.assertTrue(nudge.isVisible())

        self.assertTrue(app._accel_focus_nudge())
        self.qt_app.processEvents()
        self.assertEqual(nudge.focusWidget(), nudge._back_btn)
        self.assertTrue(
            nudge._back_btn.hasFocus()
            or QtWidgets.QApplication.focusWidget() is nudge._back_btn
        )

        # 1) Dirty goal edit wins over an active nudge card.
        app.task_entry.setText("rust cargo")
        self.qt_app.processEvents()
        self.assertTrue(app._goal_dirty)
        app._accel_escape()
        self.assertEqual(app.task_entry.text(), "python coding")
        self.assertFalse(app._goal_dirty)
        self.assertTrue(nudge.isVisible())

        # 2) Clean edit with active nudge: Escape dismisses the card.
        app._accel_escape()
        self.qt_app.processEvents()
        self.assertFalse(nudge.isVisible())
        self.assertTrue(app._nudge_episode.dismissed)
        self.assertTrue(app.win.isVisible())

        # 3) No nudge active: Escape hides to the tray.
        app._accel_escape()
        self.qt_app.processEvents()
        self.assertFalse(app.win.isVisible())


    def test_version_chip_help_menu_and_first_run_tour(self):
        settings_path = os.path.join(tempfile.mkdtemp(), "settings.json")
        self.addCleanup(lambda: os.path.isdir(os.path.dirname(settings_path)) and __import__("shutil").rmtree(os.path.dirname(settings_path), ignore_errors=True))
        app, _ = self._make_app(settings_path=settings_path)
        self.assertEqual(app.version_label.text(), "v0.5.2")
        self.assertTrue(
            app.version_label.textInteractionFlags()
            & QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.assertEqual(app.version_label.accessibleName(), "Focus Guard version")
        self.assertEqual(app.help_btn.text(), "&Help")
        actions = [a.text() for a in app.help_menu.actions()]
        self.assertEqual(
            actions,
            [
                "Tutorial…",
                "FAQ…",
                "Keyboard shortcuts…",
                "Changelog…",
                "Documentation",
                "About Focus Guard…",
            ],
        )
        self.assertEqual(app.hint_tour_btn.text(), "Take &the tour")
        self.assertEqual(app.show_tutorial_btn.text(), "Show tutorial")
        self.assertIn("under Help", app.help_hint_label.text())

    def test_docs_and_about_dialogs_content_and_actions(self):
        app, _ = self._make_app()
        with mock.patch.object(
            gui_win.QtGui.QDesktopServices, "openUrl", return_value=True
        ) as open_url:
            app.help_docs_btn.trigger()
        self.assertEqual(
            open_url.call_args.args[0].toString(), gui_win.help_content.DOCS_URL
        )

        captured = {}

        def fake_about_exec(dlg):
            captured["title"] = dlg.windowTitle()
            captured["labels"] = [lbl.text() for lbl in dlg.findChildren(QtWidgets.QLabel)]
            buttons = dlg.findChildren(QtWidgets.QPushButton)
            copy_btn = next(b for b in buttons if b.text() == "Copy diagnostics")
            with mock.patch.object(app, "_copy_text", return_value=True) as copy_m:
                copy_btn.click()
            captured["copy"] = copy_m.call_args[0][0]
            captured["feedback"] = app.feedback.text()
            open_btn = next(b for b in buttons if b.text() == "Open data folder")
            with mock.patch.object(
                gui_win.QtGui.QDesktopServices, "openUrl", return_value=True
            ) as folder_open:
                open_btn.click()
            captured["folder_url"] = folder_open.call_args.args[0].toString()
            return int(QtWidgets.QDialog.DialogCode.Rejected)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_about_exec):
            app._on_about()
        self.assertEqual(captured["title"], "About Focus Guard")
        joined = "\n".join(captured["labels"])
        self.assertIn("Version 0.5.2", joined)
        self.assertIn("Offline · no telemetry", joined)
        self.assertIn("MIT License", joined)
        self.assertIn("Focus Guard 0.5.2", captured["copy"])
        self.assertNotIn("python terminal", captured["copy"])
        self.assertIn("Copied diagnostics", captured["feedback"])
        self.assertTrue(captured["folder_url"].startswith("file:"))

    def test_changelog_faq_shortcuts_dialogs_render_content(self):
        app, _ = self._make_app()
        for title, callback, needles in (
            (
                "Changelog",
                app._on_show_changelog,
                ("Version 0.5.2", "Version 0.4.1", "Version 0.1.0"),
            ),
            (
                "FAQ — Focus Guard",
                app._on_show_faq,
                ("Why is Trust this app disabled?",),
            ),
            (
                "Keyboard shortcuts",
                app._on_show_shortcuts,
                ("Ctrl+P", "Ctrl+Shift+N", "F1"),
            ),
        ):
            captured = {}

            def fake_exec(dlg):
                captured["title"] = dlg.windowTitle()
                captured["text"] = "\n".join(
                    lbl.text() for lbl in dlg.findChildren(QtWidgets.QLabel)
                )
                return int(QtWidgets.QDialog.DialogCode.Rejected)

            with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_exec):
                callback()
            self.assertEqual(captured["title"], title)
            for needle in needles:
                self.assertIn(needle, captured["text"])

    def test_tutorial_navigation_and_persistence_never_autopens(self):
        settings_path = os.path.join(tempfile.mkdtemp(), "settings.json")
        self.addCleanup(lambda: os.path.isdir(os.path.dirname(settings_path)) and __import__("shutil").rmtree(os.path.dirname(settings_path), ignore_errors=True))
        app, _ = self._make_app(settings_path=settings_path)
        seen = {}

        def fake_exec(dlg):
            seen["title"] = dlg.windowTitle()
            labels = dlg.findChildren(QtWidgets.QLabel)
            buttons = dlg.findChildren(QtWidgets.QPushButton)
            next_btn = next(b for b in buttons if b.text() == "Next")
            back_btn = next(b for b in buttons if b.text() == "Back")
            skip_btn = next(b for b in buttons if b.text() == "Skip")
            seen["page1"] = [l.text() for l in labels]
            self.assertFalse(back_btn.isEnabled())
            next_btn.click()
            seen["page2"] = [l.text() for l in labels]
            self.assertTrue(back_btn.isEnabled())
            for _ in range(4):
                next_btn.click()
            seen["finish_label"] = next_btn.text()
            next_btn.click()
            seen["skip_enabled"] = skip_btn.isEnabled()
            return int(QtWidgets.QDialog.DialogCode.Accepted)

        with mock.patch.object(QtWidgets.QDialog, "exec", new=fake_exec):
            app._on_show_tutorial()
        self.assertEqual(seen["title"], "Tutorial — How Focus Guard works")
        self.assertTrue(any("Set your goal" in t for t in seen["page1"]))
        self.assertTrue(any("Read the status card" in t for t in seen["page2"]))
        self.assertEqual(seen["finish_label"], "Finish")
        with open(settings_path, encoding="utf-8") as fh:
            loaded = json.load(fh)
        self.assertEqual(
            loaded["tutorial_completed_version"],
            gui_win.help_content.TUTORIAL_VERSION,
        )
        self.assertEqual(app._tutorial_dialog, None)

    def test_d5_settings_headings_autostart_elapsed_and_log_empty_state(self):
        app, _ = self._make_app()
        self.assertEqual(app.alerts_heading.text(), "Alerts")
        self.assertEqual(app.startup_heading.text(), "Startup")
        self.assertEqual(app.tips_heading.text(), "Tips & Help")
        self.assertTrue(app.autostart_label.text().startswith("Autostart:"))
        self.assertEqual(app.elapsed_label.text(), "Monitored 0s")
        app._update_elapsed(100.0)
        app._update_elapsed(161.0)
        self.assertEqual(app.elapsed_label.text(), "Monitored 1m")
        self.assertFalse(app.log_empty_label.isHidden())
        app.items.append("item")
        app._update_log_empty_state()
        self.assertTrue(app.log_empty_label.isHidden())
        app.items.clear()
        app._update_log_empty_state()
        self.assertFalse(app.log_empty_label.isHidden())

    def test_quit_button_stops_cleanly(self):
        app, _ = self._make_app(tray_available=True)
        self.assertEqual(app.quit_btn.text(), "&Quit")
        self.assertEqual(
            app.quit_btn.toolTip(),
            "Stop monitoring and exit Focus Guard (Ctrl+Q)",
        )
        self.assertEqual(app.quit_btn.accessibleName(), "Quit Focus Guard")
        with mock.patch.object(QtWidgets.QApplication, "quit") as quit_mock:
            app.quit_btn.click()
        self.assertTrue(app._stopped)
        self.assertTrue(app._quitting)
        quit_mock.assert_called_once()

    def test_quit_guards_unsaved_goal_edit(self):
        app, _ = self._make_app(tray_available=True)
        app.task_entry.setText("rust cargo")
        self.qt_app.processEvents()
        self.assertTrue(app._goal_dirty)

        with mock.patch.object(
            app, "_confirm_discard_goal_edit", return_value=False
        ) as confirm, mock.patch.object(
            QtWidgets.QApplication, "quit"
        ) as quit_mock:
            app.quit_btn.click()
        confirm.assert_called_once()
        self.assertFalse(app._stopped)
        self.assertEqual(app.task_entry.text(), "rust cargo")
        self.assertEqual(
            app.feedback.text(),
            "Unsaved goal — press Set Goal to apply or Esc to revert",
        )
        quit_mock.assert_not_called()

        with mock.patch.object(
            app, "_confirm_discard_goal_edit", return_value=False
        ):
            self.assertFalse(app._request_quit())
        self.assertFalse(app._stopped)

        with mock.patch.object(
            app, "_confirm_discard_goal_edit", return_value=True
        ) as confirm, mock.patch.object(
            QtWidgets.QApplication, "quit"
        ) as quit_mock:
            app.quit_btn.click()
        confirm.assert_called_once()
        self.assertTrue(app._stopped)
        quit_mock.assert_called_once()

    def test_window_close_guards_unsaved_goal_when_not_hiding_to_tray(self):
        app, _ = self._make_app(tray_available=False)
        app.task_entry.setText("rust cargo")
        self.qt_app.processEvents()
        self.assertTrue(app._goal_dirty)

        with mock.patch.object(
            app, "_confirm_discard_goal_edit", return_value=False
        ), mock.patch.object(QtWidgets.QApplication, "quit") as quit_mock:
            app.win.close()
        self.assertFalse(app._stopped)
        self.assertEqual(app.task_entry.text(), "rust cargo")
        self.assertIn("Unsaved goal", app.feedback.text())
        quit_mock.assert_not_called()

        with mock.patch.object(
            app, "_confirm_discard_goal_edit", return_value=True
        ), mock.patch.object(QtWidgets.QApplication, "quit"):
            app.win.close()
        self.assertTrue(app._stopped)

    def test_clean_goal_quits_without_confirmation(self):
        app, _ = self._make_app(tray_available=True)
        with mock.patch.object(
            app, "_confirm_discard_goal_edit"
        ) as confirm, mock.patch.object(
            QtWidgets.QApplication, "quit"
        ) as quit_mock:
            app.quit_btn.click()
        confirm.assert_not_called()
        self.assertTrue(app._stopped)
        quit_mock.assert_called_once()

    def test_close_to_tray_setting_controls_window_close(self):
        settings_path = os.path.join(tempfile.mkdtemp(), "settings.json")
        app, _ = self._make_app(
            tray_available=True, settings_path=settings_path
        )
        self.addCleanup(
            lambda: os.path.isdir(os.path.dirname(settings_path))
            and __import__("shutil").rmtree(
                os.path.dirname(settings_path), ignore_errors=True
            )
        )
        chk = app.close_to_tray_chk
        self.assertEqual(chk.text(), "Clos&e window hides to tray")
        self.assertTrue(chk.isChecked())
        self.assertTrue(app._close_to_tray_enabled())
        app.win.close()
        self.assertFalse(app.win.isVisible())
        self.assertFalse(app._stopped)
        self.assertEqual(app.feedback.text(), "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.")

        chk.setChecked(False)
        self.assertFalse(app._close_to_tray_enabled())
        self.assertEqual(app.feedback.text(), "Window close quits Focus Guard")
        with open(settings_path, encoding="utf-8") as fh:
            self.assertFalse(json.load(fh)["close_to_tray"])
        with mock.patch.object(QtWidgets.QApplication, "quit"):
            app.win.close()
        self.assertTrue(app._stopped)

        # A saved close_to_tray=False starts with the option unchecked and quits on close.
        other, _ = self._make_app(
            tray_available=True,
            settings={"close_to_tray": False},
        )
        self.assertFalse(other.close_to_tray_chk.isChecked())
        self.assertFalse(other._close_to_tray_enabled())
        with mock.patch.object(QtWidgets.QApplication, "quit"):
            other.win.close()
        self.assertTrue(other._stopped)

    def test_feedback_severity_property_and_accessible_description(self):
        app, _ = self._make_app()
        app._set_feedback("Saved", gui_win.FEEDBACK_SUCCESS)
        self.assertEqual(app.feedback.text(), "Saved")
        self.assertEqual(app.feedback.property("fgFeedback"), "success")
        self.assertIn("Success", app.feedback.accessibleDescription())
        app._set_feedback("Could not save", gui_win.FEEDBACK_ERROR)
        self.assertEqual(app.feedback.property("fgFeedback"), "error")
        self.assertIn("Error", app.feedback.accessibleDescription())
        self.assertIsNotNone(app._feedback_timer)
        app._set_feedback("")
        self.assertEqual(app.feedback.text(), "")
        self.assertEqual(app.feedback.property("fgFeedback"), "")


if __name__ == "__main__":
    unittest.main()
