"""Alert surfacing: desktop notification and optional sound."""

import os
import shutil
import subprocess

_BELL = "/usr/share/sounds/freedesktop/stereo/bell.oga"
_BELL_FALLBACK = "/usr/share/sounds/freedesktop/stereo/dialog-warning.oga"
_VALID_URGENCIES = ("low", "normal", "critical")
_AUDIO_PLAYERS = ("paplay", "pw-play")


def _run(cmd):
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
    return _run(["notify-send", "-u", level, "--", title, message])


def bell():
    """Play the system bell with player/sound fallbacks; return True on success."""
    sound = next((path for path in (_BELL, _BELL_FALLBACK) if os.path.exists(path)), None)
    if sound is not None:
        for player in _AUDIO_PLAYERS:
            if shutil.which(player) and _run([player, sound]):
                return True
    if shutil.which("canberra-gtk-play"):
        return _run(["canberra-gtk-play", "-i", "bell"])
    return False