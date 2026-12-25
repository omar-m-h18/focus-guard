"""Redacted diagnostics text for the About dialog (pure, offline)."""

import os
import platform
import sys

from . import __version__, state


def app_version():
    return str(__version__)


def platform_label(platform_name=None):
    """Return a short human-readable platform label."""
    if platform_name is None:
        name = platform.system() or "Unknown"
        release = platform.release() or ""
        return f"{name} {release}".strip() if release else name
    return str(platform_name).strip() or "Unknown"


def linux_autostart_path(home=None):
    """Return the XDG autostart desktop-entry path for the current user."""
    base = home if home is not None else os.path.expanduser("~")
    return os.path.join(base, ".config", "autostart", "focus-guard.desktop")


def _windows_autostart_enabled():
    """Return True when HKCU Run has a FocusGuard entry (Windows only)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "FocusGuard")
        return bool(str(value).strip())
    except (ImportError, OSError):
        return False


def autostart_enabled(platform_name=None, home=None, windows_run_enabled=None):
    """Return True when Focus Guard is configured to start at sign-in.

    Testable pure-ish helper: pass *platform_name*, *home*, or
    *windows_run_enabled* to override OS probing.
    """
    name = str(platform_name if platform_name is not None else sys.platform).lower()
    if name.startswith("win"):
        if windows_run_enabled is not None:
            return bool(windows_run_enabled)
        return _windows_autostart_enabled()
    return os.path.isfile(linux_autostart_path(home))


def autostart_status_text(enabled):
    """Human-readable autostart line for Settings."""
    if enabled:
        return "Autostart: On — starts minimized at sign-in"
    return "Autostart: Off — install with autostart (Windows installer option or ./install.sh --autostart)"


def data_dir(state_file=None):
    """Return the user data/state directory path (no file contents)."""
    path = state_file or state.DEFAULT_STATE_FILE
    return os.path.dirname(os.path.abspath(os.fspath(path)))


def build_diagnostics(
    version=None,
    platform_name=None,
    ui="GTK 3",
    data_dir_path=None,
):
    """Return short copyable diagnostics without titles/rules/log contents."""
    ver = app_version() if version is None else str(version)
    plat = platform_label(platform_name)
    folder = data_dir_path if data_dir_path is not None else data_dir()
    return "\n".join(
        (
            f"Focus Guard {ver}",
            f"Platform: {plat}",
            f"UI: {ui}",
            f"Data folder: {folder}",
        )
    )
