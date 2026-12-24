"""Redacted diagnostics text for the About dialog (pure, offline)."""

import os
import platform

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
