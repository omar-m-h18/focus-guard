"""Log reading and focus summary analytics for focus-guard."""

import collections
import gzip
import json
import math
import os
import time

from . import state

DEFAULT_MAX_GAP_SEC = state.DEFAULT_LOG_HEARTBEAT_SEC + 5.0
_INACTIVE_STATES = frozenset(
    {"idle", "no_window", "snoozed", "paused", "stopped", "inactive"}
)


def _is_inactive(rec: dict) -> bool:
    if rec.get("inactive"):
        return True
    return str(rec.get("state") or "").strip().lower() in _INACTIVE_STATES


def read_log_records(log_file=None, include_rotated=True) -> list[dict]:
    """Read JSONL records from *log_file* and its rotated segments.

    Rotated segments (``<log>.N`` / ``<log>.N.gz``) are read oldest-first,
    followed by the active file. With *include_rotated* false only the active
    file is read. Blank lines, unreadable files, corrupt gzip archives,
    invalid JSON, and non-dict JSON entries are skipped without raising.
    """
    path = log_file or state.DEFAULT_LOG_FILE
    paths = []
    if include_rotated:
        segments = state.log_segment_paths(path)
        # Highest index is oldest; for the same index plain text is newer.
        segments.sort(key=lambda item: (-item[0], 0 if item[1] else 1))
        paths.extend(seg_path for _index, _is_gz, seg_path in segments)
    paths.append(path)
    records: list[dict] = []
    for p in paths:
        if not os.path.exists(p):
            continue
        try:
            opener = gzip.open if p.endswith(".gz") else open
            with opener(p, "rt", encoding="utf-8", errors="replace") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    if isinstance(rec, dict):
                        records.append(rec)
        except (OSError, EOFError):
            continue
    return records


def _is_numeric(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


_DISTRACTION_REASON_PREFIX = "Distraction detected: "


def _record_label(rec: dict) -> str:
    proc_val = rec.get("proc")
    proc = str(proc_val).strip() if proc_val is not None else ""
    if proc:
        reason = rec.get("reason")
        if isinstance(reason, str) and reason.startswith(_DISTRACTION_REASON_PREFIX):
            kw = reason[len(_DISTRACTION_REASON_PREFIX):].strip()
            if kw:
                return f"{proc} · {kw}"
        return proc

    title_val = rec.get("title")
    title = str(title_val).strip() if title_val is not None else ""
    if title:
        return title
    return "unknown"


def summarize(records, days=1, now_ts=None, max_gap_sec=DEFAULT_MAX_GAP_SEC) -> dict:
    """Compute focus metrics over *records* within the trailing *days* window.

    Each active record describes the interval from its timestamp to the next
    record; intervals longer than *max_gap_sec* are treated as unknown (so
    idle, sleep, or quit gaps are not counted). Inactive boundary markers
    (``inactive: true`` or inactive states such as ``idle``/``no_window``/
    ``snoozed``/``stopped``) end the interval, are excluded from sample and
    app counts, and reset streaks.
    """
    now = time.time() if now_ts is None else float(now_ts)
    cutoff = now - days * 86400.0 if (days and days > 0) else None
    max_gap = max(float(max_gap_sec), 0.0)

    filtered: list[tuple[float, dict]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        ts = rec.get("ts")
        if not _is_numeric(ts):
            continue
        ts_f = float(ts)
        if cutoff is not None and ts_f < cutoff:
            continue
        filtered.append((ts_f, rec))

    filtered.sort(key=lambda item: item[0])

    samples = 0
    on_task_samples = 0
    off_task_samples = 0
    focused_sec = 0.0
    off_task_sec = 0.0
    current_streak = 0.0
    longest_streak_sec = 0.0
    alerts = 0
    app_counts: collections.Counter[str] = collections.Counter()
    distraction_counts: collections.Counter[str] = collections.Counter()
    distraction_secs: collections.defaultdict[str, float] = collections.defaultdict(float)

    for i, (ts, rec) in enumerate(filtered):
        if i + 1 < len(filtered):
            gap = filtered[i + 1][0] - ts
            dt = gap if 0.0 <= gap <= max_gap else 0.0
            gap_broke = gap > max_gap
        else:
            dt = min(1.0, max_gap)
            gap_broke = False

        if _is_inactive(rec):
            current_streak = 0.0
            continue

        samples += 1
        on_task = bool(rec.get("on_task", rec.get("state") == "on_task"))
        label = _record_label(rec)
        app_counts[label] += 1

        if on_task:
            on_task_samples += 1
            focused_sec += dt
            current_streak += dt
            if current_streak > longest_streak_sec:
                longest_streak_sec = current_streak
        else:
            off_task_samples += 1
            off_task_sec += dt
            current_streak = 0.0
            distraction_counts[label] += 1
            distraction_secs[label] += dt

        if gap_broke:
            current_streak = 0.0

        if bool(rec.get("alert")):
            alerts += 1

    total_sec = focused_sec + off_task_sec
    if total_sec > 0.0:
        focus_pct = round(100.0 * focused_sec / total_sec, 1)
    elif samples:
        focus_pct = round(100.0 * on_task_samples / samples, 1)
    else:
        focus_pct = 0.0

    if total_sec > 0.0:
        ranked_distractions = [
            (label, count)
            for label, count in distraction_counts.items()
            if distraction_secs.get(label, 0.0) > 0.0
        ]
    else:
        ranked_distractions = list(distraction_counts.items())
    sorted_distractions = sorted(
        ranked_distractions,
        key=lambda item: (distraction_secs[item[0]], item[1]),
        reverse=True,
    )
    top_distractions = [
        [label, count] for label, count in sorted_distractions[:3]
    ]

    return {
        "days": days,
        "samples": samples,
        "on_task_samples": on_task_samples,
        "off_task_samples": off_task_samples,
        "focus_pct": focus_pct,
        "focused_sec": focused_sec,
        "off_task_sec": off_task_sec,
        "longest_streak_sec": longest_streak_sec,
        "alerts": alerts,
        "top_distractions": top_distractions,
        "top_distraction_secs": {
            label: round(distraction_secs[label], 1) for label, _ in top_distractions
        },
        "top_apps": [[label, count] for label, count in app_counts.most_common(3)],
    }


def _format_duration(seconds: float) -> str:
    total = max(int(round(seconds)), 0)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        if secs:
            return f"{hours}h {minutes}m {secs}s"
        if minutes:
            return f"{hours}h {minutes}m"
        return f"{hours}h"
    if minutes:
        return f"{minutes}m {secs}s" if secs else f"{minutes}m"
    return f"{secs}s"


def _format_duration_sec(sec: float) -> str:
    if not _is_numeric(sec):
        return "0s"
    sec = max(0, int(round(float(sec))))
    hours, rem = divmod(sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def summary_rows(report: dict) -> list[tuple[str, str]]:
    """Return ordered (label, value) rows for a report, or [] when empty."""
    if not isinstance(report, dict) or not report.get("samples", 0):
        return []
    focus_pct = report.get("focus_pct")
    if not _is_numeric(focus_pct):
        focus_pct = 0.0
    top_distractions = report.get("top_distractions") or []
    top_secs = report.get("top_distraction_secs") or {}
    parts = []
    for label, count in top_distractions:
        if label in top_secs and _is_numeric(top_secs[label]):
            parts.append(f"{label} ({_format_duration_sec(top_secs[label])})")
        else:
            parts.append(f"{label} ({count})")
    rows = [
        ("Focus rate", f"{focus_pct:.1f}%"),
        ("Focused time", _format_duration_sec(report.get("focused_sec", 0.0))),
        ("Off-task time", _format_duration_sec(report.get("off_task_sec", 0.0))),
        (
            "Longest streak",
            _format_duration_sec(report.get("longest_streak_sec", 0.0)),
        ),
        ("Alerts", str(report.get("alerts", 0))),
        ("Top distractions", ", ".join(parts) if parts else "(none)"),
    ]
    return rows


def summary_display_sections(day_report: dict, week_report: dict):
    """Return [("Today", rows), ("Last 7 days", rows)] for the summary dialog."""
    return [
        ("Today", summary_rows(day_report)),
        ("Last 7 days", summary_rows(week_report)),
    ]


def summary_copy_text(day_report: dict, week_report: dict) -> str:
    """Plain-text summary for both periods (for the Copy summary button)."""
    blocks = []
    for title, report, days in (
        ("Today", day_report, 1),
        ("Last 7 days", week_report, 7),
    ):
        block = format_summary(report, days=days)
        blocks.append(f"{title}\n{block}")
    return "\n\n".join(blocks)


def format_summary(report: dict, days=None) -> str:
    """Format a summary *report* dict into a plain-English multi-line string."""
    samples = report.get("samples", 0)
    if not samples:
        return "No activity recorded in this period."

    eff_days = report.get("days") if days is None else days
    if _is_numeric(eff_days) and eff_days > 0:
        unit = "day" if eff_days == 1 else "days"
        period = f"last {eff_days:g} {unit}"
    else:
        period = "all recorded activity"

    top_distractions = report.get("top_distractions") or []
    top_distraction_secs = report.get("top_distraction_secs") or {}
    if top_distractions:
        parts = []
        for label, count in top_distractions:
            if label in top_distraction_secs and _is_numeric(top_distraction_secs[label]):
                parts.append(f"{label} ({_format_duration(top_distraction_secs[label])})")
            else:
                parts.append(f"{label} ({count})")
        distractions_str = ", ".join(parts)
    else:
        distractions_str = "(none)"

    focus_pct = report.get("focus_pct")
    if not _is_numeric(focus_pct):
        focus_pct = 0.0

    lines = [
        f"Focus summary ({period}, {samples} samples):",
        f"  Focus rate:       {focus_pct:.1f}%",
        f"  Focused time:     {_format_duration(report.get('focused_sec', 0.0))}",
        f"  Off-task time:    {_format_duration(report.get('off_task_sec', 0.0))}",
        f"  Longest streak:   {_format_duration(report.get('longest_streak_sec', 0.0))}",
        f"  Alerts:           {report.get('alerts', 0)}",
        f"  Top distractions: {distractions_str}",
    ]
    return "\n".join(lines)
