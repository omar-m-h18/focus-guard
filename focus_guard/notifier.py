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


def notify_actionable(title, message, on_trust=None, on_snooze=None, urgency="normal"):
    """Send a desktop notification with optional Trust/Snooze actions; fallback to notify()."""
    level = urgency if urgency in _VALID_URGENCIES else "normal"
    try:
        import gi

        gi.require_version("Notify", "0.7")
        from gi.repository import Notify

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
        n.show()
        return True
    except Exception:
        return notify(title, message, urgency=level)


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