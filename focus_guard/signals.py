"""Signal collection on Linux/X11.

Everything is read-only and local: X11 root property, per-window properties,
/proc entries, and an idle query via libXss. No network calls are made.

Signals per sample:
    win_id  - X11 window id of the active window (or None)
    title   - WM_NAME/_NET_WM_NAME of the active window
    cls     - WM_CLASS second field (e.g. "firefox")
    proc    - /proc/<pid>/comm of the active window's process
    cwd     - /proc/<pid>/cwd of the active window's process
    url     - first http(s) URL found in the title, else None
    idle_ms - milliseconds since last user input (libXss), or None
"""

import ctypes
import ctypes.util
import os
import re
import subprocess
import sys

from .backends import backend

_URL_RE = re.compile(r"https?://\S+")
_QUOTED_RE = re.compile(r'"((?:\\.|[^"\\])*)"')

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


def _run(cmd):
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=1.0, check=False
        ).stdout
        return out.strip()
    except Exception:
        sys.stderr.write(
            "focus-guard: signals._run failed for %s; returning empty signal\n"
            % (cmd,)
        )
        return ""


def active_window():
    """Return (win_id, props) where props maps property name -> raw value."""
    if sys.platform == "win32":
        return backend.active_window()
    out = _run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
    m = re.search(r"window id # (0x[0-9a-fA-F]+)", out)
    if not m:
        return None, {}
    wid = m.group(1)
    if int(wid, 16) == 0:
        return wid, {}
    detail = _run(
        ["xprop", "-id", wid, "WM_CLASS", "WM_NAME", "_NET_WM_PID", "_NET_WM_NAME"]
    )
    props = {}
    for line in detail.splitlines():
        if " = " in line:
            key, val = line.split(" = ", 1)
            props[key.split("(")[0].strip()] = val.strip()
    return wid, props


def has_active_window(sample):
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
    if sys.platform == "win32":
        return backend.proc_info(pid)
    if not pid:
        return None, None
    try:
        with open(f"/proc/{pid}/comm", "r") as f:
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
    if sys.platform == "win32":
        return backend.idle_ms()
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
    if sys.platform == "win32":
        return backend.collect()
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
