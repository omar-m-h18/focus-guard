"""focus-guard GTK3 GUI.

Lets the user set a plain-English goal, shows the current focus status with a
"Why?" explanation, offers one-click "Trust this app" / "Flag as distraction"
feedback, and logs recent activity in a collapsible expander.

Requires: python3-gi (Gtk 3), and an X display. Run:
    python3 -m focus_guard.gui --task "python coding" [--interval 1]
"""

import argparse
import os
import queue
import sys
import threading
import time
from collections import deque

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import signals, state, summary  # noqa: E402
from .matcher import Task  # noqa: E402
from .monitor import Monitor  # noqa: E402
from .notifier import bell, notify, notify_actionable  # noqa: E402

MAX_ITEMS = 50
SNOOZE_SEC = 300
GRACE_CHOICES = (15, 30, 45, 60)
GOAL_PRESETS = (
    ("Coding", "python code terminal"),
    ("Writing", "writing docs notes"),
    ("Studying", "studying reading research"),
    ("Terminal", "terminal shell cli"),
)
_HERO_CLASSES = ("fg-on", "fg-grace", "fg-strayed", "fg-paused")
_CSS = b"""
.fg-card {
    background-color: alpha(@theme_fg_color, 0.03);
    border: 1px solid alpha(@theme_fg_color, 0.14);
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
.fg-muted {
    color: alpha(@theme_fg_color, 0.72);
}
.fg-alert-banner {
    background-color: #cf222e;
    color: #ffffff;
    padding: 8px 10px;
    border-radius: 6px;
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
    ):
        self.grace_sec = max(0.0, float(grace_sec))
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
        )
        self.sound = bool(sound)
        self.notify_enabled = bool(notify_enabled)
        self._paused = False
        self.items = deque(maxlen=MAX_ITEMS)
        self._stopped = False
        self._collecting = False
        self._generation = 0
        self._collect_q = queue.Queue(maxsize=1)
        self._alert_q = queue.Queue()
        self._last_sample = None
        self._last_title = None
        self._last_hero_state = "ON TASK"
        self._last_why_text = "Why: Checking your active window…"
        self._last_window_text = "Window: -"
        self._focused_sec = 0.0
        self._off_sec = 0.0
        self._alert_count = 0
        self._last_eval_ts = None
        self._last_log_key = None
        self._tray_pause_item = None
        self._tray_snooze_item = None

        _set_app_metadata()
        self._apply_css()

        win = Gtk.Window()
        self.win = win
        self._set_title_state("On task")
        win.set_default_size(760, 500)

        accel = Gtk.AccelGroup()
        win.add_accel_group(accel)
        for spec, cb in (
            ("<Control>q", self._on_destroy),
            ("<Control>l", lambda *_: self.task_entry.grab_focus() or True),
        ):
            key, mods = Gtk.accelerator_parse(spec)
            accel.connect(key, mods, Gtk.AccelFlags.VISIBLE, cb)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vbox.set_border_width(12)
        win.add(vbox)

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
            "Press Enter to apply, or Escape to revert."
        )
        _set_accessible(
            self.task_entry,
            name="Current goal",
            description="Enter keywords or a plain-English description of your goal",
        )
        task_lbl.set_mnemonic_widget(self.task_entry)
        self.task_entry.connect("activate", self._apply_task)
        self.task_entry.connect("key-press-event", self._on_task_key_press)
        hbox.pack_start(self.task_entry, True, True, 0)

        apply_btn = Gtk.Button.new_with_mnemonic("Set _Goal")
        apply_btn.set_tooltip_text(
            "Apply the goal and reset focus drift detection"
        )
        _set_accessible(
            apply_btn,
            description="Apply the entered goal and reset drift detection",
        )
        apply_btn.connect("clicked", self._apply_task)
        hbox.pack_start(apply_btn, False, False, 0)
        vbox.pack_start(hbox, False, False, 0)

        # hero status card
        hero_frame = Gtk.Frame()
        hero_frame.set_shadow_type(Gtk.ShadowType.NONE)
        _add_style_class(hero_frame, "fg-card")
        hero_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hero_frame.add(hero_box)
        self.hero_state = Gtk.Label(label=self._last_hero_state)
        self.hero_state.set_xalign(0.0)
        self.hero_state.set_selectable(True)
        _add_style_class(self.hero_state, "fg-badge")
        self._set_hero_style("fg-on")
        _set_accessible(self.hero_state, name="Current focus status")
        self.status = self.hero_state
        hero_box.pack_start(self.hero_state, False, False, 0)

        self.grace_bar = Gtk.ProgressBar()
        self.grace_bar.set_show_text(True)
        self.grace_bar.set_no_show_all(True)
        self.grace_bar.hide()
        _set_accessible(self.grace_bar, name="Grace countdown")
        hero_box.pack_start(self.grace_bar, False, False, 0)

        self.why_label = Gtk.Label(label=self._last_why_text)
        self.why_label.set_xalign(0.0)
        self.why_label.set_line_wrap(True)
        self.why_label.set_selectable(True)
        _set_accessible(self.why_label, name="Focus explanation")
        hero_box.pack_start(self.why_label, False, False, 0)

        self.window_label = Gtk.Label(label=self._last_window_text)
        self.window_label.set_xalign(0.0)
        self.window_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.window_label.set_selectable(True)
        _add_style_class(self.window_label, "fg-muted")
        _set_accessible(self.window_label, name="Active window")
        hero_box.pack_start(self.window_label, False, False, 0)

        self.session_label = Gtk.Label(label=self._format_session_text())
        self.session_label.set_xalign(0.0)
        _add_style_class(self.session_label, "fg-muted")
        _set_accessible(self.session_label, name="Session summary")
        hero_box.pack_start(self.session_label, False, False, 0)
        vbox.pack_start(hero_frame, False, False, 0)

        # primary action bar (monitoring, app feedback, summary/rules, settings)
        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pause_btn = Gtk.ToggleButton.new_with_mnemonic("_Pause monitoring")
        self.pause_btn.set_tooltip_text(
            "Pause or resume window sampling and drift detection"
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
            "Pause monitoring for 5 minutes with automatic resume"
        )
        _set_accessible(
            self.snooze_btn,
            description="Start or end a 5-minute auto-resuming break",
        )
        self.snooze_btn.connect("clicked", self._on_snooze_clicked)
        ctrl_box.pack_start(self.snooze_btn, False, False, 0)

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
        self._update_app_buttons()
        vbox.pack_start(ctrl_box, False, False, 0)

        fb_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        summary_btn = Gtk.Button.new_with_mnemonic("Daily summar_y…")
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

        grace_lbl = Gtk.Label.new_with_mnemonic("Nudge _delay:")
        self.grace_combo = Gtk.ComboBoxText()
        for sec in GRACE_CHOICES:
            self.grace_combo.append_text(f"{sec}s")
        closest_idx = min(
            range(len(GRACE_CHOICES)),
            key=lambda i: abs(GRACE_CHOICES[i] - self.grace_sec),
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
        pop_box.pack_start(self.notify_chk, False, False, 0)
        pop_box.pack_start(self.sound_chk, False, False, 0)
        delay_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        delay_row.pack_start(grace_lbl, False, False, 0)
        delay_row.pack_start(self.grace_combo, False, False, 0)
        pop_box.pack_start(delay_row, False, False, 0)
        pop_box.show_all()
        settings_pop.add(pop_box)
        settings_btn.set_popover(settings_pop)
        self.settings_btn = settings_btn
        fb_row.pack_end(settings_btn, False, False, 0)
        vbox.pack_start(fb_row, False, False, 0)

        # starter goal presets for first-time users (compact secondary bar)
        preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        preset_lbl = Gtk.Label(label="Quick start:")
        _add_style_class(preset_lbl, "fg-muted")
        preset_row.pack_start(preset_lbl, False, False, 0)
        for label, goal in GOAL_PRESETS:
            btn = Gtk.Button(label=label)
            btn.set_tooltip_text(f"Set goal to: {goal}")
            btn.connect("clicked", lambda _w, g=goal: self._apply_preset(g))
            preset_row.pack_start(btn, False, False, 0)
        vbox.pack_start(preset_row, False, False, 0)

        # task feedback label (separated from 1 Hz monitoring status)
        initial_feedback = (
            "Tip: Enter what you're working on above or pick a Quick start preset."
            if self.task_keywords == "focus guard python terminal"
            else ""
        )
        self.feedback = Gtk.Label(label=initial_feedback)
        self.feedback.set_xalign(0.0)
        self.feedback.set_line_wrap(True)
        self.feedback.set_selectable(True)
        _set_accessible(self.feedback, name="Task feedback")
        vbox.pack_start(self.feedback, False, False, 0)

        # persistent drift alert banner (hidden unless strayed)
        self.alert_banner = Gtk.Label(label="")
        self.alert_banner.set_xalign(0.0)
        self.alert_banner.set_line_wrap(True)
        self.alert_banner.set_selectable(True)
        self.alert_banner.set_no_show_all(True)
        self.alert_banner.hide()
        _add_style_class(self.alert_banner, "fg-alert-banner")
        _set_accessible(self.alert_banner, name="Drift alert banner")
        vbox.pack_start(self.alert_banner, False, False, 0)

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
        self.scw.add(self.text)

        self.expander = Gtk.Expander.new_with_mnemonic("Recent _activity")
        self.expander.set_expanded(False)
        _set_accessible(
            self.expander,
            name="Recent activity",
            description="Expand or collapse recent window activity log",
        )
        exp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        exp_box.pack_start(self.scw, True, True, 0)
        clear_btn = Gtk.Button.new_with_mnemonic("_Clear history")
        clear_btn.set_tooltip_text(
            "Clear the activity log without resetting drift detection"
        )
        _set_accessible(
            clear_btn,
            description="Clear the displayed activity log without resetting drift state",
        )
        clear_btn.connect("clicked", self._clear_history)
        clear_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        clear_row.pack_end(clear_btn, False, False, 0)
        exp_box.pack_start(clear_row, False, False, 0)
        self.expander.add(exp_box)
        vbox.pack_start(self.expander, True, True, 0)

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
        GLib.timeout_add(int(interval * 1000), self._sample_cb)

        self._tray = (
            self._init_tray() if Gdk.Screen.get_default() is not None else None
        )
        win.connect("delete-event", self._on_delete_event)
        win.connect("destroy", self._on_destroy)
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

    def _init_tray(self):
        """Initialize an optional system tray icon (AppIndicator3 or StatusIcon)."""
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
            quit_item.connect("activate", self._on_destroy)
            menu.append(quit_item)

            self._tray_pause_item = pause_item
            self._tray_snooze_item = snooze_item
            self._update_tray_labels()
            menu.show_all()
        except Exception:
            return None

        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3

            indicator = AyatanaAppIndicator3.Indicator.new(
                "focus-guard",
                "appointment-soon",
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
            status_icon = Gtk.StatusIcon.new_from_icon_name("appointment-soon")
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
                icon.set_from_icon_name(icon_name)
            icon.set_tooltip_text(tooltip)

    def _update_tray_labels(self):
        """Sync tray menu item labels with current pause and break state."""
        if self._tray_pause_item is not None:
            self._tray_pause_item.set_label(
                "Resume monitoring" if self._paused else "Pause monitoring"
            )
        if self._tray_snooze_item is not None:
            snoozed = self.monitor.snooze_remaining() > 0
            self._tray_snooze_item.set_label(
                "End Break" if snoozed else "Break 5m"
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
        self._tray_pause_item = None
        self._tray_snooze_item = None

    def _toggle_window_visibility(self, *_args):
        """Toggle main window visibility from the tray menu or icon click."""
        if self.win.get_visible():
            self.win.hide()
        else:
            self.win.show_all()
            self.win.present()

    def _tray_toggle_pause(self, *_args):
        """Toggle the Pause monitoring button from the tray menu."""
        target = not self._paused
        self.pause_btn.set_active(target)
        if self._paused != target:
            self._on_pause_toggled(self.pause_btn)

    def _on_delete_event(self, *_args):
        """Hide to tray on window close when a tray icon is active."""
        if self._tray is not None:
            self.win.hide()
            return True
        return False

    def _on_destroy(self, *_args):
        self._stopped = True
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
        self.monitor.mark_stopped()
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

    def _format_session_text(self):
        focused_m = int(self._focused_sec // 60)
        off_m = int(self._off_sec // 60)
        alert_word = "alert" if self._alert_count == 1 else "alerts"
        return (
            f"Session: {focused_m}m focused · {off_m}m off-task"
            f" · {self._alert_count} {alert_word}"
        )

    def _update_session_label(self):
        self.session_label.set_label(self._format_session_text())

    def _update_app_buttons(self):
        app_name = self._current_app_name()
        has_app = bool(app_name)
        if has_app:
            self.trust_btn.set_label(f'_Trust "{app_name}"')
            self.flag_btn.set_label(f'_Flag "{app_name}"')
        else:
            self.trust_btn.set_label("_Trust this app")
            self.flag_btn.set_label("_Flag as distraction")
        self.trust_btn.set_sensitive(has_app)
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
        title = "focus-guard — %s" % state_label
        if title != self._last_title:
            self._last_title = title
            self.win.set_title(title)

    def _hide_alert_banner(self):
        self.alert_banner.set_label("")
        self.alert_banner.hide()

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
    ):
        """Apply synchronized status, banner, grace bar, title, and tray state."""
        self._set_hero_state(hero_text)
        self._set_hero_style(badge_cls)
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
        self._update_tray(tray_tip, icon_name=tray_icon)
        self._update_tray_labels()

    def _current_app_name(self):
        if not self._last_sample:
            return ""
        proc = (self._last_sample.get("proc") or "").strip()
        cls = (self._last_sample.get("cls") or "").strip()
        return proc or cls

    # -- UI handlers -------------------------------------------------
    def _on_pause_toggled(self, btn):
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

    def _on_snooze_clicked(self, *_args):
        """Start or cancel an auto-resuming 5-minute break."""
        if self.monitor.snooze_remaining() > 0:
            self.monitor.cancel_snooze()
            self._last_eval_ts = None
            self.snooze_btn.set_label("_Break 5m")
            self.feedback.set_label("Break ended — monitoring resumed")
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
            if self._paused:
                self._paused = False
                if self.pause_btn.get_active():
                    self.pause_btn.set_active(False)
                self.pause_btn.set_label("_Pause monitoring")
            self.monitor.start_snooze(SNOOZE_SEC)
            self._last_eval_ts = None
            self.snooze_btn.set_label("End _Break")
            self.feedback.set_label(
                "Break started (5m) — monitoring will auto-resume"
            )
            self._apply_visual_state(
                hero_text="SNOOZED (5m 00s)",
                why_text="On a 5-minute break — auto-resumes automatically",
                title_state="Snoozed",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip="Focus Guard — Snoozed (5m 00s)",
                show_banner=False,
                show_grace=False,
            )

    def _on_notify_toggled(self, btn):
        self.notify_enabled = bool(btn.get_active())

    def _on_sound_toggled(self, btn):
        self.sound = bool(btn.get_active())

    def _on_grace_changed(self, combo):
        idx = combo.get_active()
        if idx < 0 or idx >= len(GRACE_CHOICES):
            return
        sec = float(GRACE_CHOICES[idx])
        self.grace_sec = sec
        self.monitor.set_grace(sec)
        self.feedback.set_label(f"Alert delay set to {int(sec)}s")

    def _clear_history(self, *_args):
        self.items.clear()
        self._last_log_key = None
        self._refresh_list()
        self.feedback.set_label("History cleared")

    def _on_task_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.task_entry.set_text(self.task_keywords)
            self.feedback.set_label("Edits reverted")
            return True
        return False

    def _apply_preset(self, goal):
        self.task_entry.set_text(goal)
        self._apply_task(None)

    def _apply_task(self, _):
        text = self.task_entry.get_text().strip()
        if not text:
            self.feedback.set_label("Please enter what you're working on")
            return
        if text == self.task_keywords:
            self.feedback.set_label("Goal unchanged: %s" % text)
            return
        try:
            self.monitor.set_task(text)
        except ValueError:
            self.feedback.set_label("Please enter what you're working on")
            return
        self._generation += 1
        self.items.clear()
        self._last_log_key = None
        self._focused_sec = 0.0
        self._off_sec = 0.0
        self._alert_count = 0
        self._last_eval_ts = None
        self._update_session_label()
        self._refresh_list()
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
        self._update_app_buttons()
        self.feedback.set_label(
            f"Goal set — matching: {', '.join(self.task.tokens)}"
        )

    def _on_trust_app(self, *_args):
        app_name = self._current_app_name()
        if not app_name:
            self.feedback.set_label("No active app to trust")
            return
        self.rules.remove_rule("flagged_apps", app_name)
        self.rules.trust_app(app_name)
        self.feedback.set_label(f"Trusted app '{app_name}'")
        self._reevaluate_last_sample(reset_to_on_task=True)

    def _on_flag_app(self, *_args):
        app_name = self._current_app_name()
        if not app_name:
            self.feedback.set_label("No active app to flag")
            return
        self.rules.remove_rule("trusted_apps", app_name)
        self.rules.flag_app(app_name)
        self.feedback.set_label(f"Flagged app '{app_name}' as distraction")
        self._reevaluate_last_sample(reset_to_on_task=False)

    def _on_manage_rules(self, *_args):
        dialog = Gtk.Dialog(
            title="Manage Rules",
            transient_for=self.win,
            flags=0,
        )
        dialog.set_default_size(420, 320)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(6)
        content.set_border_width(10)

        rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.pack_start(rules_box, True, True, 0)

        kind_labels = (
            ("trusted_apps", "Trusted app"),
            ("flagged_apps", "Flagged app"),
            ("trusted_keywords", "Trusted keyword"),
            ("flagged_keywords", "Flagged keyword"),
        )

        def rebuild():
            for child in list(rules_box.get_children()):
                rules_box.remove(child)
            all_rules = self.rules.list_rules()
            has_any = False
            for kind, prefix in kind_labels:
                for val in all_rules.get(kind, ()):
                    has_any = True
                    row = Gtk.Box(
                        orientation=Gtk.Orientation.HORIZONTAL, spacing=8
                    )
                    lbl = Gtk.Label(label=f"{prefix}: {val}")
                    lbl.set_xalign(0.0)
                    rm_btn = Gtk.Button(label="Remove")
                    _set_accessible(rm_btn, name=f"Remove {prefix} {val}")
                    rm_btn.connect(
                        "clicked",
                        lambda _b, k=kind, v=val: (
                            self.rules.remove_rule(k, v),
                            self.feedback.set_label(f"Removed rule: {v}"),
                            rebuild(),
                            self._reevaluate_last_sample(reset_to_on_task=True),
                        ),
                    )
                    row.pack_start(lbl, True, True, 0)
                    row.pack_start(rm_btn, False, False, 0)
                    rules_box.pack_start(row, False, False, 0)
            if not has_any:
                empty_lbl = Gtk.Label(label="No custom rules saved yet.")
                empty_lbl.set_xalign(0.0)
                rules_box.pack_start(empty_lbl, False, False, 0)
            rules_box.show_all()

        rebuild()
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _on_show_summary(self, *_args):
        records = summary.read_log_records(log_file=self.monitor._log_file)
        day_rep = summary.summarize(records, days=1)
        week_rep = summary.summarize(records, days=7)

        dialog = Gtk.Dialog(
            title="Focus Summary",
            transient_for=self.win,
            flags=0,
        )
        dialog.set_default_size(460, 320)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_border_width(12)

        for text in (
            summary.format_summary(day_rep),
            summary.format_summary(week_rep),
        ):
            lbl = Gtk.Label(label=text)
            lbl.set_xalign(0.0)
            lbl.set_line_wrap(True)
            lbl.set_selectable(True)
            content.pack_start(lbl, False, False, 0)

        dialog.show_all()
        dialog.run()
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
            self.feedback.set_label(message)
        return False

    def _alert_loop(self):
        while True:
            item = self._alert_q.get()
            if item is None or self._stopped:
                break
            if len(item) == 4:
                msg, notify_enabled, sound_enabled, urgency = item
            else:
                msg, notify_enabled, sound_enabled = item
                urgency = "normal"
            errors = []
            for enabled, fn, err_msg in (
                (
                    notify_enabled,
                    lambda: notify_actionable(
                        "focus-guard",
                        msg,
                        on_trust=lambda: GLib.idle_add(self._on_trust_app),
                        on_snooze=lambda: GLib.idle_add(self._on_snooze_clicked),
                        urgency=urgency,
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
    def _reevaluate_last_sample(self, reset_to_on_task=False):
        if not self._last_sample or not signals.has_active_window(self._last_sample):
            return
        now_mono = time.monotonic()
        outcome = self.monitor.reevaluate(
            self._last_sample,
            reset_to_on_task=reset_to_on_task,
            now_mono=now_mono,
        )
        self._apply_evaluated_outcome(self._last_sample, outcome, now_mono=now_mono)

    def _apply_evaluated_outcome(self, sample, outcome, now_mono=None):
        if now_mono is None:
            now_mono = time.monotonic()
        res = outcome["eval"]
        info = outcome["info"]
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

        if (self.notify_enabled or self.sound) and outcome["trigger_alert"]:
            proc = sample.get("proc") or sample.get("cls") or "(unknown)"
            if info.get("alert_count", 1) >= 2:
                msg = "Still off-task (%dm) on %s — %s" % (
                    max(1, int(info.get("off_task_sec", 0) // 60)),
                    proc,
                    res["reason"],
                )
            else:
                msg = "Strayed from task '%s': %s" % (
                    self.task_keywords,
                    sample.get("title") or "(none)",
                )
            try:
                self._alert_q.put_nowait(
                    (
                        msg,
                        self.notify_enabled,
                        self.sound,
                        info.get("urgency", "normal"),
                    )
                )
            except queue.Full:
                pass
        if outcome["state_changed"]:
            print("[%s] state: %s" % (time.strftime("%H:%M:%S"), info["state"]))

        phase = info.get(
            "phase", "strayed" if info["state"] == "strayed" else "on_task"
        )
        off_sec = info.get("off_task_sec", 0.0)
        grace_sec = info.get("grace_sec", self.grace_sec)

        if phase == "strayed":
            state_word = "DISTRACTED"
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
                show_grace=True,
                grace_frac=1.0,
                grace_text=f"Off-task {int(off_sec)}s (alert triggered)",
            )
        elif phase == "grace":
            state_word = "OFF TASK"
            frac = min(1.0, off_sec / grace_sec) if grace_sec > 0 else 1.0
            self._apply_visual_state(
                hero_text=f"OFF TASK ({int(off_sec)}s / {int(round(grace_sec))}s)",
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
        outcome = self.monitor.step(sample, now_mono=now_mono)
        kind = outcome["kind"]
        if kind == "self_window":
            return False
        if outcome.get("snooze_resumed"):
            self.snooze_btn.set_label("_Break 5m")
            self.feedback.set_label("Break ended — monitoring resumed")
        if kind == "snoozed":
            remaining = max(0, int(round(outcome.get("remaining_sec", 0.0))))
            mins, secs = divmod(remaining, 60)
            hero = f"SNOOZED ({mins}m {secs:02d}s)"
            self._last_eval_ts = None
            self._apply_visual_state(
                hero_text=hero,
                why_text="On a 5-minute break — monitoring auto-resumes when timer ends",
                title_state="Snoozed",
                badge_cls="fg-paused",
                tray_icon="media-playback-pause",
                tray_tip=f"Focus Guard — {hero}",
                show_banner=False,
                show_grace=False,
            )
            return False
        if kind == "no_window":
            self._last_sample = None
            self._last_eval_ts = None
            self._set_window("Window: (none)")
            self._update_app_buttons()
            self._apply_visual_state(
                hero_text="NO ACTIVE WINDOW",
                why_text="No active window detected",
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
        while buf.get_line_count() - 1 > MAX_ITEMS:
            start = buf.get_start_iter()
            line_end = buf.get_iter_at_line(1)
            buf.delete(start, line_end)
        if at_bottom:
            self.text.scroll_to_mark(self._end_mark, 0.0, False, 0.0, 1.0)

    def _refresh_list(self):
        buf = self.text.get_buffer()
        buf.set_text("\n".join(self.items) + ("\n" if self.items else ""))


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="focus-guard-gui",
        description="Launch the Focus Guard GTK3 desktop task-drift monitor.",
    )
    p.add_argument(
        "--task",
        default="focus guard python terminal",
        help="Initial task description or keywords to monitor (default: 'focus guard python terminal')",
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
        default=30.0,
        help="Seconds off-task before alerting (default: 30.0)",
    )
    p.add_argument(
        "--sound",
        action="store_true",
        help="Play the system bell via paplay when an alert fires",
    )
    p.add_argument(
        "--no-notify",
        action="store_true",
        help="Disable desktop notifications when an alert fires",
    )
    args = p.parse_args(argv)
    if not Task(args.task).tokens:
        print(
            "focus-guard-gui: --task must contain at least one keyword",
            file=sys.stderr,
        )
        return 1
    lock_fd = state.acquire_lock()
    if lock_fd is None:
        print(
            "focus-guard-gui: another instance is already running",
            file=sys.stderr,
        )
        return 1
    try:
        _set_app_metadata()
        App(
            args.task,
            args.interval,
            sound=args.sound,
            notify_enabled=not args.no_notify,
            grace_sec=args.grace,
        )
        Gtk.main()
        return 0
    finally:
        state.release_lock(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
