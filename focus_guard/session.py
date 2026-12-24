"""Shared UI-agnostic session constants and formatting helpers for focus-guard."""

import math

DEFAULT_TASK = "focus guard python terminal"
DEFAULT_GRACE_SEC = 30.0
RELEASES_URL = "https://github.com/omar-m-h18/focus-guard/releases/latest"
WINDOWS_INSTALLER_URL = (
    "https://github.com/omar-m-h18/focus-guard/releases/latest/download/"
    "FocusGuard-Setup.exe"
)
LINUX_DEB_URL = (
    "https://github.com/omar-m-h18/focus-guard/releases/latest/download/"
    "focus-guard_amd64.deb"
)
GRACE_CHOICES = (15, 30, 45, 60)
SNOOZE_CHOICES = (120, 300, 900)
SNOOZE_SEC = 300
MAX_ITEMS = 150
GOAL_PRESETS = (
    ("Coding", "python code terminal"),
    ("Writing", "writing docs notes"),
    ("Studying", "studying reading research"),
    ("Terminal", "terminal shell cli"),
)
FIRST_RUN_HINT_TITLE = "Three things to know"
FIRST_RUN_HINT_LINES = (
    "Type what you're working on, or pick a preset below — you can change it anytime.",
    "Closing this window keeps Focus Guard running in the system tray. Use Quit (or Ctrl+Q) to stop it.",
    "When it says you drifted, the 'Why?' line explains exactly what matched.",
)
FIRST_RUN_HINT_DISMISS = "Got it"


def normalize_grace_sec(value, default=DEFAULT_GRACE_SEC):
    """Return *value* as a finite non-negative float, else *default*."""
    try:
        sec = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(sec) or sec < 0.0:
        return float(default)
    return sec


def format_duration(sec):
    """Format a duration in seconds as ``Xs`` or ``Xm``."""
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec}s"
    return f"{sec // 60}m"


def format_session_text(focused_sec, off_sec, alert_count):
    """Format the live session summary line."""
    focused_str = format_duration(focused_sec)
    off_str = format_duration(off_sec)
    alert_word = "alert" if alert_count == 1 else "alerts"
    return (
        f"Session: {focused_str} focused · {off_str} off-task"
        f" · {alert_count} {alert_word}"
    )


def truncate_app_name(name, max_len=18):
    """Truncate *name* to *max_len* characters with a trailing ellipsis."""
    if len(name) <= max_len:
        return name
    return name[: max_len - 1] + "…"
