"""Persistent user-settings storage for focus-guard GUI applications."""

import json
import math
import os

from . import state
from .matcher import Task
from .session import DEFAULT_TASK, SNOOZE_CHOICES

DEFAULT_SETTINGS_FILE = os.path.join(state.DEFAULT_STATE_DIR, "settings.json")

_VALID_BREAK_MINUTES = frozenset(max(1, sec // 60) for sec in SNOOZE_CHOICES)

DEFAULTS = {
    "task": DEFAULT_TASK,
    "grace_sec": 30.0,
    "break_minutes": 5,
    "sound": True,
    "notify": True,
    "show_nudge_card": True,
    "first_run_hint_dismissed": False,
    "tutorial_completed_version": 0,
    "close_to_tray": True,
    "locale": "en",
}

_BOOL_KEYS = (
    "sound",
    "notify",
    "show_nudge_card",
    "first_run_hint_dismissed",
    "close_to_tray",
)


def _valid_task(value):
    return isinstance(value, str) and bool(Task(value).tokens)


def _valid_grace(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value)) and float(value) >= 0.0


def _valid_break_minutes(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value in _VALID_BREAK_MINUTES
    )


def _valid_locale(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_value(key, value):
    """Return a normalized valid *value* for *key*, or ``None`` when invalid."""
    if key == "task":
        return value if _valid_task(value) else None
    if key == "grace_sec":
        return float(value) if _valid_grace(value) else None
    if key == "break_minutes":
        return int(value) if _valid_break_minutes(value) else None
    if key in _BOOL_KEYS:
        return value if isinstance(value, bool) else None
    if key == "tutorial_completed_version":
        return (
            int(value)
            if isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 0
            else None
        )
    if key == "locale":
        return value.strip() if _valid_locale(value) else None
    return None


def _normalize(data):
    """Merge *data* over defaults, keeping only valid known settings."""
    normalized = dict(DEFAULTS)
    if not isinstance(data, dict):
        return normalized
    for key in DEFAULTS:
        if key not in data:
            continue
        value = _validate_value(key, data[key])
        if value is not None:
            normalized[key] = value
    return normalized


def _resolve_path(path):
    return os.fspath(path) if path is not None else DEFAULT_SETTINGS_FILE


def load_settings(path=None):
    """Load settings from *path*, merging valid values over defaults.

    Missing or unreadable files return defaults. Corrupt or non-object JSON
    is preserved as ``<name>.corrupt-<UTC timestamp>`` before defaults are
    returned, so a later save cannot silently overwrite the bad file. Invalid
    individual values fall back to their default without raising.
    """
    resolved = _resolve_path(path)
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError):
        state.quarantine_file(resolved)
        return dict(DEFAULTS)
    except OSError:
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        state.quarantine_file(resolved)
        return dict(DEFAULTS)
    return _normalize(data)


def save_settings(data, path=None):
    """Normalize *data* and atomically write it as JSON to *path*."""
    state._atomic_write_json(_resolve_path(path), _normalize(data))


def update_settings(path=None, **changes):
    """Load settings, merge *changes*, atomically save, and return the result."""
    current = load_settings(path)
    current.update(changes)
    updated = _normalize(current)
    state._atomic_write_json(_resolve_path(path), updated)
    return updated
