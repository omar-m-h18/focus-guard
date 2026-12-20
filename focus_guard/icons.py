"""Cross-platform asset lookup for Focus Guard's shield icon family."""

import os
import sys

STATE_ICON_NAMES = {
    "fg-on": "focus-guard-on",
    "fg-grace": "focus-guard-grace",
    "fg-strayed": "focus-guard-strayed",
    "fg-paused": "focus-guard-paused",
    "fg-snoozed": "focus-guard-snoozed",
}
BASE_ICON_NAME = "focus-guard"
_SYSTEM_ICON_DIR = "/usr/share/icons/hicolor/scalable/apps"


def asset_dirs():
    """Return candidate asset directories in resolution order."""
    dirs = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(os.path.join(meipass, "assets"))
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dirs.append(os.path.join(pkg_parent, "assets"))
    dirs.append("/usr/share/focus-guard/assets")
    seen = set()
    ordered = []
    for path in dirs:
        if path not in seen:
            seen.add(path)
            ordered.append(path)
    return ordered


def _first_existing(paths):
    for path in paths:
        if path and os.path.isfile(path):
            return path
    return None


def base_icon_path():
    """Return the base shield SVG path, or None when assets are unavailable."""
    candidates = [os.path.join(d, "focus-guard.svg") for d in asset_dirs()]
    candidates.append(os.path.join(_SYSTEM_ICON_DIR, "focus-guard.svg"))
    return _first_existing(candidates)


def state_icon_name(badge_cls):
    """Map a GTK/Qt badge CSS class to its icon-theme name."""
    return STATE_ICON_NAMES.get(badge_cls, BASE_ICON_NAME)


def state_icon_path(badge_cls):
    """Return the state badge SVG path, or None when it is unavailable."""
    name = state_icon_name(badge_cls)
    if name == BASE_ICON_NAME:
        return base_icon_path()
    candidates = []
    for directory in asset_dirs():
        candidates.append(os.path.join(directory, "icons", f"{name}.svg"))
    candidates.append(os.path.join(_SYSTEM_ICON_DIR, f"{name}.svg"))
    return _first_existing(candidates)
