"""Linux/X11 platform backend for Focus Guard."""

import ctypes
import ctypes.util
import fcntl
import os
import re
import shutil
import subprocess
import sys
import threading

_URL_RE = re.compile(r"https?://\S+")
_QUOTED_RE = re.compile(r'"((?:\\.|[^"\\])*)"')

_BELL = "/usr/share/sounds/freedesktop/stereo/bell.oga"
_BELL_FALLBACK = "/usr/share/sounds/freedesktop/stereo/dialog-warning.oga"
_VALID_URGENCIES = ("low", "normal", "critical")
_AUDIO_PLAYERS = ("paplay", "pw-play")
_ACTIVE_NOTIFICATIONS = set()
_ACTIVE_NOTIFICATIONS_LOCK = threading.Lock()

_x11 = None
_xss = None
_root = None
_dpy = None


class _Info(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("til_or_since", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("eventMask", ctypes.c_ulong),
    ]


def default_state_dir():
    """Return the default per-user state directory on Linux."""
    return os.path.expanduser("~/.local/state/focus-guard")


def acquire_lock(lock_path):
    """Acquire an exclusive non-blocking file lock via fcntl.flock.

    Returns the open file object on success, or ``None`` if already locked or
    an ``OSError`` occurs.
    """
    parent = os.path.dirname(os.path.abspath(lock_path))
    f = None
    try:
        os.makedirs(parent, exist_ok=True)
        f = open(lock_path, "a+", encoding="utf-8")
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.seek(0)
        f.truncate()
        f.write(f"{os.getpid()}\n")
        f.flush()
        return f
    except OSError:
        if f is not None:
            try:
                f.close()
            except OSError:
                pass
        return None


def release_lock(lock_obj):
    """Release an fcntl file lock and close *lock_obj*, ignoring OSError."""
    if lock_obj is None:
        return
    try:
        fcntl.flock(lock_obj.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        lock_obj.close()
    except OSError:
        pass


def is_pid_alive(pid):
    """Return True if *pid* refers to a live OS process."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _init_x():
    """Open the X display and negotiate the XScreenSaver extension (once)."""
    global _x11, _xss, _root, _dpy
    if _x11 is not None:
        return True
    try:
        x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        xss = ctypes.CDLL(ctypes.util.find_library("Xss"))
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        xss.XScreenSaverQueryExtension.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        xss.XScreenSaverQueryExtension.restype = ctypes.c_int
        xss.XScreenSaverQueryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(_Info),
        ]
        xss.XScreenSaverQueryInfo.restype = ctypes.c_int
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return False
        root = x11.XDefaultRootWindow(dpy)
        ev = ctypes.c_int()
        err = ctypes.c_int()
        x11.XCloseDisplay.restype = ctypes.c_int
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        if not xss.XScreenSaverQueryExtension(dpy, ctypes.byref(ev), ctypes.byref(err)):
            x11.XCloseDisplay(dpy)
            return False
        _x11, _xss, _root, _dpy = x11, xss, root, dpy
        return True
    except Exception:
        return False


def _reset_x():
    """Close the X display (if open) and clear cached X11/Xss state."""
    global _x11, _xss, _root, _dpy
    if _dpy and _x11:
        try:
            _x11.XCloseDisplay(_dpy)
        except Exception:
            pass
    _x11 = _xss = _root = _dpy = None


def _run_signal_cmd(cmd):
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=1.0, check=False
        ).stdout
        return out.strip()
    except Exception:
        sys.stderr.write(
            "focus-guard: linux_x11._run_signal_cmd failed for %s; returning empty signal\n"
            % (cmd,)
        )
        return ""


def active_window():
    """Return (win_id, props) where props maps property name -> raw value."""
    out = _run_signal_cmd(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
    m = re.search(r"window id # (0x[0-9a-fA-F]+)", out)
    if not m:
        return None, {}
    wid = m.group(1)
    if int(wid, 16) == 0:
        return wid, {}
    detail = _run_signal_cmd(
        ["xprop", "-id", wid, "WM_CLASS", "WM_NAME", "_NET_WM_PID", "_NET_WM_NAME"]
    )
    props = {}
    for line in detail.splitlines():
        if " = " in line:
            key, val = line.split(" = ", 1)
            props[key.split("(")[0].strip()] = val.strip()
    return wid, props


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


def _unescape_quoted(value):
    return value.replace('\\"', '"').replace("\\\\", "\\")


def _quoted(value):
    m = _QUOTED_RE.search(value or "")
    if not m:
        return None
    return _unescape_quoted(m.group(1))


def proc_info(pid):
    """Return (comm, cwd) for a pid, or (None, None) when unreadable."""
    if not pid:
        return None, None
    try:
        with open(f"/proc/{pid}/comm", "r", encoding="utf-8") as f:
            comm = f.read().strip()
    except OSError:
        comm = None
    if comm is not None and len(comm) == 15:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw = f.read()
            argv0 = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
            base = os.path.basename(argv0).strip()
            if base and (base.startswith(comm) or len(base) > len(comm)):
                comm = base
        except OSError:
            pass
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = None
    return comm, cwd


def idle_ms():
    """Milliseconds since last user input, via libXss. None if unavailable."""
    if not _init_x():
        return None
    info = _Info()
    try:
        ok = _xss.XScreenSaverQueryInfo(_dpy, _root, ctypes.byref(info))
        if not ok:
            _reset_x()
            return None
        return int(info.idle)
    except Exception:
        _reset_x()
        return None


def collect():
    """Collect one sample of signals. Never raises."""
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
        sample["title"] = _quoted(props.get("_NET_WM_NAME")) or _quoted(props.get("WM_NAME"))
        wm_class = props.get("WM_CLASS")
        if wm_class:
            parts = [_unescape_quoted(p) for p in _QUOTED_RE.findall(wm_class)]
            sample["cls"] = parts[1] if len(parts) > 1 else (parts[0] if parts else None)
        pid = props.get("_NET_WM_PID")
        if pid and pid.isdigit():
            pid_int = int(pid)
            sample["pid"] = pid_int
            comm, cwd = proc_info(pid_int)
            sample["proc"] = comm
            sample["cwd"] = cwd
        title = sample["title"] or ""
        m = _URL_RE.search(title)
        if m:
            sample["url"] = m.group(0)
        sample["idle_ms"] = idle_ms()
    except Exception:
        pass
    return sample


def _run_notify_cmd(cmd):
    """Run a list-form command with a short timeout; return True on exit 0."""
    try:
        cp = subprocess.run(cmd, capture_output=True, timeout=2.0, check=False)
        return cp.returncode == 0
    except Exception:
        return False


def notify(title, message, urgency="normal"):
    """Send a desktop notification; return True on success."""
    if not shutil.which("notify-send"):
        return False
    level = urgency if urgency in _VALID_URGENCIES else "normal"
    return _run_notify_cmd(["notify-send", "-u", level, "--", title, message])


def _on_notification_closed(notif, *_args):
    """Release the strong reference to a closed Notify.Notification."""
    with _ACTIVE_NOTIFICATIONS_LOCK:
        _ACTIVE_NOTIFICATIONS.discard(notif)


def notify_actionable(title, message, on_trust=None, on_snooze=None, urgency="normal"):
    """Send a desktop notification with optional Trust/Snooze actions; fallback to notify()."""
    level = urgency if urgency in _VALID_URGENCIES else "normal"
    n = None
    try:
        import gi

        gi.require_version("Notify", "0.7")
        from gi.repository import Notify

        if not hasattr(Notify, "is_initted") or not Notify.is_initted():
            Notify.init("focus-guard")
        n = Notify.Notification.new(title, message, "appointment-soon")
        if hasattr(n, "set_urgency"):
            urgency_map = {
                "low": Notify.Urgency.LOW,
                "normal": Notify.Urgency.NORMAL,
                "critical": Notify.Urgency.CRITICAL,
            }
            n.set_urgency(urgency_map[level])
        if callable(on_trust):
            n.add_action("trust", "Trust this app", lambda _n, _a: on_trust())
        if callable(on_snooze):
            n.add_action("snooze", "Snooze 5m", lambda _n, _a: on_snooze())
        has_connect = hasattr(n, "connect")
        if has_connect:
            n.connect("closed", _on_notification_closed)
            with _ACTIVE_NOTIFICATIONS_LOCK:
                _ACTIVE_NOTIFICATIONS.add(n)
        if not n.show():
            if has_connect:
                with _ACTIVE_NOTIFICATIONS_LOCK:
                    _ACTIVE_NOTIFICATIONS.discard(n)
            return notify(title, message, urgency=level)
        return True
    except Exception:
        if n is not None:
            with _ACTIVE_NOTIFICATIONS_LOCK:
                _ACTIVE_NOTIFICATIONS.discard(n)
        return notify(title, message, urgency=level)


def bell():
    """Play the system bell with player/sound fallbacks; return True on success."""
    sound = next((path for path in (_BELL, _BELL_FALLBACK) if os.path.exists(path)), None)
    if sound is not None:
        for player in _AUDIO_PLAYERS:
            if shutil.which(player) and _run_notify_cmd([player, sound]):
                return True
    if shutil.which("canberra-gtk-play"):
        return _run_notify_cmd(["canberra-gtk-play", "-i", "bell"])
    return False
