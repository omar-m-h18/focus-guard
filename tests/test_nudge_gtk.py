"""Unit tests for focus_guard.nudge_gtk using lightweight fake GTK modules."""

import unittest

from focus_guard import nudge, nudge_gtk


class _Style:
    def __init__(self):
        self.classes = []

    def add_class(self, name):
        self.classes.append(name)


class _Acc:
    def __init__(self):
        self.name = None
        self.description = None

    def set_name(self, name):
        self.name = name

    def set_description(self, description):
        self.description = description


class _Widget:
    def __init__(self, *args, **kwargs):
        self._style = _Style()
        self._acc = _Acc()
        self.connected = []
        self.visible = True
        self.sensitive = True
        self.tooltip_text = None
        self.grab_focus_calls = 0

    def grab_focus(self):
        self.grab_focus_calls += 1

    def set_sensitive(self, sensitive):
        self.sensitive = bool(sensitive)

    def set_tooltip_text(self, text):
        self.tooltip_text = text

    def get_style_context(self):
        return self._style

    def get_accessible(self):
        return self._acc

    def connect(self, signal, callback):
        self.connected.append((signal, callback))

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class _Window(_Widget):
    def __init__(self, *args, **kwargs):
        super().__init__()
        self.props = {}
        self.child = None
        self.moved = None
        self.shown = False
        self.hidden = False
        self.destroyed = False
        self.presented = 0

    def present(self):
        self.presented += 1

    def __getattr__(self, name):
        if name.startswith("set_"):
            key = name[4:]

            def setter(*values):
                self.props[key] = values[0] if len(values) == 1 else values

            return setter
        raise AttributeError(name)

    def add(self, child):
        self.child = child

    def move(self, x, y):
        self.moved = (x, y)

    def show_all(self):
        self.shown = True
        self.visible = True

    def hide(self):
        self.hidden = True
        self.visible = False

    def destroy(self):
        self.destroyed = True


class _Box(_Widget):
    def __init__(self, orientation=None, spacing=0):
        super().__init__()
        self.orientation = orientation
        self.spacing = spacing
        self.border_width = 0
        self.children = []

    def set_border_width(self, width):
        self.border_width = width

    def pack_start(self, child, expand=True, fill=True, padding=0):
        self.children.append(child)

    def pack_end(self, child, expand=True, fill=True, padding=0):
        self.children.append(child)


class _Label(_Widget):
    def __init__(self, label="", *args, **kwargs):
        super().__init__()
        self.label = label
        self.xalign = None
        self.line_wrap = None
        self.selectable = None
        self.can_focus = None

    def set_label(self, label):
        self.label = label

    def set_xalign(self, value):
        self.xalign = value

    def set_line_wrap(self, value):
        self.line_wrap = value

    def set_selectable(self, value):
        self.selectable = value

    def set_can_focus(self, value):
        self.can_focus = value


class _Button(_Label):
    def emit_clicked(self):
        for signal, callback in self.connected:
            if signal == "clicked":
                callback(self)


class _Image(_Widget):
    def __init__(self, icon_name=None, size=None):
        super().__init__()
        self.icon_name = icon_name
        self.size = size

    @classmethod
    def new_from_icon_name(cls, icon_name, size):
        return cls(icon_name, size)


class _Gtk:
    class Orientation:
        VERTICAL = 1
        HORIZONTAL = 2

    class IconSize:
        LARGE_TOOLBAR = 3

    Window = _Window
    Box = _Box
    Label = _Label
    Button = _Button
    Image = _Image


class _Rect:
    def __init__(self, x, y, width, height):
        self.x = x
        self.y = y
        self.width = width
        self.height = height


class _Monitor:
    def __init__(self, rect):
        if isinstance(rect, tuple):
            rect = _Rect(*rect)
        self.rect = rect

    def get_workarea(self):
        return self.rect


class _Pointer:
    def __init__(self, pos):
        self.pos = pos

    def get_position(self):
        return (True, self.pos[0], self.pos[1])


class _Seat:
    def __init__(self, pos):
        self.pointer = _Pointer(pos)

    def get_pointer(self):
        return self.pointer


class _Display:
    def __init__(self, pos):
        self.seat = _Seat(pos)

    def get_default_seat(self):
        return self.seat


class _Screen:
    def __init__(self, monitor):
        self.monitor = monitor
        self.point = None

    def get_monitor_at_point(self, x, y):
        self.point = (x, y)
        return self.monitor

    def get_n_monitors(self):
        return 1

    def get_monitor(self, index):
        return self.monitor


class _Gdk:
    class WindowTypeHint:
        NOTIFICATION = 5

    def __init__(self, workarea, pointer_pos=(500, 300), fail=False):
        self.screen = _Screen(_Monitor(workarea))
        self.display = _Display(pointer_pos)
        self.fail = fail

    class _ScreenNS:
        pass

    @property
    def _screen_cls(self):
        return _Screen

    def bind(self):
        gdk = self

        class ScreenNS:
            @staticmethod
            def get_default():
                if gdk.fail:
                    raise RuntimeError("no display")
                return gdk.screen

        class DisplayNS:
            @staticmethod
            def get_default():
                return gdk.display

        self.Screen = ScreenNS
        self.Display = DisplayNS
        return self


def _make_gdk(workarea=(100, 50, 1280, 720), pointer_pos=(500, 300), fail=False):
    gdk = _Gdk(workarea, pointer_pos, fail)
    return gdk.bind()


def _sample_copy(**overrides):
    values = dict(
        sample={
            "proc": "firefox",
            "title": "Cat Videos",
            "url": "https://youtube.com/watch?v=1",
        },
        task_text="python terminal",
        reason="Distraction detected: youtube",
        off_task_sec=72.0,
        alert_count=1,
        break_seconds=300,
    )
    values.update(overrides)
    return nudge.build_nudge_copy(**values)


class TestNudgeWindow(unittest.TestCase):
    def test_construction_sets_window_flags_and_accessibility(self):
        calls = {}
        win = nudge_gtk.NudgeWindow(
            _Gtk,
            _make_gdk(),
            on_back=lambda: calls.setdefault("back", True),
            on_trust=lambda: calls.setdefault("trust", True),
            on_break=lambda: calls.setdefault("break", True),
        )
        top = win._win
        self.assertEqual(top.props["title"], "Focus Guard — Drift nudge")
        self.assertFalse(top.props["decorated"])
        self.assertFalse(top.props["resizable"])
        self.assertTrue(top.props["keep_above"])
        self.assertTrue(top.props["skip_taskbar_hint"])
        self.assertTrue(top.props["skip_pager_hint"])
        self.assertTrue(top.props["accept_focus"])
        self.assertFalse(top.props["focus_on_map"])
        self.assertTrue(top.props["can_focus"])
        self.assertEqual(top.props["type_hint"], _Gdk.WindowTypeHint.NOTIFICATION)
        self.assertEqual(top.props["default_size"], (nudge_gtk.NUDGE_WIDTH, -1))
        self.assertIn("fg-nudge-window", top._style.classes)
        self.assertEqual(win._header._acc.name, "Drift status")
        self.assertEqual(win._app._acc.name, "Off-task application")
        self.assertEqual(win._why._acc.name, "Reason for drift alert")
        self.assertEqual(win._back_btn._acc.name, "Back to task")
        self.assertTrue(win._back_btn.can_focus)
        self.assertIn("Dismiss this nudge", win._back_btn._acc.description)
        self.assertTrue(win._trust_btn.can_focus)
        self.assertIn("on-task", win._trust_btn._acc.description)
        self.assertTrue(win._break_btn.can_focus)
        self.assertIn("timed break", win._break_btn._acc.description)

        win._back_btn.emit_clicked()
        win._trust_btn.emit_clicked()
        win._break_btn.emit_clicked()
        self.assertEqual(calls, {"back": True, "trust": True, "break": True})

    def test_show_copy_updates_labels_positions_top_right_and_hides(self):
        gdk = _make_gdk(workarea=(100, 50, 1280, 720), pointer_pos=(600, 400))
        win = nudge_gtk.NudgeWindow(_Gtk, gdk)
        copy = _sample_copy()

        self.assertTrue(win.show_copy(copy))
        self.assertTrue(win._win.shown)
        self.assertTrue(win._visible)
        self.assertEqual(win._header.label, "Off task for 1m 12s")
        self.assertEqual(win._goal.label, "Goal: python terminal")
        self.assertEqual(win._app.label, "youtube.com in firefox")
        self.assertEqual(win._why.label, "Distraction detected: youtube")
        self.assertEqual(win._title.label, "Cat Videos")
        self.assertTrue(win._title.visible)
        self.assertEqual(win._back_btn.label, "Back to task")
        self.assertEqual(win._trust_btn.label, "Trust this app")
        self.assertTrue(win._trust_btn.sensitive)
        self.assertEqual(
            win._trust_btn.tooltip_text,
            "Always treat the active application as on-task",
        )
        self.assertEqual(win._trust_btn._acc.name, "Trust this app")
        self.assertIn(
            "on-task", win._trust_btn._acc.description
        )
        self.assertEqual(win._break_btn.label, "Take a 5m break")
        self.assertEqual(win._win.moved, (100 + 1280 - 420 - 16, 50 + 16))

        self.assertTrue(win.focus_card())
        self.assertEqual(win._win.presented, 1)
        self.assertEqual(win._back_btn.grab_focus_calls, 1)

        blocked = _sample_copy(blocked_keyword="youtube")
        self.assertTrue(win.show_copy(blocked))
        self.assertFalse(win._trust_btn.sensitive)
        self.assertIn("youtube", win._trust_btn.tooltip_text)
        self.assertEqual(win._trust_btn._acc.name, "Trust this app (blocked)")
        self.assertIn("youtube", win._trust_btn._acc.description)

        win.hide()
        self.assertFalse(win._visible)
        self.assertTrue(win._win.hidden)

        win.destroy()
        self.assertTrue(win._win.destroyed)

    def test_empty_title_hides_title_label_and_small_screen_clamps(self):
        win = nudge_gtk.NudgeWindow(_Gtk, _make_gdk(workarea=(100, 50, 300, 200)))
        copy = _sample_copy(sample={"proc": "notepad.exe", "title": "", "url": None})
        self.assertTrue(win.show_copy(copy))
        self.assertFalse(win._title.visible)
        self.assertEqual(win._win.moved, (100, 66))

    def test_placement_failure_is_swallowed_and_card_still_shows(self):
        win = nudge_gtk.NudgeWindow(_Gtk, _make_gdk(fail=True))
        self.assertTrue(win.show_copy(_sample_copy()))
        self.assertTrue(win._win.shown)
        self.assertIsNone(win._win.moved)


if __name__ == "__main__":
    unittest.main()
