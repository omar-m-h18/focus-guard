"""Unit tests for focus_guard.signals."""

import sys
import unittest
from unittest.mock import MagicMock, mock_open, patch

from focus_guard import signals


class TestHasActiveWindow(unittest.TestCase):
    def test_none_zero_and_valid(self):
        self.assertFalse(signals.has_active_window(None))
        self.assertFalse(signals.has_active_window({}))
        self.assertFalse(signals.has_active_window({"win_id": None}))
        self.assertFalse(signals.has_active_window({"win_id": "0x0"}))
        self.assertFalse(signals.has_active_window({"win_id": "0x00000000"}))
        self.assertFalse(signals.has_active_window({"win_id": "not-hex"}))
        self.assertTrue(signals.has_active_window({"win_id": "0x123"}))
        self.assertFalse(signals.has_active_window({"win_id": 0}))
        self.assertFalse(signals.has_active_window({"win_id": False}))
        self.assertFalse(signals.has_active_window({"win_id": True}))
        self.assertTrue(signals.has_active_window({"win_id": 0x123}))
        self.assertTrue(signals.has_active_window({"win_id": 1}))


class TestQuoted(unittest.TestCase):
    def test_quoted_extraction(self):
        self.assertEqual(signals._quoted('"Firefox"'), "Firefox")
        self.assertEqual(signals._quoted('"first", "second"'), "first")
        self.assertEqual(signals._quoted('""'), "")
        self.assertEqual(signals._quoted(r'"Foo \"Bar\" Baz"'), 'Foo "Bar" Baz')
        self.assertEqual(signals._quoted(r'"C:\\path\\file"'), r"C:\path\file")
        self.assertIsNone(signals._quoted("unquoted"))
        self.assertIsNone(signals._quoted(""))
        self.assertIsNone(signals._quoted(None))


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestProcInfo(unittest.TestCase):
    def test_empty_or_none_pid(self):
        self.assertEqual(signals.proc_info(None), (None, None))
        self.assertEqual(signals.proc_info(0), (None, None))

    def test_success(self):
        m_open = mock_open(read_data="python3\n")
        with patch("builtins.open", m_open), \
             patch("focus_guard.signals.os.readlink", return_value="/home/omar/project") as m_link:
            comm, cwd = signals.proc_info(4242)

        self.assertEqual(comm, "python3")
        self.assertEqual(cwd, "/home/omar/project")
        m_open.assert_called_once_with("/proc/4242/comm", "r")
        m_link.assert_called_once_with("/proc/4242/cwd")

    def test_os_errors_return_none_fields(self):
        with patch("builtins.open", side_effect=OSError("no proc")), \
             patch("focus_guard.signals.os.readlink", side_effect=OSError("no cwd")):
            self.assertEqual(signals.proc_info(9999), (None, None))

        m_open = mock_open(read_data="bash\n")
        with patch("builtins.open", m_open), \
             patch("focus_guard.signals.os.readlink", side_effect=PermissionError("denied")):
            self.assertEqual(signals.proc_info(1111), ("bash", None))

    def test_cmdline_recovers_truncated_comm(self):
        def fake_open(path, mode="r"):
            if path == "/proc/3333/comm":
                return mock_open(read_data="gnome-terminal-\n")()
            if path == "/proc/3333/cmdline":
                return mock_open(read_data=b"/usr/libexec/gnome-terminal-server\x00--app-id\x00")()
            raise FileNotFoundError(path)

        with patch("builtins.open", side_effect=fake_open), \
             patch("focus_guard.signals.os.readlink", return_value="/home/omar"):
            comm, cwd = signals.proc_info(3333)

        self.assertEqual(comm, "gnome-terminal-server")
        self.assertEqual(cwd, "/home/omar")

    def test_cmdline_unreadable_or_empty_falls_back_to_comm(self):
        def fake_open_unreadable(path, mode="r"):
            if path == "/proc/4444/comm":
                return mock_open(read_data="gnome-terminal-\n")()
            if path == "/proc/4444/cmdline":
                raise OSError("unreadable")
            raise FileNotFoundError(path)

        with patch("builtins.open", side_effect=fake_open_unreadable), \
             patch("focus_guard.signals.os.readlink", return_value="/home/omar"):
            self.assertEqual(signals.proc_info(4444), ("gnome-terminal-", "/home/omar"))

        def fake_open_empty(path, mode="r"):
            if path == "/proc/5555/comm":
                return mock_open(read_data="gnome-terminal-\n")()
            if path == "/proc/5555/cmdline":
                return mock_open(read_data=b"")()
            raise FileNotFoundError(path)

        with patch("builtins.open", side_effect=fake_open_empty), \
             patch("focus_guard.signals.os.readlink", return_value="/home/omar"):
            self.assertEqual(signals.proc_info(5555), ("gnome-terminal-", "/home/omar"))


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestActiveWindow(unittest.TestCase):
    def test_no_window_id_in_output(self):
        with patch("focus_guard.signals._run", return_value="") as m_run:
            wid, props = signals.active_window()
        self.assertIsNone(wid)
        self.assertEqual(props, {})
        m_run.assert_called_once_with(["xprop", "-root", "_NET_ACTIVE_WINDOW"])

    def test_zero_window_id_short_circuits(self):
        for zero_wid in ("0x0", "0x00"):
            root_out = f"_NET_ACTIVE_WINDOW(WINDOW): window id # {zero_wid}"
            with patch("focus_guard.signals._run", return_value=root_out) as m_run:
                wid, props = signals.active_window()
            self.assertEqual(wid, zero_wid)
            self.assertEqual(props, {})
            m_run.assert_called_once_with(["xprop", "-root", "_NET_ACTIVE_WINDOW"])

    def test_parses_window_id_and_properties(self):
        root_out = "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x2a00003"
        detail_out = (
            'WM_CLASS(STRING) = "Navigator", "firefox"\n'
            'WM_NAME(STRING) = "Fallback Title"\n'
            '_NET_WM_PID(CARDINAL) = 5678\n'
            '_NET_WM_NAME(UTF8_STRING) = "Docs - https://example.com"\n'
        )
        with patch("focus_guard.signals._run", side_effect=[root_out, detail_out]) as m_run:
            wid, props = signals.active_window()

        self.assertEqual(wid, "0x2a00003")
        self.assertEqual(props["WM_CLASS"], '"Navigator", "firefox"')
        self.assertEqual(props["WM_NAME"], '"Fallback Title"')
        self.assertEqual(props["_NET_WM_PID"], "5678")
        self.assertEqual(props["_NET_WM_NAME"], '"Docs - https://example.com"')
        self.assertEqual(m_run.call_count, 2)


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestIdleMs(unittest.TestCase):
    def test_init_x_failure_returns_none(self):
        with patch("focus_guard.signals._init_x", return_value=False):
            self.assertIsNone(signals.idle_ms())

    def test_query_info_success_and_failures(self):
        mock_xss = MagicMock()
        mock_info = MagicMock(idle=4321)

        def set_ok(dpy, root, info):
            return 1

        mock_xss.XScreenSaverQueryInfo.side_effect = set_ok

        with patch("focus_guard.signals._init_x", return_value=True), \
             patch("focus_guard.signals._xss", mock_xss), \
             patch("focus_guard.signals._Info", return_value=mock_info), \
             patch("focus_guard.signals.ctypes.byref", side_effect=lambda x: x):
            self.assertEqual(signals.idle_ms(), 4321)

            mock_xss.XScreenSaverQueryInfo.side_effect = lambda d, r, i: 0
            self.assertIsNone(signals.idle_ms())

            mock_xss.XScreenSaverQueryInfo.side_effect = RuntimeError("x11 error")
            self.assertIsNone(signals.idle_ms())

    def test_query_info_zero_resets_x_and_allows_recovery(self):
        mock_x11 = MagicMock()
        mock_xss = MagicMock()
        mock_xss.XScreenSaverQueryInfo.return_value = 0
        new_xss = MagicMock()
        new_xss.XScreenSaverQueryInfo.return_value = 1

        def reinit():
            if signals._x11 is not None:
                return True
            signals._x11 = MagicMock()
            signals._xss = new_xss
            signals._root = 99
            signals._dpy = 88
            return True

        with patch("focus_guard.signals._x11", mock_x11), \
             patch("focus_guard.signals._xss", mock_xss), \
             patch("focus_guard.signals._root", 1), \
             patch("focus_guard.signals._dpy", 2), \
             patch("focus_guard.signals._init_x", side_effect=reinit) as m_init, \
             patch("focus_guard.signals._Info", return_value=MagicMock(idle=789)), \
             patch("focus_guard.signals.ctypes.byref", side_effect=lambda x: x):
            self.assertIsNone(signals.idle_ms())
            mock_x11.XCloseDisplay.assert_called_once_with(2)
            self.assertIsNone(signals._x11)
            self.assertIsNone(signals._xss)
            self.assertIsNone(signals._root)
            self.assertIsNone(signals._dpy)

            self.assertEqual(signals.idle_ms(), 789)
            self.assertEqual(m_init.call_count, 2)
            new_xss.XScreenSaverQueryInfo.assert_called_once()

    def test_query_info_exception_resets_x_even_if_close_fails(self):
        mock_x11 = MagicMock()
        mock_x11.XCloseDisplay.side_effect = RuntimeError("disconnect")
        mock_xss = MagicMock()
        mock_xss.XScreenSaverQueryInfo.side_effect = RuntimeError("x11 error")

        with patch("focus_guard.signals._x11", mock_x11), \
             patch("focus_guard.signals._xss", mock_xss), \
             patch("focus_guard.signals._root", 1), \
             patch("focus_guard.signals._dpy", 2), \
             patch("focus_guard.signals._init_x", return_value=True), \
             patch("focus_guard.signals._Info", return_value=MagicMock()), \
             patch("focus_guard.signals.ctypes.byref", side_effect=lambda x: x):
            self.assertIsNone(signals.idle_ms())
            mock_x11.XCloseDisplay.assert_called_once_with(2)
            self.assertIsNone(signals._x11)
            self.assertIsNone(signals._xss)
            self.assertIsNone(signals._root)
            self.assertIsNone(signals._dpy)


@unittest.skipIf(sys.platform == "win32", "Linux/X11-only")
class TestCollect(unittest.TestCase):
    def test_collect_extracts_url_wm_class_and_proc_info(self):
        props = {
            "_NET_WM_NAME": '"Issue #1 - https://example.org/issues/1 - Browser"',
            "WM_NAME": '"Ignored"',
            "WM_CLASS": '"Navigator", "firefox"',
            "_NET_WM_PID": "321",
        }
        with patch("focus_guard.signals.active_window", return_value=("0xabc", props)), \
             patch("focus_guard.signals.proc_info", return_value=("firefox", "/home/omar")) as m_proc, \
             patch("focus_guard.signals.idle_ms", return_value=150):
            sample = signals.collect()

        m_proc.assert_called_once_with(321)
        self.assertIs(type(sample["pid"]), int)
        self.assertEqual(sample, {
            "win_id": "0xabc",
            "title": "Issue #1 - https://example.org/issues/1 - Browser",
            "cls": "firefox",
            "pid": 321,
            "proc": "firefox",
            "cwd": "/home/omar",
            "url": "https://example.org/issues/1",
            "idle_ms": 150,
        })

    def test_collect_single_wm_class_and_wm_name_fallback(self):
        props = {
            "WM_NAME": '"Terminal"',
            "WM_CLASS": '"Alacritty"',
            "_NET_WM_PID": "not_a_pid",
        }
        with patch("focus_guard.signals.active_window", return_value=("0x1", props)), \
             patch("focus_guard.signals.proc_info") as m_proc, \
             patch("focus_guard.signals.idle_ms", return_value=None):
            sample = signals.collect()

        m_proc.assert_not_called()
        self.assertEqual(sample["title"], "Terminal")
        self.assertEqual(sample["cls"], "Alacritty")
        self.assertIsNone(sample["pid"])
        self.assertIsNone(sample["proc"])
        self.assertIsNone(sample["url"])

    def test_collect_never_propagates_exceptions(self):
        with patch("focus_guard.signals.active_window", side_effect=RuntimeError("boom")):
            sample = signals.collect()
        self.assertEqual(sample, {
            "win_id": None,
            "title": None,
            "cls": None,
            "pid": None,
            "proc": None,
            "cwd": None,
            "url": None,
            "idle_ms": None,
        })

        with patch("focus_guard.signals.active_window", return_value=("0x1", {"_NET_WM_PID": "10"})), \
             patch("focus_guard.signals.proc_info", side_effect=OSError("proc failed")), \
             patch("focus_guard.signals.idle_ms", return_value=50):
            sample2 = signals.collect()
        self.assertEqual(sample2["win_id"], "0x1")
        self.assertEqual(sample2["pid"], 10)
        self.assertIsNone(sample2["proc"])

    def test_collect_unescapes_wm_class_quotes_and_backslashes(self):
        props = {
            "WM_CLASS": r'"Inst", "My \"App\" \\ Class"',
        }
        with patch("focus_guard.signals.active_window", return_value=("0x1", props)), \
             patch("focus_guard.signals.idle_ms", return_value=None):
            sample = signals.collect()

        self.assertEqual(sample["cls"], 'My "App" \\ Class')


if __name__ == "__main__":
    unittest.main()
