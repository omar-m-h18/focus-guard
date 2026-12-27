"""UI-agnostic copy and state helpers for Focus Guard's drift nudge card."""

from dataclasses import dataclass

NUDGE_TITLE_FIRST = "Focus Guard — You've drifted"
NUDGE_TITLE_REPEAT = "Focus Guard — Still off task"


@dataclass(frozen=True)
class NudgeCopy:
    """All text shown by the nudge card and its OS-notification fallback."""

    header: str
    goal: str
    app_label: str
    why: str
    window_title: str
    back_label: str
    trust_label: str
    break_label: str
    toast_title: str
    toast_body: str
    toast_snooze_label: str
    trust_enabled: bool = True
    trust_hint: str = ""


class NudgeEpisode:
    """Tracks whether the drift card is visible during one strayed stretch."""

    def __init__(self):
        self.visible = False
        self.dismissed = False

    def on_alert(self):
        """Show the card for a fresh (or repeat) drift alert."""
        self.dismissed = False
        self.visible = True

    def on_strayed(self):
        """Keep the card visible on later off-task samples unless dismissed."""
        if not self.dismissed:
            self.visible = True

    def on_on_task(self):
        """Hide the card once the user is back on task."""
        self.visible = False

    def on_dismiss(self):
        """Hide the card until the next repeat alert."""
        self.dismissed = True
        self.visible = False

    def clear(self):
        """Hide the card and forget any dismissal (pause, break, idle, reset)."""
        self.dismissed = False
        self.visible = False


def format_off_task(seconds):
    """Format off-task duration as ``45s``, ``1m 12s`` or ``2m``."""
    try:
        total = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        total = 0
    minutes, secs = divmod(total, 60)
    if minutes and secs:
        return f"{minutes}m {secs}s"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


def format_break_minutes(seconds):
    """Whole-minute break label for buttons and snooze actions."""
    try:
        sec = float(seconds)
    except (TypeError, ValueError):
        sec = 300.0
    return max(1, int(round(sec / 60.0)))


def truncate_text(text, max_len=70):
    """Collapse whitespace and truncate with a trailing ellipsis when needed."""
    value = " ".join(str(text or "").split())
    if len(value) <= max_len:
        return value
    return value[: max(1, max_len - 1)] + "…"


def clean_app_name(sample):
    """Return a human-friendly app name from a sampled window."""
    sample = sample or {}
    proc = str(sample.get("proc") or "").strip()
    cls = str(sample.get("cls") or "").strip()
    name = proc or cls
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return name or "Unknown app"


def site_from_url(sample):
    """Extract a bare host from the sampled URL without importing urllib."""
    url = str((sample or {}).get("url") or "").strip()
    if not url:
        return ""
    if "://" in url:
        url = url.split("://", 1)[1]
    host = url.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    if host.lower().startswith("www."):
        host = host[4:]
    return host.strip().lower()


def sample_app_label(sample):
    """Return e.g. ``youtube.com in firefox`` or ``notepad``."""
    app = clean_app_name(sample)
    site = site_from_url(sample)
    if site and site != app.lower():
        return f"{site} in {app}"
    return app


def build_nudge_copy(
    sample,
    task_text,
    reason,
    off_task_sec,
    alert_count=1,
    break_seconds=300,
    blocked_keyword=None,
):
    """Build the card copy and the fallback toast copy for a drift alert."""
    app_label = sample_app_label(sample)
    duration = format_off_task(off_task_sec)
    why = str(reason or "").strip() or "Off task"
    short_why = truncate_text(why, 60)
    task_label = truncate_text(task_text, 70) or "your goal"
    repeat = int(alert_count or 1) >= 2
    break_mins = format_break_minutes(break_seconds)
    header = (
        f"Still off task · {duration}"
        if repeat
        else f"Off task for {duration}"
    )
    toast_title = NUDGE_TITLE_REPEAT if repeat else NUDGE_TITLE_FIRST
    if repeat:
        toast_body = f"Still off task for {duration} · {app_label} · {short_why}"
    else:
        toast_body = f"{app_label} · off for {duration} · {short_why}"
    blocker = str(blocked_keyword or "").strip()
    trust_enabled = not bool(blocker)
    trust_hint = (
        f"Blocked by keyword '{blocker}' — trusting the app can't override it. "
        "Use Trust keyword (or Manage rules) in the main window, or change your goal."
        if blocker
        else ""
    )
    return NudgeCopy(
        header=header,
        goal=f"Goal: {task_label}",
        app_label=app_label,
        why=why,
        window_title=truncate_text((sample or {}).get("title") or ""),
        back_label="Back to task",
        trust_label="Trust this app",
        break_label=f"Take a {break_mins}m break",
        toast_title=toast_title,
        toast_body=toast_body,
        toast_snooze_label=f"Snooze {break_mins}m",
        trust_enabled=trust_enabled,
        trust_hint=trust_hint,
    )
