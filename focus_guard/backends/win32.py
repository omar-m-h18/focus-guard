"""Windows (Win32) platform backend for Focus Guard."""

import ctypes
import hashlib
import ntpath
import os
import re
from ctypes import wintypes

_URL_RE = re.compile(r"https?://\S+")

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_ACCESS_DENIED = 5
_ERROR_ALREADY_EXISTS = 183
_STILL_ACTIVE = 259

# Shell/overlay surfaces owned by Explorer and other Windows shell processes.
# They are never useful as "the app the user is working in", and treating them
# as an app makes Focus Guard report "explorer.exe" after launching from the
# Start menu, taskbar, desktop, Alt+Tab, or search.
_SHELL_WINDOW_CLASSES = frozenset(
    {
        "shell_traywnd",
        "shell_secondarytraywnd",
        "progman",
        "workerw",
        "multitaskingviewframe",
        "foregroundstaging",
        "xamlexplorerhostislandwindow",
        "taskswitcherwnd",
        "tasklistthumbnailwnd",
    }
)
_SHELL_PROCESSES = frozenset(
    {
        "startmenuexperiencehost.exe",
        "searchapp.exe",
        "searchui.exe",
        "searchhost.exe",
        "shellexperiencehost.exe",
        "textinputhost.exe",
    }
)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwTime", ctypes.c_uint32),
    ]


_ENUM_CHILD_PROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
)


def is_shell_window(cls=None, proc=None):
    """Return True for Windows shell/overlay surfaces that are not real apps."""
    cls_l = (cls or "").strip().lower()
    proc_l = (proc or "").strip().lower()
    if cls_l in _SHELL_WINDOW_CLASSES:
        return True
    if proc_l in _SHELL_PROCESSES:
        return True
    # Explorer hosts some Start/search surfaces as Windows.UI.Core windows.
    # Keep real File Explorer windows (CabinetWClass) detectable.
    return proc_l == "explorer.exe" and cls_l.startswith("windows.ui.core.")


def _configure_user32(user32):
    """Declare Win32 prototypes so 64-bit handles are not truncated."""
    try:
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [
            wintypes.HWND,
            wintypes.LPWSTR,
            ctypes.c_int,
        ]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetClassNameW.argtypes = [
            wintypes.HWND,
            wintypes.LPWSTR,
            ctypes.c_int,
        ]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
        user32.GetLastInputInfo.restype = wintypes.BOOL
        user32.EnumChildWindows.argtypes = [
            wintypes.HWND,
            _ENUM_CHILD_PROC,
            wintypes.LPARAM,
        ]
        user32.EnumChildWindows.restype = wintypes.BOOL
    except Exception:
        pass


def _configure_kernel32(kernel32):
    """Declare Win32 prototypes so 64-bit handles are not truncated."""
    try:
        kernel32.CreateMutexW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.GetTickCount.argtypes = []
        kernel32.GetTickCount.restype = wintypes.DWORD
    except Exception:
        pass


def _user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    _configure_user32(user32)
    return user32


def _kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _configure_kernel32(kernel32)
    return kernel32


def default_state_dir():
    """Return the default per-user state directory on Windows."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local"
    )
    return os.path.join(base, "focus-guard")


def acquire_lock(lock_path):
    """Acquire a named Win32 mutex derived from *lock_path*.

    Returns the mutex handle on success, or ``None`` if already held or on error.
    """
    try:
        kernel32 = _kernel32()
        digest = hashlib.sha256(
            os.path.abspath(lock_path).encode("utf-8")
        ).hexdigest()[:16]
        name = f"Local\\focus-guard-{digest}"
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            return None
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return None
        return handle
    except Exception:
        return None


def release_lock(lock_obj):
    """Close a Win32 mutex handle safely."""
    if not lock_obj:
        return
    try:
        kernel32 = _kernel32()
        kernel32.CloseHandle(lock_obj)
    except Exception:
        pass


def is_pid_alive(pid):
    """Return True if *pid* refers to a live Windows process."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False


def proc_info(pid):
    """Return (basename, None) for *pid* via QueryFullProcessImageNameW."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None, None
    try:
        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None, None
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            ok = kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)
            )
            if ok and buf.value:
                return ntpath.basename(buf.value) or None, None
            return None, None
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None, None


def _resolve_uwp_child_proc(user32, hwnd, host_pid):
    """Find the underlying UWP app (pid, proc) hosted by ApplicationFrameHost."""
    result = [None, None]

    def _callback(child_hwnd, _lparam):
        child_pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(child_hwnd, ctypes.byref(child_pid))
        cpid = int(child_pid.value)
        if cpid and cpid != host_pid:
            cproc, _ = proc_info(cpid)
            if cproc and cproc.lower() != "applicationframehost.exe":
                result[0] = cpid
                result[1] = cproc
                return 0
        return 1

    cb = _ENUM_CHILD_PROC(_callback)
    user32.EnumChildWindows(hwnd, cb, 0)
    return result[0], result[1]


def active_window():
    """Return (wid_hex, props) for the foreground window on Windows."""
    try:
        user32 = _user32()
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "0x0", {}
        wid_hex = hex(int(hwnd))

        length = user32.GetWindowTextLengthW(hwnd)
        title = None
        if length > 0:
            title_buf = ctypes.create_unicode_buffer(length + 1)
            copied = user32.GetWindowTextW(hwnd, title_buf, length + 1)
            if copied > 0:
                title = title_buf.value

        cls_buf = ctypes.create_unicode_buffer(256)
        cls_len = user32.GetClassNameW(hwnd, cls_buf, 256)
        cls = cls_buf.value[:cls_len] if cls_len > 0 else None

        # Taskbar/desktop/Alt+Tab surfaces must not become the "active app".
        if is_shell_window(cls, None):
            return "0x0", {}

        pid_val = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value) if pid_val.value else None

        proc, _ = proc_info(pid)
        if (proc or "").lower() == "applicationframehost.exe" and pid is not None:
            uwp_pid, uwp_proc = _resolve_uwp_child_proc(user32, hwnd, pid)
            if uwp_proc:
                pid, proc = uwp_pid, uwp_proc

        # Start/search/notification hosts are shell surfaces too.
        if is_shell_window(cls, proc):
            return "0x0", {}

        return wid_hex, {
            "title": title,
            "cls": cls,
            "pid": pid,
            "proc": proc,
        }
    except Exception:
        return None, {}


def has_active_window(sample):
    """Return True if *sample* has a non-zero active window id."""
    wid = (sample or {}).get("win_id")
    if not wid:
        return False
    if isinstance(wid, int) and not isinstance(wid, bool):
        return wid != 0
    try:
        return int(wid, 16) != 0
    except (ValueError, TypeError):
        return False


def register_restart():
    """Register this process for restart by the Windows Restart Manager."""
    try:
        kernel32 = _kernel32()
        fn = kernel32.RegisterApplicationRestart
        fn.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        fn.restype = ctypes.c_long
        return fn(None, 0) == 0
    except Exception:
        return False


def idle_ms():
    """Milliseconds since last user input on Windows, or None if unavailable."""
    try:
        user32 = _user32()
        kernel32 = _kernel32()
        lii = _LASTINPUTINFO(cbSize=8)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        tick = kernel32.GetTickCount()
        return int((tick - lii.dwTime) & 0xFFFFFFFF)
    except Exception:
        return None


def collect():
    """Collect one sample of signals on Windows. Never raises."""
    sample = {
        "win_id": None,
        "title": None,
        "cls": None,
        "pid": None,
        "proc": None,
        "cwd": None,
        "url": None,
        "idle_ms": None,
    }
    try:
        wid, props = active_window()
        sample["win_id"] = wid
        sample["title"] = props.get("title")
        sample["cls"] = props.get("cls")
        sample["pid"] = props.get("pid")
        sample["proc"] = props.get("proc")
        title = sample["title"] or ""
        m = _URL_RE.search(title)
        if m:
            sample["url"] = m.group(0)
        sample["idle_ms"] = idle_ms()
    except Exception:
        pass
    return sample


def bell():
    """Play the Windows exclamation sound; return True on success, False on error."""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        return True
    except Exception:
        return False


def notify(title, message, urgency="normal"):
    """Send a Windows toast notification; return True on success, False if unavailable."""
    return notify_actionable(title, message, urgency=urgency)


def notify_actionable(
    title,
    message,
    on_trust=None,
    on_snooze=None,
    urgency="normal",
    snooze_label="Snooze 5m",
):
    """Send a Windows toast notification with optional Trust/Snooze buttons."""
    try:
        from windows_toasts import InteractableWindowsToaster, Toast, ToastButton

        scenario = None
        if urgency == "critical":
            try:
                from windows_toasts import ToastScenario

                scenario = getattr(ToastScenario, "Important", None)
            except Exception:
                scenario = None
        toaster = InteractableWindowsToaster("focus-guard")
        if scenario is not None:
            try:
                toast = Toast(scenario=scenario)
            except TypeError:
                toast = Toast()
        else:
            toast = Toast()
        toast.text_fields = [title, message]
        actions = {}
        if callable(on_trust):
            toast.AddAction(ToastButton("Trust this app", arguments="trust"))
            actions["trust"] = on_trust
        if callable(on_snooze):
            toast.AddAction(ToastButton(snooze_label, arguments="snooze"))
            actions["snooze"] = on_snooze
        if actions:
            def _on_activated(event_args):
                arg = getattr(event_args, "arguments", None)
                cb = actions.get(arg)
                if callable(cb):
                    cb()

            toast.on_activated = _on_activated
        toaster.show_toast(toast)
        return True
    except Exception:
        return False
