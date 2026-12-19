"""Unit tests for focus_guard.backends.win32 (portable across Linux and Windows)."""

import os
import sys
import types
import unittest
from unittest import mock

from focus_guard.backends import win32


class TestDefaultStateDir(unittest.TestCase):
    def test_uses_localappdata_when_set(self):
        local_app_data = os.path.join("C:", "Users", "omar", "AppData", "Local")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": local_app_data}, clear=True):
            self.assertEqual(
                win32.default_state_dir(),
                os.path.join(local_app_data, "focus-guard"),
            )

    def test_falls_back_to_home_appdata_local(self):
        home_dir = os.path.join("/tmp", "fakehome")
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("focus_guard.backends.win32.os.path.expanduser", return_value=home_dir),
        ):
            self.assertEqual(
                win32.default_state_dir(),
                os.path.join(home_dir, "AppData", "Local", "focus-guard"),
            )


class TestLocks(unittest.TestCase):
    def test_acquire_lock_uses_per_path_mutex_name_and_releases(self):
        kernel32 = mock.MagicMock()
        kernel32.CreateMutexW.side_effect = [101, 102]

        with (
            mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True) as windll,
            mock.patch.object(win32.ctypes, "get_last_error", return_value=0, create=True),
        ):
            h1 = win32.acquire_lock("/tmp/state-a/focus-guard.lock")
            h2 = win32.acquire_lock("/tmp/state-b/focus-guard.lock")
            win32.release_lock(h1)
            win32.release_lock(None)

        self.assertEqual(h1, 101)
        self.assertEqual(h2, 102)
        windll.assert_any_call("kernel32", use_last_error=True)

        name1 = kernel32.CreateMutexW.call_args_list[0].args[2]
        name2 = kernel32.CreateMutexW.call_args_list[1].args[2]
        self.assertRegex(name1, r"^Local\\focus-guard-[0-9a-f]{16}$")
        self.assertRegex(name2, r"^Local\\focus-guard-[0-9a-f]{16}$")
        self.assertNotEqual(name1, name2)

        kernel32.CloseHandle.assert_called_once_with(101)

    def test_acquire_lock_already_exists_closes_handle_and_returns_none(self):
        kernel32 = mock.MagicMock()
        kernel32.CreateMutexW.return_value = 555

        with (
            mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True),
            mock.patch.object(win32.ctypes, "get_last_error", return_value=183, create=True),
        ):
            handle = win32.acquire_lock("/tmp/focus-guard.lock")

        self.assertIsNone(handle)
        kernel32.CloseHandle.assert_called_once_with(555)

    def test_acquire_lock_null_handle_or_error_returns_none(self):
        kernel32 = mock.MagicMock()
        kernel32.CreateMutexW.return_value = 0

        with mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True):
            self.assertIsNone(win32.acquire_lock("/tmp/focus-guard.lock"))
        kernel32.CloseHandle.assert_not_called()

        with mock.patch.object(win32.ctypes, "WinDLL", side_effect=OSError("no dll"), create=True):
            self.assertIsNone(win32.acquire_lock("/tmp/focus-guard.lock"))


class TestIsPidAlive(unittest.TestCase):
    def test_invalid_pids_return_false_without_winapi(self):
        with mock.patch.object(win32.ctypes, "WinDLL", create=True) as windll:
            for bad in (None, 0, -5, True, False, "123"):
                with self.subTest(pid=bad):
                    self.assertFalse(win32.is_pid_alive(bad))
        windll.assert_not_called()

    def test_still_active_259_returns_true(self):
        kernel32 = mock.MagicMock()
        kernel32.OpenProcess.return_value = 77

        def fake_exit_code(_handle, byref_code):
            byref_code._obj.value = 259
            return 1

        kernel32.GetExitCodeProcess.side_effect = fake_exit_code

        with mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True):
            self.assertTrue(win32.is_pid_alive(1234))

        kernel32.OpenProcess.assert_called_once_with(
            win32._PROCESS_QUERY_LIMITED_INFORMATION, False, 1234
        )
        kernel32.CloseHandle.assert_called_once_with(77)

    def test_dead_exit_code_and_failed_query_return_false(self):
        kernel32 = mock.MagicMock()
        kernel32.OpenProcess.return_value = 88

        def fake_exit_code_zero(_handle, byref_code):
            byref_code._obj.value = 0
            return 1

        kernel32.GetExitCodeProcess.side_effect = fake_exit_code_zero
        with mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True):
            self.assertFalse(win32.is_pid_alive(1234))
        kernel32.CloseHandle.assert_called_once_with(88)

        kernel32.reset_mock()
        kernel32.OpenProcess.return_value = 89
        kernel32.GetExitCodeProcess.side_effect = None
        kernel32.GetExitCodeProcess.return_value = 0
        with mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True):
            self.assertFalse(win32.is_pid_alive(1234))
        kernel32.CloseHandle.assert_called_once_with(89)

    def test_open_process_access_denied_5_returns_true_other_error_false(self):
        kernel32 = mock.MagicMock()
        kernel32.OpenProcess.return_value = 0

        with (
            mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True),
            mock.patch.object(win32.ctypes, "get_last_error", return_value=5, create=True),
        ):
            self.assertTrue(win32.is_pid_alive(4321))

        with (
            mock.patch.object(win32.ctypes, "WinDLL", return_value=kernel32, create=True),
            mock.patch.object(win32.ctypes, "get_last_error", return_value=87, create=True),
        ):
            self.assertFalse(win32.is_pid_alive(4321))


class TestIdleMs(unittest.TestCase):
    def _mock_dlls(self, dw_time, tick_count, ok=1):
        user32 = mock.MagicMock()
        kernel32 = mock.MagicMock()

        def fake_last_input(byref_lii):
            byref_lii._obj.dwTime = dw_time
            return ok

        user32.GetLastInputInfo.side_effect = fake_last_input
        kernel32.GetTickCount.return_value = tick_count

        def fake_windll(name, use_last_error=False):
            return user32 if name == "user32" else kernel32

        return fake_windll

    def test_idle_ms_normal_and_32bit_wraparound(self):
        with mock.patch.object(
            win32.ctypes, "WinDLL", side_effect=self._mock_dlls(1000, 2500), create=True
        ):
            self.assertEqual(win32.idle_ms(), 1500)

        with mock.patch.object(
            win32.ctypes,
            "WinDLL",
            side_effect=self._mock_dlls(0xFFFFFFF0, 0x00000010),
            create=True,
        ):
            self.assertEqual(win32.idle_ms(), 32)

    def test_idle_ms_failure_returns_none(self):
        with mock.patch.object(
            win32.ctypes, "WinDLL", side_effect=self._mock_dlls(0, 0, ok=0), create=True
        ):
            self.assertIsNone(win32.idle_ms())

        with mock.patch.object(win32.ctypes, "WinDLL", side_effect=OSError("fail"), create=True):
            self.assertIsNone(win32.idle_ms())


class TestNotificationsAndBell(unittest.TestCase):
    def test_bell_success_and_missing_winsound_fallback(self):
        fake_winsound = types.SimpleNamespace(
            MB_ICONEXCLAMATION=0x30,
            MessageBeep=mock.MagicMock(),
        )
        with mock.patch.dict(sys.modules, {"winsound": fake_winsound}):
            self.assertTrue(win32.bell())
        fake_winsound.MessageBeep.assert_called_once_with(0x30)

        with mock.patch.dict(sys.modules, {"winsound": None}):
            self.assertFalse(win32.bell())

        bad_winsound = types.SimpleNamespace(
            MB_ICONEXCLAMATION=0x30,
            MessageBeep=mock.MagicMock(side_effect=RuntimeError("audio error")),
        )
        with mock.patch.dict(sys.modules, {"winsound": bad_winsound}):
            self.assertFalse(win32.bell())

    def test_notify_actionable_fallback_when_windows_toasts_absent(self):
        with mock.patch.dict(sys.modules, {"windows_toasts": None}):
            self.assertFalse(win32.notify_actionable("Focus Guard", "Stay focused"))
            self.assertFalse(win32.notify("Focus Guard", "Stay focused"))

    def test_notify_actionable_with_mocked_windows_toasts(self):
        shown_toasts = []

        class FakeToastButton:
            def __init__(self, content, arguments=None):
                self.content = content
                self.arguments = arguments

        class FakeToast:
            def __init__(self):
                self.text_fields = []
                self.actions = []
                self.on_activated = None

            def AddAction(self, button):
                self.actions.append(button)

        class FakeToaster:
            def __init__(self, app_id):
                self.app_id = app_id

            def show_toast(self, toast):
                shown_toasts.append((self.app_id, toast))

        fake_mod = types.SimpleNamespace(
            InteractableWindowsToaster=FakeToaster,
            Toast=FakeToast,
            ToastButton=FakeToastButton,
        )
        trusted = mock.MagicMock()
        snoozed = mock.MagicMock()

        with mock.patch.dict(sys.modules, {"windows_toasts": fake_mod}):
            ok = win32.notify_actionable(
                "Focus Guard",
                "Off task on YouTube",
                on_trust=trusted,
                on_snooze=snoozed,
                urgency="critical",
            )

        self.assertTrue(ok)
        self.assertEqual(len(shown_toasts), 1)
        app_id, toast = shown_toasts[0]
        self.assertEqual(app_id, "focus-guard")
        self.assertEqual(toast.text_fields, ["Focus Guard", "Off task on YouTube"])
        self.assertEqual([a.arguments for a in toast.actions], ["trust", "snooze"])

        toast.on_activated(types.SimpleNamespace(arguments="trust"))
        toast.on_activated(types.SimpleNamespace(arguments="snooze"))
        trusted.assert_called_once_with()
        snoozed.assert_called_once_with()

    def test_notify_actionable_uses_important_scenario_and_custom_snooze_label(self):
        shown_toasts = []

        class FakeToastButton:
            def __init__(self, content, arguments=None):
                self.content = content
                self.arguments = arguments

        class FakeToast:
            def __init__(self, scenario=None):
                self.scenario = scenario
                self.text_fields = []
                self.actions = []

            def AddAction(self, button):
                self.actions.append(button)

        class FakeToaster:
            def __init__(self, app_id):
                self.app_id = app_id

            def show_toast(self, toast):
                shown_toasts.append(toast)

        fake_mod = types.SimpleNamespace(
            InteractableWindowsToaster=FakeToaster,
            Toast=FakeToast,
            ToastButton=FakeToastButton,
            ToastScenario=types.SimpleNamespace(Important="important"),
        )
        with mock.patch.dict(sys.modules, {"windows_toasts": fake_mod}):
            ok = win32.notify_actionable(
                "Focus Guard — Still off task",
                "Still off task",
                on_snooze=lambda: None,
                urgency="critical",
                snooze_label="Snooze 15m",
            )
            ok_normal = win32.notify_actionable(
                "Focus Guard — You've drifted",
                "Off task",
                on_snooze=lambda: None,
                urgency="normal",
                snooze_label="Snooze 2m",
            )

        self.assertTrue(ok)
        self.assertTrue(ok_normal)
        critical_toast, normal_toast = shown_toasts
        self.assertEqual(critical_toast.scenario, "important")
        self.assertIsNone(normal_toast.scenario)
        self.assertEqual(critical_toast.actions[0].content, "Snooze 15m")
        self.assertEqual(normal_toast.actions[0].content, "Snooze 2m")


class TestRestartRegistration(unittest.TestCase):
    def test_register_restart_success_and_failure(self):
        kernel32 = mock.MagicMock()
        kernel32.RegisterApplicationRestart.return_value = 0
        with mock.patch.object(
            win32.ctypes, "WinDLL", return_value=kernel32, create=True
        ):
            self.assertTrue(win32.register_restart())
        fn = kernel32.RegisterApplicationRestart
        self.assertEqual(fn.call_args.args, (None, 0))
        self.assertEqual(fn.argtypes, [win32.ctypes.c_wchar_p, win32.ctypes.c_uint32])

        kernel32.RegisterApplicationRestart.return_value = -1
        with mock.patch.object(
            win32.ctypes, "WinDLL", return_value=kernel32, create=True
        ):
            self.assertFalse(win32.register_restart())

        with mock.patch.object(
            win32.ctypes, "WinDLL", side_effect=OSError("fail"), create=True
        ):
            self.assertFalse(win32.register_restart())


class TestCollectAndWindowHelpers(unittest.TestCase):
    def test_has_active_window_handles_hex_int_and_empty(self):
        self.assertFalse(win32.has_active_window(None))
        self.assertFalse(win32.has_active_window({"win_id": "0x0"}))
        self.assertFalse(win32.has_active_window({"win_id": 0}))
        self.assertFalse(win32.has_active_window({"win_id": True}))
        self.assertTrue(win32.has_active_window({"win_id": "0x1234"}))
        self.assertTrue(win32.has_active_window({"win_id": 42}))

    def test_collect_extracts_url_and_handles_errors(self):
        with (
            mock.patch(
                "focus_guard.backends.win32.active_window",
                return_value=(
                    "0x1a",
                    {"title": "Docs https://docs.python.org/3/", "cls": "Chrome_WidgetWin_1", "pid": 42, "proc": "msedge.exe"},
                ),
            ),
            mock.patch("focus_guard.backends.win32.idle_ms", return_value=250),
        ):
            sample = win32.collect()

        self.assertEqual(sample["win_id"], "0x1a")
        self.assertEqual(sample["proc"], "msedge.exe")
        self.assertEqual(sample["url"], "https://docs.python.org/3/")
        self.assertEqual(sample["idle_ms"], 250)

        with mock.patch("focus_guard.backends.win32.active_window", side_effect=RuntimeError("boom")):
            err_sample = win32.collect()
        self.assertIsNone(err_sample["win_id"])


class TestActiveWindowShellFiltering(unittest.TestCase):
    def _run_active_window(
        self,
        *,
        hwnd=0x1234,
        title="Google Keep - Google Chrome",
        cls="Chrome_WidgetWin_1",
        pid=4321,
        proc_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        enum_children=None,
    ):
        user32 = mock.MagicMock()
        kernel32 = mock.MagicMock()
        user32.GetForegroundWindow.return_value = hwnd
        user32.GetWindowTextLengthW.return_value = len(title)

        def get_text(_hwnd, buf, _size):
            buf.value = title
            return len(title)

        def get_class(_hwnd, buf, _size):
            buf.value = cls
            return len(cls)

        def get_pid(window, pid_ref):
            pid_ref._obj.value = pid
            return 1

        user32.GetWindowTextW.side_effect = get_text
        user32.GetClassNameW.side_effect = get_class
        user32.GetWindowThreadProcessId.side_effect = get_pid
        if enum_children is not None:
            user32.EnumChildWindows.side_effect = enum_children

        kernel32.OpenProcess.return_value = 99

        def query(_handle, _flags, buf, _size):
            buf.value = proc_path
            return 1

        kernel32.QueryFullProcessImageNameW.side_effect = query

        def fake_windll(name, **_kwargs):
            return user32 if name == "user32" else kernel32

        with mock.patch.object(
            win32.ctypes, "WinDLL", side_effect=fake_windll, create=True
        ):
            result = win32.active_window()
        return result, user32, kernel32

    def test_shell_classes_are_rejected_before_process_lookup(self):
        for cls in (
            "Shell_TrayWnd",
            "Shell_SecondaryTrayWnd",
            "Progman",
            "WorkerW",
            "MultitaskingViewFrame",
            "ForegroundStaging",
            "XamlExplorerHostIslandWindow",
            "TaskSwitcherWnd",
        ):
            with self.subTest(cls=cls):
                (wid, props), _user32, kernel32 = self._run_active_window(
                    cls=cls, proc_path=r"C:\Windows\explorer.exe"
                )
                self.assertEqual(wid, "0x0")
                self.assertEqual(props, {})
                kernel32.OpenProcess.assert_not_called()

    def test_shell_processes_are_rejected_after_process_lookup(self):
        for proc_path in (
            r"C:\Windows\SystemApps\MicrosoftWindows.Client.CBS_cw5n1h2txyewy\SearchHost.exe",
            r"C:\Windows\SystemApps\ShellExperienceHost_cw5n1h2txyewy\ShellExperienceHost.exe",
            r"C:\Windows\SystemApps\Microsoft.Windows.StartMenuExperienceHost_cw5n1h2txyewy\StartMenuExperienceHost.exe",
            r"C:\Windows\SystemApps\MicrosoftWindows.Client.CBS_cw5n1h2txyewy\TextInputHost.exe",
        ):
            with self.subTest(proc_path=proc_path):
                (wid, props), _user32, kernel32 = self._run_active_window(
                    cls="Windows.UI.Core.CoreWindow", proc_path=proc_path
                )
                self.assertEqual(wid, "0x0")
                self.assertEqual(props, {})
                kernel32.OpenProcess.assert_called_once()

    def test_real_app_and_file_explorer_are_kept(self):
        (wid, props), _user32, _kernel32 = self._run_active_window()
        self.assertEqual(wid, "0x1234")
        self.assertEqual(props["proc"], "chrome.exe")
        self.assertEqual(props["cls"], "Chrome_WidgetWin_1")

        (wid, props), _user32, _kernel32 = self._run_active_window(
            cls="CabinetWClass",
            proc_path=r"C:\Windows\explorer.exe",
            title="Downloads",
        )
        self.assertEqual(wid, "0x1234")
        self.assertEqual(props["proc"], "explorer.exe")
        self.assertEqual(props["cls"], "CabinetWClass")

    def test_uwp_child_process_still_resolves(self):
        host_pid = 500
        child_pid = 777

        def get_pid(window, pid_ref):
            pid_ref._obj.value = child_pid if window == 0x5555 else host_pid
            return 1

        def enum_children(_hwnd, callback, lparam):
            callback(0x5555, lparam)
            return 1

        user32 = mock.MagicMock()
        kernel32 = mock.MagicMock()
        user32.GetForegroundWindow.return_value = 0x1234
        user32.GetWindowTextLengthW.return_value = len("Calculator")
        user32.GetWindowTextW.side_effect = lambda _h, buf, _n: (
            setattr(buf, "value", "Calculator") or 10
        )
        user32.GetClassNameW.side_effect = lambda _h, buf, _n: (
            setattr(buf, "value", "ApplicationFrameWindow") or 21
        )
        user32.GetWindowThreadProcessId.side_effect = get_pid
        user32.EnumChildWindows.side_effect = enum_children
        kernel32.OpenProcess.side_effect = lambda _access, _inherit, pid: 1000 + pid

        def query(handle, _flags, buf, _size):
            if handle == 1000 + child_pid:
                buf.value = r"C:\Program Files\WindowsApps\Calculator.exe"
            else:
                buf.value = r"C:\Windows\System32\ApplicationFrameHost.exe"
            return 1

        kernel32.QueryFullProcessImageNameW.side_effect = query

        def fake_windll(name, **_kwargs):
            return user32 if name == "user32" else kernel32

        with mock.patch.object(
            win32.ctypes, "WinDLL", side_effect=fake_windll, create=True
        ):
            wid, props = win32.active_window()

        self.assertEqual(wid, "0x1234")
        self.assertEqual(props["pid"], child_pid)
        self.assertEqual(props["proc"], "Calculator.exe")


if __name__ == "__main__":
    unittest.main()
