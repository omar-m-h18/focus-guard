"""focus-guard GTK3 GUI.

Lets the user set a plain-English goal, shows the current focus status with a
"Why?" explanation, offers one-click "Trust this app" / "Flag as distraction"
feedback, and logs recent activity in a collapsible expander.

Requires: python3-gi (Gtk 3), and an X display. Run:
    python3 -m focus_guard.gui --task "python coding" [--interval 1]
"""

import argparse
import math
import os
import queue
import shutil
import sys
import threading
import time
from collections import deque

if sys.platform != "win32":
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GLib", "2.0")
    gi.require_version("Pango", "1.0")

    from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402
else:
    gi = None  # type: ignore[assignment]
    Gdk = GLib = Gtk = Pango = None  # type: ignore[assignment]

from . import (  # noqa: E402
    changelog,
    diagnostics,
    help_content,
    icons,
    settings as settings_store,
    signals,
    state,
    summary,
    wayland,
)
from .matcher import Task, keyword_blocker  # noqa: E402
from .monitor import Monitor  # noqa: E402
from .notifier import bell, notify, notify_actionable  # noqa: E402
from .nudge import NudgeEpisode, build_nudge_copy  # noqa: E402
from .nudge_gtk import NudgeWindow  # noqa: E402
from .session import (  # noqa: E402
    DEFAULT_TASK,
    FEEDBACK_ERROR,
    FEEDBACK_INFO,
    FEEDBACK_SUCCESS,
    FEEDBACK_TRANSIENT_SEC,
    FEEDBACK_WARNING,
    FIRST_RUN_HINT_DISMISS,
    FIRST_RUN_HINT_FIND_HELP,
    FIRST_RUN_HINT_LINES,
    ACTIVITY_EMPTY_TEXT,
    FIRST_RUN_HINT_TITLE,
    GOAL_PRESETS,
    GRACE_CHOICES,
    MAX_ITEMS,
    LINUX_DEB_URL,
    MINIMIZED_TO_TRAY_MESSAGE,
    RELEASES_URL,
    SETTINGS_HEADING_ALERTS,
    SETTINGS_HEADING_STARTUP,
    SETTINGS_HEADING_TIPS,
    SNOOZE_CHOICES,
    SNOOZE_SEC,
    is_debian_family,
    normalize_grace_sec,
    resolve_updates_target,
)
_HERO_CLASSES = ("fg-on", "fg-grace", "fg-strayed", "fg-paused", "fg-snoozed")
PERSIST_WARNING_SEC = 60.0
SETTINGS_SAVE_WARNING = (
    "Couldn't save settings — change is active for this session only"
)
_CSS = b"""
.fg-card {
    background-color: @theme_base_color;
    border: 1px solid @borders;
    border-radius: 8px;
    padding: 14px;
}
.fg-badge {
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: bold;
    font-size: 1.15em;
}
.fg-on {
    background-color: #1f7a34;
    color: #ffffff;
}
.fg-grace {
    background-color: #f2cc60;
    color: #1f2328;
}
.fg-strayed {
    background-color: #cf222e;
    color: #ffffff;
}
.fg-paused {
    background-color: alpha(@theme_fg_color, 0.12);
    color: @theme_fg_color;
}
.fg-snoozed {
    background-color: #0969da;
    color: #ffffff;
    border: 1px solid #0969da;
}
.fg-muted {
    color: alpha(@theme_fg_color, 0.80);
}
.fg-why {
    font-size: 1.05em;
    font-weight: 500;
}
.fg-meta {
    font-size: 0.9em;
}
.fg-mono {
    font-family: monospace;
}
progressbar.fg-grace-bar progress {
    background-color: #d4a72c;
}
progressbar.fg-strayed-bar progress {
    background-color: #cf222e;
}
.fg-alert-banner {
    background-color: #cf222e;
    color: #ffffff;
    padding: 8px 10px;
    border-radius: 6px;
    font-weight: 600;
}
.fg-feedback-info {
    color: alpha(@theme_fg_color, 0.85);
}
.fg-feedback-success {
    color: #1a7f37;
    font-weight: 500;
}
.fg-feedback-warning {
    color: #9a6700;
    font-weight: 600;
}
.fg-feedback-error {
    color: #cf222e;
    font-weight: 700;
}
.fg-hint {
    background-color: alpha(@theme_fg_color, 0.05);
    border: 1px solid @borders;
    border-radius: 8px;
}
.fg-hint-title {
    font-weight: 600;
}
.fg-nudge-window {
    background-color: @theme_base_color;
    border: 2px solid #cf222e;
    border-radius: 10px;
}
.fg-nudge-header {
    font-size: 1.25em;
    font-weight: bold;
}
.fg-nudge-app {
    font-size: 1.08em;
    font-weight: 600;
}
.fg-preset-active {
    background-color: @theme_selected_bg_color;
    color: @theme_selected_fg_color;
    border-color: @theme_selected_bg_color;
    font-weight: 600;
}
"""


def _add_style_class(widget, cls_name):
    """Attach a CSS class to a GTK widget when a style context is available."""
    ctx_fn = getattr(widget, "get_style_context", None)
    if ctx_fn is None:
        return
    ctx = ctx_fn()
    if ctx is not None:
        ctx.add_class(cls_name)


def _set_app_metadata():
    """Set GLib program and application names once to avoid repeat-call warnings."""
    if GLib.get_prgname() != "focus-guard":
        GLib.set_prgname("focus-guard")
    if GLib.get_application_name() != "Focus Guard":
        GLib.set_application_name("Focus Guard")


def _theme_has_icon(name):
    """Return True when the active GTK icon theme exposes *name*."""
    try:
        theme = Gtk.IconTheme.get_default()
        return bool(theme is not None and theme.has_icon(name))
    except Exception:
        return False


def _set_accessible(widget, name=None, description=None):
    """Assign ATK accessible name and/or description when an accessible exists."""
    acc = widget.get_accessible()
    if acc is None:
        return
    if name is not None:
        acc.set_name(name)
    if description is not None:
        acc.set_description(description)


class App:
    """Main GTK3 application window for Focus Guard."""

    def __init__(
        self,
        task_keywords,
        interval,
        sound=False,
        notify_enabled=True,
        grace_sec=30.0,
        rules_path=None,
        state_file=None,
        log_file=None,
        nudge_enabled=True,
        settings=None,
        settings_path=None,
        start_minimized=False,
        started_at=None,
    ):
        self.grace_sec = normalize_grace_sec(grace_sec)
        self._settings = dict(settings) if isinstance(settings, dict) else {}
        self._settings_path = settings_path
        self._started_at = time.time() if started_at is None else float(started_at)
        self._hint_dismissed = bool(
            self._settings.get("first_run_hint_dismissed", False)
        )
        if rules_path is not None:
            rules_dir = os.path.dirname(rules_path)
            if state_file is None:
                state_file = os.path.join(rules_dir, "state.json")
            if log_file is None:
                log_file = os.path.join(rules_dir, "log.jsonl")
        else:
            if state_file is None:
                state_file = state.DEFAULT_STATE_FILE
            if log_file is None:
                log_file = state.DEFAULT_LOG_FILE
        self.monitor = Monitor(
            task_keywords,
            grace_sec=self.grace_sec,
            rules_path=rules_path,
            state_file=state_file,
            log_file=log_file,
            instance_kind="gui",
        )
        self.sound = bool(sound)
        self.notify_enabled = bool(notify_enabled)
        self.nudge_enabled = bool(nudge_enabled)
        self._nudge = None
        self._nudge_episode = NudgeEpisode()
        self._paused = False
        self._updating_pause_btn = False
        self._active_task_text = self.task_keywords
        self._goal_dirty = False
        self._compact = False
        self._updating_compact_btn = False
        self.items = deque(maxlen=MAX_ITEMS)
        self._stopped = False
        self._collecting = False
        self._generation = 0
        self._collect_q = queue.Queue(maxsize=1)
        self._alert_q = queue.Queue()
        self._last_sample = None
        self._last_result = None
        self._last_persist_warning_ts = None
        self._last_title = None
        self._last_hero_state = "READY"
        self._last_why_text = "Why: Waiting for active window…"
        self._last_window_text = "Window: -"
        self._focused_sec = 0.0
        self._off_sec = 0.0
        self._alert_count = 0
        self._session_started_mono = None
        self._session_elapsed_sec = 0.0
        self._last_eval_ts = None
        self._last_log_key = None
        self._rule_undo = None
        self._tray_show_item = None
        self._tray_pause_item = None
        self._tray_snooze_item = None

        _set_app_metadata()
        self._apply_css()

        win = Gtk.Window()
        self.win = win
        self._set_title_state("Ready")
        self._apply_window_icon()
        win.set_default_size(620, -1)

        accel = Gtk.AccelGroup()
        win.add_accel_group(accel)
        for spec, cb in (
            ("<Control>q", self._request_quit),
            ("<Control>l", self._accel_focus_goal),
            ("<Control>p", self._accel_toggle_pause),
            ("<Control>b", self._accel_toggle_break),
            ("<Control>m", self._accel_toggle_compact),
            ("<Control><Shift>n", self._accel_focus_nudge),
            ("<Control>z", self._accel_undo_rule),
            ("Escape", self._accel_escape_hide),
            ("F1", self._accel_show_tutorial),
        ):
            key, mods = Gtk.accelerator_parse(spec)
            accel.connect(key, mods, Gtk.AccelFlags.VISIBLE, cb)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._vbox = vbox
        vbox.set_border_width(12)
        win.add(vbox)

        # first-run hint card (inline, dismissible; hidden in Compact HUD)
        hint_frame = Gtk.Frame()
        hint_frame.set_shadow_type(Gtk.ShadowType.NONE)
        _add_style_class(hint_frame, "fg-hint")
        self.hint_card = hint_frame
        _set_accessible(
            hint_frame,
            name="First-run tips",
            description=(
                "Three quick tips for setting a goal, running in the tray, "
                "and reading drift explanations"
            ),
        )
        hint_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        hint_box.set_border_width(10)
        hint_title = Gtk.Label(label=FIRST_RUN_HINT_TITLE)
        hint_title.set_xalign(0.0)
        hint_title.set_line_wrap(True)
        hint_title.set_can_focus(False)
        _add_style_class(hint_title, "fg-hint-title")
        _set_accessible(hint_title, name="First-run tips heading")
        hint_box.pack_start(hint_title, False, False, 0)
        for index, text in enumerate(FIRST_RUN_HINT_LINES, start=1):
            line = Gtk.Label(label=f"{index}. {text}")
            line.set_xalign(0.0)
            line.set_line_wrap(True)
            line.set_selectable(True)
            line.set_can_focus(False)
            hint_box.pack_start(line, False, False, 0)
        hint_help = Gtk.Label(label=FIRST_RUN_HINT_FIND_HELP)
        hint_help.set_xalign(0.0)
        hint_help.set_line_wrap(True)
        hint_help.set_can_focus(False)
        _add_style_class(hint_help, "fg-muted")
        _add_style_class(hint_help, "fg-meta")
        hint_box.pack_start(hint_help, False, False, 0)
        hint_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hint_tour = Gtk.Button.new_with_mnemonic("_Take the tour")
        hint_tour.set_tooltip_text("Open the short tutorial")
        _set_accessible(
            hint_tour,
            name="Take the tour",
            description="Open the Focus Guard tutorial",
        )
        hint_tour.connect("clicked", self._on_show_tutorial)
        self.hint_tour_btn = hint_tour
        hint_actions.pack_end(hint_tour, False, False, 0)
        hint_dismiss = Gtk.Button(label=FIRST_RUN_HINT_DISMISS)
        hint_dismiss.set_tooltip_text("Dismiss these first-run tips")
        _set_accessible(
            hint_dismiss,
            name=FIRST_RUN_HINT_DISMISS,
            description="Dismiss the first-run tips card",
        )
        hint_dismiss.connect("clicked", self._on_dismiss_hint)
        self.hint_dismiss_btn = hint_dismiss
        hint_actions.pack_end(hint_dismiss, False, False, 0)
        hint_box.pack_start(hint_actions, False, False, 0)
        hint_frame.add(hint_box)
        vbox.pack_start(hint_frame, False, False, 0)
        self._sync_hint_visibility()

        # goal row
        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        task_lbl = Gtk.Label.new_with_mnemonic("_What are you working on?")
        hbox.pack_start(task_lbl, False, False, 0)
        self.task_entry = Gtk.Entry()
        self.task_entry.set_text(self.task_keywords)
        self.task_entry.set_placeholder_text(
            "e.g. antigravity terminal, python coding"
        )
        self.task_entry.set_tooltip_text(
            "Describe your current goal in plain English. "
            "Press Enter to apply, or Escape to revert (Ctrl+L to focus)."
        )
        _set_accessible(
            self.task_entry,
            name="Current goal",
            description="Enter keywords or a plain-English description of your goal",
        )
        task_lbl.set_mnemonic_widget(self.task_entry)
        self.task_entry.connect("activate", self._apply_task)
        self.task_entry.connect("changed", self._on_task_entry_changed)
        self.task_entry.connect("key-press-event", self._on_task_key_press)
        hbox.pack_start(self.task_entry, True, True, 0)

        apply_btn = Gtk.Button.new_with_mnemonic("Set _Goal")
        apply_btn.set_tooltip_text(
            "Apply the goal and reset focus drift detection (Enter)"
        )
        _set_accessible(
            apply_btn,
            description="Apply the entered goal and reset drift detection",
        )
        apply_btn.connect("clicked", self._apply_task)
        self.apply_btn = apply_btn
        hbox.pack_start(apply_btn, False, False, 0)

        self.compact_btn = Gtk.ToggleButton(label="Compact")
        self.compact_btn.set_tooltip_text(
            "Toggle compact corner HUD mode (Ctrl+M)"
        )
        _set_accessible(
            self.compact_btn,
            name="Compact mode",
            description="Hide secondary rows for a compact corner HUD",
        )
        self.compact_btn.connect("toggled", self._on_compact_toggled)
        hbox.pack_start(self.compact_btn, False, False, 0)
        vbox.pack_start(hbox, False, False, 0)

        # hero status card
        hero_frame = Gtk.Frame()
        hero_frame.set_shadow_type(Gtk.ShadowType.NONE)
        _add_style_class(hero_frame, "fg-card")
        hero_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hero_frame.add(hero_box)
        hero_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.hero_icon = Gtk.Image.new_from_icon_name(
            "media-playback-pause", Gtk.IconSize.LARGE_TOOLBAR
        )
        hero_header.pack_start(self.hero_icon, False, False, 0)
        self.hero_state = Gtk.Label(label=self._last_hero_state)
        self.hero_state.set_xalign(0.0)
        self.hero_state.set_halign(Gtk.Align.START)
        self.hero_state.set_selectable(True)
        self.hero_state.set_can_focus(False)
        _add_style_class(self.hero_state, "fg-badge")
        self._set_hero_style("fg-paused")
        _set_accessible(self.hero_state, name="Current focus status")
        self.status = self.hero_state
        hero_header.pack_start(self.hero_state, False, False, 0)
        hero_box.pack_start(hero_header, False, False, 0)

        self.grace_bar = Gtk.ProgressBar()
        self.grace_bar.set_show_text(True)
        self.grace_bar.set_no_show_all(True)
        self.grace_bar.hide()
        _set_accessible(self.grace_bar, name="Grace countdown")
        hero_box.pack_start(self.grace_bar, False, False, 0)

        # persistent drift alert banner anchored to hero card (hidden unless strayed)
        self.alert_banner = Gtk.Label(label="")
        self.alert_banner.set_xalign(0.0)
        self.alert_banner.set_line_wrap(True)
        self.alert_banner.set_selectable(True)
        self.alert_banner.set_can_focus(False)
        self.alert_banner.set_no_show_all(True)
        self.alert_banner.hide()
        _add_style_class(self.alert_banner, "fg-alert-banner")
        _set_accessible(self.alert_banner, name="Drift alert banner")
        hero_box.pack_start(self.alert_banner, False, False, 0)

        self.why_label = Gtk.Label(label=self._last_why_text)
        self.why_label.set_xalign(0.0)
        self.why_label.set_line_wrap(True)
        self.why_label.set_selectable(True)
        self.why_label.set_can_focus(False)
        _add_style_class(self.why_label, "fg-why")
        _set_accessible(self.why_label, name="Focus explanation")
        hero_box.pack_start(self.why_label, False, False, 0)

        self.window_label = Gtk.Label(label=self._last_window_text)
        self.window_label.set_xalign(0.0)
        self.window_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.window_label.set_selectable(True)
        self.window_label.set_can_focus(False)
        _add_style_class(self.window_label, "fg-muted")
        _set_accessible(self.window_label, name="Active window")
        hero_box.pack_start(self.window_label, False, False, 0)

        self.session_label = Gtk.Label(label=self._format_session_text())
        self.session_label.set_xalign(0.0)
        _add_style_class(self.session_label, "fg-muted")
        _add_style_class(self.session_label, "fg-meta")
        _set_accessible(self.session_label, name="Session summary")
        hero_box.pack_start(self.session_label, False, False, 0)
        self.elapsed_label = Gtk.Label(label="Monitored 0s")
        self.elapsed_label.set_xalign(0.0)
        self.elapsed_label.set_can_focus(False)
        _add_style_class(self.elapsed_label, "fg-muted")
        _add_style_class(self.elapsed_label, "fg-meta")
        _set_accessible(self.elapsed_label, name="Session elapsed")
        hero_box.pack_start(self.elapsed_label, False, False, 0)
        self.version_label = Gtk.Label(label=f"v{diagnostics.app_version()}")
        self.version_label.set_xalign(0.0)
        self.version_label.set_selectable(True)
        self.version_label.set_can_focus(False)
        _add_style_class(self.version_label, "fg-muted")
        _add_style_class(self.version_label, "fg-meta")
        _set_accessible(self.version_label, name="Focus Guard version")
        hero_box.pack_start(self.version_label, False, False, 0)
        vbox.pack_start(hero_frame, False, False, 0)

        # primary action bar (monitoring, app feedback, summary/rules, settings)
        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pause_btn = Gtk.ToggleButton.new_with_mnemonic("_Pause monitoring")
        self.pause_btn.set_tooltip_text(
            "Pause or resume window sampling and drift detection (Ctrl+P)"
        )
        _set_accessible(
            self.pause_btn,
            name="Pause or resume monitoring",
            description="Toggle pausing and resuming window monitoring",
        )
        self.pause_btn.connect("toggled", self._on_pause_toggled)
        ctrl_box.pack_start(self.pause_btn, False, False, 0)

        self.snooze_btn = Gtk.Button.new_with_mnemonic("_Break 5m")
        self.snooze_btn.set_tooltip_text(
            "Pause monitoring for 5 minutes with automatic resume (Ctrl+B)"
        )
        _set_accessible(
            self.snooze_btn,
            description="Start or end a 5-minute auto-resuming break",
        )
        self.snooze_btn.connect("clicked", self._on_snooze_clicked)
        ctrl_box.pack_start(self.snooze_btn, False, False, 0)

        self.snooze_combo = Gtk.ComboBoxText()
        default_snooze_idx = next(
            (i for i, sec in enumerate(SNOOZE_CHOICES) if sec == SNOOZE_SEC), 0
        )
        saved_break = self._settings.get("break_minutes")
        if isinstance(saved_break, int) and not isinstance(saved_break, bool):
            for i, sec in enumerate(SNOOZE_CHOICES):
                if sec == saved_break * 60:
                    default_snooze_idx = i
                    break
        for i, sec in enumerate(SNOOZE_CHOICES):
            self.snooze_combo.append_text(f"{sec // 60}m")
        self.snooze_combo.set_active(default_snooze_idx)
        self.snooze_combo.set_tooltip_text("Break duration")
        _set_accessible(
            self.snooze_combo,
            name="Break duration",
            description="Choose break duration before auto-resume",
        )
        self.snooze_combo.connect("changed", self._on_snooze_duration_changed)
        ctrl_box.pack_start(self.snooze_combo, False, False, 0)

        ctrl_box.pack_start(
            Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2
        )

        self.trust_btn = Gtk.Button.new_with_mnemonic("_Trust this app")
        self.trust_btn.set_tooltip_text(
            "Always treat the active application as on-task"
        )
        _set_accessible(
            self.trust_btn,
            description="Trust the currently active application",
        )
        self.trust_btn.connect("clicked", self._on_trust_app)
        ctrl_box.pack_start(self.trust_btn, False, False, 0)

        self.flag_btn = Gtk.Button.new_with_mnemonic("_Flag as distraction")
        self.flag_btn.set_tooltip_text(
            "Always treat the active application as a distraction"
        )
        _set_accessible(
            self.flag_btn,
            description="Flag the currently active application as a distraction",
        )
        self.flag_btn.connect("clicked", self._on_flag_app)
        ctrl_box.pack_start(self.flag_btn, False, False, 0)

        self.trust_keyword_btn = Gtk.Button.new_with_mnemonic("Trust _keyword")
        self.trust_keyword_btn.set_no_show_all(True)
        self.trust_keyword_btn.hide()
        self.trust_keyword_btn.set_tooltip_text(
            "Trust the blocking keyword so it no longer counts as a distraction"
        )
        _set_accessible(
            self.trust_keyword_btn,
            name="Trust keyword",
            description="Add the blocking keyword to trusted keywords",
        )
        self.trust_keyword_btn.connect("clicked", self._on_trust_keyword)
        ctrl_box.pack_start(self.trust_keyword_btn, False, False, 0)

        self.quit_btn = Gtk.Button.new_with_mnemonic("_Quit")
        self.quit_btn.set_tooltip_text(
            "Stop monitoring and exit Focus Guard (Ctrl+Q)"
        )
        _set_accessible(
            self.quit_btn,
            name="Quit Focus Guard",
            description="Stop monitoring and exit Focus Guard",
        )
        self.quit_btn.connect("clicked", self._on_quit_clicked)
        ctrl_box.pack_end(self.quit_btn, False, False, 0)
        self._update_app_buttons()
        vbox.pack_start(ctrl_box, False, False, 0)

        fb_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.fb_row = fb_row
        summary_btn = Gtk.Button.new_with_mnemonic("Focus summar_y…")
        summary_btn.set_tooltip_text(
            "View today's and 7-day focus summary"
        )
        _set_accessible(
            summary_btn,
            description="Open dialog showing focus summary from activity logs",
        )
        summary_btn.connect("clicked", self._on_show_summary)
        fb_row.pack_start(summary_btn, False, False, 0)

        manage_btn = Gtk.Button.new_with_mnemonic("_Manage rules…")
        manage_btn.set_tooltip_text(
            "View and remove saved trusted or flagged rules"
        )
        _set_accessible(
            manage_btn,
            description="Open dialog to manage saved app and keyword rules",
        )
        manage_btn.connect("clicked", self._on_manage_rules)
        fb_row.pack_start(manage_btn, False, False, 0)

        updates_btn = Gtk.Button.new_with_mnemonic("_Updates")
        _updates_target = resolve_updates_target(
            sys.platform, portable=False, debian_family=is_debian_family()
        )
        updates_btn.set_tooltip_text(
            f"{_updates_target['tooltip']} (opens the Releases page if that fails)"
        )
        _set_accessible(
            updates_btn,
            description=(
                f"{_updates_target['tooltip']} (falls back to the GitHub Releases page)"
            ),
        )
        updates_btn.connect("clicked", self._on_open_updates)
        fb_row.pack_start(updates_btn, False, False, 0)
        self.updates_btn = updates_btn

        self.undo_btn = Gtk.Button(label="Undo")
        self.undo_btn.set_tooltip_text(
            "Undo the last Trust or Flag rule change (Ctrl+Z)"
        )
        self.undo_btn.set_no_show_all(True)
        self.undo_btn.hide()
        _set_accessible(
            self.undo_btn,
            name="Undo last rule change",
            description="Restore rules from before the last Trust or Flag action",
        )
        self.undo_btn.connect("clicked", self._on_undo_rule)
        fb_row.pack_start(self.undo_btn, False, False, 0)

        # help menu (secondary bar)
        self.help_btn = Gtk.MenuButton.new()
        self.help_btn.set_label("_Help")
        self.help_btn.set_use_underline(True)
        self.help_btn.set_tooltip_text(
            "Tutorial, FAQ, keyboard shortcuts, changelog, documentation, and About"
        )
        _set_accessible(
            self.help_btn,
            name="Help",
            description="Open help: tutorial, FAQ, shortcuts, changelog, documentation, about",
        )
        help_pop = Gtk.Popover()
        help_pop.set_border_width(8)
        help_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for label, accessible_name, callback in (
            ("Tutorial…", "Tutorial", self._on_show_tutorial),
            ("FAQ…", "FAQ", self._on_show_faq),
            ("Keyboard shortcuts…", "Keyboard shortcuts", self._on_show_shortcuts),
            ("Changelog…", "Changelog", self._on_show_changelog),
            ("Documentation", "Documentation", self._on_open_docs),
            ("About Focus Guard…", "About Focus Guard", self._on_about),
        ):
            item = Gtk.Button(label=label)
            _set_accessible(item, name=accessible_name)
            item.connect("clicked", callback)
            help_box.pack_start(item, False, False, 0)
            attr = {
                "Tutorial…": "help_tutorial_btn",
                "FAQ…": "help_faq_btn",
                "Keyboard shortcuts…": "help_shortcuts_btn",
                "Changelog…": "help_changelog_btn",
                "Documentation": "help_docs_btn",
                "About Focus Guard…": "help_about_btn",
            }[label]
            setattr(self, attr, item)
        help_box.show_all()
        help_pop.add(help_box)
        self.help_btn.set_popover(help_pop)
        self.help_popover = help_pop
        fb_row.pack_end(self.help_btn, False, False, 0)

        # progressive-disclosure settings popover
        self.notify_chk = Gtk.CheckButton.new_with_mnemonic("_Notifications")
        self.notify_chk.set_active(self.notify_enabled)
        self.notify_chk.set_tooltip_text(
            "Show desktop notifications when straying from task"
        )
        _set_accessible(
            self.notify_chk,
            description="Enable or disable desktop notifications for drift alerts",
        )
        self.notify_chk.connect("toggled", self._on_notify_toggled)

        self.nudge_chk = Gtk.CheckButton(label="Show nudge card")
        self.nudge_chk.set_active(self.nudge_enabled)
        self.nudge_chk.set_tooltip_text(
            "Show an always-on-top Focus Guard card when straying from task"
        )
        _set_accessible(
            self.nudge_chk,
            description="Enable or disable the on-screen drift nudge card",
        )
        self.nudge_chk.connect("toggled", self._on_nudge_toggled)

        self.sound_chk = Gtk.CheckButton.new_with_mnemonic("S_ound")
        self.sound_chk.set_active(self.sound)
        self.sound_chk.set_tooltip_text(
            "Play alert bell sound when straying from task"
        )
        _set_accessible(
            self.sound_chk,
            description="Enable or disable sound bell for drift alerts",
        )
        self.sound_chk.connect("toggled", self._on_sound_toggled)

        grace_lbl = Gtk.Label.new_with_mnemonic("Alert _delay:")
        self.grace_combo = Gtk.ComboBoxText()
        self._grace_values = [float(sec) for sec in GRACE_CHOICES]
        if not any(
            abs(value - self.grace_sec) < 1e-9 for value in self._grace_values
        ):
            self._grace_values.append(self.grace_sec)
        for sec in self._grace_values:
            self.grace_combo.append_text(f"{sec:g}s")
        closest_idx = min(
            range(len(self._grace_values)),
            key=lambda i: abs(self._grace_values[i] - self.grace_sec),
        )
        self.grace_combo.set_active(closest_idx)
        self.grace_combo.set_tooltip_text("Seconds off-task before alerting")
        _set_accessible(
            self.grace_combo,
            name="Alert delay",
            description="Select seconds off-task before alerting",
        )
        grace_lbl.set_mnemonic_widget(self.grace_combo)
        self.grace_combo.connect("changed", self._on_grace_changed)

        settings_btn = Gtk.MenuButton.new()
        settings_btn.set_label("_Settings")
        settings_btn.set_use_underline(True)
        settings_btn.set_tooltip_text(
            "Configure notifications, alert sound, and nudge delay"
        )
        _set_accessible(
            settings_btn,
            name="Settings",
            description="Open settings for notifications, sound, and nudge delay",
        )
        settings_pop = Gtk.Popover()
        settings_pop.set_border_width(10)
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.alerts_heading = Gtk.Label(label=SETTINGS_HEADING_ALERTS)
        self.alerts_heading.set_xalign(0.0)
        self.alerts_heading.set_can_focus(False)
        _add_style_class(self.alerts_heading, "fg-hint-title")
        pop_box.pack_start(self.alerts_heading, False, False, 0)
        pop_box.pack_start(self.notify_chk, False, False, 0)
        pop_box.pack_start(self.nudge_chk, False, False, 0)
        pop_box.pack_start(self.sound_chk, False, False, 0)
        delay_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        delay_row.pack_start(grace_lbl, False, False, 0)
        delay_row.pack_start(self.grace_combo, False, False, 0)
        pop_box.pack_start(delay_row, False, False, 0)
        self.startup_heading = Gtk.Label(label=SETTINGS_HEADING_STARTUP)
        self.startup_heading.set_xalign(0.0)
        self.startup_heading.set_can_focus(False)
        _add_style_class(self.startup_heading, "fg-hint-title")
        pop_box.pack_start(self.startup_heading, False, False, 0)
        self.close_to_tray_chk = Gtk.CheckButton.new_with_mnemonic(
            "Clos_e window hides to tray"
        )
        self.close_to_tray_chk.set_active(self._close_to_tray_enabled())
        self.close_to_tray_chk.set_tooltip_text(
            "When off, the window close button exits Focus Guard instead of "
            "hiding to the tray"
        )
        _set_accessible(
            self.close_to_tray_chk,
            name="Close window hides to tray",
            description="Keep Focus Guard running in the tray when the window is closed; off means closing quits",
        )
        self.close_to_tray_chk.connect(
            "toggled", self._on_close_to_tray_toggled
        )
        pop_box.pack_start(self.close_to_tray_chk, False, False, 0)
        self.autostart_label = Gtk.Label(
            label=diagnostics.autostart_status_text(
                diagnostics.autostart_enabled()
            )
        )
        self.autostart_label.set_xalign(0.0)
        self.autostart_label.set_line_wrap(True)
        self.autostart_label.set_can_focus(False)
        _add_style_class(self.autostart_label, "fg-muted")
        _add_style_class(self.autostart_label, "fg-meta")
        _set_accessible(self.autostart_label, name="Autostart status")
        pop_box.pack_start(self.autostart_label, False, False, 0)
        self.tips_heading = Gtk.Label(label=SETTINGS_HEADING_TIPS)
        self.tips_heading.set_xalign(0.0)
        self.tips_heading.set_can_focus(False)
        _add_style_class(self.tips_heading, "fg-hint-title")
        pop_box.pack_start(self.tips_heading, False, False, 0)
        self.show_hint_btn = Gtk.Button(label="Show first-run tips")
        self.show_hint_btn.set_tooltip_text("Show the first-run tips card again")
        _set_accessible(
            self.show_hint_btn,
            name="Show first-run tips",
            description="Show the first-run tips card again",
        )
        self.show_hint_btn.connect("clicked", self._on_show_hint)
        pop_box.pack_start(self.show_hint_btn, False, False, 0)
        self.show_tutorial_btn = Gtk.Button(label="Show tutorial")
        self.show_tutorial_btn.set_tooltip_text("Open the Focus Guard tutorial again")
        _set_accessible(
            self.show_tutorial_btn,
            name="Show tutorial",
            description="Open the Focus Guard tutorial again",
        )
        self.show_tutorial_btn.connect("clicked", self._on_show_tutorial)
        pop_box.pack_start(self.show_tutorial_btn, False, False, 0)
        self.help_hint_label = Gtk.Label(
            label="Tutorial, FAQ, shortcuts, Changelog, Documentation, and About are under Help."
        )
        self.help_hint_label.set_xalign(0.0)
        self.help_hint_label.set_line_wrap(True)
        self.help_hint_label.set_can_focus(False)
        _add_style_class(self.help_hint_label, "fg-muted")
        _add_style_class(self.help_hint_label, "fg-meta")
        _set_accessible(
            self.help_hint_label,
            name="Help location",
            description="Help menu holds tutorial, FAQ, shortcuts, changelog, documentation, and about",
        )
        pop_box.pack_start(self.help_hint_label, False, False, 0)
        pop_box.show_all()
        settings_pop.add(pop_box)
        settings_btn.set_popover(settings_pop)
        self.settings_btn = settings_btn
        fb_row.pack_end(settings_btn, False, False, 0)
        vbox.pack_start(fb_row, False, False, 0)

        # starter goal presets for first-time users (compact secondary bar)
        preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.preset_row = preset_row
        preset_lbl = Gtk.Label(label="Quick start:")
        _add_style_class(preset_lbl, "fg-muted")
        preset_row.pack_start(preset_lbl, False, False, 0)
        self.preset_buttons = {}
        for label, goal in GOAL_PRESETS:
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(f"Set goal to: {goal}")
            _set_accessible(
                btn,
                name=f"Preset: {label}",
                description=f"Set goal to: {goal}",
            )
            btn.connect("clicked", lambda _w, g=goal: self._apply_preset(g))
            preset_row.pack_start(btn, False, False, 0)
            self.preset_buttons[label] = btn
        vbox.pack_start(preset_row, False, False, 0)
        self._update_preset_state()

        # task feedback label (separated from 1 Hz monitoring status)
        initial_feedback = (
            "Tip: Enter what you're working on above or pick a Quick start preset."
            if self.task_keywords == DEFAULT_TASK
            else ""
        )
        self.feedback = Gtk.Label(label=initial_feedback)
        self.feedback.set_xalign(0.0)
        self.feedback.set_line_wrap(True)
        self.feedback.set_selectable(True)
        self.feedback.set_can_focus(False)
        _set_accessible(self.feedback, name="Task feedback")
        vbox.pack_start(self.feedback, False, False, 0)
        if initial_feedback:
            self._set_feedback(initial_feedback, FEEDBACK_INFO)
        self._sync_goal_dirty_state()

        # collapsible activity log (TextView inside ScrolledWindow inside Expander)
        self.text = Gtk.TextView()
        self.text.set_editable(False)
        self.text.set_accepts_tab(False)
        self.text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text.set_monospace(True)
        _set_accessible(
            self.text,
            name="Recent activity log",
            description="Scrollable log of sampled windows and focus explanations",
        )
        buf = self.text.get_buffer()
        self._end_mark = buf.create_mark("end", buf.get_end_iter(), False)
        self.scw = Gtk.ScrolledWindow()
        self.scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scw.set_shadow_type(Gtk.ShadowType.IN)
        if hasattr(self.scw, "set_min_content_height"):
            self.scw.set_min_content_height(140)
        self.scw.add(self.text)

        self.expander = Gtk.Expander.new_with_mnemonic("Recent _activity")
        self.expander.set_expanded(False)
        self.expander.connect("notify::expanded", self._on_expander_toggled)
        _set_accessible(
            self.expander,
            name="Recent activity",
            description="Expand or collapse recent window activity log",
        )
        exp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.log_empty_label = Gtk.Label(label=ACTIVITY_EMPTY_TEXT)
        self.log_empty_label.set_xalign(0.0)
        self.log_empty_label.set_line_wrap(True)
        self.log_empty_label.set_selectable(True)
        self.log_empty_label.set_can_focus(False)
        _add_style_class(self.log_empty_label, "fg-muted")
        _add_style_class(self.log_empty_label, "fg-meta")
        _set_accessible(self.log_empty_label, name="Activity log empty state")
        exp_box.pack_start(self.log_empty_label, False, False, 0)
        exp_box.pack_start(self.scw, True, True, 0)
        self._update_log_empty_state()
        clear_btn = Gtk.Button.new_with_mnemonic("_Clear activity log")
        clear_btn.set_tooltip_text(
            "Clear the displayed activity log without resetting totals or drift detection"
        )
        _set_accessible(
            clear_btn,
            description="Clear the displayed activity log without resetting drift state",
        )
        clear_btn.connect("clicked", self._clear_activity_log)
        clear_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        clear_row.pack_end(clear_btn, False, False, 0)
        exp_box.pack_start(clear_row, False, False, 0)
        self.expander.add(exp_box)
        vbox.pack_start(self.expander, False, False, 0)

        # background worker threads (single collector owns signals' X11 handle;
        # alert worker keeps notify-send / paplay off the GTK main loop)
        threading.Thread(
            target=self._collector_loop, daemon=True, name="fg-collector"
        ).start()
        threading.Thread(
            target=self._alert_loop, daemon=True, name="fg-alert"
        ).start()

        # schedule periodic sampling (clamp so the timeout is never 0)
        interval = max(interval, 0.2)
        self._sample_timeout_id = GLib.timeout_add(
            int(interval * 1000), self._sample_cb
        )
        self._activation_timeout_id = GLib.timeout_add(
            1000, self._poll_show_request
        )

        self._tray = (
            self._init_tray() if Gdk.Screen.get_default() is not None else None
        )
        win.connect("delete-event", self._on_delete_event)
        win.connect("destroy", self._on_destroy)
        if start_minimized and self._tray is not None:
            self._set_feedback(
                MINIMIZED_TO_TRAY_MESSAGE,
                FEEDBACK_INFO,
            )
        else:
            win.show_all()
            self.task_entry.grab_focus()

    @property
    def task_keywords(self):
        return self.monitor.task_keywords

    @task_keywords.setter
    def task_keywords(self, value):
        self.monitor.task_keywords = value

    @property
    def task(self):
        return self.monitor.task

    @task.setter
    def task(self, value):
        self.monitor.task = value

    @property
    def rules(self):
        return self.monitor.rules

    @rules.setter
    def rules(self, value):
        self.monitor.rules = value

    @property
    def evaluator(self):
        return self.monitor.evaluator

    @evaluator.setter
    def evaluator(self, value):
        self.monitor.evaluator = value

    @property
    def detector(self):
        return self.monitor.detector

    @detector.setter
    def detector(self, value):
        self.monitor.detector = value

    @property
    def prev_alert(self):
        return self.monitor.prev_alert

    @prev_alert.setter
    def prev_alert(self, value):
        self.monitor.prev_alert = value

    @property
    def prev_state(self):
        return self.monitor.prev_state

    @prev_state.setter
    def prev_state(self, value):
        self.monitor.prev_state = value

    def _poll_show_request(self):
        """Present the window when another launch asked this instance to show."""
        if self._stopped:
            return False
        if state.consume_show_request(min_ts=self._started_at):
            self._show_window()
        return True

    def _sample_cb(self):
        if self._stopped:
            return False
        if self._paused:
            return True
        if not self._collecting:
            self._collecting = True
            try:
                self._collect_q.put_nowait((self._generation,))
            except queue.Full:
                self._collecting = False
        return True

    def _apply_window_icon(self):
        """Use the installed shield icon, falling back to a themed icon."""
        if _theme_has_icon(icons.BASE_ICON_NAME):
            self.win.set_icon_name(icons.BASE_ICON_NAME)
            return
        base_path = icons.base_icon_path()
        if base_path:
            try:
                self.win.set_icon_from_file(base_path)
                return
            except Exception:
                pass
        self.win.set_icon_name("preferences-system-time")

    def _resolve_tray_icon(self, badge_cls, fallback="appointment-soon"):
        """Resolve a branded state icon ref (theme name or absolute SVG path)."""
        name = icons.state_icon_name(badge_cls)
        if _theme_has_icon(name):
            return name
        path = icons.state_icon_path(badge_cls)
        if path:
            return path
        return fallback

    def _new_status_icon(self, icon_ref):
        """Create a Gtk.StatusIcon from a theme name or absolute SVG path."""
        if os.path.isabs(icon_ref) and hasattr(Gtk.StatusIcon, "new_from_file"):
            return Gtk.StatusIcon.new_from_file(icon_ref)
        return Gtk.StatusIcon.new_from_icon_name(icon_ref)

    def _init_tray(self):
        """Initialize an optional system tray icon (AppIndicator3 or StatusIcon)."""
        initial_icon = self._resolve_tray_icon("fg-paused", "appointment-soon")
        try:
            menu = Gtk.Menu()
            show_item = Gtk.MenuItem(label="Show / Hide Window")
            show_item.connect("activate", self._toggle_window_visibility)
            menu.append(show_item)

            pause_item = Gtk.MenuItem(label="Pause monitoring")
            pause_item.connect("activate", self._tray_toggle_pause)
            menu.append(pause_item)

            snooze_item = Gtk.MenuItem(label="Break 5m")
            snooze_item.connect("activate", self._on_snooze_clicked)
            menu.append(snooze_item)

            quit_item = Gtk.MenuItem(label="Quit")
            quit_item.connect("activate", self._request_quit)
            menu.append(quit_item)

            self._tray_show_item = show_item
            self._tray_pause_item = pause_item
            self._tray_snooze_item = snooze_item
            self._update_tray_labels()
            menu.show_all()
        except Exception:
            self._tray_show_item = None
            self._tray_pause_item = None
            self._tray_snooze_item = None
            return None

        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3

            indicator = AyatanaAppIndicator3.Indicator.new(
                "focus-guard",
                initial_icon,
                AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS,
            )
            indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
            indicator.set_menu(menu)
            if hasattr(indicator, "set_title"):
                indicator.set_title("Focus Guard")
            return {
                "kind": "indicator",
                "indicator": indicator,
                "menu": menu,
                "indicator_passive": AyatanaAppIndicator3.IndicatorStatus.PASSIVE,
            }
        except Exception:
            pass

        try:
            status_icon = self._new_status_icon(initial_icon)
            status_icon.set_tooltip_text("Focus Guard — On task")
            status_icon.set_visible(True)
            status_icon.connect("activate", self._toggle_window_visibility)
            status_icon.connect(
                "popup-menu",
                lambda icon, button, activate_time: menu.popup(
                    None,
                    None,
                    Gtk.StatusIcon.position_menu,
                    icon,
                    button,
                    activate_time,
                ),
            )
            return {
                "kind": "status_icon",
                "status_icon": status_icon,
                "menu": menu,
            }
        except Exception:
            self._tray_show_item = None
            self._tray_pause_item = None
            self._tray_snooze_item = None
            return None

    def _update_tray(self, tooltip, icon_name="appointment-soon"):
        """Update the tray icon and tooltip if a tray handle is active."""
        if not self._tray:
            return
        kind = self._tray.get("kind")
        if kind == "indicator":
            ind = self._tray["indicator"]
            if icon_name:
                if hasattr(ind, "set_icon_full"):
                    ind.set_icon_full(icon_name, tooltip)
                else:
                    ind.set_icon(icon_name)
            if hasattr(ind, "set_title"):
                ind.set_title(tooltip)
        elif kind == "status_icon":
            icon = self._tray["status_icon"]
            if icon_name:
                if os.path.isabs(icon_name) and hasattr(icon, "set_from_file"):
                    icon.set_from_file(icon_name)
                else:
                    icon.set_from_icon_name(icon_name)
            icon.set_tooltip_text(tooltip)

    def _update_tray_labels(self):
        """Sync tray menu item labels with current visibility, pause, and break state."""
        if self._tray_show_item is not None:
            visible = True
            if hasattr(self, "win") and hasattr(self.win, "get_visible"):
                visible = bool(self.win.get_visible())
            self._tray_show_item.set_label(
                "Hide Window" if visible else "Show Window"
            )
        if self._tray_pause_item is not None:
            self._tray_pause_item.set_label(
                "Resume monitoring" if self._paused else "Pause monitoring"
            )
        snoozed = self.monitor.snooze_remaining() > 0
        if hasattr(self, "snooze_btn"):
            self.snooze_btn.set_label(
                "End _Break" if snoozed else self._break_btn_label()
            )
        if self._tray_snooze_item is not None:
            self._tray_snooze_item.set_label(
                "End Break" if snoozed else self._tray_break_label()
            )

    def _cleanup_tray(self):
        """Hide or deactivate the tray icon before quitting."""
        if not self._tray:
            return
        kind = self._tray.get("kind")
        if kind == "status_icon":
            self._tray["status_icon"].set_visible(False)
        elif kind == "indicator":
            ind = self._tray["indicator"]
            if hasattr(ind, "set_status") and "indicator_passive" in self._tray:
                ind.set_status(self._tray["indicator_passive"])
        self._tray = None
        self._tray_show_item = None
        self._tray_pause_item = None
        self._tray_snooze_item = None

    def _hide_to_tray(self):
        """Hide the main window to the tray and inform the user."""
        self.win.hide()
        self._set_feedback(MINIMIZED_TO_TRAY_MESSAGE, FEEDBACK_INFO)
        self._update_tray_labels()

    def _show_window(self):
        """Restore and present the main window from the tray."""
        self.win.show_all()
        if hasattr(self.win, "deiconify"):
            self.win.deiconify()
        self.win.present()
        if hasattr(self.win, "present_with_time"):
            self.win.present_with_time(getattr(Gdk, "CURRENT_TIME", 0))
        self._update_tray_labels()

    def _toggle_window_visibility(self, *_args):
        """Toggle main window visibility from the tray menu or icon click."""
        if self.win.get_visible():
            self._hide_to_tray()
        else:
            self._show_window()

    def _set_pause_btn_active(self, active):
        """Programmatically set pause_btn state without triggering duplicate toggled work."""
        self._updating_pause_btn = True
        try:
            self.pause_btn.set_active(bool(active))
        finally:
            self._updating_pause_btn = False

    def _tray_toggle_pause(self, *_args):
        """Toggle the Pause monitoring button from the tray menu."""
        target = not self._paused
        self._set_pause_btn_active(target)
        if self._paused != target:
            self._on_pause_toggled(self.pause_btn)

    def _accel_focus_goal(self, *_args):
        self.task_entry.grab_focus()
        select_region = getattr(self.task_entry, "select_region", None)
        if callable(select_region):
            select_region(0, len(self.task_entry.get_text()))
        return True

    def _accel_toggle_pause(self, *_args):
        self._tray_toggle_pause()
        return True

    def _accel_show_tutorial(self, *_args):
        self._on_show_tutorial()
        return True

    def _accel_toggle_break(self, *_args):
        self._on_snooze_clicked()
        return True

    def _accel_toggle_compact(self, *_args):
        target = not self._compact
        self._updating_compact_btn = True
        try:
            self.compact_btn.set_active(target)
        finally:
            self._updating_compact_btn = False
        if self._compact != target:
            self._on_compact_toggled(self.compact_btn)
        return True

    def _sync_hint_visibility(self):
        """Show the first-run hint only when not dismissed or in Compact HUD."""
        show = (not self._hint_dismissed) and (not self._compact)
        self.hint_card.set_no_show_all(not show)
        if show:
            # show_all() is required: children skipped by an earlier show_all()
            # while no_show_all was set never receive the visible flag.
            self.hint_card.show_all()
        else:
            self.hint_card.hide()

    def _on_dismiss_hint(self, *_args):
        self._hint_dismissed = True
        self._persist_setting("first_run_hint_dismissed", True)
        self._sync_hint_visibility()

    def _on_show_hint(self, *_args):
        self._hint_dismissed = False
        persisted = self._persist_setting("first_run_hint_dismissed", False)
        self._sync_hint_visibility()
        if persisted:
            self._set_feedback("First-run tips shown", FEEDBACK_SUCCESS)
        return False

    def _maybe_warn_persist_error(self, now_mono):
        """Throttled feedback when state/log persistence fails mid-session."""
        err = getattr(self.monitor, "last_persist_error", None)
        if not isinstance(err, OSError):
            return False
        last = getattr(self, "_last_persist_warning_ts", None)
        if last is not None and (float(now_mono) - last) < PERSIST_WARNING_SEC:
            return False
        self._last_persist_warning_ts = float(now_mono)
        self._set_feedback(
            "Couldn't save Focus Guard data — monitoring continues",
            FEEDBACK_WARNING,
        )
        return True

    def _on_compact_toggled(self, btn):
        if self._updating_compact_btn:
            return
        compact = bool(btn.get_active())
        self._compact = compact
        for widget in (self.preset_row, self.fb_row, self.expander):
            if compact:
                widget.hide()
            else:
                widget.show()
        self._sync_hint_visibility()

    def _on_expander_toggled(self, exp, _param=None):
        expanded = bool(exp.get_expanded())
        if hasattr(self._vbox, "set_child_packing"):
            self._vbox.set_child_packing(
                exp, expanded, expanded, 0, Gtk.PackType.START
            )

    def _has_unsaved_goal_edit(self):
        return bool(getattr(self, "_goal_dirty", False)) or (
            self.task_entry.get_text().strip() != self.task_keywords.strip()
        )

    def _nudge_is_active(self):
        nudge = self._nudge
        if nudge is None:
            return False
        visible = getattr(nudge, "_visible", None)
        if visible is not None:
            return bool(visible)
        return bool(getattr(nudge, "visible", False))

    def _set_rule_undo(self, snapshot, label, reset_to_on_task):
        self._rule_undo = {
            "snapshot": snapshot,
            "label": label,
            "reset_to_on_task": bool(reset_to_on_task),
        }
        self.undo_btn.set_tooltip_text(f"Undo: {label} (Ctrl+Z)")
        _set_accessible(
            self.undo_btn,
            name="Undo last rule change",
            description=f"Undo rule change: {label}",
        )
        self.undo_btn.set_no_show_all(True)
        self.undo_btn.show_all()

    def _clear_rule_undo(self):
        self._rule_undo = None
        self.undo_btn.hide()

    def _accel_undo_rule(self, *_args):
        return self._on_undo_rule()

    def _on_undo_rule(self, *_args):
        undo = getattr(self, "_rule_undo", None)
        if not undo:
            self._set_feedback("Nothing to undo", FEEDBACK_INFO)
            return False
        label = undo.get("label", "rule change")
        try:
            self.rules.restore(undo["snapshot"])
        except (OSError, ValueError) as exc:
            self._set_feedback(f"Couldn't save rules — {exc}", FEEDBACK_ERROR)
            return False
        self._clear_rule_undo()
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=False)
        self._set_feedback(f"Undone: {label}", FEEDBACK_SUCCESS)
        return True

    def _accel_escape_hide(self, *_args):
        if self._has_unsaved_goal_edit():
            self.task_entry.set_text(self.task_keywords)
            self._sync_goal_dirty_state()
            self._set_feedback("Edits reverted", FEEDBACK_SUCCESS)
            return True
        if self._nudge_is_active():
            self._dismiss_nudge()
            return True
        if self._tray is not None:
            self._hide_to_tray()
            return True
        return False

    def _accel_focus_nudge(self, *_args):
        if not self._nudge_is_active():
            return False
        focus_card = getattr(self._nudge, "focus_card", None)
        if callable(focus_card):
            return bool(focus_card())
        return False

    def _close_to_tray_enabled(self):
        value = self._settings.get("close_to_tray", True)
        return value if isinstance(value, bool) else True

    def _on_close_to_tray_toggled(self, btn):
        value = bool(btn.get_active())
        persisted = self._persist_setting("close_to_tray", value)
        if persisted:
            self._set_feedback(
                "Window close hides to tray"
                if value
                else "Window close quits Focus Guard",
                FEEDBACK_SUCCESS,
            )

    def _confirm_discard_goal_edit(self):
        """Ask before quitting with an unsaved goal edit; True = discard & quit."""
        dialog = Gtk.Dialog(
            title="Unsaved goal change",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(420, -1)
        dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("_Discard and quit", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        content = dialog.get_content_area()
        content.set_border_width(12)
        label = Gtk.Label(
            label=(
                "Your typed goal hasn't been applied.\n"
                "Press Set Goal to apply it, or discard it and quit."
            )
        )
        label.set_line_wrap(True)
        label.set_xalign(0.0)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.ACCEPT

    def _cancel_quit_with_unsaved_goal(self):
        self._set_feedback(
            "Unsaved goal — press Set Goal to apply or Esc to revert",
            FEEDBACK_WARNING,
        )
        self.task_entry.grab_focus()

    def _request_quit(self, *_args):
        """Quit path that guards an unsaved goal edit before shutting down."""
        if self._stopped:
            return True
        if self._has_unsaved_goal_edit() and not self._confirm_discard_goal_edit():
            self._cancel_quit_with_unsaved_goal()
            return False
        self._on_destroy()
        return True

    def _on_quit_clicked(self, *_args):
        self._request_quit()

    def _on_delete_event(self, *_args):
        """Hide to tray on window close when enabled and a tray is active."""
        if self._tray is not None and self._close_to_tray_enabled():
            self._hide_to_tray()
            return True
        if self._has_unsaved_goal_edit() and not self._confirm_discard_goal_edit():
            self._cancel_quit_with_unsaved_goal()
            return True
        return False

    def _on_destroy(self, *_args):
        if self._stopped:
            return True
        self._stopped = True
        if self._nudge is not None:
            try:
                self._nudge.destroy()
            except Exception:
                pass
            self._nudge = None
        seen_sources = []
        for attr in ("_sample_timeout_id", "_activation_timeout_id"):
            timeout_id = getattr(self, attr, None)
            if timeout_id is None:
                continue
            setattr(self, attr, None)
            if any(timeout_id is seen for seen in seen_sources):
                continue
            seen_sources.append(timeout_id)
            try:
                if (
                    not isinstance(timeout_id, int)
                    or GLib.MainContext.default().find_source_by_id(timeout_id)
                    is not None
                ):
                    GLib.source_remove(timeout_id)
            except Exception:
                pass
        for q in (self._collect_q, self._alert_q):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
            try:
                q.put_nowait(None)
            except queue.Full:
                pass
        self._cleanup_tray()
        try:
            self.monitor.mark_stopped()
        except Exception:
            pass
        if getattr(self, "win", None) is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
        if Gtk.main_level() > 0:
            Gtk.main_quit()
        return True

    def _apply_css(self):
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(_CSS)
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _set_hero_style(self, cls_name):
        ctx_fn = getattr(self.hero_state, "get_style_context", None)
        if ctx_fn is None:
            return
        ctx = ctx_fn()
        if ctx is None:
            return
        for name in _HERO_CLASSES:
            ctx.remove_class(name)
        if cls_name:
            ctx.add_class(cls_name)

    def _set_grace_bar_style(self, cls_name):
        ctx_fn = getattr(self.grace_bar, "get_style_context", None)
        if ctx_fn is None:
            return
        ctx = ctx_fn()
        if ctx is None:
            return
        for name in ("fg-grace-bar", "fg-strayed-bar"):
            ctx.remove_class(name)
        if cls_name:
            ctx.add_class(cls_name)

    @staticmethod
    def _format_duration(sec):
        sec = max(0, int(sec))
        if sec < 60:
            return f"{sec}s"
        return f"{sec // 60}m"

    def _format_session_text(self):
        focused_str = self._format_duration(self._focused_sec)
        off_str = self._format_duration(self._off_sec)
        alert_word = "alert" if self._alert_count == 1 else "alerts"
        return (
            f"Session: {focused_str} focused · {off_str} off-task"
            f" · {self._alert_count} {alert_word}"
        )

    def _update_session_label(self):
        self.session_label.set_label(self._format_session_text())

    def _update_elapsed(self, now_mono):
        if self._session_started_mono is None:
            self._session_started_mono = float(now_mono)
        self._session_elapsed_sec = max(
            0.0, float(now_mono) - self._session_started_mono
        )
        self.elapsed_label.set_label(
            "Monitored " + self._format_duration(self._session_elapsed_sec)
        )

    def _update_log_empty_state(self):
        empty = not self.items
        self.log_empty_label.set_no_show_all(not empty)
        if empty:
            self.log_empty_label.show_all()
        else:
            self.log_empty_label.hide()

    @staticmethod
    def _truncate_app_name(name, max_len=18):
        if len(name) <= max_len:
            return name
        return name[: max_len - 1] + "…"

    def _current_keyword_blocker(self):
        return keyword_blocker(getattr(self, "_last_result", None))

    def _update_app_buttons(self):
        app_name = self._current_app_name()
        has_app = bool(app_name)
        blocker = self._current_keyword_blocker()
        if has_app:
            display = self._truncate_app_name(app_name)
            all_rules = self.rules.list_rules()
            low = app_name.lower()
            is_trusted = low in {r.lower() for r in all_rules.get("trusted_apps", ())}
            is_flagged = low in {r.lower() for r in all_rules.get("flagged_apps", ())}
            if blocker:
                self.trust_btn.set_label(f'_Trust "{display}" (blocked)')
            elif is_trusted:
                self.trust_btn.set_label(f'_Trust "{display}" (Trusted ✓)')
            else:
                self.trust_btn.set_label(f'_Trust "{display}"')
            if is_flagged:
                self.flag_btn.set_label(f'_Flag "{display}" (Flagged)')
            else:
                self.flag_btn.set_label(f'_Flag "{display}"')
        else:
            self.trust_btn.set_label("_Trust this app")
            self.flag_btn.set_label("_Flag as distraction")
        if blocker:
            hint = (
                f"Blocked by keyword '{blocker}' — trusting the app can't "
                "override it. Use Trust keyword (or Manage rules) to trust "
                "the keyword, or change your goal."
            )
            self.trust_btn.set_tooltip_text(hint)
            _set_accessible(
                self.trust_btn,
                name=f"Trust this app blocked by keyword {blocker}",
                description=hint,
            )
            self.trust_keyword_btn.set_label(
                f'Trust _keyword "{blocker}"'
            )
            self.trust_keyword_btn.set_tooltip_text(
                f"Trust keyword '{blocker}' so it no longer counts as a "
                "distraction (undo with Ctrl+Z)"
            )
            _set_accessible(
                self.trust_keyword_btn,
                name=f"Trust keyword {blocker}",
                description=(
                    f"Add keyword '{blocker}' to trusted keywords so it no "
                    "longer blocks trust"
                ),
            )
            self.trust_keyword_btn.set_no_show_all(True)
            self.trust_keyword_btn.show_all()
        else:
            self.trust_btn.set_tooltip_text(
                "Always treat the active application as on-task"
            )
            _set_accessible(
                self.trust_btn,
                description="Trust the currently active application",
            )
            self.trust_keyword_btn.hide()
        self.trust_btn.set_sensitive(has_app and not blocker)
        self.flag_btn.set_sensitive(has_app)

    def _set_hero_state(self, text):
        if text != self._last_hero_state:
            self._last_hero_state = text
            self.hero_state.set_label(text)

    def _set_why(self, reason):
        text = reason if reason.startswith("Why: ") else f"Why: {reason}"
        if text != self._last_why_text:
            self._last_why_text = text
            self.why_label.set_label(text)

    def _set_window(self, text):
        if text != self._last_window_text:
            self._last_window_text = text
            self.window_label.set_label(text)

    def _set_title_state(self, state_label):
        title = "focus-guard %s — %s" % (diagnostics.app_version(), state_label)
        if title != self._last_title:
            self._last_title = title
            self.win.set_title(title)

    def _hide_alert_banner(self):
        self.alert_banner.set_label("")
        self.alert_banner.hide()

    def _present_nudge(self, copy):
        if not self.nudge_enabled or self._stopped:
            return False
        try:
            if self._nudge is None:
                self._nudge = NudgeWindow(
                    Gtk,
                    Gdk,
                    on_back=self._dismiss_nudge,
                    on_trust=self._trust_from_nudge,
                    on_break=self._break_from_nudge,
                )
            return bool(self._nudge.show_copy(copy))
        except Exception:
            return False

    def _hide_nudge(self, reset=False):
        if self._nudge is not None:
            try:
                self._nudge.hide()
            except Exception:
                pass
        if reset and hasattr(self, "_nudge_episode"):
            self._nudge_episode.clear()

    def _dismiss_nudge(self, *_args):
        self._nudge_episode.on_dismiss()
        self._hide_nudge()
        return False

    def _trust_from_nudge(self, *_args):
        return self._on_trust_app()

    def _break_from_nudge(self, *_args):
        self._start_snooze()
        self._hide_nudge()
        return False

    def _apply_visual_state(
        self,
        hero_text,
        why_text,
        title_state,
        badge_cls,
        tray_icon,
        tray_tip,
        show_banner=False,
        banner_text="",
        show_grace=False,
        grace_frac=0.0,
        grace_text="",
        hero_icon_name=None,
    ):
        """Apply synchronized status, banner, grace bar, title, and tray state."""
        self._set_hero_state(hero_text)
        self._set_hero_style(badge_cls)
        icon_name = hero_icon_name or {
            "fg-on": "emblem-default",
            "fg-grace": "dialog-warning",
            "fg-strayed": "dialog-error",
            "fg-paused": "media-playback-pause",
            "fg-snoozed": "appointment-soon",
        }.get(badge_cls, "appointment-soon")
        self.hero_icon.set_from_icon_name(icon_name, Gtk.IconSize.LARGE_TOOLBAR)
        self._set_why(why_text)
        self._set_title_state(title_state)
        if show_banner:
            self.alert_banner.set_label(banner_text)
            self.alert_banner.show()
        else:
            self._hide_alert_banner()
        if show_grace:
            self.grace_bar.set_fraction(grace_frac)
            self.grace_bar.set_text(grace_text)
            self.grace_bar.show()
        else:
            self.grace_bar.hide()
        resolved_tray_icon = self._resolve_tray_icon(badge_cls, tray_icon)
        self._update_tray(tray_tip, icon_name=resolved_tray_icon)
        self._update_tray_labels()
        if badge_cls != "fg-strayed":
            self._hide_nudge(reset=True)

    def _current_app_name(self):
        if not self._last_sample:
            return ""
        proc = (self._last_sample.get("proc") or "").strip()
        cls = (self._last_sample.get("cls") or "").strip()
        return proc or cls

    # -- UI handlers -------------------------------------------------
    def _on_pause_toggled(self, btn):
        if self._updating_pause_btn:
            return
        if btn.get_active():
            self._paused = True
            self._last_eval_ts = None
            btn.set_label("_Resume monitoring")
            self._apply_visual_state(
                hero_text="PAUSED",
                why_text="Monitoring paused by user",
                title_state="Paused",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip="Focus Guard — Paused",
                show_banner=False,
                show_grace=False,
            )
        else:
            self._paused = False
            self._last_eval_ts = None
            btn.set_label("_Pause monitoring")
            self._generation += 1
            rem = self.monitor.snooze_remaining()
            if rem > 0:
                mins = max(1, int((rem + 59) // 60))
                self.snooze_btn.set_label("End _Break")
                self._apply_visual_state(
                    hero_text="SNOOZED",
                    why_text=f"On break ({mins}m left)",
                    title_state="Snoozed",
                    badge_cls="fg-snoozed",
                    tray_icon="appointment-soon",
                    tray_tip=f"Focus Guard — Snoozed ({mins}m)",
                    show_banner=False,
                    show_grace=False,
                    hero_icon_name="appointment-soon",
                )
            else:
                self.snooze_btn.set_label(self._break_btn_label())
                self._apply_visual_state(
                    hero_text="ON TASK",
                    why_text="Monitoring resumed",
                    title_state="On task",
                    badge_cls="fg-on",
                    tray_icon="appointment-soon",
                    tray_tip="Focus Guard — On task",
                    show_banner=False,
                    show_grace=False,
                )

    def _selected_snooze_sec(self):
        """Return the currently selected break duration in seconds."""
        if hasattr(self, "snooze_combo"):
            text = (self.snooze_combo.get_active_text() or "").strip()
            if text.endswith("m"):
                try:
                    mins = int(text[:-1])
                    if mins > 0:
                        return mins * 60
                except ValueError:
                    pass
        return SNOOZE_SEC

    def _break_btn_label(self):
        mins = max(1, int(round(self._selected_snooze_sec() / 60)))
        return f"_Break {mins}m"

    def _tray_break_label(self):
        mins = max(1, int(round(self._selected_snooze_sec() / 60)))
        return f"Break {mins}m"

    def _on_snooze_duration_changed(self, _combo):
        sec = self._selected_snooze_sec()
        self._persist_setting("break_minutes", max(1, int(round(sec / 60))))
        if self.monitor.snooze_remaining() <= 0:
            self.snooze_btn.set_label(self._break_btn_label())
            self._update_tray_labels()

    def _start_snooze(self):
        """Start a break without cancelling an already-active one."""
        if self._stopped:
            return False
        if self.monitor.snooze_remaining() > 0:
            return False
        self._on_snooze_clicked()
        return False

    def _on_snooze_clicked(self, *_args):
        """Start or cancel an auto-resuming break."""
        if self.monitor.snooze_remaining() > 0:
            self.monitor.cancel_snooze()
            if self._paused:
                self._paused = False
                if self.pause_btn.get_active():
                    self._set_pause_btn_active(False)
                self.pause_btn.set_label("_Pause monitoring")
            self._last_eval_ts = None
            self.snooze_btn.set_label(self._break_btn_label())
            self._set_feedback("Break ended — monitoring resumed", FEEDBACK_SUCCESS)
            self._apply_visual_state(
                hero_text="ON TASK",
                why_text="Break ended — monitoring resumed",
                title_state="On task",
                badge_cls="fg-on",
                tray_icon="appointment-soon",
                tray_tip="Focus Guard — On task",
                show_banner=False,
                show_grace=False,
            )
        else:
            dur_sec = self._selected_snooze_sec()
            mins = max(1, int(round(dur_sec / 60)))
            self.monitor.start_snooze(dur_sec)
            if self._paused:
                self._paused = False
                if self.pause_btn.get_active():
                    self._set_pause_btn_active(False)
                self.pause_btn.set_label("_Pause monitoring")
            self._last_eval_ts = None
            self.snooze_btn.set_label("End _Break")
            self._set_feedback(
                f"Break started ({mins}m) — monitoring will auto-resume",
                FEEDBACK_SUCCESS,
            )
            self._apply_visual_state(
                hero_text=f"SNOOZED ({mins}m 00s)",
                why_text=f"On a {mins}-minute break — auto-resumes automatically",
                title_state="Snoozed",
                badge_cls="fg-snoozed",
                tray_icon="appointment-soon",
                tray_tip=f"Focus Guard — Snoozed ({mins}m 00s)",
                show_banner=False,
                show_grace=False,
                hero_icon_name="appointment-soon",
            )

    def _persist_setting(self, key, value):
        """Update in-memory settings and persist; warn and return False on failure."""
        self._settings[key] = value
        if not self._settings_path:
            return True
        try:
            settings_store.update_settings(self._settings_path, **{key: value})
        except (OSError, TypeError, ValueError):
            self._warn_settings_not_saved()
            return False
        return True

    def _set_feedback(self, text, kind=FEEDBACK_INFO, transient=False):
        """Set the single feedback line with a severity class (not color-only)."""
        if text:
            self.feedback.set_label(text)
        else:
            self.feedback.set_label("")
        ctx_fn = getattr(self.feedback, "get_style_context", None)
        ctx = ctx_fn() if callable(ctx_fn) else None
        if ctx is not None:
            for cls in (
                "fg-feedback-info",
                "fg-feedback-success",
                "fg-feedback-warning",
                "fg-feedback-error",
            ):
                try:
                    ctx.remove_class(cls)
                except Exception:
                    pass
            if text:
                try:
                    ctx.add_class(f"fg-feedback-{kind}")
                except Exception:
                    pass
        acc_fn = getattr(self.feedback, "get_accessible", None)
        acc = acc_fn() if callable(acc_fn) else None
        if acc is not None:
            try:
                label = {
                    FEEDBACK_ERROR: "Error",
                    FEEDBACK_WARNING: "Warning",
                    FEEDBACK_SUCCESS: "Success",
                }.get(kind, "Information")
                acc.set_description(f"{label}: {text}" if text else "Status message")
            except Exception:
                pass
        timeout_id = getattr(self, "_feedback_timeout_id", None)
        if timeout_id is not None:
            try:
                GLib.source_remove(timeout_id)
            except Exception:
                pass
            self._feedback_timeout_id = None
        if text and (transient or kind == FEEDBACK_SUCCESS):
            token = object()
            self._feedback_token = token

            def _clear():
                if getattr(self, "_feedback_token", None) is token:
                    self._feedback_timeout_id = None
                    self._feedback_token = None
                    self._set_feedback("")
                return False

            self._feedback_timeout_id = GLib.timeout_add(
                int(FEEDBACK_TRANSIENT_SEC * 1000), _clear
            )

    def _clear_feedback(self):
        self._set_feedback("")

    def _warn_settings_not_saved(self):
        self._set_feedback(SETTINGS_SAVE_WARNING, FEEDBACK_WARNING)

    def _on_notify_toggled(self, btn):
        self.notify_enabled = bool(btn.get_active())
        self._persist_setting("notify", self.notify_enabled)

    def _on_nudge_toggled(self, btn):
        self.nudge_enabled = bool(btn.get_active())
        self._persist_setting("show_nudge_card", self.nudge_enabled)
        if not self.nudge_enabled:
            self._hide_nudge(reset=True)

    def _on_sound_toggled(self, btn):
        self.sound = bool(btn.get_active())
        self._persist_setting("sound", self.sound)

    def _on_grace_changed(self, combo):
        idx = combo.get_active()
        values = getattr(self, "_grace_values", GRACE_CHOICES)
        if idx < 0 or idx >= len(values):
            return
        sec = float(values[idx])
        self.grace_sec = sec
        self.monitor.set_grace(sec)
        if self._persist_setting("grace_sec", sec):
            self._set_feedback(f"Alert delay set to {sec:g}s", FEEDBACK_SUCCESS)

    def _clear_activity_log(self, *_args):
        self.items.clear()
        self._last_log_key = None
        self._refresh_list()
        self._set_feedback(
            "Activity log cleared (totals and drift state unchanged)",
            FEEDBACK_SUCCESS,
        )

    def _sync_goal_dirty_state(self):
        current = self.task_entry.get_text().strip()
        dirty = current != self._active_task_text
        self.apply_btn.set_sensitive(dirty)
        ctx_fn = getattr(self.apply_btn, "get_style_context", None)
        ctx = ctx_fn() if ctx_fn is not None else None
        if ctx is not None:
            if dirty:
                ctx.add_class("suggested-action")
            else:
                ctx.remove_class("suggested-action")
        if dirty:
            self._goal_dirty = True
            if current:
                self._set_feedback(
                    "Unsaved goal — press Enter to apply", FEEDBACK_WARNING
                )
            else:
                self._set_feedback(
                    "Enter what you're working on, then press Enter to apply",
                    FEEDBACK_WARNING,
                )
        elif self._goal_dirty:
            self._goal_dirty = False
            self._set_feedback("")

    def _on_task_entry_changed(self, *_args):
        self._sync_goal_dirty_state()

    def _on_task_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            if not self._has_unsaved_goal_edit():
                return False
            self.task_entry.set_text(self.task_keywords)
            self._sync_goal_dirty_state()
            self._set_feedback("Edits reverted", FEEDBACK_SUCCESS)
            return True
        return False

    def _update_preset_state(self):
        """Highlight the preset matching the current applied goal, if any."""
        current = (self.task_keywords or "").strip()
        buttons = getattr(self, "preset_buttons", {})
        for label, goal in GOAL_PRESETS:
            btn = buttons.get(label)
            if btn is None:
                continue
            is_active = current == goal.strip()
            ctx_fn = getattr(btn, "get_style_context", None)
            if ctx_fn is not None:
                try:
                    ctx = ctx_fn()
                except Exception:
                    ctx = None
                if ctx is not None:
                    if is_active:
                        ctx.add_class("fg-preset-active")
                    else:
                        ctx.remove_class("fg-preset-active")
            btn.set_tooltip_text(
                f"Current goal preset: {goal}"
                if is_active
                else f"Set goal to: {goal}"
            )
            _set_accessible(
                btn,
                name=f"Preset: {label}",
                description=(
                    f"Current goal preset: {goal}"
                    if is_active
                    else f"Set goal to: {goal}"
                ),
            )

    def _apply_preset(self, goal):
        self.task_entry.set_text(goal)
        self._apply_task(None)

    def _apply_task(self, _):
        text = self.task_entry.get_text().strip()
        if not text:
            self._set_feedback(
                "Please enter what you're working on", FEEDBACK_ERROR
            )
            return
        if text == self.task_keywords:
            self._set_feedback(f"Goal unchanged: {text}", FEEDBACK_INFO)
            return
        try:
            self.monitor.set_task(text)
        except ValueError:
            self._set_feedback(
                "Please enter what you're working on", FEEDBACK_ERROR
            )
            return
        self._active_task_text = self.task_keywords
        persisted = self._persist_setting("task", self.task_keywords)
        self._sync_goal_dirty_state()
        self._update_preset_state()
        self._generation += 1
        self._last_log_key = None
        self._last_eval_ts = None
        self._update_session_label()
        if self._paused:
            self._apply_visual_state(
                hero_text="PAUSED",
                why_text="Goal updated; monitoring paused",
                title_state="Paused",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip="Focus Guard — Paused",
                show_banner=False,
                show_grace=False,
            )
        else:
            rem = self.monitor.snooze_remaining()
            if rem > 0:
                mins = max(1, int((rem + 59) // 60))
                self._apply_visual_state(
                    hero_text="SNOOZED",
                    why_text=f"Goal updated; on break ({mins}m left)",
                    title_state="Snoozed",
                    badge_cls="fg-snoozed",
                    tray_icon="appointment-soon",
                    tray_tip=f"Focus Guard — Snoozed ({mins}m)",
                    show_banner=False,
                    show_grace=False,
                    hero_icon_name="appointment-soon",
                )
            else:
                self._apply_visual_state(
                    hero_text="ON TASK",
                    why_text="Goal updated; waiting for next sample",
                    title_state="On task",
                    badge_cls="fg-on",
                    tray_icon="appointment-soon",
                    tray_tip="Focus Guard — On task",
                    show_banner=False,
                    show_grace=False,
                )
        self._last_result = None
        self._update_app_buttons()
        if persisted:
            self._set_feedback(
                f"Goal set — matching: {', '.join(self.task.tokens)}",
                FEEDBACK_SUCCESS,
            )
        else:
            self._warn_settings_not_saved()

    def _on_trust_app(self, *args):
        if self._stopped:
            return False
        blocker = self._current_keyword_blocker()
        if blocker:
            self._set_feedback(
                f"Blocked by keyword '{blocker}' — trusting the app can't "
                "override it. Use Trust keyword (or Manage rules) to trust "
                "the keyword, or change your goal.",
                FEEDBACK_WARNING,
            )
            return False
        app_name = (
            args[0]
            if args and isinstance(args[0], str) and args[0]
            else self._current_app_name()
        )
        if not app_name:
            self._set_feedback("No active app to trust", FEEDBACK_ERROR)
            return False
        snapshot = self.rules.list_rules()
        try:
            self.rules.remove_rule("flagged_apps", app_name)
            self.rules.trust_app(app_name)
        except OSError as exc:
            self._set_feedback(f"Couldn't save rules — {exc}", FEEDBACK_ERROR)
            self._update_app_buttons()
            return False
        self._set_rule_undo(snapshot, f"Trust '{app_name}'", True)
        self._set_feedback(f"Trusted app '{app_name}'", FEEDBACK_SUCCESS)
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=True)
        return False

    def _on_trust_keyword(self, *_args):
        if self._stopped:
            return False
        blocker = self._current_keyword_blocker()
        if not blocker:
            self._set_feedback("No blocking keyword to trust", FEEDBACK_INFO)
            return False
        snapshot = self.rules.list_rules()
        try:
            self.rules.remove_rule("flagged_keywords", blocker)
            self.rules.trust_keyword(blocker)
        except OSError as exc:
            self._set_feedback(f"Couldn't save rules — {exc}", FEEDBACK_ERROR)
            self._update_app_buttons()
            return False
        self._set_rule_undo(snapshot, f"Trust keyword '{blocker}'", True)
        self._set_feedback(
            f"Trusted keyword '{blocker}'", FEEDBACK_SUCCESS
        )
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=True)
        return False

    def _on_flag_app(self, *_args):
        app_name = self._current_app_name()
        if not app_name:
            self._set_feedback("No active app to flag", FEEDBACK_ERROR)
            return
        snapshot = self.rules.list_rules()
        try:
            self.rules.remove_rule("trusted_apps", app_name)
            self.rules.flag_app(app_name)
        except OSError as exc:
            self._set_feedback(f"Couldn't save rules — {exc}", FEEDBACK_ERROR)
            self._update_app_buttons()
            return
        self._set_rule_undo(snapshot, f"Flag '{app_name}'", False)
        self._set_feedback(
            f"Flagged app '{app_name}' as distraction", FEEDBACK_SUCCESS
        )
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=False)

    def _on_open_updates(self, *_args):
        current_time = getattr(Gdk, "CURRENT_TIME", 0)
        target = resolve_updates_target(
            sys.platform,
            portable=False,
            debian_family=is_debian_family(),
        )
        primary_url = target["url"]
        primary_text = target["feedback"]
        try:
            opened = Gtk.show_uri_on_window(
                self.win, primary_url, current_time
            )
        except Exception:
            opened = False
        if opened:
            self._set_feedback(primary_text, FEEDBACK_INFO)
            return True
        if primary_url != RELEASES_URL:
            try:
                opened = Gtk.show_uri_on_window(
                    self.win, RELEASES_URL, current_time
                )
            except Exception:
                opened = False
            if opened:
                self._set_feedback(
                    "Opened the GitHub Releases page to download the latest version",
                    FEEDBACK_INFO,
                )
                return True
        self._set_feedback(
            f"Could not open browser — visit {RELEASES_URL}", FEEDBACK_ERROR
        )
        return False

    def _on_manage_rules(self, *_args):
        dialog = Gtk.Dialog(
            title="Manage Rules",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(460, 360)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(10)

        scw = Gtk.ScrolledWindow()
        scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scw.add(rules_box)
        content.pack_start(scw, True, True, 0)

        status_label = Gtk.Label(label="")
        status_label.set_xalign(0.0)
        status_label.set_line_wrap(True)
        _set_accessible(
            status_label,
            name="Rules status",
            description="Status messages for rule changes",
        )

        kind_labels = (
            ("trusted_apps", "Trusted app"),
            ("flagged_apps", "Flagged app"),
            ("trusted_keywords", "Trusted keyword"),
            ("flagged_keywords", "Flagged keyword"),
        )
        remove_buttons = []

        def set_status(message):
            status_label.set_label(message)
            kind = FEEDBACK_INFO
            lower = str(message).lower()
            if "couldn't" in lower or "error" in lower or "failed" in lower:
                kind = FEEDBACK_ERROR
            elif "enter" in lower or "choose" in lower:
                kind = FEEDBACK_WARNING
            elif lower.startswith(("added", "removed")):
                kind = FEEDBACK_SUCCESS
            self._set_feedback(message, kind)

        def all_entries():
            all_rules = self.rules.list_rules()
            entries = []
            for kind, prefix in kind_labels:
                for val in all_rules.get(kind, ()):
                    entries.append((kind, prefix, val))
            return entries

        def current_scroll():
            get_adj = getattr(scw, "get_vadjustment", None)
            if not callable(get_adj):
                return None
            adj = get_adj()
            return adj.get_value() if adj is not None else None

        def restore_scroll(pos):
            if pos is None:
                return
            get_adj = getattr(scw, "get_vadjustment", None)
            if not callable(get_adj):
                return
            adj = get_adj()
            if adj is not None:
                adj.set_value(pos)

        def rebuild(focus_index=None, focus_entry=False):
            saved_scroll = current_scroll()
            for child in list(rules_box.get_children()):
                rules_box.remove(child)
            remove_buttons.clear()
            entries = all_entries()
            for row_index, (kind, prefix, val) in enumerate(entries):
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                lbl = Gtk.Label(label=f"{prefix}: {val}")
                lbl.set_xalign(0.0)
                rm_btn = Gtk.Button(label="Remove")
                _set_accessible(
                    rm_btn,
                    name=f"Remove {prefix.lower()}: {val}",
                    description=f"Remove {prefix.lower()} rule {val}",
                )

                def on_remove_rule(_b, k=kind, v=val, idx=row_index):
                    try:
                        self.rules.remove_rule(k, v)
                    except OSError as exc:
                        set_status(f"Couldn't save rules — {exc}")
                        rebuild(focus_index=idx)
                        self._update_app_buttons()
                        return
                    self._clear_rule_undo()
                    set_status(f"Removed rule: {v}")
                    remaining = len(all_entries())
                    if remaining == 0:
                        rebuild(focus_entry=True)
                    else:
                        rebuild(focus_index=min(idx, remaining - 1))
                    self._update_app_buttons()
                    self._reevaluate_last_sample(
                        reset_to_on_task=k.startswith("flagged_")
                    )

                rm_btn.connect("clicked", on_remove_rule)
                remove_buttons.append(rm_btn)
                row.pack_start(lbl, True, True, 0)
                row.pack_start(rm_btn, False, False, 0)
                rules_box.pack_start(row, False, False, 0)
            if not entries:
                empty_lbl = Gtk.Label(label="No custom rules saved yet.")
                empty_lbl.set_xalign(0.0)
                rules_box.pack_start(empty_lbl, False, False, 0)
            rules_box.show_all()
            restore_scroll(saved_scroll)
            if focus_index is not None and remove_buttons:
                idx = min(max(int(focus_index), 0), len(remove_buttons) - 1)
                remove_buttons[idx].grab_focus()
            elif focus_entry:
                rule_entry.grab_focus()

        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        kind_lbl = Gtk.Label.new_with_mnemonic("_Type:")
        kind_combo = Gtk.ComboBoxText()
        for _key, action_label in (
            ("trusted_apps", "Trust app"),
            ("flagged_apps", "Flag app"),
            ("trusted_keywords", "Trust keyword"),
            ("flagged_keywords", "Flag keyword"),
        ):
            kind_combo.append_text(action_label)
        kind_combo.set_active(0)
        _set_accessible(
            kind_combo,
            name="Rule type",
            description="Choose trust or flag for an app or keyword",
        )
        kind_lbl.set_mnemonic_widget(kind_combo)

        rule_lbl = Gtk.Label.new_with_mnemonic("_Value:")
        rule_entry = Gtk.Entry()
        rule_entry.set_placeholder_text("App name or keyword…")
        _set_accessible(
            rule_entry,
            name="Rule value",
            description="Enter an app name or keyword to add",
        )
        rule_lbl.set_mnemonic_widget(rule_entry)

        add_btn = Gtk.Button.new_with_mnemonic("_Add rule")
        _set_accessible(
            add_btn,
            name="Add rule",
            description="Add the rule value to the selected rule type",
        )

        def on_add_rule(*_btn_args):
            val = rule_entry.get_text().strip()
            idx = kind_combo.get_active()
            if not val:
                set_status("Enter a rule value")
                rule_entry.grab_focus()
                return
            if idx < 0 or idx >= len(kind_labels):
                set_status("Choose a rule type")
                return
            kind_key, _prefix = kind_labels[idx]
            try:
                if kind_key == "trusted_apps":
                    self.rules.remove_rule("flagged_apps", val)
                    self.rules.trust_app(val)
                elif kind_key == "flagged_apps":
                    self.rules.remove_rule("trusted_apps", val)
                    self.rules.flag_app(val)
                elif kind_key == "trusted_keywords":
                    self.rules.remove_rule("flagged_keywords", val)
                    self.rules.trust_keyword(val)
                elif kind_key == "flagged_keywords":
                    self.rules.remove_rule("trusted_keywords", val)
                    self.rules.flag_keyword(val)
            except OSError as exc:
                set_status(f"Couldn't save rules — {exc}")
                rebuild()
                self._update_app_buttons()
                rule_entry.grab_focus()
                return
            rule_entry.set_text("")
            self._clear_rule_undo()
            set_status(f"Added rule: {val}")
            rebuild(focus_entry=True)
            self._update_app_buttons()
            self._reevaluate_last_sample(
                reset_to_on_task=kind_key.startswith("trusted_")
            )

        add_btn.connect("clicked", on_add_rule)
        rule_entry.connect("activate", on_add_rule)
        add_row.pack_start(kind_lbl, False, False, 0)
        add_row.pack_start(kind_combo, False, False, 0)
        add_row.pack_start(rule_lbl, False, False, 0)
        add_row.pack_start(rule_entry, True, True, 0)
        add_row.pack_start(add_btn, False, False, 0)
        content.pack_start(add_row, False, False, 0)
        content.pack_start(status_label, False, False, 0)

        rebuild()
        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()

    def _open_external_url(self, url):
        current_time = getattr(Gdk, "CURRENT_TIME", 0)
        try:
            opened = Gtk.show_uri_on_window(self.win, url, current_time)
        except Exception:
            opened = False
        if opened:
            return True
        self._set_feedback(
            f"Could not open browser — visit {url}", FEEDBACK_ERROR
        )
        return False

    def _copy_text(self, text):
        try:
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.set_text(text, -1)
            return True
        except Exception:
            return False

    def _open_data_folder(self):
        path = diagnostics.data_dir()
        current_time = getattr(Gdk, "CURRENT_TIME", 0)
        try:
            opened = Gtk.show_uri_on_window(
                self.win, f"file://{path}", current_time
            )
        except Exception:
            opened = False
        if opened:
            self._set_feedback("Opened Focus Guard data folder", FEEDBACK_INFO)
            return True
        self._set_feedback(
            f"Could not open data folder — {path}", FEEDBACK_ERROR
        )
        return False

    def _on_open_docs(self, *_args):
        self._open_external_url(help_content.HELP_URLS["docs"])
        return False

    def _on_show_changelog(self, *_args):
        dialog = Gtk.Dialog(
            title="Changelog",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(560, 460)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_border_width(12)
        scw = Gtk.ScrolledWindow()
        scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for release in changelog.CHANGELOG_ENTRIES:
            heading_text = (
                f"Version {release.version} — {release.date}"
                if release.version != "Unreleased"
                else "Unreleased — in development"
            )
            heading = Gtk.Label(label=heading_text)
            heading.set_xalign(0.0)
            heading.set_line_wrap(True)
            heading.set_can_focus(False)
            _add_style_class(heading, "fg-hint-title")
            _set_accessible(
                heading, name=f"Focus Guard {release.version} release notes"
            )
            box.pack_start(heading, False, False, 0)
            for bullet in release.highlights:
                lbl = Gtk.Label(label=f"• {bullet}")
                lbl.set_xalign(0.0)
                lbl.set_line_wrap(True)
                lbl.set_selectable(True)
                lbl.set_can_focus(False)
                box.pack_start(lbl, False, False, 0)
        scw.add(box)
        content.pack_start(scw, True, True, 0)
        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()
        return False

    def _on_show_faq(self, *_args):
        dialog = Gtk.Dialog(
            title="FAQ — Focus Guard",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(560, 460)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_border_width(12)
        scw = Gtk.ScrolledWindow()
        scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for item in help_content.FAQ_ITEMS:
            q = Gtk.Label(label=item.question)
            q.set_xalign(0.0)
            q.set_line_wrap(True)
            q.set_can_focus(False)
            _add_style_class(q, "fg-hint-title")
            _set_accessible(q, name="FAQ question")
            box.pack_start(q, False, False, 0)
            a = Gtk.Label(label=item.answer)
            a.set_xalign(0.0)
            a.set_line_wrap(True)
            a.set_selectable(True)
            a.set_can_focus(False)
            box.pack_start(a, False, False, 0)
        scw.add(box)
        content.pack_start(scw, True, True, 0)
        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()
        return False

    def _on_show_shortcuts(self, *_args):
        dialog = Gtk.Dialog(
            title="Keyboard shortcuts",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(480, 380)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)
        for shortcut in help_content.SHORTCUTS:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            keys = Gtk.Label(label=shortcut.keys)
            keys.set_xalign(0.0)
            keys.set_can_focus(False)
            _add_style_class(keys, "fg-mono")
            action = Gtk.Label(label=shortcut.action)
            action.set_xalign(0.0)
            action.set_line_wrap(True)
            action.set_selectable(True)
            action.set_can_focus(False)
            row.pack_start(keys, False, False, 0)
            row.pack_start(action, True, True, 0)
            content.pack_start(row, False, False, 0)
        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()
        return False

    def _on_about(self, *_args):
        dialog = Gtk.Dialog(
            title="About Focus Guard",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(480, 360)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)
        name = Gtk.Label(label=help_content.APP_DISPLAY_NAME)
        name.set_xalign(0.0)
        name.set_can_focus(False)
        _add_style_class(name, "fg-hint-title")
        content.pack_start(name, False, False, 0)
        version = Gtk.Label(label=f"Version {diagnostics.app_version()}")
        version.set_xalign(0.0)
        version.set_selectable(True)
        version.set_can_focus(False)
        _set_accessible(version, name="Focus Guard version")
        content.pack_start(version, False, False, 0)
        offline = Gtk.Label(label="Offline · no telemetry")
        offline.set_xalign(0.0)
        offline.set_can_focus(False)
        content.pack_start(offline, False, False, 0)
        license_label = Gtk.Label(label=help_content.LICENSE_LABEL)
        license_label.set_xalign(0.0)
        license_label.set_can_focus(False)
        content.pack_start(license_label, False, False, 0)
        path_label = Gtk.Label(label=f"Data folder: {diagnostics.data_dir()}")
        path_label.set_xalign(0.0)
        path_label.set_line_wrap(True)
        path_label.set_selectable(True)
        path_label.set_can_focus(False)
        _add_style_class(path_label, "fg-meta")
        content.pack_start(path_label, False, False, 0)

        actions = [
            ("Changelog…", self._on_show_changelog),
            ("Documentation", self._on_open_docs),
            (
                help_content.ISSUES_LABEL,
                lambda *_: self._open_external_url(help_content.ISSUES_URL),
            ),
            (
                help_content.REPO_LABEL,
                lambda *_: self._open_external_url(help_content.REPO_URL),
            ),
            ("Open data folder", lambda *_: self._open_data_folder()),
        ]
        for label, callback in actions:
            btn = Gtk.Button(label=label)
            _set_accessible(btn, name=label)
            btn.connect("clicked", callback)
            content.pack_start(btn, False, False, 0)
        copy_btn = Gtk.Button(label="Copy diagnostics")
        _set_accessible(copy_btn, name="Copy diagnostics")

        def on_copy(*_args):
            if self._copy_text(diagnostics.build_diagnostics(ui="GTK 3")):
                self._set_feedback("Copied diagnostics", FEEDBACK_SUCCESS)
            else:
                self._set_feedback(
                    "Could not copy diagnostics to clipboard", FEEDBACK_ERROR
                )

        copy_btn.connect("clicked", on_copy)
        content.pack_start(copy_btn, False, False, 0)
        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()
        return False

    def _on_show_tutorial(self, *_args):
        pages = help_content.TUTORIAL_PAGES
        if not pages:
            return False
        dialog = Gtk.Dialog(
            title="Tutorial — How Focus Guard works",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(560, 380)
        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_border_width(12)
        counter = Gtk.Label(label=f"1 of {len(pages)}")
        counter.set_xalign(0.0)
        counter.set_can_focus(False)
        _add_style_class(counter, "fg-meta")
        title = Gtk.Label(label=pages[0].title)
        title.set_xalign(0.0)
        title.set_line_wrap(True)
        title.set_can_focus(False)
        _add_style_class(title, "fg-hint-title")
        body = Gtk.Label(label=pages[0].body)
        body.set_xalign(0.0)
        body.set_line_wrap(True)
        body.set_selectable(True)
        body.set_can_focus(False)
        _set_accessible(counter, name="Tutorial page")
        _set_accessible(title, name="Tutorial page title")
        _set_accessible(body, name="Tutorial page content")
        content.pack_start(counter, False, False, 0)
        content.pack_start(title, False, False, 0)
        content.pack_start(body, True, True, 0)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        skip_btn = Gtk.Button(label="Skip")
        back_btn = Gtk.Button(label="Back")
        next_btn = Gtk.Button(label="Next")
        buttons.pack_start(skip_btn, False, False, 0)
        buttons.pack_end(next_btn, False, False, 0)
        buttons.pack_end(back_btn, False, False, 0)
        content.pack_start(buttons, False, False, 0)
        self._tutorial_dialog = dialog
        self._tutorial_page = 0

        def finish(mark=True):
            if mark:
                self._persist_setting(
                    "tutorial_completed_version", help_content.TUTORIAL_VERSION
                )
            self._tutorial_dialog = None
            try:
                dialog.response(Gtk.ResponseType.CLOSE)
            except Exception:
                dialog.destroy()

        def render():
            index = self._tutorial_page
            page = pages[index]
            counter.set_label(f"{index + 1} of {len(pages)}")
            title.set_label(page.title)
            body.set_label(page.body)
            back_btn.set_sensitive(index > 0)
            next_btn.set_label(
                "Finish" if index == len(pages) - 1 else "Next"
            )

        def on_back(*_args):
            self._tutorial_page = max(0, self._tutorial_page - 1)
            render()

        def on_next(*_args):
            if self._tutorial_page >= len(pages) - 1:
                finish()
                return
            self._tutorial_page += 1
            render()

        back_btn.connect("clicked", on_back)
        next_btn.connect("clicked", on_next)
        skip_btn.connect("clicked", lambda *_: finish(mark=True))
        dialog.connect("response", lambda *_a: finish(mark=False))
        render()
        dialog.show_all()
        dialog.run()
        self._tutorial_dialog = None
        if not self._stopped:
            dialog.destroy()
        return False

    def _on_show_summary(self, *_args):
        records = summary.read_log_records(log_file=self.monitor._log_file)
        day_rep = summary.summarize(records, days=1)
        week_rep = summary.summarize(records, days=7)
        sections = summary.summary_display_sections(day_rep, week_rep)

        dialog = Gtk.Dialog(
            title="Focus Summary",
            transient_for=self.win,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(500, 420)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_border_width(12)

        copy_btn = Gtk.Button(label="Copy summary")
        _set_accessible(copy_btn, name="Copy summary")

        def on_copy(*_args):
            text = summary.summary_copy_text(day_rep, week_rep)
            if self._copy_text(text):
                self._set_feedback("Copied focus summary", FEEDBACK_SUCCESS)
            else:
                self._set_feedback(
                    "Could not copy summary to clipboard", FEEDBACK_ERROR
                )

        copy_btn.connect("clicked", on_copy)
        content.pack_start(copy_btn, False, False, 0)

        scw = Gtk.ScrolledWindow()
        scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        summary_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for section_title, rows in sections:
            heading = Gtk.Label(label=section_title)
            heading.set_xalign(0.0)
            heading.set_can_focus(False)
            _add_style_class(heading, "fg-hint-title")
            _set_accessible(heading, name=f"{section_title} summary")
            summary_box.pack_start(heading, False, False, 0)
            if not rows:
                empty = Gtk.Label(
                    label="No activity recorded yet — Focus Guard logs while it monitors."
                )
                empty.set_xalign(0.0)
                empty.set_line_wrap(True)
                empty.set_selectable(True)
                empty.set_can_focus(False)
                _add_style_class(empty, "fg-muted")
                summary_box.pack_start(empty, False, False, 0)
                continue
            for label_text, value_text in rows:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                row.pack_start(
                    Gtk.Label(label=label_text), False, False, 0
                )
                val = Gtk.Label(label=value_text)
                val.set_xalign(1.0)
                val.set_selectable(True)
                val.set_can_focus(False)
                row.pack_end(val, False, False, 0)
                summary_box.pack_start(row, False, False, 0)
        scw.add(summary_box)
        content.pack_start(scw, True, True, 0)

        dialog.show_all()
        dialog.run()
        if not self._stopped:
            dialog.destroy()

    # -- background workers -------------------------------------------
    def _collector_loop(self):
        while True:
            item = self._collect_q.get()
            if item is None or self._stopped:
                break
            (gen,) = item
            try:
                sample = signals.collect()
            except Exception:
                sample = None
            if not self._stopped:
                GLib.idle_add(self._on_sample, gen, sample)

    def _on_alert_error(self, message):
        if not self._stopped:
            self._set_feedback(message, FEEDBACK_WARNING)
        return False

    def _alert_loop(self):
        while True:
            item = self._alert_q.get()
            if item is None or self._stopped:
                break
            if len(item) == 7:
                (
                    title,
                    msg,
                    notify_enabled,
                    sound_enabled,
                    urgency,
                    alert_app,
                    snooze_label,
                ) = item
            elif len(item) == 6:
                title, msg, notify_enabled, sound_enabled, urgency, alert_app = item
                snooze_label = "Snooze 5m"
            elif len(item) == 5:
                title = "focus-guard"
                msg, notify_enabled, sound_enabled, urgency, alert_app = item
                snooze_label = "Snooze 5m"
            elif len(item) == 4:
                title = "focus-guard"
                msg, notify_enabled, sound_enabled, urgency = item
                alert_app = None
                snooze_label = "Snooze 5m"
            else:
                title = "focus-guard"
                msg, notify_enabled, sound_enabled = item
                urgency = "normal"
                alert_app = None
                snooze_label = "Snooze 5m"
            errors = []
            for enabled, fn, err_msg in (
                (
                    notify_enabled,
                    lambda: notify_actionable(
                        title,
                        msg,
                        on_trust=lambda app=alert_app: GLib.idle_add(
                            self._on_trust_app, app
                        ),
                        on_snooze=lambda: GLib.idle_add(self._start_snooze),
                        urgency=urgency,
                        snooze_label=snooze_label,
                    ),
                    "Desktop notification unavailable",
                ),
                (sound_enabled, bell, "Alert sound unavailable"),
            ):
                if not enabled:
                    continue
                try:
                    ok = fn()
                except Exception:
                    ok = False
                if not ok:
                    errors.append(err_msg)
            if errors and not self._stopped:
                GLib.idle_add(self._on_alert_error, "; ".join(errors))

    # -- sampling -----------------------------------------------------
    def _build_nudge_copy(self, sample, res, off_sec, alert_count):
        return build_nudge_copy(
            sample,
            self.task_keywords,
            res.get("reason", ""),
            off_sec,
            alert_count=alert_count,
            break_seconds=self._selected_snooze_sec(),
            blocked_keyword=keyword_blocker(res),
        )

    def _reevaluate_last_sample(self, reset_to_on_task=False):
        if self._paused or self.monitor.snooze_remaining() > 0:
            return
        if not self._last_sample or not signals.has_active_window(self._last_sample):
            return
        now_mono = time.monotonic()
        outcome = self.monitor.reevaluate(
            self._last_sample,
            reset_to_on_task=reset_to_on_task,
            now_mono=now_mono,
        )
        self._maybe_warn_persist_error(now_mono)
        self._apply_evaluated_outcome(self._last_sample, outcome, now_mono=now_mono)

    def _apply_evaluated_outcome(self, sample, outcome, now_mono=None):
        if now_mono is None:
            now_mono = time.monotonic()
        res = outcome["eval"]
        info = outcome["info"]
        self._last_result = res
        if self._last_eval_ts is not None:
            dt = min(max(now_mono - self._last_eval_ts, 0.0), 5.0)
            if info["on_task"]:
                self._focused_sec += dt
            else:
                self._off_sec += dt
        self._last_eval_ts = now_mono
        if info["alert"]:
            self._alert_count += 1
        self._update_session_label()

        if outcome["state_changed"]:
            print("[%s] state: %s" % (time.strftime("%H:%M:%S"), info["state"]))

        phase = info.get(
            "phase", "strayed" if info["state"] == "strayed" else "on_task"
        )
        off_sec = info.get("off_task_sec", 0.0)
        grace_sec = info.get("grace_sec", self.grace_sec)
        trigger_alert = bool(outcome.get("trigger_alert"))
        alert_count = info.get("alert_count", 1)
        recovering = bool(info.get("on_task") or info.get("recovering"))
        copy = None
        nudge_shown = False

        if phase == "strayed":
            if recovering:
                self._hide_nudge()
                self._nudge_episode.on_on_task()
            else:
                if trigger_alert:
                    self._nudge_episode.on_alert()
                else:
                    self._nudge_episode.on_strayed()
                if self.nudge_enabled and self._nudge_episode.visible:
                    copy = self._build_nudge_copy(
                        sample, res, off_sec, alert_count
                    )
                    nudge_shown = self._present_nudge(copy)
                    if not nudge_shown:
                        self._hide_nudge()
                else:
                    self._hide_nudge()
        else:
            self._hide_nudge()
            if phase == "on_task":
                self._nudge_episode.on_on_task()
            else:
                self._nudge_episode.clear()

        if trigger_alert:
            if copy is None:
                copy = self._build_nudge_copy(sample, res, off_sec, alert_count)
            toast_needed = bool(self.notify_enabled and not nudge_shown)
            if toast_needed or self.sound:
                try:
                    self._alert_q.put_nowait(
                        (
                            copy.toast_title,
                            copy.toast_body,
                            toast_needed,
                            self.sound,
                            info.get("urgency", "normal"),
                            sample.get("proc") or sample.get("cls") or "",
                            copy.toast_snooze_label,
                        )
                    )
                except queue.Full:
                    pass

        if phase == "strayed":
            state_word = "DISTRACTED"
            self._set_grace_bar_style("fg-strayed-bar")
            self._apply_visual_state(
                hero_text="DISTRACTED",
                why_text=res["reason"],
                title_state="Distracted",
                badge_cls="fg-strayed",
                tray_icon="dialog-warning",
                tray_tip="Focus Guard — Distracted",
                show_banner=True,
                banner_text="ALERT: Strayed from '%s' — %s"
                % (self.task_keywords, res["reason"]),
                show_grace=recovering,
                grace_frac=1.0,
                grace_text="Back on task — confirming…" if recovering else "",
            )
        elif phase == "grace":
            state_word = "OFF TASK"
            frac = min(1.0, off_sec / grace_sec) if grace_sec > 0 else 1.0
            self._set_grace_bar_style("fg-grace-bar")
            self._apply_visual_state(
                hero_text="OFF TASK",
                why_text=res["reason"],
                title_state=f"Off task ({int(off_sec)}s)",
                badge_cls="fg-grace",
                tray_icon="dialog-warning",
                tray_tip=f"Focus Guard — Off task ({int(off_sec)}s)",
                show_banner=False,
                show_grace=True,
                grace_frac=frac,
                grace_text=f"Grace countdown: {int(off_sec)}s / {int(round(grace_sec))}s",
            )
        else:
            state_word = "ON TASK"
            self._apply_visual_state(
                hero_text="ON TASK",
                why_text=res["reason"],
                title_state="On task",
                badge_cls="fg-on",
                tray_icon="appointment-soon",
                tray_tip="Focus Guard — On task",
                show_banner=False,
                show_grace=False,
            )

        title = (sample.get("title") or "").strip() or "(none)"
        proc = (
            (sample.get("proc") or "").strip()
            or (sample.get("cls") or "").strip()
            or "-"
        )

        self._set_window(f"Window: {title} ({proc})")
        self._update_app_buttons()

        log_key = (state_word, proc, res["reason"])
        if log_key != self._last_log_key:
            self._last_log_key = log_key
            item = "[%s] %s — %s: %s" % (
                time.strftime("%H:%M:%S"),
                state_word,
                proc,
                res["reason"],
            )
            self.items.append(item)
            self._append_item(item)

    def _on_sample(self, gen, sample):
        self._collecting = False
        if self._stopped or self._paused or gen != self._generation:
            return False
        now_mono = time.monotonic()
        self._update_elapsed(now_mono)
        outcome = self.monitor.step(sample, now_mono=now_mono)
        kind = outcome["kind"]
        if kind == "self_window":
            self._hide_nudge()
            return False
        self._maybe_warn_persist_error(now_mono)
        if outcome.get("snooze_resumed"):
            self.snooze_btn.set_label(self._break_btn_label())
            self._set_feedback("Break ended — monitoring resumed", FEEDBACK_SUCCESS)
            if self.notify_enabled:
                try:
                    self._alert_q.put_nowait(
                        (
                            "Break ended — Focus Guard resumed",
                            True,
                            False,
                            "low",
                        )
                    )
                except queue.Full:
                    pass
        if kind == "snoozed":
            remaining = max(0, int(round(outcome.get("remaining_sec", 0.0))))
            mins, secs = divmod(remaining, 60)
            hero = f"SNOOZED ({mins}m {secs:02d}s)"
            break_mins = max(1, int(round(self._selected_snooze_sec() / 60)))
            self._last_eval_ts = None
            self._apply_visual_state(
                hero_text=hero,
                why_text=(
                    f"On a {break_mins}-minute break — monitoring auto-resumes"
                    " when timer ends"
                ),
                title_state="Snoozed",
                badge_cls="fg-snoozed",
                tray_icon="appointment-soon",
                tray_tip=f"Focus Guard — {hero}",
                show_banner=False,
                show_grace=False,
                hero_icon_name="appointment-soon",
            )
            return False
        if kind == "no_window":
            self._last_sample = None
            self._last_result = None
            self._last_eval_ts = None
            self._set_window("Window: (none)")
            self._update_app_buttons()
            if (
                shutil.which("xprop") is None
                or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
            ):
                why_text = (
                    "X11 active window unavailable — Wayland is unsupported"
                    " or x11-utils (xprop) is missing"
                )
            else:
                why_text = "No active window detected"
            self._apply_visual_state(
                hero_text="NO ACTIVE WINDOW",
                why_text=why_text,
                title_state="No active window",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip="Focus Guard — No active window",
                show_banner=False,
                show_grace=False,
            )
            return False
        if kind == "idle":
            self._last_eval_ts = None
            self._apply_visual_state(
                hero_text="IDLE — PAUSED",
                why_text="No user input for over 30s",
                title_state="Idle",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip="Focus Guard — Idle",
                show_banner=False,
                show_grace=False,
            )
            return False
        if kind == "evaluated":
            self._last_sample = sample
            self._apply_evaluated_outcome(sample, outcome, now_mono=now_mono)
        return False

    def _append_item(self, item):
        buf = self.text.get_buffer()
        vadj = self.scw.get_vadjustment()
        at_bottom = (
            vadj is None
            or vadj.get_upper() <= vadj.get_page_size()
            or vadj.get_value() + vadj.get_page_size() >= vadj.get_upper() - 24
        )
        buf.insert(buf.get_end_iter(), item + "\n")
        self._update_log_empty_state()
        while buf.get_line_count() - 1 > MAX_ITEMS:
            start = buf.get_start_iter()
            line_end = buf.get_iter_at_line(1)
            buf.delete(start, line_end)
        if at_bottom:
            self.text.scroll_to_mark(self._end_mark, 0.0, False, 0.0, 1.0)

    def _refresh_list(self):
        buf = self.text.get_buffer()
        buf.set_text("\n".join(self.items) + ("\n" if self.items else ""))
        self._update_log_empty_state()


def main(argv=None):
    if sys.platform == "win32":
        from . import gui_win

        return gui_win.main(argv)
    p = argparse.ArgumentParser(
        prog="focus-guard-gui",
        description="Launch the Focus Guard GTK3 desktop task-drift monitor.",
    )
    p.add_argument(
        "--task",
        default=None,
        help=(
            "Initial task description or keywords to monitor "
            f"(default: saved goal, or '{DEFAULT_TASK}')"
        ),
    )
    p.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Sampling interval in seconds (> 0, default: 1.0)",
    )
    p.add_argument(
        "--grace",
        type=float,
        default=None,
        help="Seconds off-task before alerting (default: saved delay, or 30.0)",
    )
    p.add_argument(
        "--sound",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Play the system bell via paplay when an alert fires "
            "(default: saved setting, or on; use --no-sound to mute)"
        ),
    )
    p.add_argument(
        "--no-notify",
        action="store_true",
        help="Disable desktop notifications when an alert fires",
    )
    p.add_argument(
        "--minimized",
        action="store_true",
        help="Start hidden in the system tray (falls back to showing the window if no tray is available)",
    )
    args = p.parse_args(argv)
    if not math.isfinite(args.interval) or args.interval <= 0:
        print(
            "focus-guard-gui: --interval must be a finite number > 0",
            file=sys.stderr,
        )
        return 1
    if args.grace is not None and (
        not math.isfinite(args.grace) or args.grace < 0
    ):
        print(
            "focus-guard-gui: --grace must be a finite number >= 0",
            file=sys.stderr,
        )
        return 1
    if wayland.is_wayland_session():
        print(
            f"focus-guard-gui: {wayland.X11_REQUIRED_MESSAGE}",
            file=sys.stderr,
        )
        return 1
    loaded = settings_store.load_settings()
    task = args.task if args.task is not None else loaded["task"]
    grace_sec = (
        args.grace if args.grace is not None else loaded["grace_sec"]
    )
    sound = args.sound if args.sound is not None else loaded["sound"]
    notify_enabled = False if args.no_notify else loaded["notify"]
    if not Task(task).tokens:
        print(
            "focus-guard-gui: --task must contain at least one keyword",
            file=sys.stderr,
        )
        return 1
    started_at = time.time()
    lock_fd = state.acquire_lock()
    if lock_fd is None:
        if state.get_instance_kind() == "cli":
            print(
                "focus-guard-gui: a CLI monitor (focus-guard start) is already "
                "running — stop it to open the GUI",
                file=sys.stderr,
            )
            return 1
        try:
            state.request_show()
        except OSError:
            print(
                "focus-guard-gui: another instance is already running",
                file=sys.stderr,
            )
            return 1
        return 0
    try:
        if not Gtk.init_check([])[0]:
            print(
                "focus-guard-gui: cannot open display (GTK initialization failed)",
                file=sys.stderr,
            )
            return 1
        _set_app_metadata()
        App(
            task,
            args.interval,
            sound=sound,
            notify_enabled=notify_enabled,
            grace_sec=grace_sec,
            settings=loaded,
            settings_path=settings_store.DEFAULT_SETTINGS_FILE,
            start_minimized=args.minimized,
            started_at=started_at,
        )
        Gtk.main()
        return 0
    finally:
        state.release_lock(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
