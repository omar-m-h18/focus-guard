"""focus-guard GTK3 GUI.

Lets the user choose the task (keyword tokens) and shows live window
samples, affinity, drift score D, evidence E, and on-task/strayed state.
Alerts (notify + bell) are surfaced on strayed transitions, same as CLI.

Requires: python3-gi (Gtk 3), and an X display. Run:
    python3 -m focus_guard.gui --task "focus guard python" [--interval 1]
"""

import argparse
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

from . import signals  # noqa: E402
from .detector import Detector  # noqa: E402
from .matcher import Affinity, Task  # noqa: E402
from .notifier import bell, notify  # noqa: E402

MAX_ITEMS = 50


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
    def __init__(self, task_keywords, interval, sound=False, notify_enabled=True):
        self.task_keywords = task_keywords
        self.task = Task(task_keywords)
        if not self.task.tokens:
            raise ValueError("task_keywords must contain at least one keyword")
        self.aff = Affinity(self.task)
        self.detector = Detector()
        self.prev_alert = False
        self.prev_state = "on_task"
        self.sound = bool(sound)
        self.notify_enabled = bool(notify_enabled)
        self._paused = False
        self.items = deque(maxlen=MAX_ITEMS)
        self._stopped = False
        self._collecting = False
        self._generation = 0
        self._collect_q = queue.Queue(maxsize=1)
        self._alert_q = queue.Queue()
        self._last_title = None

        _set_app_metadata()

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

        # task row
        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        task_lbl = Gtk.Label.new_with_mnemonic("_Task keywords:")
        hbox.pack_start(task_lbl, False, False, 0)
        self.task_entry = Gtk.Entry()
        self.task_entry.set_text(self.task_keywords)
        self.task_entry.set_placeholder_text("Enter space-separated task keywords")
        self.task_entry.set_tooltip_text(
            "Space-separated keywords describing your current task. "
            "Press Enter to apply, or Escape to revert."
        )
        _set_accessible(
            self.task_entry,
            name="Task keywords",
            description="Enter space-separated keywords for your current task",
        )
        task_lbl.set_mnemonic_widget(self.task_entry)
        self.task_entry.connect("activate", self._apply_task)
        self.task_entry.connect("key-press-event", self._on_task_key_press)
        hbox.pack_start(self.task_entry, True, True, 0)

        apply_btn = Gtk.Button.new_with_mnemonic("_Apply task")
        apply_btn.set_tooltip_text(
            "Apply the task keywords and reset drift detection"
        )
        _set_accessible(
            apply_btn,
            description="Apply the entered task keywords and reset drift detection",
        )
        apply_btn.connect("clicked", self._apply_task)
        hbox.pack_start(apply_btn, False, False, 0)
        vbox.pack_start(hbox, False, False, 0)

        # controls row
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
        ctrl_box.pack_start(self.notify_chk, False, False, 0)

        self.sound_chk = Gtk.CheckButton.new_with_mnemonic("_Sound")
        self.sound_chk.set_active(self.sound)
        self.sound_chk.set_tooltip_text(
            "Play alert bell sound when straying from task"
        )
        _set_accessible(
            self.sound_chk,
            description="Enable or disable sound bell for drift alerts",
        )
        self.sound_chk.connect("toggled", self._on_sound_toggled)
        ctrl_box.pack_start(self.sound_chk, False, False, 0)

        clear_btn = Gtk.Button.new_with_mnemonic("_Clear history")
        clear_btn.set_tooltip_text(
            "Clear the window sample history without resetting drift detection"
        )
        _set_accessible(
            clear_btn,
            description="Clear the displayed window history without resetting drift state",
        )
        clear_btn.connect("clicked", self._clear_history)
        ctrl_box.pack_start(clear_btn, False, False, 0)
        vbox.pack_start(ctrl_box, False, False, 0)

        # task feedback label (separated from 1 Hz monitoring status)
        self.feedback = Gtk.Label(label="")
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
        _set_accessible(self.alert_banner, name="Drift alert banner")
        vbox.pack_start(self.alert_banner, False, False, 0)

        # window list (TextView inside a scrolled window)
        history_lbl = Gtk.Label.new_with_mnemonic("Window _history:")
        history_lbl.set_xalign(0.0)
        vbox.pack_start(history_lbl, False, False, 0)

        self.text = Gtk.TextView()
        self.text.set_editable(False)
        self.text.set_accepts_tab(False)
        self.text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text.set_monospace(True)
        _set_accessible(
            self.text,
            name="Window sample history",
            description="Scrollable log of sampled windows and drift scores",
        )
        history_lbl.set_mnemonic_widget(self.text)
        buf = self.text.get_buffer()
        self._end_mark = buf.create_mark("end", buf.get_end_iter(), False)
        self.scw = Gtk.ScrolledWindow()
        self.scw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scw.set_shadow_type(Gtk.ShadowType.IN)
        self.scw.add(self.text)
        vbox.pack_start(self.scw, True, True, 0)

        # status label
        initial_status = "state: on_task  D: -  E: -  alert: no"
        self.status = Gtk.Label(label=initial_status)
        self._last_status_text = initial_status
        self.status.set_xalign(0.0)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.set_selectable(True)
        self.status.set_tooltip_text(
            "Current monitoring state, affinity, drift score D, and evidence E"
        )
        _set_accessible(self.status, name="Monitoring status")
        vbox.pack_start(self.status, False, False, 0)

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

        win.connect("destroy", self._on_destroy)
        win.show_all()
        self.task_entry.grab_focus()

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
        Gtk.main_quit()
        return True

    def _set_status(self, text):
        if text != self._last_status_text:
            self._last_status_text = text
            self.status.set_label(text)

    def _set_title_state(self, state_label):
        title = "focus-guard — %s" % state_label
        if title != self._last_title:
            self._last_title = title
            self.win.set_title(title)

    def _hide_alert_banner(self):
        self.alert_banner.set_label("")
        self.alert_banner.hide()

    # -- UI handlers -------------------------------------------------
    def _on_pause_toggled(self, btn):
        if btn.get_active():
            self._paused = True
            btn.set_label("_Resume monitoring")
            self._hide_alert_banner()
            self._set_title_state("Paused")
            self._set_status("Monitoring paused")
        else:
            self._paused = False
            btn.set_label("_Pause monitoring")
            self._generation += 1
            self._set_title_state("On task")
            self._set_status("Monitoring resumed")

    def _on_notify_toggled(self, btn):
        self.notify_enabled = bool(btn.get_active())

    def _on_sound_toggled(self, btn):
        self.sound = bool(btn.get_active())

    def _clear_history(self, *_args):
        self.items.clear()
        self._refresh_list()
        self.feedback.set_label("History cleared")

    def _on_task_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.task_entry.set_text(self.task_keywords)
            self.feedback.set_label("Edits reverted")
            return True
        return False

    def _apply_task(self, _):
        text = self.task_entry.get_text().strip()
        new_task = Task(text)
        if not text or not new_task.tokens:
            self.feedback.set_label(
                "Task keywords must contain at least one keyword"
            )
            return
        if text == self.task_keywords:
            self.feedback.set_label("Task keywords unchanged: %s" % text)
            return
        self._generation += 1
        self.task_keywords = text
        self.task = new_task
        self.aff = Affinity(self.task)
        self.detector = Detector()
        self.prev_alert = False
        self.prev_state = "on_task"
        self.items.clear()
        self._refresh_list()
        self._hide_alert_banner()
        self._set_title_state("On task")
        self.feedback.set_label("Task updated: %s" % text)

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
            msg, notify_enabled, sound_enabled = item
            errors = []
            for enabled, fn, err_msg in (
                (
                    notify_enabled,
                    lambda: notify("focus-guard", msg),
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
    def _idle_active(self, sample):
        im = sample.get("idle_ms")
        return im is not None and im > 30000

    def _on_sample(self, gen, sample):
        self._collecting = False
        if self._stopped or self._paused or gen != self._generation:
            return False
        if not signals.has_active_window(sample):
            self._set_status("No active window — waiting")
            return False
        if self._idle_active(sample):
            self._set_status("idle — paused (waiting for input)")
            self._set_title_state("Idle")
            return False
        info = self.detector.update(time.time() * 1000.0, self.aff(sample))
        if (
            (self.notify_enabled or self.sound)
            and info["alert"]
            and not self.prev_alert
        ):
            msg = (
                "Strayed from task '%s': %s"
                % (self.task_keywords, sample.get("title") or "(none)")
            )
            try:
                self._alert_q.put_nowait((msg, self.notify_enabled, self.sound))
            except queue.Full:
                pass
        self.prev_alert = info["alert"]
        if info["state"] != self.prev_state:
            print("[%s] state: %s" % (time.strftime("%H:%M:%S"), info["state"]))
        self.prev_state = info["state"]

        if info["state"] == "strayed":
            self.alert_banner.set_label(
                "ALERT: Strayed from task '%s' (D=%.2f, E=%.2f)"
                % (self.task_keywords, info["D"], info["E"])
            )
            self.alert_banner.show()
        else:
            self._hide_alert_banner()

        item = "%s | class=%s | aff=%.3f D=%.3f E=%.3f state=%s" % (
            sample.get("title") or "(none)",
            sample.get("cls") or "-",
            info["affinity"],
            info["D"],
            info["E"],
            info["state"],
        )
        self.items.append(item)
        self._append_item(item)

        self._set_title_state("Strayed" if info["state"] == "strayed" else "On task")
        self._set_status(
            "state=%s aff=%.3f D=%.3f E=%.3f alert=%s"
            % (
                info["state"],
                info["affinity"],
                info["D"],
                info["E"],
                "yes" if info["alert"] else "no",
            )
        )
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
    _set_app_metadata()
    app = App(
        args.task,
        args.interval,
        sound=args.sound,
        notify_enabled=not args.no_notify,
    )
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
