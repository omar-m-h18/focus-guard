"""Headless unit tests for focus_guard.gui.

Uses unittest.mock.patch on focus_guard.gui.Gtk and focus_guard.gui.GLib
per test (without mutating sys.modules) together with real Gtk.TextBuffer
and Gtk.Adjustment instances so everything runs cleanly with DISPLAY="".
"""

import contextlib
import io
import queue
import threading
import time
import types
import unittest
from unittest import mock

from focus_guard import gui


class _FakeAccessible:
    def __init__(self):
        self.name = None
        self.description = None

    def set_name(self, name):
        self.name = name

    def set_description(self, description):
        self.description = description


class _FakeWidget:
    def __init__(self):
        self._accessible = _FakeAccessible()
        self.tooltip_text = None
        self.connected = []
        self.grab_focus_calls = 0

    def get_accessible(self):
        return self._accessible

    def set_tooltip_text(self, text):
        self.tooltip_text = text

    def connect(self, signal_name, callback):
        self.connected.append((signal_name, callback))

    def grab_focus(self):
        self.grab_focus_calls += 1


class _FakeEntry(_FakeWidget):
    def __init__(self):
        super().__init__()
        self._text = ""
        self.placeholder_text = None

    def set_text(self, text):
        self._text = text

    def get_text(self):
        return self._text

    def set_placeholder_text(self, text):
        self.placeholder_text = text


class _FakeLabel(_FakeWidget):
    def __init__(self, label="", mnemonic=False):
        super().__init__()
        self.label = label
        self.mnemonic = mnemonic
        self.mnemonic_widget = None
        self.xalign = None
        self.line_wrap = False
        self.selectable = False
        self.ellipsize = None
        self.visible = True
        self.no_show_all = False
        self.set_label_calls = []

    def set_label(self, label):
        self.label = label
        self.set_label_calls.append(label)

    def set_mnemonic_widget(self, widget):
        self.mnemonic_widget = widget

    def set_xalign(self, xalign):
        self.xalign = xalign

    def set_line_wrap(self, wrap):
        self.line_wrap = wrap

    def set_selectable(self, selectable):
        self.selectable = selectable

    def set_ellipsize(self, mode):
        self.ellipsize = mode

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def set_no_show_all(self, no_show_all):
        self.no_show_all = bool(no_show_all)


class _FakeButton(_FakeWidget):
    def __init__(self, label="", mnemonic=False):
        super().__init__()
        self.label = label
        self.mnemonic = mnemonic
        self.set_label_calls = []

    def set_label(self, label):
        self.label = label
        self.set_label_calls.append(label)


class _FakeToggleButton(_FakeButton):
    def __init__(self, label="", mnemonic=False):
        super().__init__(label, mnemonic=mnemonic)
        self._active = False

    def set_active(self, active):
        self._active = bool(active)

    def get_active(self):
        return self._active


class _FakeCheckButton(_FakeToggleButton):
    pass


class _FakeTextView(_FakeWidget):
    def __init__(self):
        super().__init__()
        self._buffer = gui.Gtk.TextBuffer()
        self.editable = True
        self.accepts_tab = True
        self.wrap_mode = None
        self.monospace = False
        self.scroll_calls = []

    def set_editable(self, editable):
        self.editable = editable

    def set_accepts_tab(self, accepts_tab):
        self.accepts_tab = accepts_tab

    def set_wrap_mode(self, wrap_mode):
        self.wrap_mode = wrap_mode

    def set_monospace(self, monospace):
        self.monospace = monospace

    def get_buffer(self):
        return self._buffer

    def scroll_to_mark(self, mark, within_margin, use_align, xalign, yalign):
        self.scroll_calls.append((mark, within_margin, use_align, xalign, yalign))


class _FakeScrolledWindow:
    def __init__(self):
        self.child = None
        self.hscrollbar_policy = None
        self.vscrollbar_policy = None
        self.shadow_type = None
        self._vadj = gui.Gtk.Adjustment(
            value=0.0,
            lower=0.0,
            upper=0.0,
            step_increment=1.0,
            page_increment=10.0,
            page_size=0.0,
        )

    def add(self, child):
        self.child = child

    def set_policy(self, hpolicy, vpolicy):
        self.hscrollbar_policy = hpolicy
        self.vscrollbar_policy = vpolicy

    def set_shadow_type(self, shadow_type):
        self.shadow_type = shadow_type

    def get_vadjustment(self):
        return self._vadj

    def set_vadjustment(self, adj):
        self._vadj = adj


class _FakeAccelGroup:
    def __init__(self):
        self.bindings = []

    def connect(self, accel_key, accel_mods, accel_flags, callback):
        self.bindings.append((accel_key, accel_mods, accel_flags, callback))


def _buf_text(buf):
    return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)


class _HeadlessGuiMixin:
    """Provide per-test headless Gtk/GLib patches without touching sys.modules."""

    def _enter_gtk_patches(self, spawn_threads=False):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)

        created_labels = []
        created_buttons = []
        created_toggle_buttons = []
        created_check_buttons = []
        created_accels = []

        def make_label(label=""):
            lbl = _FakeLabel(label, mnemonic=False)
            created_labels.append(lbl)
            return lbl

        def make_mnemonic_label(label=""):
            lbl = _FakeLabel(label, mnemonic=True)
            created_labels.append(lbl)
            return lbl

        def make_button(label=""):
            btn = _FakeButton(label, mnemonic=False)
            created_buttons.append(btn)
            return btn

        def make_mnemonic_button(label=""):
            btn = _FakeButton(label, mnemonic=True)
            created_buttons.append(btn)
            return btn

        def make_toggle_button(label=""):
            btn = _FakeToggleButton(label, mnemonic=False)
            created_toggle_buttons.append(btn)
            return btn

        def make_mnemonic_toggle_button(label=""):
            btn = _FakeToggleButton(label, mnemonic=True)
            created_toggle_buttons.append(btn)
            return btn

        def make_check_button(label=""):
            btn = _FakeCheckButton(label, mnemonic=False)
            created_check_buttons.append(btn)
            return btn

        def make_mnemonic_check_button(label=""):
            btn = _FakeCheckButton(label, mnemonic=True)
            created_check_buttons.append(btn)
            return btn

        def make_accel_group():
            ag = _FakeAccelGroup()
            created_accels.append(ag)
            return ag

        # Resolve GI Button subclasses before patching Gtk.Button, because
        # PyGObject inspects the parent class when lazily loading a subclass.
        _ = (gui.Gtk.CheckButton, gui.Gtk.ToggleButton, gui.Gtk.Button)

        label_mock = stack.enter_context(
            mock.patch.object(gui.Gtk, "Label", side_effect=make_label)
        )
        label_mock.new_with_mnemonic.side_effect = make_mnemonic_label

        button_mock = stack.enter_context(
            mock.patch.object(gui.Gtk, "Button", side_effect=make_button)
        )
        button_mock.new_with_mnemonic.side_effect = make_mnemonic_button

        toggle_button_mock = stack.enter_context(
            mock.patch.object(
                gui.Gtk, "ToggleButton", side_effect=make_toggle_button
            )
        )
        toggle_button_mock.new_with_mnemonic.side_effect = make_mnemonic_toggle_button

        check_button_mock = stack.enter_context(
            mock.patch.object(
                gui.Gtk, "CheckButton", side_effect=make_check_button
            )
        )
        check_button_mock.new_with_mnemonic.side_effect = make_mnemonic_check_button

        mocks = {
            "Window": stack.enter_context(mock.patch.object(gui.Gtk, "Window")),
            "Box": stack.enter_context(mock.patch.object(gui.Gtk, "Box")),
            "Label": label_mock,
            "Entry": stack.enter_context(
                mock.patch.object(gui.Gtk, "Entry", side_effect=_FakeEntry)
            ),
            "Button": button_mock,
            "ToggleButton": toggle_button_mock,
            "CheckButton": check_button_mock,
            "TextView": stack.enter_context(
                mock.patch.object(gui.Gtk, "TextView", side_effect=_FakeTextView)
            ),
            "ScrolledWindow": stack.enter_context(
                mock.patch.object(
                    gui.Gtk, "ScrolledWindow", side_effect=_FakeScrolledWindow
                )
            ),
            "AccelGroup": stack.enter_context(
                mock.patch.object(
                    gui.Gtk, "AccelGroup", side_effect=make_accel_group
                )
            ),
            "accelerator_parse": stack.enter_context(
                mock.patch.object(
                    gui.Gtk,
                    "accelerator_parse",
                    wraps=gui.Gtk.accelerator_parse,
                )
            ),
            "main_quit": stack.enter_context(
                mock.patch.object(gui.Gtk, "main_quit")
            ),
            "main": stack.enter_context(mock.patch.object(gui.Gtk, "main")),
            "timeout_add": stack.enter_context(
                mock.patch.object(gui.GLib, "timeout_add")
            ),
            "idle_add": stack.enter_context(
                mock.patch.object(gui.GLib, "idle_add")
            ),
            "labels": created_labels,
            "buttons": created_buttons,
            "toggle_buttons": created_toggle_buttons,
            "check_buttons": created_check_buttons,
            "accel_groups": created_accels,
        }

        if not spawn_threads:
            mocks["Thread"] = stack.enter_context(
                mock.patch.object(gui.threading, "Thread")
            )
        else:
            real_thread = threading.Thread
            created_threads = []

            def track_thread(*args, **kwargs):
                t = real_thread(*args, **kwargs)
                created_threads.append(t)
                return t

            mocks["Thread"] = stack.enter_context(
                mock.patch.object(
                    gui.threading, "Thread", side_effect=track_thread
                )
            )
            mocks["created_threads"] = created_threads

        return mocks


class TestGuiMainAndInit(_HeadlessGuiMixin, unittest.TestCase):
    def test_main_rejects_empty_and_tokenless_task_without_creating_app(self):
        for argv in (["--task", ""], ["--task=---"]):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with (
                    mock.patch.object(gui, "App") as app_cls,
                    mock.patch.object(gui.Gtk, "main") as gtk_main,
                    contextlib.redirect_stderr(err),
                ):
                    rc = gui.main(argv)
                self.assertEqual(rc, 1)
                app_cls.assert_not_called()
                gtk_main.assert_not_called()
                self.assertIn("at least one keyword", err.getvalue())

    def test_app_invalid_task_raises_before_widgets_or_threads(self):
        mocks = self._enter_gtk_patches(spawn_threads=False)
        with self.assertRaises(ValueError):
            gui.App("---", 1.0)
        mocks["Window"].assert_not_called()
        mocks["Thread"].assert_not_called()
        mocks["timeout_add"].assert_not_called()

    def test_app_sets_metadata_window_layout_and_initial_focus(self):
        mocks = self._enter_gtk_patches(spawn_threads=False)
        with (
            mock.patch.object(gui.GLib, "get_prgname", return_value="python3"),
            mock.patch.object(gui.GLib, "get_application_name", return_value="python3"),
            mock.patch.object(gui.GLib, "set_prgname") as set_prg,
            mock.patch.object(gui.GLib, "set_application_name") as set_app,
        ):
            app = gui.App("python terminal", 1.0)

        set_prg.assert_called_once_with("focus-guard")
        set_app.assert_called_once_with("Focus Guard")
        win = mocks["Window"].return_value
        win.set_default_size.assert_called_once_with(760, 500)
        win.resize.assert_not_called()
        win.set_title.assert_called_with("focus-guard — On task")
        win.show_all.assert_called_once_with()
        self.assertEqual(app.task_entry.grab_focus_calls, 1)

        vbox = mocks["Box"].return_value
        vbox.set_border_width.assert_called_once_with(12)
        self.assertIn(
            mock.call(orientation=gui.Gtk.Orientation.VERTICAL, spacing=8),
            mocks["Box"].call_args_list,
        )

    def test_main_passes_sound_and_no_notify_flags_to_app(self):
        with (
            mock.patch.object(gui, "App") as app_cls,
            mock.patch.object(gui.Gtk, "main") as gtk_main,
            mock.patch.object(gui, "_set_app_metadata"),
        ):
            rc = gui.main(["--task", "python", "--interval", "2", "--sound", "--no-notify"])
        self.assertEqual(rc, 0)
        app_cls.assert_called_once_with(
            "python", 2.0, sound=True, notify_enabled=False
        )
        gtk_main.assert_called_once_with()

        with (
            mock.patch.object(gui, "App") as app_cls,
            mock.patch.object(gui.Gtk, "main"),
            mock.patch.object(gui, "_set_app_metadata"),
        ):
            rc = gui.main(["--task", "python"])
        self.assertEqual(rc, 0)
        app_cls.assert_called_once_with(
            "python", 1.0, sound=False, notify_enabled=True
        )


class TestAccessibilityAndKeybindings(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App("python terminal", 1.0)

    def test_mnemonics_atk_metadata_textview_and_scrolled_window(self):
        mnemonic_labels = {
            lbl.label: lbl for lbl in self.mocks["labels"] if lbl.mnemonic
        }
        self.assertIn("_Task keywords:", mnemonic_labels)
        self.assertIs(
            mnemonic_labels["_Task keywords:"].mnemonic_widget, self.app.task_entry
        )
        self.assertIn("Window _history:", mnemonic_labels)
        history_lbl = mnemonic_labels["Window _history:"]
        self.assertIs(history_lbl.mnemonic_widget, self.app.text)
        self.assertEqual(history_lbl.xalign, 0.0)

        self.assertEqual(
            self.app.task_entry.placeholder_text,
            "Enter space-separated task keywords",
        )
        self.assertTrue(self.app.task_entry.tooltip_text)
        self.assertEqual(
            self.app.task_entry.get_accessible().name, "Task keywords"
        )
        self.assertTrue(self.app.task_entry.get_accessible().description)

        apply_btn = self.mocks["buttons"][0]
        self.assertTrue(apply_btn.mnemonic)
        self.assertEqual(apply_btn.label, "_Apply task")
        self.assertTrue(apply_btn.tooltip_text)
        self.assertTrue(apply_btn.get_accessible().description)

        self.assertFalse(self.app.text.editable)
        self.assertFalse(self.app.text.accepts_tab)
        self.assertEqual(self.app.text.wrap_mode, gui.Gtk.WrapMode.WORD_CHAR)
        self.assertTrue(self.app.text.monospace)
        self.assertEqual(
            self.app.text.get_accessible().name, "Window sample history"
        )
        self.assertTrue(self.app.text.get_accessible().description)

        self.assertEqual(
            self.app.scw.hscrollbar_policy, gui.Gtk.PolicyType.NEVER
        )
        self.assertEqual(
            self.app.scw.vscrollbar_policy, gui.Gtk.PolicyType.AUTOMATIC
        )
        self.assertEqual(self.app.scw.shadow_type, gui.Gtk.ShadowType.IN)

        self.assertEqual(self.app.feedback.xalign, 0.0)
        self.assertTrue(self.app.feedback.line_wrap)
        self.assertTrue(self.app.feedback.selectable)
        self.assertEqual(self.app.feedback.get_accessible().name, "Task feedback")

        self.assertEqual(self.app.status.xalign, 0.0)
        self.assertEqual(
            self.app.status.ellipsize, gui.Pango.EllipsizeMode.END
        )
        self.assertTrue(self.app.status.selectable)
        self.assertTrue(self.app.status.tooltip_text)
        self.assertEqual(
            self.app.status.get_accessible().name, "Monitoring status"
        )

    def test_controls_row_mnemonics_uniqueness_and_alert_banner_metadata(self):
        self.assertTrue(self.app.pause_btn.mnemonic)
        self.assertEqual(self.app.pause_btn.label, "_Pause monitoring")
        self.assertTrue(self.app.pause_btn.tooltip_text)
        self.assertEqual(
            self.app.pause_btn.get_accessible().name,
            "Pause or resume monitoring",
        )

        self.assertTrue(self.app.notify_chk.mnemonic)
        self.assertEqual(self.app.notify_chk.label, "_Notifications")
        self.assertTrue(self.app.notify_chk.get_active())
        self.assertTrue(self.app.notify_chk.tooltip_text)
        self.assertTrue(self.app.notify_chk.get_accessible().description)

        self.assertTrue(self.app.sound_chk.mnemonic)
        self.assertEqual(self.app.sound_chk.label, "_Sound")
        self.assertFalse(self.app.sound_chk.get_active())
        self.assertTrue(self.app.sound_chk.tooltip_text)
        self.assertTrue(self.app.sound_chk.get_accessible().description)

        clear_btn = self.mocks["buttons"][1]
        self.assertTrue(clear_btn.mnemonic)
        self.assertEqual(clear_btn.label, "_Clear history")
        self.assertTrue(clear_btn.tooltip_text)
        self.assertTrue(clear_btn.get_accessible().description)

        # All mnemonics across the window are distinct.
        mnemonic_texts = (
            [lbl.label for lbl in self.mocks["labels"] if lbl.mnemonic]
            + [btn.label for btn in self.mocks["buttons"] if btn.mnemonic]
            + [btn.label for btn in self.mocks["toggle_buttons"] if btn.mnemonic]
            + [btn.label for btn in self.mocks["check_buttons"] if btn.mnemonic]
        )
        chars = []
        for txt in mnemonic_texts:
            idx = txt.index("_")
            chars.append(txt[idx + 1].lower())
        self.assertEqual(len(chars), 7)
        self.assertEqual(len(set(chars)), 7)

        # Alert banner starts hidden with no_show_all and ATK name.
        self.assertEqual(self.app.alert_banner.label, "")
        self.assertEqual(self.app.alert_banner.xalign, 0.0)
        self.assertTrue(self.app.alert_banner.line_wrap)
        self.assertTrue(self.app.alert_banner.selectable)
        self.assertTrue(self.app.alert_banner.no_show_all)
        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(
            self.app.alert_banner.get_accessible().name, "Drift alert banner"
        )

    def test_escape_key_handler_reverts_task_entry_only_on_escape(self):
        key_handlers = [
            cb
            for sig, cb in self.app.task_entry.connected
            if sig == "key-press-event"
        ]
        self.assertEqual(len(key_handlers), 1)
        handler = key_handlers[0]

        self.app.task_entry.set_text("unsaved edits")
        non_escape = types.SimpleNamespace(keyval=gui.Gdk.KEY_a)
        self.assertFalse(handler(self.app.task_entry, non_escape))
        self.assertEqual(self.app.task_entry.get_text(), "unsaved edits")

        escape = types.SimpleNamespace(keyval=gui.Gdk.KEY_Escape)
        self.assertTrue(handler(self.app.task_entry, escape))
        self.assertEqual(self.app.task_entry.get_text(), "python terminal")
        self.assertEqual(self.app.feedback.label, "Edits reverted")

    def test_accel_group_wires_ctrl_q_and_ctrl_l(self):
        self.assertEqual(len(self.mocks["accel_groups"]), 1)
        accel = self.mocks["accel_groups"][0]
        self.mocks["Window"].return_value.add_accel_group.assert_called_once_with(
            accel
        )

        key_q, mods_q = gui.Gtk.accelerator_parse("<Control>q")
        key_l, mods_l = gui.Gtk.accelerator_parse("<Control>l")
        by_key = {(k, m): (flags, cb) for k, m, flags, cb in accel.bindings}

        self.assertIn((key_q, mods_q), by_key)
        flags_q, cb_q = by_key[(key_q, mods_q)]
        self.assertEqual(flags_q, gui.Gtk.AccelFlags.VISIBLE)
        self.assertEqual(cb_q, self.app._on_destroy)

        self.assertIn((key_l, mods_l), by_key)
        flags_l, cb_l = by_key[(key_l, mods_l)]
        self.assertEqual(flags_l, gui.Gtk.AccelFlags.VISIBLE)
        before_focus = self.app.task_entry.grab_focus_calls
        self.assertTrue(cb_l(accel, self.app.win, key_l, mods_l))
        self.assertEqual(self.app.task_entry.grab_focus_calls, before_focus + 1)


class TestTaskApplication(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App("python terminal", 1.0)

    def test_task_entry_wired_to_apply_task(self):
        self.assertIn(("activate", self.app._apply_task), self.app.task_entry.connected)

    def test_apply_task_rejects_tokenless_and_blank_preserving_state(self):
        self.app.items.append("existing sample")
        orig_gen = self.app._generation
        orig_task = self.app.task
        orig_keywords = self.app.task_keywords

        for bad in ("---", "   "):
            with self.subTest(bad=bad):
                self.app.task_entry.set_text(bad)
                self.app._apply_task(None)
                self.assertEqual(self.app._generation, orig_gen)
                self.assertIs(self.app.task, orig_task)
                self.assertEqual(self.app.task_keywords, orig_keywords)
                self.assertEqual(list(self.app.items), ["existing sample"])
                self.assertIn("at least one keyword", self.app.feedback.label)

    def test_apply_task_unchanged_reports_to_feedback_without_resetting(self):
        orig_gen = self.app._generation
        self.app.items.append("keep me")
        self.app.task_entry.set_text("  python terminal  ")
        self.app._apply_task(None)

        self.assertEqual(self.app._generation, orig_gen)
        self.assertEqual(list(self.app.items), ["keep me"])
        self.assertEqual(
            self.app.feedback.label,
            "Task keywords unchanged: python terminal",
        )

    def test_apply_task_accepts_valid_task_and_increments_generation(self):
        self.app.items.append("stale sample")
        self.app._refresh_list()
        orig_gen = self.app._generation

        self.app.task_entry.set_text("  python3  ")
        self.app._apply_task(None)

        self.assertEqual(self.app._generation, orig_gen + 1)
        self.assertEqual(self.app.task_keywords, "python3")
        self.assertEqual(self.app.task.tokens, ["python3"])
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(_buf_text(self.app.text.get_buffer()), "")
        self.assertEqual(self.app.feedback.label, "Task updated: python3")

    def test_feedback_preserved_across_on_sample_ticks(self):
        self.app.task_entry.set_text("---")
        self.app._apply_task(None)
        self.assertIn("at least one keyword", self.app.feedback.label)

        sample = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        self.app._on_sample(self.app._generation, sample)
        self.assertIn("at least one keyword", self.app.feedback.label)
        self.assertTrue(self.app.status.label.startswith("state=on_task "))


class TestSamplingAndAlerts(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App("python terminal", 1.0)

    def test_sample_cb_non_blocking_and_deduplicates_collecting(self):
        self.assertFalse(self.app._collecting)
        self.assertTrue(self.app._sample_cb())
        self.assertTrue(self.app._collecting)
        self.assertEqual(self.app._collect_q.get_nowait(), (0,))

        # Second timer tick while collection is in flight does not enqueue.
        self.assertTrue(self.app._sample_cb())
        self.assertTrue(self.app._collect_q.empty())

    def test_sample_cb_handles_full_queue_and_stopped_flag(self):
        self.app._collect_q.put_nowait((99,))
        self.assertTrue(self.app._sample_cb())
        self.assertFalse(self.app._collecting)

        self.app._stopped = True
        self.assertFalse(self.app._sample_cb())

    def test_on_sample_discards_stale_generation(self):
        self.app._generation = 2
        self.app._collecting = True
        sample = {
            "win_id": "0x1",
            "title": "YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        orig_status = self.app.status.label

        rc = self.app._on_sample(1, sample)

        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(self.app.status.label, orig_status)

    def test_on_sample_skips_when_no_active_window_or_idle_and_deduplicates_status(self):
        self.app._collecting = True
        rc = self.app._on_sample(self.app._generation, {"win_id": None, "idle_ms": 0})
        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(self.app.status.label, "No active window — waiting")
        calls_after_first_wait = len(self.app.status.set_label_calls)

        # Second consecutive no-active-window tick does not re-call set_label.
        self.app._collecting = True
        self.app._on_sample(self.app._generation, {"win_id": None, "idle_ms": 0})
        self.assertEqual(
            len(self.app.status.set_label_calls), calls_after_first_wait
        )

        self.app._collecting = True
        rc = self.app._on_sample(
            self.app._generation,
            {"win_id": "0x10", "title": "anything", "idle_ms": 35000},
        )
        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertIn("idle", self.app.status.label)
        self.app.win.set_title.assert_called_with("focus-guard — Idle")
        calls_after_first_idle = len(self.app.status.set_label_calls)

        # Second consecutive idle tick does not re-call set_label.
        self.app._collecting = True
        self.app._on_sample(
            self.app._generation,
            {"win_id": "0x10", "title": "anything", "idle_ms": 40000},
        )
        self.assertEqual(
            len(self.app.status.set_label_calls), calls_after_first_idle
        )

    def test_on_sample_updates_detector_and_enqueues_alert_non_blocking(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        timestamps = iter([1000.0 + i for i in range(8)])
        fake_time = types.SimpleNamespace(
            time=lambda: next(timestamps),
            strftime=time.strftime,
        )
        self.app.sound = True

        out = io.StringIO()
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(out),
        ):
            for _ in range(8):
                self.app._collecting = True
                self.assertFalse(self.app._on_sample(self.app._generation, off_task))

        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 8)
        self.assertTrue(self.app.status.label.startswith("state=strayed "))
        self.app.win.set_title.assert_called_with("focus-guard — Strayed")
        self.assertIn("state: strayed", out.getvalue())

        # Exactly one alert enqueued for the strayed transition.
        self.assertEqual(self.app._alert_q.qsize(), 1)
        msg, notify_flag, sound_flag = self.app._alert_q.get_nowait()
        self.assertIn("python terminal", msg)
        self.assertIn("Cat Videos", msg)
        self.assertTrue(notify_flag)
        self.assertTrue(sound_flag)

    def test_on_sample_skips_alert_queue_when_notify_and_sound_disabled(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        self.app.notify_enabled = False
        self.app.sound = False
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "affinity": 0.0,
                    "D": 0.95,
                    "E": 0.8,
                    "state": "strayed",
                    "alert": True,
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, off_task)

        self.assertTrue(self.app._alert_q.empty())
        self.assertTrue(self.app.prev_alert)
        self.assertTrue(self.app.alert_banner.visible)

    def test_pause_and_resume_toggle_gating_and_generation(self):
        toggled_cbs = [
            cb for sig, cb in self.app.pause_btn.connected if sig == "toggled"
        ]
        self.assertEqual(len(toggled_cbs), 1)
        on_toggle = toggled_cbs[0]

        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        orig_gen = self.app._generation

        # Pause
        self.app.pause_btn.set_active(True)
        on_toggle(self.app.pause_btn)
        self.assertTrue(self.app._paused)
        self.assertEqual(self.app.pause_btn.label, "_Resume monitoring")
        self.app.win.set_title.assert_called_with("focus-guard — Paused")
        self.assertEqual(self.app.status.label, "Monitoring paused")
        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(self.app.alert_banner.label, "")

        # _sample_cb returns True without enqueuing while paused.
        self.assertTrue(self.app._sample_cb())
        self.assertFalse(self.app._collecting)
        self.assertTrue(self.app._collect_q.empty())

        # _on_sample drops samples while paused and clears _collecting.
        self.app._collecting = True
        sample = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        self.assertFalse(self.app._on_sample(self.app._generation, sample))
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)

        # Resume increments generation and updates labels.
        self.app.pause_btn.set_active(False)
        on_toggle(self.app.pause_btn)
        self.assertFalse(self.app._paused)
        self.assertEqual(self.app.pause_btn.label, "_Pause monitoring")
        self.assertEqual(self.app._generation, orig_gen + 1)
        self.app.win.set_title.assert_called_with("focus-guard — On task")
        self.assertEqual(self.app.status.label, "Monitoring resumed")

        # Stale pre-pause generation is still dropped after resume.
        self.assertFalse(self.app._on_sample(orig_gen, sample))
        self.assertEqual(len(self.app.items), 0)

    def test_notify_and_sound_checkboxes_toggle_flags(self):
        notify_cbs = [
            cb for sig, cb in self.app.notify_chk.connected if sig == "toggled"
        ]
        sound_cbs = [
            cb for sig, cb in self.app.sound_chk.connected if sig == "toggled"
        ]
        self.assertEqual(len(notify_cbs), 1)
        self.assertEqual(len(sound_cbs), 1)

        self.app.notify_chk.set_active(False)
        notify_cbs[0](self.app.notify_chk)
        self.assertFalse(self.app.notify_enabled)

        self.app.notify_chk.set_active(True)
        notify_cbs[0](self.app.notify_chk)
        self.assertTrue(self.app.notify_enabled)

        self.app.sound_chk.set_active(True)
        sound_cbs[0](self.app.sound_chk)
        self.assertTrue(self.app.sound)

        self.app.sound_chk.set_active(False)
        sound_cbs[0](self.app.sound_chk)
        self.assertFalse(self.app.sound)

    def test_clear_history_button_preserves_detector_and_generation(self):
        clear_btn = self.mocks["buttons"][1]
        clicked_cbs = [cb for sig, cb in clear_btn.connected if sig == "clicked"]
        self.assertEqual(len(clicked_cbs), 1)

        self.app.items.extend(["one", "two"])
        self.app._refresh_list()
        orig_detector = self.app.detector
        orig_gen = self.app._generation

        clicked_cbs[0](clear_btn)

        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(_buf_text(self.app.text.get_buffer()), "")
        self.assertIs(self.app.detector, orig_detector)
        self.assertEqual(self.app._generation, orig_gen)
        self.assertEqual(self.app.feedback.label, "History cleared")

    def test_alert_banner_shows_on_strayed_and_hides_on_recovery_or_apply_task(self):
        sample = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "affinity": 0.0,
                    "D": 0.85,
                    "E": 0.62,
                    "state": "strayed",
                    "alert": False,
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, sample)

        self.assertTrue(self.app.alert_banner.visible)
        self.assertEqual(
            self.app.alert_banner.label,
            "ALERT: Strayed from task 'python terminal' (D=0.85, E=0.62)",
        )

        # Returning to on_task hides and clears the banner.
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "affinity": 1.0,
                    "D": 0.4,
                    "E": 0.1,
                    "state": "on_task",
                    "alert": False,
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, sample)

        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(self.app.alert_banner.label, "")

        # Show again, then verify _apply_task hides and clears it.
        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        self.app.task_entry.set_text("python3")
        self.app._apply_task(None)
        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(self.app.alert_banner.label, "")

    def test_alert_loop_respects_flags_and_surfaces_delivery_failures(self):
        # 1. Sound only (notify_enabled=False, sound_enabled=True) succeeding.
        self.app._alert_q.put(("drift msg", False, True))
        self.app._alert_q.put(None)
        with (
            mock.patch.object(gui, "notify", return_value=True) as notify_m,
            mock.patch.object(gui, "bell", return_value=True) as bell_m,
        ):
            self.app._alert_loop()
        notify_m.assert_not_called()
        bell_m.assert_called_once_with()
        self.mocks["idle_add"].assert_not_called()

        # 2. Notify returns False and bell raises -> dispatches _on_alert_error.
        self.mocks["idle_add"].reset_mock()
        self.app._alert_q.put(("drift msg 2", True, True))
        self.app._alert_q.put(None)
        with (
            mock.patch.object(gui, "notify", return_value=False) as notify_m,
            mock.patch.object(gui, "bell", side_effect=OSError("no pulse")),
        ):
            self.app._alert_loop()
        notify_m.assert_called_once_with("focus-guard", "drift msg 2")
        self.mocks["idle_add"].assert_called_once()
        cb, err_text = self.mocks["idle_add"].call_args[0]
        self.assertEqual(cb, self.app._on_alert_error)
        self.assertIn("Desktop notification unavailable", err_text)
        self.assertIn("Alert sound unavailable", err_text)

        # Invoking _on_alert_error sets feedback and returns False.
        self.assertFalse(cb(err_text))
        self.assertEqual(self.app.feedback.label, err_text)

    def test_on_sample_ignores_alert_queue_full(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "affinity": 0.0,
                    "D": 0.95,
                    "E": 0.8,
                    "state": "strayed",
                    "alert": True,
                },
            ),
            mock.patch.object(self.app._alert_q, "put_nowait", side_effect=queue.Full),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc = self.app._on_sample(self.app._generation, off_task)

        self.assertFalse(rc)
        self.assertEqual(len(self.app.items), 1)


class TestBufferScrollAndDestroy(_HeadlessGuiMixin, unittest.TestCase):
    def test_append_item_incremental_without_set_text_and_trims_max_items(self):
        self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0)
        buf = app.text.get_buffer()

        with mock.patch.object(buf, "set_text", wraps=buf.set_text) as set_text_spy:
            total = gui.MAX_ITEMS + 5
            for i in range(total):
                app._append_item(f"item-{i}")

        set_text_spy.assert_not_called()
        self.assertEqual(buf.get_line_count() - 1, gui.MAX_ITEMS)
        lines = _buf_text(buf).splitlines()
        self.assertEqual(lines, [f"item-{i}" for i in range(5, total)])

    def test_append_item_conditional_autoscroll(self):
        self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0)

        # At bottom: value (150) + page_size (50) >= upper (200) - 24 -> scrolls.
        adj_bottom = gui.Gtk.Adjustment(
            value=150.0,
            lower=0.0,
            upper=200.0,
            step_increment=1.0,
            page_increment=10.0,
            page_size=50.0,
        )
        app.scw.set_vadjustment(adj_bottom)
        app._append_item("at-bottom")
        self.assertEqual(len(app.text.scroll_calls), 1)
        self.assertEqual(
            app.text.scroll_calls[0], (app._end_mark, 0.0, False, 0.0, 1.0)
        )

        # Scrolled up: value (20) + page_size (50) < upper (200) - 24 -> no scroll.
        adj_up = gui.Gtk.Adjustment(
            value=20.0,
            lower=0.0,
            upper=200.0,
            step_increment=1.0,
            page_increment=10.0,
            page_size=50.0,
        )
        app.scw.set_vadjustment(adj_up)
        app._append_item("scrolled-up")
        self.assertEqual(len(app.text.scroll_calls), 1)

    def test_refresh_list_rebuilds_and_clears_buffer(self):
        self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0)
        buf = app.text.get_buffer()

        app.items.extend(["first", "second"])
        app._refresh_list()
        self.assertEqual(_buf_text(buf), "first\nsecond\n")

        app.items.clear()
        app._refresh_list()
        self.assertEqual(_buf_text(buf), "")

    def test_on_destroy_stops_collector_and_alert_threads_cleanly(self):
        mocks = self._enter_gtk_patches(spawn_threads=True)
        with (
            mock.patch.object(gui.signals, "collect", return_value={"win_id": None}),
            mock.patch.object(gui, "notify"),
            mock.patch.object(gui, "bell"),
        ):
            app = gui.App("python terminal", 1.0)
            threads = mocks["created_threads"]
            self.assertEqual({t.name for t in threads}, {"fg-collector", "fg-alert"})
            for t in threads:
                self.assertTrue(t.is_alive())

            app._on_destroy()

            self.assertTrue(app._stopped)
            mocks["main_quit"].assert_called_once_with()
            for t in threads:
                t.join(timeout=2.0)
                self.assertFalse(t.is_alive(), f"Thread {t.name} did not stop")


if __name__ == "__main__":
    unittest.main()
