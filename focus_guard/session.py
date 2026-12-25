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
WINDOWS_PORTABLE_URL = (
    "https://github.com/omar-m-h18/focus-guard/releases/latest/download/"
    "FocusGuard-portable-win64.zip"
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
FIRST_RUN_HINT_FIND_HELP = "Find Tutorial, FAQ, and shortcuts under Help."
ACTIVITY_EMPTY_TEXT = (
    "No activity yet — Focus Guard logs changes while it monitors. "
    "On Linux it needs an X11/Xorg session."
)
SETTINGS_HEADING_ALERTS = "Alerts"
SETTINGS_HEADING_STARTUP = "Startup"
SETTINGS_HEADING_TIPS = "Tips & Help"
MINIMIZED_TO_TRAY_MESSAGE = (
    "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit."
)
FEEDBACK_INFO = "info"
FEEDBACK_SUCCESS = "success"
FEEDBACK_WARNING = "warning"
FEEDBACK_ERROR = "error"
FEEDBACK_TRANSIENT_SEC = 5.0


def is_debian_family(os_release_path="/etc/os-release"):
    """Return True when *os_release_path* identifies a Debian-family distro.

    Reads ``ID`` and ``ID_LIKE`` (newline-separated ``KEY=VALUE`` lines, quotes
    stripped) and matches ``debian`` or ``ubuntu``. Missing/unreadable files
    return False so callers fall back to the general Releases page.
    """
    try:
        with open(os_release_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    values = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        values[key.strip().upper()] = raw.strip().strip("\"'").strip().lower()
    tokens = set()
    id_value = values.get("ID", "")
    if id_value:
        tokens.add(id_value)
    for token in values.get("ID_LIKE", "").split():
        tokens.add(token)
    return bool(tokens & {"debian", "ubuntu"})


def resolve_updates_target(
    platform_name, portable=False, debian_family=False
):
    """Return the browser target, tooltip and feedback for Updates."""
    name = str(platform_name or "").lower()
    if name.startswith("win"):
        if portable:
            return {
                "url": WINDOWS_PORTABLE_URL,
                "tooltip": "Download the latest portable ZIP in your browser",
                "feedback": (
                    "Downloading the latest portable ZIP in your browser — extract "
                    "it over your Focus Guard folder to update"
                ),
                "fallback_url": RELEASES_URL,
            }
        return {
            "url": WINDOWS_INSTALLER_URL,
            "tooltip": "Download the latest Windows installer in your browser",
            "feedback": (
                "Downloading the latest installer in your browser — run it to update"
            ),
            "fallback_url": RELEASES_URL,
        }
    if name.startswith("linux"):
        if debian_family:
            return {
                "url": LINUX_DEB_URL,
                "tooltip": "Download the latest .deb in your browser",
                "feedback": (
                    "Downloading the latest .deb in your browser — install it "
                    "with your package manager"
                ),
                "fallback_url": RELEASES_URL,
            }
        return {
            "url": RELEASES_URL,
            "tooltip": "Open the latest Releases page in your browser",
            "feedback": (
                "Opened the GitHub Releases page — choose the download for "
                "your Linux distribution"
            ),
            "fallback_url": RELEASES_URL,
        }
    return {
        "url": RELEASES_URL,
        "tooltip": "Open the latest Releases page in your browser",
        "feedback": "Opened the GitHub Releases page to download the latest version",
        "fallback_url": RELEASES_URL,
    }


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
