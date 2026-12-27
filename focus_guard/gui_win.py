"""focus-guard Windows PySide6 GUI.

Mirrors the Focus Guard GTK3 desktop UX on Windows using PySide6 (Qt6) and
``QSystemTrayIcon``, with a thread-safe ``QtCore.Signal`` bridge for both the
background signal collector and ``windows-toasts`` COM MTA callbacks.

Requires: PySide6. Run:
    python -m focus_guard.gui --task "python coding" [--interval 1]
"""

import argparse
import math
import os
import queue
import sys
import threading
import time
from collections import deque

from PySide6 import QtCore, QtGui, QtWidgets

from . import (
    changelog,
    diagnostics,
    help_content,
    icons,
    settings as settings_store,
    signals,
    state,
    summary,
)
from .matcher import Task, keyword_blocker
from .monitor import Monitor
from .notifier import bell, notify_actionable
from .nudge import NudgeEpisode, build_nudge_copy
from .nudge_qt import NudgeWindow
from .session import (
    ACTIVITY_EMPTY_TEXT,
    DEFAULT_TASK,
    FEEDBACK_ERROR,
    FEEDBACK_INFO,
    FEEDBACK_SUCCESS,
    FEEDBACK_TRANSIENT_SEC,
    FEEDBACK_WARNING,
    FIRST_RUN_HINT_DISMISS,
    FIRST_RUN_HINT_FIND_HELP,
    FIRST_RUN_HINT_LINES,
    FIRST_RUN_HINT_TITLE,
    GOAL_PRESETS,
    GRACE_CHOICES,
    MAX_ITEMS,
    MINIMIZED_TO_TRAY_MESSAGE,
    RELEASES_URL,
    SNOOZE_CHOICES,
    WINDOWS_INSTALLER_URL,
    WINDOWS_PORTABLE_URL,
    SETTINGS_HEADING_ALERTS,
    SETTINGS_HEADING_STARTUP,
    SETTINGS_HEADING_TIPS,
    SNOOZE_SEC,
    format_session_text,
    normalize_grace_sec,
    resolve_updates_target,
    truncate_app_name,
)

_WINDOWS_UNINSTALL_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{8F4C7B6E-3D1A-4E9C-9B2A-1A2B3C4D5E6F}_is1"
)


def _windows_install_locations():
    """Return known Windows install directories (default + Inno registry)."""
    locations = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        locations.append(os.path.join(local, "Programs", "Focus Guard"))
    if sys.platform == "win32":
        try:
            import winreg
        except ImportError:
            winreg = None
        if winreg is not None:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, _WINDOWS_UNINSTALL_KEY
                ) as key:
                    loc, _kind = winreg.QueryValueEx(key, "InstallLocation")
                if isinstance(loc, str) and loc.strip():
                    locations.append(loc)
            except OSError:
                pass
    return locations


def is_portable_windows_build(
    executable=None, frozen=None, install_locations=None
):
    """Return True for a frozen Focus Guard running outside an install dir."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return False
    if install_locations is None:
        install_locations = _windows_install_locations()
    exe = executable or sys.executable
    exe_dir = os.path.abspath(os.path.dirname(os.path.abspath(exe)))
    if not install_locations:
        return True
    norm = lambda p: os.path.normcase(os.path.normpath(os.path.abspath(p)))
    return not any(
        norm(exe_dir) == norm(loc) for loc in install_locations if loc
    )


PERSIST_WARNING_SEC = 60.0
SETTINGS_SAVE_WARNING = (
    "Couldn't save settings — change is active for this session only"
)

_BADGE_STYLES = {
    "fg-on": "background-color: #1f7a34; color: #ffffff;",
    "fg-grace": "background-color: #f2cc60; color: #1f2328;",
    "fg-strayed": "background-color: #cf222e; color: #ffffff;",
    "fg-paused": "background-color: rgba(128, 128, 128, 0.16); color: palette(window-text);",
    "fg-snoozed": "background-color: #0969da; color: #ffffff;",
}

_GRACE_BAR_COLORS = {
    "fg-grace-bar": "#d4a72c",
    "fg-strayed-bar": "#cf222e",
}

_WINDOW_QSS = """
QFrame#fgCard {
    background-color: palette(base);
    border: 1px solid palette(mid);
    border-radius: 8px;
}
QLabel#fgHeroBadge {
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: bold;
    font-size: 13pt;
}
QLabel#fgWhy {
    font-size: 11pt;
    font-weight: 500;
}
QLabel#fgMuted {
    color: palette(placeholder-text);
}
QLabel#fgMeta {
    color: palette(placeholder-text);
    font-size: 9pt;
}
QLabel#fgAlertBanner {
    background-color: #cf222e;
    color: #ffffff;
    padding: 8px 10px;
    border-radius: 6px;
    font-weight: 600;
}
QPushButton[fgActive="true"] {
    background-color: palette(highlight);
    color: palette(highlighted-text);
    border: 1px solid palette(highlight);
    font-weight: 600;
}
QFrame#fgHint {
    background-color: palette(alternate-base);
    border: 1px solid palette(mid);
    border-radius: 8px;
}
QLabel#fgHintTitle {
    font-weight: 600;
}
QLabel[fgFeedback="success"] {
    color: #1a7f37;
    font-weight: 500;
}
QLabel[fgFeedback="warning"] {
    color: #9a6700;
    font-weight: 600;
}
QLabel[fgFeedback="error"] {
    color: #cf222e;
    font-weight: 700;
}
QLabel[fgFeedback="info"] {
    color: palette(text);
}
"""


def _set_accessible(widget, name=None, description=None):
    """Set Qt accessible name and/or description when supported."""
    try:
        if name is not None:
            widget.setAccessibleName(name)
        if description is not None:
            widget.setAccessibleDescription(description)
    except Exception:
        pass


_BRAND_ICON_CACHE = {}


def _load_brand_icon(path):
    """Load and cache a QIcon from *path*, returning None when unavailable."""
    if not path:
        return None
    if path not in _BRAND_ICON_CACHE:
        try:
            icon = QtGui.QIcon(path)
        except Exception:
            icon = None
        _BRAND_ICON_CACHE[path] = (
            icon if icon is not None and not icon.isNull() else None
        )
    return _BRAND_ICON_CACHE.get(path)


class _SignalBridge(QtCore.QObject):
    """Thread-safe Qt signal bridge for collector, alert, and toast callbacks."""

    sample_ready = QtCore.Signal(int, object)
    alert_error = QtCore.Signal(str)
    trust_requested = QtCore.Signal(str)
    snooze_requested = QtCore.Signal()


class _MainWindow(QtWidgets.QWidget):
    """Top-level window that delegates close events to the WinApp controller."""

    def __init__(self, app_controller):
        super().__init__()
        self._app_controller = app_controller

    def closeEvent(self, event):
        if self._app_controller._handle_close_event():
            event.ignore()
            return
        self._app_controller.shutdown()
        event.accept()


class WinApp:
    """Main PySide6 application controller for Focus Guard on Windows."""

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
        tray_available=None,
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
        self._quitting = False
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

        self._bridge = _SignalBridge()
        self._bridge.sample_ready.connect(self._on_sample)
        self._bridge.alert_error.connect(self._on_alert_error)
        self._bridge.trust_requested.connect(self._on_trust_app)
        self._bridge.snooze_requested.connect(self._start_snooze)

        self.win = _MainWindow(self)
        self.win.setStyleSheet(_WINDOW_QSS)
        _set_accessible(self.win, name="Focus Guard")
        base_icon = _load_brand_icon(icons.base_icon_path())
        self.win.setWindowIcon(
            base_icon
            or self._std_icon(QtWidgets.QStyle.StandardPixmap.SP_ComputerIcon)
        )
        self.win.resize(640, 420)
        self.win.setMinimumSize(640, 440)
        self._set_title_state("Ready")

        root = QtWidgets.QVBoxLayout(self.win)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)
        self._root_layout = root

        # First-run hint card (inline, dismissible; hidden in Compact HUD)
        hint_card = QtWidgets.QFrame()
        hint_card.setObjectName("fgHint")
        self.hint_card = hint_card
        _set_accessible(
            hint_card,
            name="First-run tips",
            description=(
                "Three quick tips for setting a goal, running in the tray, "
                "and reading drift explanations"
            ),
        )
        hint_layout = QtWidgets.QVBoxLayout(hint_card)
        hint_layout.setContentsMargins(10, 8, 10, 8)
        hint_layout.setSpacing(4)
        hint_title = QtWidgets.QLabel(FIRST_RUN_HINT_TITLE)
        hint_title.setObjectName("fgHintTitle")
        hint_layout.addWidget(hint_title)
        for index, text in enumerate(FIRST_RUN_HINT_LINES, start=1):
            line = QtWidgets.QLabel(f"{index}. {text}")
            line.setWordWrap(True)
            line.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            hint_layout.addWidget(line)
        hint_help = QtWidgets.QLabel(FIRST_RUN_HINT_FIND_HELP)
        hint_help.setWordWrap(True)
        hint_help.setObjectName("fgMeta")
        hint_layout.addWidget(hint_help)
        hint_actions = QtWidgets.QHBoxLayout()
        hint_actions.addStretch(1)
        hint_tour = QtWidgets.QPushButton("Take &the tour")
        hint_tour.setToolTip("Open the short tutorial")
        _set_accessible(
            hint_tour,
            name="Take the tour",
            description="Open the Focus Guard tutorial",
        )
        hint_tour.clicked.connect(self._on_show_tutorial)
        self.hint_tour_btn = hint_tour
        hint_actions.addWidget(hint_tour)
        hint_dismiss = QtWidgets.QPushButton(FIRST_RUN_HINT_DISMISS)
        hint_dismiss.setToolTip("Dismiss these first-run tips")
        _set_accessible(
            hint_dismiss,
            name=FIRST_RUN_HINT_DISMISS,
            description="Dismiss the first-run tips card",
        )
        hint_dismiss.clicked.connect(self._on_dismiss_hint)
        self.hint_dismiss_btn = hint_dismiss
        hint_actions.addWidget(hint_dismiss)
        hint_layout.addLayout(hint_actions)
        root.addWidget(hint_card)
        self._sync_hint_visibility()

        # Goal row
        goal_row = QtWidgets.QHBoxLayout()
        goal_row.setSpacing(8)
        goal_lbl = QtWidgets.QLabel("&What are you working on:")
        self.task_entry = QtWidgets.QLineEdit()
        self.task_entry.setText(self.task_keywords)
        self.task_entry.setPlaceholderText("e.g. antigravity terminal, python coding")
        self.task_entry.setToolTip(
            "Describe your current goal in plain English. "
            "Press Enter to apply, or Escape to revert (Ctrl+L to focus)."
        )
        _set_accessible(
            self.task_entry,
            name="Current goal",
            description="Enter keywords or a plain-English description of your goal",
        )
        goal_lbl.setBuddy(self.task_entry)
        self.task_entry.returnPressed.connect(self._apply_task)
        self.task_entry.textChanged.connect(self._sync_goal_dirty_state)

        self.apply_btn = QtWidgets.QPushButton("Set &Goal")
        self.apply_btn.setToolTip("Apply the goal and reset focus drift detection (Enter)")
        _set_accessible(
            self.apply_btn,
            description="Apply the entered goal and reset drift detection",
        )
        self.apply_btn.clicked.connect(self._apply_task)

        self.compact_btn = QtWidgets.QPushButton("&Compact")
        self.compact_btn.setCheckable(True)
        self.compact_btn.setToolTip("Toggle compact corner HUD mode (Ctrl+M)")
        _set_accessible(
            self.compact_btn,
            name="Compact mode",
            description="Hide secondary rows for a compact corner HUD",
        )
        self.compact_btn.toggled.connect(self._on_compact_toggled)

        goal_row.addWidget(goal_lbl)
        goal_row.addWidget(self.task_entry, 1)
        goal_row.addWidget(self.apply_btn)
        goal_row.addWidget(self.compact_btn)
        root.addLayout(goal_row)

        # Hero status card
        hero_frame = QtWidgets.QFrame()
        hero_frame.setObjectName("fgCard")
        hero_layout = QtWidgets.QVBoxLayout(hero_frame)
        hero_layout.setContentsMargins(14, 14, 14, 14)
        hero_layout.setSpacing(6)

        hero_header = QtWidgets.QHBoxLayout()
        hero_header.setSpacing(8)
        self.hero_icon = QtWidgets.QLabel()
        self._set_hero_icon("fg-paused")
        self.hero_state = QtWidgets.QLabel(self._last_hero_state)
        self.hero_state.setObjectName("fgHeroBadge")
        self.hero_state.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.hero_state, name="Current focus status")
        self._set_hero_style("fg-paused")
        self.status = self.hero_state
        hero_header.addWidget(self.hero_icon)
        hero_header.addWidget(self.hero_state)
        hero_header.addStretch(1)
        hero_layout.addLayout(hero_header)

        self.grace_bar = QtWidgets.QProgressBar()
        self.grace_bar.setRange(0, 100)
        self.grace_bar.setTextVisible(True)
        _set_accessible(
            self.grace_bar,
            name="Grace countdown",
            description="Seconds off task before a drift alert fires",
        )
        self.grace_bar.hide()
        self._set_grace_bar_style("fg-grace-bar")
        hero_layout.addWidget(self.grace_bar)

        self.alert_banner = QtWidgets.QLabel("")
        self.alert_banner.setObjectName("fgAlertBanner")
        self.alert_banner.setWordWrap(True)
        self.alert_banner.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.alert_banner, name="Drift alert banner")
        self.alert_banner.hide()
        hero_layout.addWidget(self.alert_banner)

        self.why_label = QtWidgets.QLabel(self._last_why_text)
        self.why_label.setObjectName("fgWhy")
        self.why_label.setWordWrap(True)
        self.why_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.why_label, name="Focus explanation")
        hero_layout.addWidget(self.why_label)

        self.window_label = QtWidgets.QLabel(self._last_window_text)
        self.window_label.setObjectName("fgMuted")
        self.window_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.window_label, name="Active window")
        hero_layout.addWidget(self.window_label)

        self.session_label = QtWidgets.QLabel(
            format_session_text(self._focused_sec, self._off_sec, self._alert_count)
        )
        self.session_label.setObjectName("fgMeta")
        _set_accessible(self.session_label, name="Session summary")
        hero_layout.addWidget(self.session_label)
        self.elapsed_label = QtWidgets.QLabel("Monitored 0s")
        self.elapsed_label.setObjectName("fgMeta")
        _set_accessible(self.elapsed_label, name="Session elapsed")
        hero_layout.addWidget(self.elapsed_label)
        self.version_label = QtWidgets.QLabel(f"v{diagnostics.app_version()}")
        self.version_label.setObjectName("fgMeta")
        self.version_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.version_label, name="Focus Guard version")
        hero_layout.addWidget(self.version_label)
        root.addWidget(hero_frame)

        # Primary action bar
        ctrl_row = QtWidgets.QHBoxLayout()
        ctrl_row.setSpacing(8)
        self.pause_btn = QtWidgets.QPushButton("&Pause monitoring")
        self.pause_btn.setCheckable(True)
        self.pause_btn.setToolTip(
            "Pause or resume window sampling and drift detection (Ctrl+P)"
        )
        _set_accessible(
            self.pause_btn,
            name="Pause or resume monitoring",
            description="Toggle pausing and resuming window monitoring",
        )
        self.pause_btn.toggled.connect(self._on_pause_toggled)
        ctrl_row.addWidget(self.pause_btn)

        self.snooze_btn = QtWidgets.QPushButton("&Break 5m")
        self.snooze_btn.setToolTip(
            "Pause monitoring for a break with automatic resume (Ctrl+B)"
        )
        _set_accessible(
            self.snooze_btn,
            description="Start or end a timed auto-resuming break",
        )
        self.snooze_btn.clicked.connect(self._on_snooze_clicked)
        ctrl_row.addWidget(self.snooze_btn)

        self.snooze_combo = QtWidgets.QComboBox()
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
            self.snooze_combo.addItem(f"{sec // 60}m", sec)
        self.snooze_combo.setCurrentIndex(default_snooze_idx)
        self.snooze_combo.setToolTip("Break duration")
        _set_accessible(
            self.snooze_combo,
            name="Break duration",
            description="Choose break duration before auto-resume",
        )
        self.snooze_combo.currentIndexChanged.connect(self._on_snooze_duration_changed)
        ctrl_row.addWidget(self.snooze_combo)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        sep.setFrameShadow(QtWidgets.QFrame.Shadow.Sunken)
        ctrl_row.addWidget(sep)

        self.trust_btn = QtWidgets.QPushButton("&Trust this app")
        self.trust_btn.setToolTip("Always treat the active application as on-task")
        _set_accessible(
            self.trust_btn, description="Trust the currently active application"
        )
        self.trust_btn.clicked.connect(lambda: self._on_trust_app())
        ctrl_row.addWidget(self.trust_btn)

        self.flag_btn = QtWidgets.QPushButton("&Flag as distraction")
        self.flag_btn.setToolTip("Always treat the active application as a distraction")
        _set_accessible(
            self.flag_btn,
            description="Flag the currently active application as a distraction",
        )
        self.flag_btn.clicked.connect(self._on_flag_app)
        ctrl_row.addWidget(self.flag_btn)

        self.trust_keyword_btn = QtWidgets.QPushButton("Trust &keyword")
        self.trust_keyword_btn.setVisible(False)
        self.trust_keyword_btn.setToolTip(
            "Trust the blocking keyword so it no longer counts as a distraction"
        )
        _set_accessible(
            self.trust_keyword_btn,
            name="Trust keyword",
            description="Add the blocking keyword to trusted keywords",
        )
        self.trust_keyword_btn.clicked.connect(self._on_trust_keyword)
        ctrl_row.addWidget(self.trust_keyword_btn)
        ctrl_row.addStretch(1)

        self.quit_btn = QtWidgets.QPushButton("&Quit")
        self.quit_btn.setToolTip("Stop monitoring and exit Focus Guard (Ctrl+Q)")
        _set_accessible(
            self.quit_btn,
            name="Quit Focus Guard",
            description="Stop monitoring and exit Focus Guard",
        )
        self.quit_btn.clicked.connect(self._on_quit_clicked)
        ctrl_row.addWidget(self.quit_btn)
        self._update_app_buttons()
        root.addLayout(ctrl_row)

        # Secondary bar (summary, rules, settings)
        self.fb_widget = QtWidgets.QWidget()
        fb_row = QtWidgets.QHBoxLayout(self.fb_widget)
        fb_row.setContentsMargins(0, 0, 0, 0)
        fb_row.setSpacing(8)

        self.summary_btn = QtWidgets.QPushButton("Focus summar&y…")
        self.summary_btn.setToolTip("View today's and 7-day focus summary")
        _set_accessible(
            self.summary_btn,
            description="Open dialog showing focus summary from activity logs",
        )
        self.summary_btn.clicked.connect(self._on_show_summary)
        fb_row.addWidget(self.summary_btn)

        self.manage_btn = QtWidgets.QPushButton("&Manage rules…")
        self.manage_btn.setToolTip("View and remove saved trusted or flagged rules")
        _set_accessible(
            self.manage_btn,
            description="Open dialog to manage saved app and keyword rules",
        )
        self.manage_btn.clicked.connect(self._on_manage_rules)
        fb_row.addWidget(self.manage_btn)

        self.updates_btn = QtWidgets.QPushButton("&Updates")
        _updates_target = resolve_updates_target(
            "win32",
            portable=is_portable_windows_build(),
            debian_family=False,
        )
        self.updates_btn.setToolTip(
            f"{_updates_target['tooltip']} (opens the Releases page if that fails)"
        )
        _set_accessible(
            self.updates_btn,
            description="Open your browser to download the latest Focus Guard installer from GitHub Releases",
        )
        self.updates_btn.clicked.connect(self._on_open_updates)
        fb_row.addWidget(self.updates_btn)

        self.undo_btn = QtWidgets.QPushButton("Undo")
        self.undo_btn.setToolTip(
            "Undo the last Trust or Flag rule change (Ctrl+Z)"
        )
        self.undo_btn.setVisible(False)
        _set_accessible(
            self.undo_btn,
            name="Undo last rule change",
            description="Restore rules from before the last Trust or Flag action",
        )
        self.undo_btn.clicked.connect(self._on_undo_rule)
        fb_row.addWidget(self.undo_btn)
        fb_row.addStretch(1)

        self.help_btn = QtWidgets.QPushButton("&Help")
        self.help_btn.setToolTip(
            "Tutorial, FAQ, keyboard shortcuts, changelog, documentation, and About"
        )
        _set_accessible(
            self.help_btn,
            name="Help",
            description="Open help: tutorial, FAQ, shortcuts, changelog, documentation, about",
        )
        help_menu = QtWidgets.QMenu(self.help_btn)
        for label, attr, callback in (
            ("Tutorial…", "help_tutorial_btn", self._on_show_tutorial),
            ("FAQ…", "help_faq_btn", self._on_show_faq),
            (
                "Keyboard shortcuts…",
                "help_shortcuts_btn",
                self._on_show_shortcuts,
            ),
            ("Changelog…", "help_changelog_btn", self._on_show_changelog),
            ("Documentation", "help_docs_btn", self._on_open_docs),
            ("About Focus Guard…", "help_about_btn", self._on_about),
        ):
            action = help_menu.addAction(label)
            action.triggered.connect(callback)
            setattr(self, attr, action)
        self.help_btn.setMenu(help_menu)
        self.help_menu = help_menu
        fb_row.addWidget(self.help_btn)

        self.settings_btn = QtWidgets.QPushButton("&Settings")
        self.settings_btn.setToolTip(
            "Configure notifications, alert sound, and nudge delay"
        )
        _set_accessible(
            self.settings_btn,
            name="Settings",
            description="Open settings for notifications, sound, and nudge delay",
        )
        settings_menu = QtWidgets.QMenu(self.settings_btn)
        settings_container = QtWidgets.QWidget(settings_menu)
        pop_layout = QtWidgets.QVBoxLayout(settings_container)
        pop_layout.setContentsMargins(10, 8, 10, 8)
        pop_layout.setSpacing(8)

        self.alerts_heading = QtWidgets.QLabel(SETTINGS_HEADING_ALERTS)
        self.alerts_heading.setObjectName("fgHintTitle")
        pop_layout.addWidget(self.alerts_heading)
        self.notify_chk = QtWidgets.QCheckBox("&Notifications")
        self.notify_chk.setChecked(self.notify_enabled)
        self.notify_chk.setToolTip("Show desktop notifications when straying from task")
        _set_accessible(
            self.notify_chk,
            description="Enable or disable desktop notifications for drift alerts",
        )
        self.notify_chk.toggled.connect(self._on_notify_toggled)
        pop_layout.addWidget(self.notify_chk)

        self.nudge_chk = QtWidgets.QCheckBox("Show nudge c&ard")
        self.nudge_chk.setChecked(self.nudge_enabled)
        self.nudge_chk.setToolTip(
            "Show an always-on-top Focus Guard card when straying from task"
        )
        _set_accessible(
            self.nudge_chk,
            description="Enable or disable the on-screen drift nudge card",
        )
        self.nudge_chk.toggled.connect(self._on_nudge_toggled)
        pop_layout.addWidget(self.nudge_chk)

        self.sound_chk = QtWidgets.QCheckBox("S&ound")
        self.sound_chk.setChecked(self.sound)
        self.sound_chk.setToolTip("Play alert bell sound when straying from task")
        _set_accessible(
            self.sound_chk,
            description="Enable or disable sound bell for drift alerts",
        )
        self.sound_chk.toggled.connect(self._on_sound_toggled)
        pop_layout.addWidget(self.sound_chk)

        delay_row = QtWidgets.QHBoxLayout()
        delay_row.setSpacing(8)
        grace_lbl = QtWidgets.QLabel("Alert &delay:")
        self.grace_combo = QtWidgets.QComboBox()
        self._grace_values = [float(sec) for sec in GRACE_CHOICES]
        if not any(
            abs(value - self.grace_sec) < 1e-9 for value in self._grace_values
        ):
            self._grace_values.append(self.grace_sec)
        for sec in self._grace_values:
            self.grace_combo.addItem(f"{sec:g}s", sec)
        closest_idx = min(
            range(len(self._grace_values)),
            key=lambda i: abs(self._grace_values[i] - self.grace_sec),
        )
        self.grace_combo.setCurrentIndex(closest_idx)
        self.grace_combo.setToolTip("Seconds off-task before alerting")
        _set_accessible(
            self.grace_combo,
            name="Alert delay",
            description="Select seconds off-task before alerting",
        )
        self.grace_combo.currentIndexChanged.connect(self._on_grace_changed)
        grace_lbl.setBuddy(self.grace_combo)
        delay_row.addWidget(grace_lbl)
        delay_row.addWidget(self.grace_combo)
        pop_layout.addLayout(delay_row)
        self.startup_heading = QtWidgets.QLabel(SETTINGS_HEADING_STARTUP)
        self.startup_heading.setObjectName("fgHintTitle")
        pop_layout.addWidget(self.startup_heading)
        self.close_to_tray_chk = QtWidgets.QCheckBox(
            "Clos&e window hides to tray"
        )
        self.close_to_tray_chk.setChecked(self._close_to_tray_enabled())
        self.close_to_tray_chk.setToolTip(
            "When off, the window close button exits Focus Guard instead of "
            "hiding to the tray"
        )
        _set_accessible(
            self.close_to_tray_chk,
            name="Close window hides to tray",
            description="Keep Focus Guard running in the tray when the window is closed; off means closing quits",
        )
        self.close_to_tray_chk.toggled.connect(
            self._on_close_to_tray_toggled
        )
        pop_layout.addWidget(self.close_to_tray_chk)
        self.autostart_label = QtWidgets.QLabel(
            diagnostics.autostart_status_text(
                diagnostics.autostart_enabled(platform_name="win32")
            )
        )
        self.autostart_label.setWordWrap(True)
        self.autostart_label.setObjectName("fgMeta")
        _set_accessible(self.autostart_label, name="Autostart status")
        pop_layout.addWidget(self.autostart_label)
        self.tips_heading = QtWidgets.QLabel(SETTINGS_HEADING_TIPS)
        self.tips_heading.setObjectName("fgHintTitle")
        pop_layout.addWidget(self.tips_heading)

        self.show_hint_btn = QtWidgets.QPushButton("Show first-run t&ips")
        self.show_hint_btn.setToolTip("Show the first-run tips card again")
        _set_accessible(
            self.show_hint_btn,
            name="Show first-run tips",
            description="Show the first-run tips card again",
        )
        self.show_hint_btn.clicked.connect(self._on_show_hint)
        pop_layout.addWidget(self.show_hint_btn)
        self.show_tutorial_btn = QtWidgets.QPushButton("Show tutorial")
        self.show_tutorial_btn.setToolTip("Open the Focus Guard tutorial again")
        _set_accessible(
            self.show_tutorial_btn,
            name="Show tutorial",
            description="Open the Focus Guard tutorial again",
        )
        self.show_tutorial_btn.clicked.connect(self._on_show_tutorial)
        pop_layout.addWidget(self.show_tutorial_btn)
        self.help_hint_label = QtWidgets.QLabel(
            "Tutorial, FAQ, shortcuts, Changelog, Documentation, and About are under Help."
        )
        self.help_hint_label.setWordWrap(True)
        self.help_hint_label.setObjectName("fgMeta")
        pop_layout.addWidget(self.help_hint_label)

        settings_action = QtWidgets.QWidgetAction(settings_menu)
        settings_action.setDefaultWidget(settings_container)
        settings_menu.addAction(settings_action)
        self.settings_btn.setMenu(settings_menu)
        fb_row.addWidget(self.settings_btn)
        root.addWidget(self.fb_widget)

        # Starter goal presets
        self.preset_widget = QtWidgets.QWidget()
        preset_row = QtWidgets.QHBoxLayout(self.preset_widget)
        preset_row.setContentsMargins(0, 0, 0, 0)
        preset_row.setSpacing(6)
        preset_lbl = QtWidgets.QLabel("Quick start:")
        preset_lbl.setObjectName("fgMuted")
        preset_row.addWidget(preset_lbl)
        self.preset_buttons = []
        for label, goal in GOAL_PRESETS:
            btn = QtWidgets.QPushButton(label)
            btn.setToolTip(f"Set goal to: {goal}")
            btn.clicked.connect(lambda _checked=False, g=goal: self._apply_preset(g))
            preset_row.addWidget(btn)
            self.preset_buttons.append((label, goal, btn))
        preset_row.addStretch(1)
        root.addWidget(self.preset_widget)
        self._update_preset_state()

        # Feedback label
        initial_feedback = (
            "Tip: Enter what you're working on above or pick a Quick start preset."
            if self.task_keywords == DEFAULT_TASK
            else ""
        )
        self.feedback = QtWidgets.QLabel(initial_feedback)
        self.feedback.setWordWrap(True)
        self.feedback.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(self.feedback, name="Task feedback")
        root.addWidget(self.feedback)
        self._sync_goal_dirty_state()

        # Collapsible activity log
        self.expander_widget = QtWidgets.QWidget()
        exp_layout = QtWidgets.QVBoxLayout(self.expander_widget)
        exp_layout.setContentsMargins(0, 0, 0, 0)
        exp_layout.setSpacing(4)

        self.expander_btn = QtWidgets.QPushButton("▶ Recent acti&vity")
        self.expander_btn.setCheckable(True)
        self.expander_btn.setFlat(True)
        self.expander_btn.setStyleSheet("text-align: left; font-weight: 500;")
        _set_accessible(
            self.expander_btn,
            name="Recent activity",
            description="Expand or collapse recent window activity log",
        )
        self.expander_btn.toggled.connect(self._on_expander_toggled)
        exp_layout.addWidget(self.expander_btn)

        self.activity_panel = QtWidgets.QWidget()
        act_layout = QtWidgets.QVBoxLayout(self.activity_panel)
        act_layout.setContentsMargins(0, 0, 0, 0)
        act_layout.setSpacing(6)

        self.log_empty_label = QtWidgets.QLabel(ACTIVITY_EMPTY_TEXT)
        self.log_empty_label.setWordWrap(True)
        self.log_empty_label.setObjectName("fgMeta")
        _set_accessible(self.log_empty_label, name="Activity log empty state")
        act_layout.addWidget(self.log_empty_label)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMinimumHeight(140)
        _set_accessible(
            self.text,
            name="Recent activity log",
            description="Scrollable log of sampled windows and focus explanations",
        )
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        self.text.setFont(mono)
        act_layout.addWidget(self.text, 1)

        clear_row = QtWidgets.QHBoxLayout()
        clear_row.addStretch(1)
        self.clear_btn = QtWidgets.QPushButton("Clear activity &log")
        self.clear_btn.setToolTip(
            "Clear the displayed activity log without resetting totals or drift detection"
        )
        _set_accessible(
            self.clear_btn,
            description="Clear the displayed activity log without resetting drift state",
        )
        self.clear_btn.clicked.connect(self._clear_activity_log)
        clear_row.addWidget(self.clear_btn)
        act_layout.addLayout(clear_row)

        self._update_log_empty_state()
        self.activity_panel.hide()
        exp_layout.addWidget(self.activity_panel, 1)
        root.addWidget(self.expander_widget, 1)

        tab_chain = [
            self.hint_dismiss_btn,
            self.task_entry,
            self.apply_btn,
            self.compact_btn,
        ]
        tab_chain.extend(btn for _label, _goal, btn in self.preset_buttons)
        tab_chain.extend(
            [
                self.pause_btn,
                self.snooze_btn,
                self.snooze_combo,
                self.trust_btn,
                self.flag_btn,
                self.trust_keyword_btn,
                self.quit_btn,
                self.summary_btn,
                self.manage_btn,
                self.updates_btn,
                self.undo_btn,
                self.settings_btn,
                self.expander_btn,
                self.text,
                self.clear_btn,
            ]
        )
        for before, after in zip(tab_chain, tab_chain[1:]):
            QtWidgets.QWidget.setTabOrder(before, after)

        # Keyboard shortcuts
        self._shortcuts = []
        for seq, cb in (
            ("Ctrl+Q", self._request_quit),
            ("Ctrl+L", self._accel_focus_goal),
            ("Ctrl+P", self._accel_toggle_pause),
            ("Ctrl+B", self._accel_toggle_break),
            ("Ctrl+M", self._accel_toggle_compact),
            ("Ctrl+Shift+N", self._accel_focus_nudge),
            ("Ctrl+Z", self._accel_undo_rule),
            ("Escape", self._accel_escape),
            ("F1", self._accel_show_tutorial),
        ):
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self.win)
            sc.activated.connect(cb)
            self._shortcuts.append(sc)

        # System tray
        self._tray = None
        self._tray_show_action = None
        self._tray_pause_action = None
        self._tray_snooze_action = None
        if tray_available is None:
            tray_available = QtWidgets.QSystemTrayIcon.isSystemTrayAvailable()
        if tray_available:
            self._init_tray()

        # Background worker threads
        threading.Thread(
            target=self._collector_loop, daemon=True, name="fg-collector"
        ).start()
        threading.Thread(
            target=self._alert_loop, daemon=True, name="fg-alert"
        ).start()

        if start_minimized and self._tray is not None:
            self._set_feedback(
                MINIMIZED_TO_TRAY_MESSAGE,
                FEEDBACK_INFO,
            )
        else:
            self.win.show()
        interval_ms = max(50, int(round(float(interval) * 1000.0)))
        self._sample_timer = QtCore.QTimer(self.win)
        self._sample_timer.setInterval(interval_ms)
        self._sample_timer.timeout.connect(self._sample_cb)
        self._sample_timer.start()

        self._activation_timer = QtCore.QTimer(self.win)
        self._activation_timer.setInterval(1000)
        self._activation_timer.timeout.connect(self._poll_show_request)
        self._activation_timer.start()

    # -- Monitor pass-through properties ------------------------------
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

    # -- Icons & styles -----------------------------------------------
    def _std_icon(self, sp):
        return self.win.style().standardIcon(sp)

    def _icon_for_style(self, badge_cls):
        state_icon = _load_brand_icon(icons.state_icon_path(badge_cls))
        if state_icon is not None:
            return state_icon
        sp_map = {
            "fg-on": QtWidgets.QStyle.StandardPixmap.SP_DialogApplyButton,
            "fg-grace": QtWidgets.QStyle.StandardPixmap.SP_MessageBoxWarning,
            "fg-strayed": QtWidgets.QStyle.StandardPixmap.SP_MessageBoxCritical,
            "fg-paused": QtWidgets.QStyle.StandardPixmap.SP_MediaPause,
            "fg-snoozed": QtWidgets.QStyle.StandardPixmap.SP_BrowserReload,
        }
        return self._std_icon(
            sp_map.get(badge_cls, QtWidgets.QStyle.StandardPixmap.SP_ComputerIcon)
        )

    def _set_hero_icon(self, badge_cls):
        icon = self._icon_for_style(badge_cls)
        self.hero_icon.setPixmap(icon.pixmap(20, 20))

    def _set_hero_style(self, cls_name):
        style = _BADGE_STYLES.get(cls_name, _BADGE_STYLES["fg-paused"])
        self.hero_state.setStyleSheet(style)

    def _set_grace_bar_style(self, cls_name):
        color = _GRACE_BAR_COLORS.get(cls_name, "#d4a72c")
        self.grace_bar.setStyleSheet(
            f"QProgressBar::chunk {{ background-color: {color}; }}"
        )

    # -- Tray lifecycle -----------------------------------------------
    def _init_tray(self):
        tray = QtWidgets.QSystemTrayIcon(
            self._icon_for_style("fg-paused"), parent=self.win
        )
        tray.setToolTip("Focus Guard — Ready")
        menu = QtWidgets.QMenu(self.win)

        self._tray_show_action = menu.addAction("Hide Window")
        self._tray_show_action.triggered.connect(self._toggle_window_visibility)
        menu.addSeparator()

        self._tray_pause_action = menu.addAction("Pause monitoring")
        self._tray_pause_action.triggered.connect(self._tray_toggle_pause)

        self._tray_snooze_action = menu.addAction(self._tray_break_label())
        self._tray_snooze_action.triggered.connect(self._on_snooze_clicked)
        menu.addSeparator()

        quit_action = menu.addAction("Quit")
        quit_action.triggered.connect(self._request_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._update_tray_labels()

    def _on_tray_activated(self, reason):
        if reason in (
            QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
            QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_window_visibility()

    def _update_tray(self, tooltip, badge_cls="fg-paused"):
        if self._tray is None:
            return
        self._tray.setToolTip(tooltip)
        self._tray.setIcon(self._icon_for_style(badge_cls))

    def _update_tray_labels(self):
        if self._tray is None:
            return
        if self._tray_show_action is not None:
            self._tray_show_action.setText(
                "Hide Window" if self.win.isVisible() else "Show Window"
            )
        if self._tray_pause_action is not None:
            self._tray_pause_action.setText(
                "Resume monitoring" if self._paused else "Pause monitoring"
            )
        if self._tray_snooze_action is not None:
            self._tray_snooze_action.setText(
                "End Break"
                if self.monitor.snooze_remaining() > 0
                else self._tray_break_label()
            )

    def _hide_to_tray(self):
        self.win.hide()
        self._set_feedback(MINIMIZED_TO_TRAY_MESSAGE, FEEDBACK_INFO)
        self._update_tray_labels()

    def _show_window(self):
        self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()
        self._update_tray_labels()

    def _toggle_window_visibility(self):
        if self.win.isVisible():
            self._hide_to_tray()
        else:
            self._show_window()

    def _close_to_tray_enabled(self):
        value = self._settings.get("close_to_tray", True)
        return value if isinstance(value, bool) else True

    def _on_close_to_tray_toggled(self, checked):
        value = bool(checked)
        persisted = self._persist_setting("close_to_tray", value)
        if persisted:
            self._set_feedback(
                "Window close hides to tray"
                if value
                else "Window close quits Focus Guard",
                FEEDBACK_SUCCESS,
            )

    def _handle_close_event(self):
        if (
            not self._quitting
            and self._tray is not None
            and self._close_to_tray_enabled()
        ):
            self._hide_to_tray()
            return True
        if (
            not self._quitting
            and self._goal_dirty
            and not self._confirm_discard_goal_edit()
        ):
            self._cancel_quit_with_unsaved_goal()
            return True
        return False

    def _prepare_for_external_shutdown(self):
        """Stop cleanly for an installer/session shutdown instead of hiding to tray."""
        self._quitting = True
        try:
            self.win.close()
        except Exception:
            pass
        self.shutdown()

    def _on_commit_data_request(self, _session_manager=None):
        """Handle Windows session-end / Restart Manager close requests."""
        self._prepare_for_external_shutdown()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()

    # -- Shortcuts & window toggles -----------------------------------
    def _accel_focus_goal(self):
        self.task_entry.setFocus()
        self.task_entry.selectAll()

    def _accel_toggle_pause(self):
        self._tray_toggle_pause()

    def _accel_toggle_break(self):
        self._on_snooze_clicked()

    def _accel_toggle_compact(self):
        target = not self._compact
        self._updating_compact_btn = True
        try:
            self.compact_btn.setChecked(target)
        finally:
            self._updating_compact_btn = False
        if self._compact != target:
            self._on_compact_toggled(target)

    def _nudge_is_active(self):
        nudge = self._nudge
        if nudge is None:
            return False
        visible = getattr(nudge, "_visible", None)
        if visible is not None:
            return bool(visible)
        return bool(getattr(nudge, "visible", False))

    def _accel_focus_nudge(self):
        if not self._nudge_is_active():
            return False
        focus_card = getattr(self._nudge, "focus_card", None)
        if callable(focus_card):
            return bool(focus_card())
        return False

    def _accel_show_tutorial(self):
        self._on_show_tutorial()

    def _set_rule_undo(self, snapshot, label, reset_to_on_task):
        self._rule_undo = {
            "snapshot": snapshot,
            "label": label,
            "reset_to_on_task": bool(reset_to_on_task),
        }
        self.undo_btn.setToolTip(f"Undo: {label} (Ctrl+Z)")
        _set_accessible(
            self.undo_btn,
            name="Undo last rule change",
            description=f"Undo rule change: {label}",
        )
        self.undo_btn.setVisible(True)

    def _clear_rule_undo(self):
        self._rule_undo = None
        self.undo_btn.setVisible(False)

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

    def _accel_escape(self):
        if self._goal_dirty:
            self.task_entry.setText(self._active_task_text)
            self._sync_goal_dirty_state()
            return
        if self._nudge_is_active():
            self._dismiss_nudge()
            return
        if self._tray is not None:
            self._hide_to_tray()

    def _confirm_discard_goal_edit(self):
        """Ask before quitting with an unsaved goal edit; True = discard & quit."""
        box = QtWidgets.QMessageBox(self.win)
        box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        box.setWindowTitle("Unsaved goal change")
        box.setText("Discard unsaved goal change and quit?")
        box.setInformativeText(
            "Your typed goal hasn't been applied. Press Set Goal to apply "
            "it, or discard it and quit."
        )
        discard = box.addButton(
            "Discard and quit", QtWidgets.QMessageBox.ButtonRole.DestructiveRole
        )
        cancel = box.addButton(
            "Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole
        )
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is discard

    def _cancel_quit_with_unsaved_goal(self):
        self._set_feedback(
            "Unsaved goal — press Set Goal to apply or Esc to revert",
            FEEDBACK_WARNING,
        )
        self.task_entry.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

    def _request_quit(self, *_args):
        """Quit path that guards an unsaved goal edit before shutting down."""
        if self._stopped:
            return True
        if self._quitting:
            return True
        if self._goal_dirty and not self._confirm_discard_goal_edit():
            self._cancel_quit_with_unsaved_goal()
            return False
        self._accel_quit()
        return True

    def _on_quit_clicked(self, *_args):
        self._request_quit()

    def _accel_quit(self):
        self._quitting = True
        self.shutdown()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()

    def _sync_hint_visibility(self):
        """Show the first-run hint only when not dismissed or in Compact HUD."""
        self.hint_card.setVisible(
            (not self._hint_dismissed) and (not self._compact)
        )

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

    def _on_compact_toggled(self, checked):
        if self._updating_compact_btn:
            return
        compact = bool(checked)
        self._compact = compact
        for widget in (self.preset_widget, self.fb_widget, self.expander_widget):
            widget.setVisible(not compact)
        self._sync_hint_visibility()

    def _on_expander_toggled(self, expanded):
        self.expander_btn.setText(
            "▼ Recent acti&vity" if expanded else "▶ Recent acti&vity"
        )
        self.activity_panel.setVisible(bool(expanded))

    def shutdown(self):
        """Stop timers, worker threads, and tray icon cleanly."""
        if self._stopped:
            return
        self._stopped = True
        self._quitting = True
        if getattr(self, "_sample_timer", None) is not None:
            self._sample_timer.stop()
        if getattr(self, "_activation_timer", None) is not None:
            self._activation_timer.stop()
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
        if self._tray is not None:
            self._tray.hide()
            self._tray = None
        if self._nudge is not None:
            try:
                self._nudge.hide()
                self._nudge.deleteLater()
            except Exception:
                pass
            self._nudge = None
        try:
            self.monitor.mark_stopped()
        except Exception:
            pass

    # -- Visual state helpers -----------------------------------------
    def _update_session_label(self):
        self.session_label.setText(
            format_session_text(self._focused_sec, self._off_sec, self._alert_count)
        )

    def _format_duration(self, sec):
        sec = max(0, int(sec))
        if sec < 60:
            return f"{sec}s"
        return f"{sec // 60}m"

    def _update_elapsed(self, now_mono):
        if self._session_started_mono is None:
            self._session_started_mono = float(now_mono)
        self._session_elapsed_sec = max(
            0.0, float(now_mono) - self._session_started_mono
        )
        self.elapsed_label.setText(
            "Monitored " + self._format_duration(self._session_elapsed_sec)
        )

    def _update_log_empty_state(self):
        if hasattr(self, "log_empty_label"):
            self.log_empty_label.setVisible(not self.items)

    def _current_app_name(self):
        if not self._last_sample:
            return ""
        proc = (self._last_sample.get("proc") or "").strip()
        cls = (self._last_sample.get("cls") or "").strip()
        return proc or cls

    def _current_keyword_blocker(self):
        return keyword_blocker(getattr(self, "_last_result", None))

    def _update_app_buttons(self):
        app_name = self._current_app_name()
        has_app = bool(app_name)
        blocker = self._current_keyword_blocker()
        if has_app:
            display = truncate_app_name(app_name)
            all_rules = self.rules.list_rules()
            low = app_name.lower()
            is_trusted = low in {r.lower() for r in all_rules.get("trusted_apps", ())}
            is_flagged = low in {r.lower() for r in all_rules.get("flagged_apps", ())}
            if blocker:
                self.trust_btn.setText(f'&Trust "{display}" (blocked)')
            elif is_trusted:
                self.trust_btn.setText(f'&Trust "{display}" (Trusted ✓)')
            else:
                self.trust_btn.setText(f'&Trust "{display}"')
            self.flag_btn.setText(
                f'&Flag "{display}" (Flagged)'
                if is_flagged
                else f'&Flag "{display}"'
            )
        else:
            self.trust_btn.setText("&Trust this app")
            self.flag_btn.setText("&Flag as distraction")
        if blocker:
            hint = (
                f"Blocked by keyword '{blocker}' — trusting the app can't "
                "override it. Use Trust keyword (or Manage rules) to trust "
                "the keyword, or change your goal."
            )
            self.trust_btn.setToolTip(hint)
            _set_accessible(
                self.trust_btn,
                name=f"Trust this app blocked by keyword {blocker}",
                description=hint,
            )
            self.trust_keyword_btn.setText(f'Trust &keyword "{blocker}"')
            self.trust_keyword_btn.setToolTip(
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
            self.trust_keyword_btn.setVisible(True)
        else:
            self.trust_btn.setToolTip(
                "Always treat the active application as on-task"
            )
            _set_accessible(
                self.trust_btn,
                description="Trust the currently active application",
            )
            self.trust_keyword_btn.setVisible(False)
        self.trust_btn.setEnabled(has_app and not blocker)
        self.flag_btn.setEnabled(has_app)

    def _set_title_state(self, state_label):
        title = f"Focus Guard {diagnostics.app_version()} — {state_label}"
        if title != self._last_title:
            self._last_title = title
            self.win.setWindowTitle(title)

    def _present_nudge(self, copy):
        if not self.nudge_enabled or self._stopped:
            return False
        try:
            if self._nudge is None:
                self._nudge = NudgeWindow(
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
        self._on_trust_app()
        return False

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
        tray_tip,
        show_banner=False,
        banner_text="",
        show_grace=False,
        grace_frac=0.0,
        grace_text="",
    ):
        """Apply synchronized status, banner, grace bar, title, and tray state."""
        self.hero_state.setText(hero_text)
        self._set_hero_style(badge_cls)
        self._set_hero_icon(badge_cls)
        self.why_label.setText(f"Why: {why_text}" if not why_text.startswith("Why:") else why_text)
        self._set_title_state(title_state)
        if show_banner:
            self.alert_banner.setText(banner_text)
            self.alert_banner.show()
        else:
            self.alert_banner.setText("")
            self.alert_banner.hide()
        if show_grace:
            self.grace_bar.setValue(max(0, min(100, int(round(grace_frac * 100)))))
            self.grace_bar.setFormat(grace_text)
            self.grace_bar.show()
        else:
            self.grace_bar.hide()
        self._update_tray(tray_tip, badge_cls=badge_cls)
        self._update_tray_labels()
        if badge_cls != "fg-strayed":
            self._hide_nudge(reset=True)

    # -- UI handlers --------------------------------------------------
    def _set_pause_btn_active(self, active):
        self._updating_pause_btn = True
        try:
            self.pause_btn.setChecked(bool(active))
        finally:
            self._updating_pause_btn = False

    def _tray_toggle_pause(self):
        target = not self._paused
        self._set_pause_btn_active(target)
        if self._paused != target:
            self._on_pause_toggled(target)

    def _on_pause_toggled(self, checked):
        if self._updating_pause_btn:
            return
        if checked:
            self._paused = True
            self._last_eval_ts = None
            self.pause_btn.setText("&Resume monitoring")
            self._apply_visual_state(
                hero_text="PAUSED",
                why_text="Monitoring paused by user",
                title_state="Paused",
                badge_cls="fg-paused",
                tray_tip="Focus Guard — Paused",
                show_banner=False,
                show_grace=False,
            )
        else:
            self._paused = False
            self._last_eval_ts = None
            self.pause_btn.setText("&Pause monitoring")
            self._generation += 1
            rem = self.monitor.snooze_remaining()
            if rem > 0:
                mins = max(1, int((rem + 59) // 60))
                self.snooze_btn.setText("End &Break")
                self._apply_visual_state(
                    hero_text="SNOOZED",
                    why_text=f"On break ({mins}m left)",
                    title_state="Snoozed",
                    badge_cls="fg-snoozed",
                    tray_tip=f"Focus Guard — Snoozed ({mins}m)",
                    show_banner=False,
                    show_grace=False,
                )
            else:
                self.snooze_btn.setText(self._break_btn_label())
                self._apply_visual_state(
                    hero_text="ON TASK",
                    why_text="Monitoring resumed",
                    title_state="On task",
                    badge_cls="fg-on",
                    tray_tip="Focus Guard — On task",
                    show_banner=False,
                    show_grace=False,
                )

    def _selected_snooze_sec(self):
        data = self.snooze_combo.currentData()
        if isinstance(data, int) and data > 0:
            return data
        return SNOOZE_SEC

    def _break_btn_label(self):
        mins = max(1, int(round(self._selected_snooze_sec() / 60)))
        return f"&Break {mins}m"

    def _tray_break_label(self):
        return self._break_btn_label()

    def _on_snooze_duration_changed(self, _idx):
        sec = self._selected_snooze_sec()
        self._persist_setting("break_minutes", max(1, int(round(sec / 60))))
        if self.monitor.snooze_remaining() <= 0:
            self.snooze_btn.setText(self._break_btn_label())
            self._update_tray_labels()

    @QtCore.Slot()
    def _start_snooze(self):
        """Start a break without cancelling an already-active one."""
        if self._stopped or self.monitor.snooze_remaining() > 0:
            return
        self._on_snooze_clicked()

    def _on_snooze_clicked(self):
        """Start or cancel an auto-resuming break."""
        if self.monitor.snooze_remaining() > 0:
            self.monitor.cancel_snooze()
            if self._paused:
                self._paused = False
                if self.pause_btn.isChecked():
                    self._set_pause_btn_active(False)
                self.pause_btn.setText("&Pause monitoring")
            self._last_eval_ts = None
            self.snooze_btn.setText(self._break_btn_label())
            self._set_feedback(
                "Break ended — monitoring resumed", FEEDBACK_SUCCESS
            )
            self._apply_visual_state(
                hero_text="ON TASK",
                why_text="Break ended — monitoring resumed",
                title_state="On task",
                badge_cls="fg-on",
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
                if self.pause_btn.isChecked():
                    self._set_pause_btn_active(False)
                self.pause_btn.setText("&Pause monitoring")
            self._last_eval_ts = None
            self.snooze_btn.setText("End &Break")
            self._set_feedback(
                f"Break started ({mins}m) — monitoring will auto-resume",
                FEEDBACK_SUCCESS,
            )
            self._apply_visual_state(
                hero_text=f"SNOOZED ({mins}m 00s)",
                why_text=f"On a {mins}-minute break — auto-resumes automatically",
                title_state="Snoozed",
                badge_cls="fg-snoozed",
                tray_tip=f"Focus Guard — Snoozed ({mins}m 00s)",
                show_banner=False,
                show_grace=False,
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
        """Set the single feedback line with a severity style (not color-only)."""
        self.feedback.setText(text or "")
        try:
            self.feedback.setProperty("fgFeedback", kind if text else "")
            style = self.feedback.style()
            if style is not None:
                style.unpolish(self.feedback)
                style.polish(self.feedback)
            label = {
                FEEDBACK_ERROR: "Error",
                FEEDBACK_WARNING: "Warning",
                FEEDBACK_SUCCESS: "Success",
            }.get(kind, "Information")
            _set_accessible(
                self.feedback,
                description=f"{label}: {text}" if text else "Status message",
            )
        except Exception:
            pass
        timer = getattr(self, "_feedback_timer", None)
        if timer is not None:
            timer.stop()
        if text and (transient or kind == FEEDBACK_SUCCESS):
            token = object()
            self._feedback_token = token
            if timer is None:
                timer = QtCore.QTimer(self.win)
                timer.setSingleShot(True)
                timer.timeout.connect(self._clear_feedback_if_current)
                self._feedback_timer = timer
            timer.start(max(1, int(FEEDBACK_TRANSIENT_SEC * 1000)))

    def _clear_feedback_if_current(self):
        if getattr(self, "_feedback_token", None) is not None:
            self._feedback_token = None
            self._set_feedback("")

    def _clear_feedback(self):
        self._feedback_token = None
        self._set_feedback("")

    def _warn_settings_not_saved(self):
        self._set_feedback(SETTINGS_SAVE_WARNING, FEEDBACK_WARNING)

    def _on_notify_toggled(self, checked):
        self.notify_enabled = bool(checked)
        self._persist_setting("notify", self.notify_enabled)

    def _on_nudge_toggled(self, checked):
        self.nudge_enabled = bool(checked)
        self._persist_setting("show_nudge_card", self.nudge_enabled)
        if not self.nudge_enabled:
            self._hide_nudge(reset=True)

    def _on_sound_toggled(self, checked):
        self.sound = bool(checked)
        self._persist_setting("sound", self.sound)

    def _on_grace_changed(self, idx):
        values = getattr(self, "_grace_values", GRACE_CHOICES)
        if idx < 0 or idx >= len(values):
            return
        sec = float(values[idx])
        self.grace_sec = sec
        self.monitor.set_grace(sec)
        if self._persist_setting("grace_sec", sec):
            self._set_feedback(
                f"Alert delay set to {sec:g}s", FEEDBACK_SUCCESS
            )

    def _clear_activity_log(self):
        self.items.clear()
        self._last_log_key = None
        self.text.clear()
        self._update_log_empty_state()
        self._set_feedback(
            "Activity log cleared (totals and drift state unchanged)",
            FEEDBACK_SUCCESS,
        )

    def _sync_goal_dirty_state(self):
        dirty = self.task_entry.text().strip() != self._active_task_text.strip()
        self._goal_dirty = dirty
        if dirty:
            self.apply_btn.setText("Set &Goal *")
            self._set_feedback(
                "Unapplied goal edit — press Enter or click Set Goal to apply",
                FEEDBACK_WARNING,
            )
        else:
            self.apply_btn.setText("Set &Goal")
            if self.feedback.text().startswith("Unapplied goal edit"):
                self._set_feedback("")

    def _update_preset_state(self):
        """Highlight the preset matching the current applied goal, if any."""
        current = (self.task_keywords or "").strip()
        for label, goal, btn in getattr(self, "preset_buttons", ()):
            active = current == goal.strip()
            btn.setProperty("fgActive", "true" if active else "false")
            style = btn.style()
            if style is not None:
                style.unpolish(btn)
                style.polish(btn)
            btn.setToolTip(
                f"Current goal preset: {goal}"
                if active
                else f"Set goal to: {goal}"
            )
            _set_accessible(
                btn,
                name=f"Preset: {label}",
                description=(
                    f"Current goal preset: {goal}"
                    if active
                    else f"Set goal to: {goal}"
                ),
            )

    def _apply_preset(self, goal):
        self.task_entry.setText(goal)
        self._apply_task()

    def _apply_task(self):
        text = self.task_entry.text().strip()
        if text == self.task_keywords:
            self._set_feedback(f"Goal unchanged: {text}", FEEDBACK_INFO)
            return
        try:
            self.monitor.set_task(text)
        except ValueError:
            self._set_feedback("Enter at least one keyword", FEEDBACK_ERROR)
            return
        self._active_task_text = text
        persisted = self._persist_setting("task", self.task_keywords)
        self._generation += 1
        self._last_eval_ts = None
        self._last_result = None
        self._sync_goal_dirty_state()
        self._update_preset_state()
        if self._paused:
            self._apply_visual_state(
                hero_text="PAUSED",
                why_text="Monitoring paused by user",
                title_state="Paused",
                badge_cls="fg-paused",
                tray_tip="Focus Guard — Paused",
                show_banner=False,
                show_grace=False,
            )
        elif self.monitor.snooze_remaining() > 0:
            rem = self.monitor.snooze_remaining()
            mins = max(1, int((rem + 59) // 60))
            self._apply_visual_state(
                hero_text="SNOOZED",
                why_text=f"On break ({mins}m left)",
                title_state="Snoozed",
                badge_cls="fg-snoozed",
                tray_tip=f"Focus Guard — Snoozed ({mins}m)",
                show_banner=False,
                show_grace=False,
            )
        else:
            self._apply_visual_state(
                hero_text="ON TASK",
                why_text="Goal updated — drift detection reset",
                title_state="On task",
                badge_cls="fg-on",
                tray_tip="Focus Guard — On task",
                show_banner=False,
                show_grace=False,
            )
        if persisted:
            self._set_feedback(f"Task updated: {text}", FEEDBACK_SUCCESS)
        else:
            self._warn_settings_not_saved()
        self._update_app_buttons()

    @QtCore.Slot(str)
    def _on_trust_app(self, app_arg=""):
        if self._stopped:
            return
        blocker = self._current_keyword_blocker()
        if blocker:
            self._set_feedback(
                f"Blocked by keyword '{blocker}' — trusting the app can't "
                "override it. Use Trust keyword (or Manage rules) to trust "
                "the keyword, or change your goal.",
                FEEDBACK_WARNING,
            )
            return
        app_name = app_arg.strip() if isinstance(app_arg, str) and app_arg.strip() else self._current_app_name()
        if not app_name:
            self._set_feedback("No active app to trust", FEEDBACK_ERROR)
            return
        snapshot = self.rules.list_rules()
        try:
            self.rules.remove_rule("flagged_apps", app_name)
            self.rules.trust_app(app_name)
        except OSError as exc:
            self._set_feedback(
                f"Couldn't save rules — {exc}", FEEDBACK_ERROR
            )
            self._update_app_buttons()
            return
        self._set_rule_undo(snapshot, f"Trust '{app_name}'", True)
        self._set_feedback(f"Trusted app '{app_name}'", FEEDBACK_SUCCESS)
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=True)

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

    def _on_flag_app(self):
        app_name = self._current_app_name()
        if not app_name:
            self._set_feedback("No active app to flag", FEEDBACK_ERROR)
            return
        snapshot = self.rules.list_rules()
        try:
            self.rules.remove_rule("trusted_apps", app_name)
            self.rules.flag_app(app_name)
        except OSError as exc:
            self._set_feedback(
                f"Couldn't save rules — {exc}", FEEDBACK_ERROR
            )
            self._update_app_buttons()
            return
        self._set_rule_undo(snapshot, f"Flag '{app_name}'", False)
        self._set_feedback(
            f"Flagged app '{app_name}' as distraction", FEEDBACK_SUCCESS
        )
        self._update_app_buttons()
        self._reevaluate_last_sample(reset_to_on_task=False)

    # -- Dialogs ------------------------------------------------------
    def _on_open_updates(self, *_args):
        target = resolve_updates_target(
            "win32",
            portable=is_portable_windows_build(),
            debian_family=False,
        )
        primary_url = target["url"]
        opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(primary_url))
        if opened:
            self._set_feedback(target["feedback"], FEEDBACK_INFO)
            return True
        fallback = QtGui.QDesktopServices.openUrl(QtCore.QUrl(RELEASES_URL))
        if fallback:
            self._set_feedback(
                "Opened the GitHub Releases page to download the latest version",
                FEEDBACK_INFO,
            )
            return True
        self._set_feedback(
            f"Could not open browser — visit {RELEASES_URL}", FEEDBACK_ERROR
        )
        return False

    def _open_external_url(self, url):
        try:
            opened = QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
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
            clipboard = QtWidgets.QApplication.clipboard()
            clipboard.setText(text)
            return True
        except Exception:
            return False

    def _open_data_folder(self):
        path = diagnostics.data_dir()
        try:
            opened = QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(path)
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
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("Changelog")
        dialog.setModal(True)
        dialog.resize(580, 460)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(8)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(content)
        box.setSpacing(8)
        for release in changelog.CHANGELOG_ENTRIES:
            heading_text = (
                f"Version {release.version} — {release.date}"
                if release.version != "Unreleased"
                else "Unreleased — in development"
            )
            heading = QtWidgets.QLabel(heading_text)
            heading.setObjectName("fgHintTitle")
            heading.setWordWrap(True)
            _set_accessible(
                heading, name=f"Focus Guard {release.version} release notes"
            )
            box.addWidget(heading)
            for bullet in release.highlights:
                lbl = QtWidgets.QLabel(f"• {bullet}")
                lbl.setWordWrap(True)
                lbl.setTextInteractionFlags(
                    QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
                )
                box.addWidget(lbl)
        box.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)
        dialog.exec()
        return False

    def _on_show_faq(self, *_args):
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("FAQ — Focus Guard")
        dialog.setModal(True)
        dialog.resize(580, 460)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(8)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(content)
        box.setSpacing(8)
        for item in help_content.FAQ_ITEMS:
            q = QtWidgets.QLabel(item.question)
            q.setObjectName("fgHintTitle")
            q.setWordWrap(True)
            _set_accessible(q, name="FAQ question")
            box.addWidget(q)
            a = QtWidgets.QLabel(item.answer)
            a.setWordWrap(True)
            a.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            box.addWidget(a)
        box.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)
        dialog.exec()
        return False

    def _on_show_shortcuts(self, *_args):
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("Keyboard shortcuts")
        dialog.setModal(True)
        dialog.resize(500, 400)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(6)
        for shortcut in help_content.SHORTCUTS:
            row = QtWidgets.QHBoxLayout()
            keys = QtWidgets.QLabel(shortcut.keys)
            keys.setObjectName("fgMono")
            action = QtWidgets.QLabel(shortcut.action)
            action.setWordWrap(True)
            action.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            row.addWidget(keys)
            row.addWidget(action, 1)
            layout.addLayout(row)
        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)
        dialog.exec()
        return False

    def _on_about(self, *_args):
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("About Focus Guard")
        dialog.setModal(True)
        dialog.resize(500, 380)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(8)
        name = QtWidgets.QLabel(help_content.APP_DISPLAY_NAME)
        name.setObjectName("fgHintTitle")
        layout.addWidget(name)
        version = QtWidgets.QLabel(f"Version {diagnostics.app_version()}")
        version.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(version, name="Focus Guard version")
        layout.addWidget(version)
        offline = QtWidgets.QLabel("Offline · no telemetry")
        layout.addWidget(offline)
        layout.addWidget(QtWidgets.QLabel(help_content.LICENSE_LABEL))
        path_label = QtWidgets.QLabel(
            f"Data folder: {diagnostics.data_dir()}"
        )
        path_label.setWordWrap(True)
        path_label.setObjectName("fgMeta")
        path_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(path_label)
        for label, callback in (
            ("Changelog…", self._on_show_changelog),
            ("Documentation", self._on_open_docs),
            (
                help_content.ISSUES_LABEL,
                lambda: self._open_external_url(help_content.ISSUES_URL),
            ),
            (
                help_content.REPO_LABEL,
                lambda: self._open_external_url(help_content.REPO_URL),
            ),
            ("Open data folder", self._open_data_folder),
        ):
            btn = QtWidgets.QPushButton(label)
            _set_accessible(btn, name=label)
            btn.clicked.connect(callback)
            layout.addWidget(btn)
        copy_btn = QtWidgets.QPushButton("Copy diagnostics")
        _set_accessible(copy_btn, name="Copy diagnostics")

        def on_copy():
            if self._copy_text(diagnostics.build_diagnostics(ui="Qt")):
                self._set_feedback("Copied diagnostics", FEEDBACK_SUCCESS)
            else:
                self._set_feedback(
                    "Could not copy diagnostics to clipboard", FEEDBACK_ERROR
                )

        copy_btn.clicked.connect(on_copy)
        layout.addWidget(copy_btn)
        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)
        dialog.exec()
        return False

    def _on_show_tutorial(self, *_args):
        pages = help_content.TUTORIAL_PAGES
        if not pages:
            return False
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("Tutorial — How Focus Guard works")
        dialog.setModal(True)
        dialog.resize(580, 400)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(8)
        counter = QtWidgets.QLabel(f"1 of {len(pages)}")
        counter.setObjectName("fgMeta")
        title = QtWidgets.QLabel(pages[0].title)
        title.setObjectName("fgHintTitle")
        title.setWordWrap(True)
        body = QtWidgets.QLabel(pages[0].body)
        body.setWordWrap(True)
        body.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        _set_accessible(counter, name="Tutorial page")
        _set_accessible(title, name="Tutorial page title")
        _set_accessible(body, name="Tutorial page content")
        layout.addWidget(counter)
        layout.addWidget(title)
        layout.addWidget(body, 1)
        buttons = QtWidgets.QHBoxLayout()
        skip_btn = QtWidgets.QPushButton("Skip")
        back_btn = QtWidgets.QPushButton("Back")
        next_btn = QtWidgets.QPushButton("Next")
        buttons.addWidget(skip_btn)
        buttons.addStretch(1)
        buttons.addWidget(back_btn)
        buttons.addWidget(next_btn)
        layout.addLayout(buttons)
        self._tutorial_dialog = dialog
        self._tutorial_page = 0
        self._tutorial_widgets = (dialog, counter, title, body, back_btn, next_btn)

        def finish(mark=True):
            if mark:
                self._persist_setting(
                    "tutorial_completed_version", help_content.TUTORIAL_VERSION
                )
            self._tutorial_dialog = None
            dialog.accept()

        def render():
            index = self._tutorial_page
            page = pages[index]
            counter.setText(f"{index + 1} of {len(pages)}")
            title.setText(page.title)
            body.setText(page.body)
            back_btn.setEnabled(index > 0)
            next_btn.setText("Finish" if index == len(pages) - 1 else "Next")

        def on_back():
            self._tutorial_page = max(0, self._tutorial_page - 1)
            render()

        def on_next():
            if self._tutorial_page >= len(pages) - 1:
                finish()
                return
            self._tutorial_page += 1
            render()

        back_btn.clicked.connect(on_back)
        next_btn.clicked.connect(on_next)
        skip_btn.clicked.connect(lambda: finish(mark=True))
        render()
        dialog.exec()
        self._tutorial_dialog = None
        return False

    def _on_manage_rules(self):
        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("Manage Rules")
        dialog.setModal(True)
        dialog.resize(480, 360)

        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(8)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        rules_container = QtWidgets.QWidget()
        rules_layout = QtWidgets.QVBoxLayout(rules_container)
        rules_layout.setSpacing(6)
        scroll.setWidget(rules_container)
        layout.addWidget(scroll, 1)

        status_label = QtWidgets.QLabel("")
        status_label.setWordWrap(True)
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
            status_label.setText(message)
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

        def restore_scroll(pos):
            rules_layout.activate()
            rules_container.adjustSize()
            value = int(pos)
            if value <= 0:
                return
            bar = scroll.verticalScrollBar()

            def apply_scroll():
                try:
                    max_value = bar.maximum()
                    if max_value > 0:
                        bar.setValue(min(value, max_value))
                except RuntimeError:
                    timer.stop()

            old_timer = getattr(self, "_rules_scroll_timer", None)
            if old_timer is not None:
                try:
                    old_timer.stop()
                except RuntimeError:
                    pass
            timer = QtCore.QTimer(scroll)
            timer.setInterval(10)
            attempts = {"n": 0}

            def tick():
                attempts["n"] += 1
                apply_scroll()
                if attempts["n"] >= 15:
                    timer.stop()

            timer.timeout.connect(tick)
            self._rules_scroll_timer = timer
            timer.start()
            apply_scroll()

        def rebuild(focus_index=None, focus_entry=False):
            saved_scroll = scroll.verticalScrollBar().value()
            while rules_layout.count():
                item = rules_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            remove_buttons.clear()
            entries = all_entries()
            for row_index, (kind, prefix, val) in enumerate(entries):
                row_widget = QtWidgets.QWidget()
                row = QtWidgets.QHBoxLayout(row_widget)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(8)
                lbl = QtWidgets.QLabel(f"{prefix}: {val}")
                rm_btn = QtWidgets.QPushButton("Remove")
                _set_accessible(
                    rm_btn,
                    name=f"Remove {prefix.lower()}: {val}",
                    description=f"Remove {prefix.lower()} rule {val}",
                )

                def on_remove_rule(_checked=False, k=kind, v=val, idx=row_index):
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

                rm_btn.clicked.connect(on_remove_rule)
                remove_buttons.append(rm_btn)
                row.addWidget(lbl, 1)
                row.addWidget(rm_btn)
                rules_layout.addWidget(row_widget)
            if not entries:
                rules_layout.addWidget(QtWidgets.QLabel("No custom rules saved yet."))
            rules_layout.addStretch(1)
            restore_scroll(saved_scroll)
            if focus_index is not None and remove_buttons:
                idx = min(max(int(focus_index), 0), len(remove_buttons) - 1)
                remove_buttons[idx].setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
            elif focus_entry:
                rule_entry.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

        add_row = QtWidgets.QHBoxLayout()
        add_row.setSpacing(6)
        type_lbl = QtWidgets.QLabel("Rule &type:")
        kind_combo = QtWidgets.QComboBox()
        for _key, action_label in (
            ("trusted_apps", "Trust app"),
            ("flagged_apps", "Flag app"),
            ("trusted_keywords", "Trust keyword"),
            ("flagged_keywords", "Flag keyword"),
        ):
            kind_combo.addItem(action_label)
        type_lbl.setBuddy(kind_combo)
        _set_accessible(
            kind_combo,
            name="Rule type",
            description="Choose trust or flag for an app or keyword",
        )

        value_lbl = QtWidgets.QLabel("Rule &value:")
        rule_entry = QtWidgets.QLineEdit()
        rule_entry.setPlaceholderText("App name or keyword…")
        value_lbl.setBuddy(rule_entry)
        _set_accessible(
            rule_entry,
            name="Rule value",
            description="Enter an app name or keyword to add",
        )

        add_btn = QtWidgets.QPushButton("&Add rule")
        _set_accessible(
            add_btn,
            name="Add rule",
            description="Add the rule value to the selected rule type",
        )

        def on_add_rule():
            val = rule_entry.text().strip()
            idx = kind_combo.currentIndex()
            if not val:
                set_status("Enter a rule value")
                rule_entry.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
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
                rule_entry.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
                return
            rule_entry.clear()
            self._clear_rule_undo()
            set_status(f"Added rule: {val}")
            rebuild(focus_entry=True)
            self._update_app_buttons()
            self._reevaluate_last_sample(
                reset_to_on_task=kind_key.startswith("trusted_")
            )

        add_btn.clicked.connect(on_add_rule)
        rule_entry.returnPressed.connect(on_add_rule)
        add_row.addWidget(type_lbl)
        add_row.addWidget(kind_combo)
        add_row.addWidget(value_lbl)
        add_row.addWidget(rule_entry, 1)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)
        layout.addWidget(status_label)

        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)

        rebuild()
        dialog.exec()

    def _on_show_summary(self):
        records = summary.read_log_records(log_file=self.monitor._log_file)
        day_rep = summary.summarize(records, days=1)
        week_rep = summary.summarize(records, days=7)
        sections = summary.summary_display_sections(day_rep, week_rep)

        dialog = QtWidgets.QDialog(self.win)
        dialog.setWindowTitle("Focus Summary")
        dialog.setModal(True)
        dialog.resize(520, 440)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setSpacing(10)

        copy_btn = QtWidgets.QPushButton("Copy summary")
        _set_accessible(copy_btn, name="Copy summary")

        def on_copy():
            if self._copy_text(summary.summary_copy_text(day_rep, week_rep)):
                self._set_feedback("Copied focus summary", FEEDBACK_SUCCESS)
            else:
                self._set_feedback(
                    "Could not copy summary to clipboard", FEEDBACK_ERROR
                )

        copy_btn.clicked.connect(on_copy)
        layout.addWidget(copy_btn)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        content_layout = QtWidgets.QVBoxLayout(content)
        content_layout.setSpacing(10)
        for section_title, rows in sections:
            heading = QtWidgets.QLabel(section_title)
            heading.setObjectName("fgHintTitle")
            _set_accessible(heading, name=f"{section_title} summary")
            content_layout.addWidget(heading)
            if not rows:
                empty = QtWidgets.QLabel(
                    "No activity recorded yet — Focus Guard logs while it monitors."
                )
                empty.setWordWrap(True)
                empty.setObjectName("fgMeta")
                empty.setTextInteractionFlags(
                    QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
                )
                content_layout.addWidget(empty)
                continue
            for label_text, value_text in rows:
                row = QtWidgets.QHBoxLayout()
                row.addWidget(QtWidgets.QLabel(label_text))
                row.addStretch(1)
                val = QtWidgets.QLabel(value_text)
                val.setTextInteractionFlags(
                    QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
                )
                row.addWidget(val)
                content_layout.addLayout(row)
        content_layout.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        close_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close
        )
        close_box.rejected.connect(dialog.reject)
        layout.addWidget(close_box)
        dialog.exec()

    # -- Background workers -------------------------------------------
    @QtCore.Slot()
    def _poll_show_request(self):
        """Present the window when another launch asked this instance to show."""
        if self._stopped:
            return
        if state.consume_show_request(min_ts=self._started_at):
            self._show_window()

    def _sample_cb(self):
        if self._stopped or self._paused or self._collecting:
            return
        self._collecting = True
        try:
            self._collect_q.put_nowait((self._generation,))
        except queue.Full:
            self._collecting = False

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
                self._bridge.sample_ready.emit(gen, sample)

    @QtCore.Slot(str)
    def _on_alert_error(self, message):
        if not self._stopped:
            self._set_feedback(message, FEEDBACK_WARNING)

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
                        on_trust=lambda app=alert_app: self._bridge.trust_requested.emit(
                            app or ""
                        ),
                        on_snooze=lambda: self._bridge.snooze_requested.emit(),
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
                self._bridge.alert_error.emit("; ".join(errors))

    # -- Sampling & evaluation ----------------------------------------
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
                    copy = self._build_nudge_copy(sample, res, off_sec, alert_count)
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
        self.window_label.setText(f"Window: {title} ({proc})")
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

    @QtCore.Slot(int, object)
    def _on_sample(self, gen, sample):
        self._collecting = False
        if self._stopped or self._paused or gen != self._generation:
            return
        now_mono = time.monotonic()
        self._update_elapsed(now_mono)
        outcome = self.monitor.step(sample, now_mono=now_mono)
        kind = outcome["kind"]
        if kind == "self_window":
            self._hide_nudge()
            return
        self._maybe_warn_persist_error(now_mono)
        if outcome.get("snooze_resumed"):
            self.snooze_btn.setText(self._break_btn_label())
            self._set_feedback(
                "Break ended — monitoring resumed", FEEDBACK_SUCCESS
            )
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
                tray_tip=f"Focus Guard — {hero}",
                show_banner=False,
                show_grace=False,
            )
            return
        if kind == "no_window":
            self._last_sample = None
            self._last_result = None
            self._last_eval_ts = None
            self.window_label.setText("Window: (none)")
            self._update_app_buttons()
            self._apply_visual_state(
                hero_text="NO ACTIVE WINDOW",
                why_text="No active window detected",
                title_state="No active window",
                badge_cls="fg-paused",
                tray_tip="Focus Guard — No active window",
                show_banner=False,
                show_grace=False,
            )
            return
        if kind == "idle":
            self._last_eval_ts = None
            self._apply_visual_state(
                hero_text="IDLE — PAUSED",
                why_text="No user input for over 30s",
                title_state="Idle",
                badge_cls="fg-paused",
                tray_tip="Focus Guard — Idle",
                show_banner=False,
                show_grace=False,
            )
            return
        if kind == "evaluated":
            self._last_sample = sample
            self._apply_evaluated_outcome(sample, outcome, now_mono=now_mono)

    def _append_item(self, item):
        self.text.appendPlainText(item)
        self._update_log_empty_state()
        doc = self.text.document()
        while doc.blockCount() > MAX_ITEMS + 1:
            cursor = QtGui.QTextCursor(doc.begin())
            cursor.select(QtGui.QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()


def main(argv=None):
    """CLI entry point for the Focus Guard Windows PySide6 GUI."""
    p = argparse.ArgumentParser(
        prog="focus-guard-gui",
        description="Launch the Focus Guard desktop task-drift monitor.",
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
            "Play the system bell when an alert fires "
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
        qt_app = QtWidgets.QApplication.instance()
        if qt_app is None:
            qt_app = QtWidgets.QApplication(sys.argv[:1])
        qt_app.setApplicationName("Focus Guard")
        qt_app.setApplicationDisplayName("Focus Guard")
        tray_available = QtWidgets.QSystemTrayIcon.isSystemTrayAvailable()
        if tray_available:
            qt_app.setQuitOnLastWindowClosed(False)
        if sys.platform == "win32":
            from .backends import backend

            backend.register_restart()
        win_app = WinApp(
            task,
            args.interval,
            sound=sound,
            notify_enabled=notify_enabled,
            grace_sec=grace_sec,
            tray_available=tray_available,
            settings=loaded,
            settings_path=settings_store.DEFAULT_SETTINGS_FILE,
            start_minimized=args.minimized,
            started_at=started_at,
        )
        qt_app.aboutToQuit.connect(win_app.shutdown)
        qt_app.commitDataRequest.connect(win_app._on_commit_data_request)
        return int(qt_app.exec())
    finally:
        state.release_lock(lock_fd)


if __name__ == "__main__":
    raise SystemExit(main())
