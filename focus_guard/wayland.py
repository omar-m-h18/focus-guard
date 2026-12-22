"""Linux session detection for the X11-only Focus Guard backend."""

import os
import sys

X11_REQUIRED_MESSAGE = (
    "Focus Guard needs an X11/Xorg session. "
    "Log out and pick 'Xorg' on the login screen."
)


def is_wayland_env(env=None):
    """Return True when *env* describes a Wayland session.

    An explicit ``XDG_SESSION_TYPE=x11`` wins so a stray ``WAYLAND_DISPLAY``
    cannot misclassify an X11 session. Otherwise ``wayland`` or any non-empty
    ``WAYLAND_DISPLAY`` (including XWayland sessions) counts as Wayland.
    """
    env = os.environ if env is None else env
    session_type = str(env.get("XDG_SESSION_TYPE", "") or "").strip().lower()
    if session_type == "wayland":
        return True
    if session_type == "x11":
        return False
    return bool(str(env.get("WAYLAND_DISPLAY", "") or "").strip())


def is_wayland_session(env=None):
    """Return True on Linux Wayland sessions; always False on Windows."""
    if sys.platform == "win32":
        return False
    return is_wayland_env(os.environ if env is None else env)
