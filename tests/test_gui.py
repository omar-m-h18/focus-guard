"""Headless unit tests for focus_guard.gui.

Uses unittest.mock.patch on focus_guard.gui.Gtk and focus_guard.gui.GLib
per test (without mutating sys.modules) together with real Gtk.TextBuffer
and Gtk.Adjustment instances so everything runs cleanly with DISPLAY="".
"""

import contextlib
import io
import json
import os
import queue
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

if sys.platform == "win32":
    raise unittest.SkipTest("GTK3 GUI tests are Linux-only")

from focus_guard import gui
from focus_guard.matcher import RuleStore


class _FakeAccessible:
    def __init__(self):
        self.name = None
        self.description = None

    def set_name(self, name):
        self.name = name

    def set_description(self, description):
        self.description = description


class _FakeStyleContext:
    def __init__(self):
        self.classes = set()

    def add_class(self, cls_name):
        self.classes.add(cls_name)

    def remove_class(self, cls_name):
        self.classes.discard(cls_name)


class _FakeWidget:
    def __init__(self):
        self._accessible = _FakeAccessible()
        self._style_context = _FakeStyleContext()
        self.tooltip_text = None
        self.connected = []
        self.grab_focus_calls = 0
        self.can_focus = True
        self.halign = None
        self.visible = True
        self.no_show_all = False
        self.show_all_calls = 0

    def get_accessible(self):
        return self._accessible

    def get_style_context(self):
        return self._style_context

    def set_tooltip_text(self, text):
        self.tooltip_text = text

    def connect(self, signal_name, callback):
        self.connected.append((signal_name, callback))

    def grab_focus(self):
        self.grab_focus_calls += 1

    def set_can_focus(self, can_focus):
        self.can_focus = bool(can_focus)

    def set_halign(self, halign):
        self.halign = halign

    def show(self):
        self.visible = True

    def show_all(self):
        self.show_all_calls += 1
        self.visible = True

    def hide(self):
        self.visible = False

    def set_visible(self, visible):
        self.visible = bool(visible)

    def get_visible(self):
        return self.visible

    def set_no_show_all(self, no_show_all):
        self.no_show_all = bool(no_show_all)


class _FakeSeparator(_FakeWidget):
    def __init__(self, orientation=None):
        super().__init__()
        self.orientation = orientation


class _FakeImage(_FakeWidget):
    def __init__(self, icon_name=None, size=None):
        super().__init__()
        self.icon_name = icon_name
        self.icon_size = size

    def set_from_icon_name(self, icon_name, size):
        self.icon_name = icon_name
        self.icon_size = size


class _FakeFrame(_FakeWidget):
    def __init__(self):
        super().__init__()
        self.child = None
        self.shadow_type = None

    def add(self, child):
        self.child = child

    def set_shadow_type(self, shadow_type):
        self.shadow_type = shadow_type

    def set_min_content_height(self, height):
        self.min_content_height = height


class _FakeProgressBar(_FakeWidget):
    def __init__(self):
        super().__init__()
        self.show_text = False
        self.no_show_all = False
        self.visible = True
        self.fraction = 0.0
        self.text = ""

    def set_show_text(self, show_text):
        self.show_text = bool(show_text)

    def set_no_show_all(self, no_show_all):
        self.no_show_all = bool(no_show_all)

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def set_fraction(self, fraction):
        self.fraction = float(fraction)

    def set_text(self, text):
        self.text = text


class _FakeCssProvider:
    def __init__(self):
        self.data = None

    def load_from_data(self, data):
        self.data = data


class _FakeBox(_FakeWidget):
    def __init__(self, orientation=None, spacing=0):
        super().__init__()
        self.orientation = orientation
        self.spacing = spacing
        self.border_width = 0
        self.children = []
        self.child_packing = {}
        self.shown = False

    def set_border_width(self, width):
        self.border_width = width

    def set_spacing(self, spacing):
        self.spacing = spacing

    def pack_start(self, child, expand=True, fill=True, padding=0):
        self.children.append(child)
        self.child_packing[id(child)] = (expand, fill, padding)

    def pack_end(self, child, expand=True, fill=True, padding=0):
        self.children.append(child)
        self.child_packing[id(child)] = (expand, fill, padding)

    def set_child_packing(self, child, expand, fill, padding, _pack_type):
        self.child_packing[id(child)] = (expand, fill, padding)

    def get_children(self):
        return list(self.children)

    def remove(self, child):
        if child in self.children:
            self.children.remove(child)

    def show_all(self):
        self.shown = True


class _FakeEntry(_FakeWidget):
    def __init__(self):
        super().__init__()
        self._text = ""
        self.placeholder_text = None
        self.selection = None

    def set_text(self, text):
        self._text = text

    def get_text(self):
        return self._text

    def set_placeholder_text(self, text):
        self.placeholder_text = text

    def select_region(self, start, end):
        self.selection = (start, end)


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
        self.sensitive = True
        self.set_label_calls = []

    def set_label(self, label):
        self.label = label
        self.set_label_calls.append(label)

    def set_sensitive(self, sensitive):
        self.sensitive = bool(sensitive)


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


class _FakeMenuButton(_FakeToggleButton):
    def __init__(self, label="", mnemonic=False):
        super().__init__(label, mnemonic=mnemonic)
        self.use_underline = False
        self.popover = None

    def set_use_underline(self, use_underline):
        self.use_underline = bool(use_underline)
        if self.use_underline and "_" in self.label:
            self.mnemonic = True

    def set_label(self, label):
        super().set_label(label)
        if self.use_underline and "_" in self.label:
            self.mnemonic = True

    def set_popover(self, popover):
        self.popover = popover

    def get_popover(self):
        return self.popover


class _FakePopover(_FakeWidget):
    def __init__(self, relative_to=None):
        super().__init__()
        self.relative_to = relative_to
        self.child = None
        self.border_width = 0
        self.shown = False

    def add(self, child):
        self.child = child

    def set_border_width(self, width):
        self.border_width = width

    def set_relative_to(self, widget):
        self.relative_to = widget

    def show_all(self):
        self.shown = True


class _FakeComboBoxText(_FakeWidget):
    def __init__(self):
        super().__init__()
        self.items = []
        self._active = -1

    def append_text(self, text):
        self.items.append(text)

    def set_active(self, index):
        self._active = int(index)

    def get_active(self):
        return self._active

    def get_active_text(self):
        if 0 <= self._active < len(self.items):
            return self.items[self._active]
        return None


class _FakeExpander(_FakeWidget):
    def __init__(self, label="", mnemonic=False):
        super().__init__()
        self.label = label
        self.mnemonic = mnemonic
        self.expanded = True
        self.child = None

    def set_expanded(self, expanded):
        self.expanded = bool(expanded)

    def get_expanded(self):
        return self.expanded

    def add(self, child):
        self.child = child


class _FakeDialog:
    def __init__(self, title="", transient_for=None, flags=0):
        self.title = title
        self.transient_for = transient_for
        self.flags = flags
        self.default_size = None
        self.buttons = []
        self._content_area = _FakeBox()
        self.shown = False
        self.ran = False
        self.destroyed = False
        self.connected = []
        self.responses = []

    def connect(self, signal_name, callback):
        self.connected.append((signal_name, callback))

    def response(self, response_id):
        self.responses.append(response_id)
        for sig, cb in self.connected:
            if sig == "response":
                cb(self, response_id)

    def set_default_size(self, w, h):
        self.default_size = (w, h)

    def add_button(self, text, response_id):
        self.buttons.append((text, response_id))

    def get_content_area(self):
        return self._content_area

    def show_all(self):
        self.shown = True

    def run(self):
        self.ran = True
        return gui.Gtk.ResponseType.CLOSE

    def destroy(self):
        self.destroyed = True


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
        self.min_content_height = None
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

    def set_min_content_height(self, height):
        self.min_content_height = height

    def get_vadjustment(self):
        return self._vadj

    def set_vadjustment(self, adj):
        self._vadj = adj


class _FakeAccelGroup:
    def __init__(self):
        self.bindings = []

    def connect(self, accel_key, accel_mods, accel_flags, callback):
        self.bindings.append((accel_key, accel_mods, accel_flags, callback))


class _FakeMenuItem(_FakeWidget):
    def __init__(self, label=""):
        super().__init__()
        self.label = label

    def set_label(self, label):
        self.label = label


class _FakeMenu(_FakeWidget):
    def __init__(self):
        super().__init__()
        self.items = []
        self.shown = False
        self.popup_calls = []

    def append(self, item):
        self.items.append(item)

    def show_all(self):
        self.shown = True

    def popup(
        self,
        parent_menu_shell,
        parent_menu_item,
        func,
        data,
        button,
        activate_time,
    ):
        self.popup_calls.append(
            (
                parent_menu_shell,
                parent_menu_item,
                func,
                data,
                button,
                activate_time,
            )
        )


class _FakeNudgeWindow:
    def __init__(self, gtk=None, gdk=None, on_back=None, on_trust=None, on_break=None):
        self.gtk = gtk
        self.gdk = gdk
        self.on_back = on_back
        self.on_trust = on_trust
        self.on_break = on_break
        self.copy = None
        self.visible = False
        self.destroyed = False
        self.show_calls = 0
        self.hide_calls = 0
        self.show_result = True
        self.show_exc = None
        self.focus_calls = 0

    def focus_card(self):
        self.focus_calls += 1
        return bool(self.visible)

    def show_copy(self, copy):
        self.show_calls += 1
        if self.show_exc is not None:
            raise self.show_exc
        if not self.show_result:
            return False
        self.copy = copy
        self.visible = True
        return True

    def hide(self):
        self.hide_calls += 1
        self.visible = False

    def destroy(self):
        self.destroyed = True
        self.visible = False

    def click_back(self):
        if callable(self.on_back):
            self.on_back()

    def click_trust(self):
        if callable(self.on_trust):
            self.on_trust()

    def click_break(self):
        if callable(self.on_break):
            self.on_break()


class _FakeStatusIcon(_FakeWidget):
    def __init__(self, icon_name=None):
        super().__init__()
        self.icon_name = icon_name
        self.icon_file = None
        self.tooltip_text = None
        self.visible = False

    def set_from_icon_name(self, icon_name):
        self.icon_name = icon_name

    def set_from_file(self, filename):
        self.icon_file = filename

    def set_tooltip_text(self, text):
        self.tooltip_text = text

    def set_visible(self, visible):
        self.visible = bool(visible)


def _buf_text(buf):
    return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)


class _HeadlessGuiMixin:
    """Provide per-test headless Gtk/GLib patches without touching sys.modules."""

    def _make_rules_path(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return os.path.join(td.name, "rules.json")

    def _enter_gtk_patches(self, spawn_threads=False):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)

        created_boxes = []
        created_frames = []
        created_progress_bars = []
        created_css_providers = []
        created_labels = []
        created_buttons = []
        created_toggle_buttons = []
        created_check_buttons = []
        created_menu_buttons = []
        created_popovers = []
        created_combo_boxes = []
        created_expanders = []
        created_dialogs = []
        created_accels = []
        created_menus = []
        created_status_icons = []
        created_images = []
        created_nudges = []

        def make_nudge(*args, **kwargs):
            nw = _FakeNudgeWindow(*args, **kwargs)
            created_nudges.append(nw)
            return nw

        def make_box(*args, **kwargs):
            box = _FakeBox(*args, **kwargs)
            created_boxes.append(box)
            return box

        def make_frame():
            frame = _FakeFrame()
            created_frames.append(frame)
            return frame

        def make_progress_bar():
            bar = _FakeProgressBar()
            created_progress_bars.append(bar)
            return bar

        def make_css_provider():
            prov = _FakeCssProvider()
            created_css_providers.append(prov)
            return prov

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

        def make_menu_button(label=""):
            btn = _FakeMenuButton(label, mnemonic=False)
            created_menu_buttons.append(btn)
            return btn

        def make_popover(relative_to=None):
            pop = _FakePopover(relative_to=relative_to)
            created_popovers.append(pop)
            return pop

        def make_combo_box():
            combo = _FakeComboBoxText()
            created_combo_boxes.append(combo)
            return combo

        def make_expander(label=""):
            exp = _FakeExpander(label, mnemonic=False)
            created_expanders.append(exp)
            return exp

        def make_mnemonic_expander(label=""):
            exp = _FakeExpander(label, mnemonic=True)
            created_expanders.append(exp)
            return exp

        def make_dialog(*args, **kwargs):
            dlg = _FakeDialog(*args, **kwargs)
            created_dialogs.append(dlg)
            return dlg

        def make_accel_group():
            ag = _FakeAccelGroup()
            created_accels.append(ag)
            return ag

        def make_menu():
            menu = _FakeMenu()
            created_menus.append(menu)
            return menu

        def make_status_icon(icon_name=None):
            icon = _FakeStatusIcon(icon_name=icon_name)
            created_status_icons.append(icon)
            return icon

        def make_image(icon_name=None, size=None):
            img = _FakeImage(icon_name=icon_name, size=size)
            created_images.append(img)
            return img

        # Resolve GI Button subclasses before patching Gtk.Button, because
        # PyGObject inspects the parent class when lazily loading a subclass.
        _ = (
            gui.Gtk.CheckButton,
            gui.Gtk.MenuButton,
            gui.Gtk.Popover,
            gui.Gtk.ToggleButton,
            gui.Gtk.Button,
            gui.Gtk.Expander,
            gui.Gtk.Dialog,
            gui.Gtk.Menu,
            gui.Gtk.MenuItem,
            gui.Gtk.StatusIcon,
        )

        class _DelegatingModule(types.SimpleNamespace):
            def __init__(self, real_mod, **attrs):
                super().__init__(**attrs)
                self._real_mod = real_mod

            def __getattr__(self, name):
                return getattr(self._real_mod, name)

        real_gtk = gui.Gtk
        real_glib = gui.GLib

        label_mock = mock.MagicMock(side_effect=make_label)
        label_mock.new_with_mnemonic.side_effect = make_mnemonic_label

        button_mock = mock.MagicMock(side_effect=make_button)
        button_mock.new_with_mnemonic.side_effect = make_mnemonic_button

        toggle_button_mock = mock.MagicMock(side_effect=make_toggle_button)
        toggle_button_mock.new_with_mnemonic.side_effect = (
            make_mnemonic_toggle_button
        )

        check_button_mock = mock.MagicMock(side_effect=make_check_button)
        check_button_mock.new_with_mnemonic.side_effect = (
            make_mnemonic_check_button
        )

        menu_button_mock = mock.MagicMock(side_effect=make_menu_button)
        menu_button_mock.new.side_effect = make_menu_button

        popover_mock = mock.MagicMock(side_effect=make_popover)
        popover_mock.new.side_effect = make_popover

        expander_mock = mock.MagicMock(side_effect=make_expander)
        expander_mock.new_with_mnemonic.side_effect = make_mnemonic_expander

        status_icon_mock = mock.MagicMock()
        status_icon_mock.new_from_icon_name.side_effect = make_status_icon
        status_icon_mock.position_menu = object()

        image_mock = mock.MagicMock(side_effect=make_image)
        image_mock.new_from_icon_name.side_effect = make_image

        real_require_version = gui.gi.require_version

        def fake_require_version(namespace, version):
            if namespace == "AyatanaAppIndicator3":
                return None
            return real_require_version(namespace, version)

        stack.enter_context(
            mock.patch.object(
                gui.gi, "require_version", side_effect=fake_require_version
            )
        )

        fake_indicator_cls = mock.MagicMock()
        fake_ayatana = types.SimpleNamespace(
            Indicator=fake_indicator_cls,
            IndicatorCategory=types.SimpleNamespace(APPLICATION_STATUS=0),
            IndicatorStatus=types.SimpleNamespace(ACTIVE=1, PASSIVE=0),
        )
        stack.enter_context(
            mock.patch.object(
                gui.gi.repository,
                "AyatanaAppIndicator3",
                fake_ayatana,
                create=True,
            )
        )

        mocks = {
            "Window": mock.MagicMock(),
            "Box": mock.MagicMock(side_effect=make_box),
            "Frame": mock.MagicMock(side_effect=make_frame),
            "ProgressBar": mock.MagicMock(side_effect=make_progress_bar),
            "CssProvider": mock.MagicMock(side_effect=make_css_provider),
            "StyleContext": mock.MagicMock(),
            "Label": label_mock,
            "Entry": mock.MagicMock(side_effect=_FakeEntry),
            "Button": button_mock,
            "ToggleButton": toggle_button_mock,
            "CheckButton": check_button_mock,
            "MenuButton": menu_button_mock,
            "Popover": popover_mock,
            "ComboBoxText": mock.MagicMock(side_effect=make_combo_box),
            "Expander": expander_mock,
            "Dialog": mock.MagicMock(side_effect=make_dialog),
            "TextView": mock.MagicMock(side_effect=_FakeTextView),
            "ScrolledWindow": mock.MagicMock(side_effect=_FakeScrolledWindow),
            "AccelGroup": mock.MagicMock(side_effect=make_accel_group),
            "Menu": mock.MagicMock(side_effect=make_menu),
            "MenuItem": mock.MagicMock(side_effect=_FakeMenuItem),
            "StatusIcon": status_icon_mock,
            "Image": image_mock,
            "Separator": mock.MagicMock(side_effect=_FakeSeparator),
            "AyatanaAppIndicator3": fake_ayatana,
            "accelerator_parse": mock.MagicMock(
                wraps=real_gtk.accelerator_parse
            ),
            "main_quit": mock.MagicMock(),
            "main_level": mock.MagicMock(return_value=1),
            "main": mock.MagicMock(),
            "timeout_add": mock.MagicMock(),
            "source_remove": mock.MagicMock(),
            "idle_add": mock.MagicMock(),
            "boxes": created_boxes,
            "frames": created_frames,
            "progress_bars": created_progress_bars,
            "css_providers": created_css_providers,
            "labels": created_labels,
            "buttons": created_buttons,
            "toggle_buttons": created_toggle_buttons,
            "check_buttons": created_check_buttons,
            "menu_buttons": created_menu_buttons,
            "popovers": created_popovers,
            "combo_boxes": created_combo_boxes,
            "expanders": created_expanders,
            "dialogs": created_dialogs,
            "accel_groups": created_accels,
            "menus": created_menus,
            "status_icons": created_status_icons,
            "images": created_images,
            "nudge_windows": created_nudges,
        }

        fake_gtk = _DelegatingModule(
            real_gtk,
            Window=mocks["Window"],
            Box=mocks["Box"],
            Frame=mocks["Frame"],
            ProgressBar=mocks["ProgressBar"],
            CssProvider=mocks["CssProvider"],
            StyleContext=mocks["StyleContext"],
            Label=mocks["Label"],
            Entry=mocks["Entry"],
            Button=mocks["Button"],
            ToggleButton=mocks["ToggleButton"],
            CheckButton=mocks["CheckButton"],
            MenuButton=mocks["MenuButton"],
            Popover=mocks["Popover"],
            ComboBoxText=mocks["ComboBoxText"],
            Expander=mocks["Expander"],
            Dialog=mocks["Dialog"],
            TextView=mocks["TextView"],
            ScrolledWindow=mocks["ScrolledWindow"],
            AccelGroup=mocks["AccelGroup"],
            Menu=mocks["Menu"],
            MenuItem=mocks["MenuItem"],
            StatusIcon=mocks["StatusIcon"],
            Image=mocks["Image"],
            Separator=mocks["Separator"],
            accelerator_parse=mocks["accelerator_parse"],
            main_quit=mocks["main_quit"],
            main_level=mocks["main_level"],
            main=mocks["main"],
        )
        fake_glib = _DelegatingModule(
            real_glib,
            timeout_add=mocks["timeout_add"],
            source_remove=mocks["source_remove"],
            idle_add=mocks["idle_add"],
        )
        stack.enter_context(mock.patch.object(gui, "Gtk", fake_gtk))
        stack.enter_context(mock.patch.object(gui, "GLib", fake_glib))
        stack.enter_context(
            mock.patch.object(gui, "NudgeWindow", side_effect=make_nudge)
        )
        # Default tests exercise the themed fallback; icon-specific tests patch
        # these helpers explicitly.
        stack.enter_context(
            mock.patch.object(gui, "_theme_has_icon", return_value=False)
        )
        stack.enter_context(
            mock.patch.object(gui.icons, "base_icon_path", return_value=None)
        )
        stack.enter_context(
            mock.patch.object(gui.icons, "state_icon_path", return_value=None)
        )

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
        loaded = dict(gui.settings_store.DEFAULTS)
        for argv in (["--task", ""], ["--task=---"]):
            with self.subTest(argv=argv):
                err = io.StringIO()
                with (
                    mock.patch.object(
                        gui.settings_store, "load_settings", return_value=loaded
                    ),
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
            gui.App("---", 1.0, rules_path=self._make_rules_path())
        mocks["Window"].assert_not_called()
        mocks["Thread"].assert_not_called()
        mocks["timeout_add"].assert_not_called()

    def test_app_sets_metadata_window_layout_and_initial_focus(self):
        mocks = self._enter_gtk_patches(spawn_threads=False)
        with (
            mock.patch.object(gui.GLib, "get_prgname", return_value="python3"),
            mock.patch.object(
                gui.GLib, "get_application_name", return_value="python3"
            ),
            mock.patch.object(gui.GLib, "set_prgname") as set_prg,
            mock.patch.object(gui.GLib, "set_application_name") as set_app,
        ):
            app = gui.App(
                "python terminal", 1.0, grace_sec=5.0, rules_path=self._make_rules_path()
            )

        set_prg.assert_called_once_with("focus-guard")
        set_app.assert_called_once_with("Focus Guard")
        win = mocks["Window"].return_value
        win.set_icon_name.assert_called_once_with("preferences-system-time")
        win.set_default_size.assert_called_once_with(620, -1)
        win.resize.assert_not_called()
        win.set_title.assert_called_with("focus-guard 0.5.1 — Ready")
        win.show_all.assert_called_once_with()
        self.assertEqual(app.task_entry.grab_focus_calls, 1)
        self.assertEqual(app.detector.grace_sec, 5.0)

        vbox = mocks["boxes"][0]
        self.assertEqual(vbox.border_width, 12)
        self.assertIn(
            mock.call(orientation=gui.Gtk.Orientation.VERTICAL, spacing=8),
            mocks["Box"].call_args_list,
        )

    def test_main_passes_sound_notify_and_grace_flags_to_app(self):
        lock_obj = object()
        loaded = dict(gui.settings_store.DEFAULTS)
        settings_path = gui.settings_store.DEFAULT_SETTINGS_FILE
        with mock.patch.object(
            gui.settings_store, "load_settings", return_value=loaded
        ):
            with (
                mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
                mock.patch.object(gui.state, "release_lock") as rel_lock,
                mock.patch.object(gui.Gtk, "init_check", return_value=(True, [])),
                mock.patch.object(gui, "App") as app_cls,
                mock.patch.object(gui.Gtk, "main") as gtk_main,
                mock.patch.object(gui, "_set_app_metadata"),
            ):
                rc = gui.main(
                    [
                        "--task",
                        "python",
                        "--interval",
                        "2",
                        "--grace",
                        "12",
                        "--sound",
                        "--no-notify",
                    ]
                )
            self.assertEqual(rc, 0)
            rel_lock.assert_called_once_with(lock_obj)
            app_cls.assert_called_once_with(
                "python",
                2.0,
                sound=True,
                notify_enabled=False,
                grace_sec=12.0,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=False,
            )
            gtk_main.assert_called_once_with()

            with (
                mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
                mock.patch.object(gui.state, "release_lock") as rel_lock2,
                mock.patch.object(gui.Gtk, "init_check", return_value=(True, [])),
                mock.patch.object(gui, "App") as app_cls,
                mock.patch.object(gui.Gtk, "main"),
                mock.patch.object(gui, "_set_app_metadata"),
            ):
                rc = gui.main(["--task", "python"])
            self.assertEqual(rc, 0)
            rel_lock2.assert_called_once_with(lock_obj)
            app_cls.assert_called_once_with(
                "python",
                1.0,
                sound=True,
                notify_enabled=True,
                grace_sec=30.0,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=False,
            )

            with (
                mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
                mock.patch.object(gui.state, "release_lock"),
                mock.patch.object(gui.Gtk, "init_check", return_value=(True, [])),
                mock.patch.object(gui, "App") as app_cls,
                mock.patch.object(gui.Gtk, "main"),
                mock.patch.object(gui, "_set_app_metadata"),
            ):
                rc = gui.main(["--task", "python", "--no-sound"])
            self.assertEqual(rc, 0)
            app_cls.assert_called_once_with(
                "python",
                1.0,
                sound=False,
                notify_enabled=True,
                grace_sec=30.0,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=False,
            )

    def test_main_uses_saved_settings_and_cli_overrides(self):
        lock_obj = object()
        loaded = dict(gui.settings_store.DEFAULTS)
        loaded.update(
            {
                "task": "writing docs",
                "grace_sec": 45.0,
                "sound": False,
                "notify": False,
                "break_minutes": 2,
            }
        )
        settings_path = gui.settings_store.DEFAULT_SETTINGS_FILE
        with mock.patch.object(
            gui.settings_store, "load_settings", return_value=loaded
        ):
            with (
                mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
                mock.patch.object(gui.state, "release_lock"),
                mock.patch.object(gui.Gtk, "init_check", return_value=(True, [])),
                mock.patch.object(gui, "App") as app_cls,
                mock.patch.object(gui.Gtk, "main"),
                mock.patch.object(gui, "_set_app_metadata"),
            ):
                rc = gui.main([])
            self.assertEqual(rc, 0)
            app_cls.assert_called_once_with(
                "writing docs",
                1.0,
                sound=False,
                notify_enabled=False,
                grace_sec=45.0,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=False,
            )

            with (
                mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
                mock.patch.object(gui.state, "release_lock"),
                mock.patch.object(gui.Gtk, "init_check", return_value=(True, [])),
                mock.patch.object(gui, "App") as app_cls,
                mock.patch.object(gui.Gtk, "main"),
                mock.patch.object(gui, "_set_app_metadata"),
            ):
                rc = gui.main(
                    [
                        "--task",
                        "python",
                        "--grace",
                        "12",
                        "--sound",
                        "--minimized",
                    ]
                )
            self.assertEqual(rc, 0)
            app_cls.assert_called_once_with(
                "python",
                1.0,
                sound=True,
                notify_enabled=False,
                grace_sec=12.0,
                settings=loaded,
                settings_path=settings_path,
                started_at=mock.ANY,
                start_minimized=True,
            )

    def test_main_on_wayland_prints_guidance_without_lock_or_gtk_init(self):
        err = io.StringIO()
        with (
            mock.patch.object(
                gui.wayland, "is_wayland_session", return_value=True
            ),
            mock.patch.object(gui.state, "acquire_lock") as acq_mock,
            mock.patch.object(gui.Gtk, "init_check") as init_mock,
            mock.patch.object(gui, "App") as app_cls,
            mock.patch.object(gui.Gtk, "main") as gtk_main,
            contextlib.redirect_stderr(err),
        ):
            rc = gui.main(["--task", "python"])
        self.assertEqual(rc, 1)
        self.assertIn(
            "focus-guard-gui: Focus Guard needs an X11/Xorg session.",
            err.getvalue(),
        )
        self.assertIn(
            "Log out and pick 'Xorg' on the login screen.", err.getvalue()
        )
        acq_mock.assert_not_called()
        init_mock.assert_not_called()
        app_cls.assert_not_called()
        gtk_main.assert_not_called()

    def test_main_rejects_invalid_interval_without_creating_app(self):
        for bad in ("0", "-1", "nan", "inf"):
            with self.subTest(interval=bad):
                err = io.StringIO()
                with (
                    mock.patch.object(gui, "App") as app_cls,
                    mock.patch.object(gui.Gtk, "main") as gtk_main,
                    contextlib.redirect_stderr(err),
                ):
                    rc = gui.main(["--task", "python", "--interval", bad])
                self.assertEqual(rc, 1)
                app_cls.assert_not_called()
                gtk_main.assert_not_called()
                self.assertIn("--interval", err.getvalue())

    def test_main_rejects_invalid_grace_before_lock_or_wayland(self):
        for bad in ("-1", "nan", "inf", "-inf"):
            with self.subTest(grace=bad):
                err = io.StringIO()
                with (
                    mock.patch.object(gui.wayland, "is_wayland_session") as wayland_mock,
                    mock.patch.object(gui.state, "acquire_lock") as lock_mock,
                    mock.patch.object(gui, "App") as app_cls,
                    contextlib.redirect_stderr(err),
                ):
                    rc = gui.main(["--task", "python", f"--grace={bad}"])
                self.assertEqual(rc, 1)
                self.assertIn("--grace must be a finite number >= 0", err.getvalue())
                wayland_mock.assert_not_called()
                lock_mock.assert_not_called()
                app_cls.assert_not_called()

    def test_main_returns_1_when_gtk_init_check_fails(self):
        lock_obj = object()
        err = io.StringIO()
        loaded = dict(gui.settings_store.DEFAULTS)
        with (
            mock.patch.object(
                gui.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui.state, "acquire_lock", return_value=lock_obj),
            mock.patch.object(gui.state, "release_lock") as rel_lock,
            mock.patch.object(gui.Gtk, "init_check", return_value=(False, [])),
            mock.patch.object(gui, "App") as app_cls,
            mock.patch.object(gui.Gtk, "main") as gtk_main,
            contextlib.redirect_stderr(err),
        ):
            rc = gui.main(["--task", "python"])
        self.assertEqual(rc, 1)
        rel_lock.assert_called_once_with(lock_obj)
        app_cls.assert_not_called()
        gtk_main.assert_not_called()
        self.assertIn("cannot open display", err.getvalue())

    def test_default_grace_sec_is_30(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        self.assertEqual(app.grace_sec, 30.0)
        self.assertEqual(app.detector.grace_sec, 30.0)
        self.assertEqual(app.grace_combo.get_active_text(), "30s")

    def test_invalid_grace_values_normalize_to_default(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        for bad in (float("nan"), float("inf"), float("-inf"), -5.0, "bad", None):
            with self.subTest(grace=bad):
                app = gui.App(
                    "python terminal",
                    1.0,
                    grace_sec=bad,
                    rules_path=self._make_rules_path(),
                )
                self.assertEqual(app.grace_sec, 30.0)
                self.assertEqual(app.detector.grace_sec, 30.0)
                self.assertEqual(app.grace_combo.get_active_text(), "30s")


class TestAccessibilityAndKeybindings(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App(
            "python terminal", 1.0, rules_path=self._make_rules_path()
        )

    def test_mnemonics_atk_metadata_hero_card_and_expander(self):
        mnemonic_labels = {
            lbl.label: lbl for lbl in self.mocks["labels"] if lbl.mnemonic
        }
        self.assertIn("_What are you working on?", mnemonic_labels)
        self.assertIs(
            mnemonic_labels["_What are you working on?"].mnemonic_widget,
            self.app.task_entry,
        )
        self.assertIn("Alert _delay:", mnemonic_labels)
        self.assertIs(
            mnemonic_labels["Alert _delay:"].mnemonic_widget,
            self.app.grace_combo,
        )
        self.assertEqual(
            self.app.grace_combo.get_accessible().name, "Alert delay"
        )

        self.assertEqual(
            self.app.task_entry.placeholder_text,
            "e.g. antigravity terminal, python coding",
        )
        self.assertTrue(self.app.task_entry.tooltip_text)
        self.assertEqual(
            self.app.task_entry.get_accessible().name, "Current goal"
        )
        self.assertTrue(self.app.task_entry.get_accessible().description)

        # Hero card labels
        self.assertEqual(self.app.hero_state.label, "READY")
        self.assertEqual(self.app.hero_state.xalign, 0.0)
        self.assertTrue(self.app.hero_state.selectable)
        self.assertFalse(self.app.hero_state.can_focus)
        self.assertEqual(
            self.app.hero_state.get_accessible().name, "Current focus status"
        )
        self.assertEqual(self.app.hero_icon.icon_name, "media-playback-pause")

        self.assertTrue(self.app.why_label.label.startswith("Why: "))
        self.assertEqual(self.app.why_label.xalign, 0.0)
        self.assertTrue(self.app.why_label.line_wrap)
        self.assertTrue(self.app.why_label.selectable)
        self.assertFalse(self.app.why_label.can_focus)
        self.assertEqual(
            self.app.why_label.get_accessible().name, "Focus explanation"
        )

        self.assertEqual(self.app.window_label.label, "Window: -")
        self.assertEqual(self.app.window_label.xalign, 0.0)
        self.assertEqual(
            self.app.window_label.ellipsize, gui.Pango.EllipsizeMode.END
        )
        self.assertTrue(self.app.window_label.selectable)
        self.assertFalse(self.app.window_label.can_focus)
        self.assertEqual(
            self.app.window_label.get_accessible().name, "Active window"
        )

        # Expander wraps scw and starts collapsed
        self.assertEqual(len(self.mocks["expanders"]), 1)
        exp = self.mocks["expanders"][0]
        self.assertIs(exp, self.app.expander)
        self.assertEqual(exp.label, "Recent _activity")
        self.assertTrue(exp.mnemonic)
        self.assertFalse(exp.get_expanded())
        self.assertIn(self.app.scw, exp.child.children)
        self.assertEqual(exp.get_accessible().name, "Recent activity")

        self.assertFalse(self.app.text.editable)
        self.assertFalse(self.app.text.accepts_tab)
        self.assertEqual(self.app.text.wrap_mode, gui.Gtk.WrapMode.WORD_CHAR)
        self.assertTrue(self.app.text.monospace)
        self.assertEqual(
            self.app.text.get_accessible().name, "Recent activity log"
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
        self.assertFalse(self.app.feedback.can_focus)
        self.assertEqual(self.app.feedback.get_accessible().name, "Task feedback")

    def test_all_10_mnemonics_unique_and_alert_banner_metadata(self):
        mnemonic_texts = (
            [lbl.label for lbl in self.mocks["labels"] if lbl.mnemonic]
            + [btn.label for btn in self.mocks["buttons"] if btn.mnemonic]
            + [btn.label for btn in self.mocks["toggle_buttons"] if btn.mnemonic]
            + [btn.label for btn in self.mocks["check_buttons"] if btn.mnemonic]
            + [btn.label for btn in self.mocks["menu_buttons"] if btn.mnemonic]
            + [exp.label for exp in self.mocks["expanders"] if exp.mnemonic]
        )
        chars = []
        for txt in mnemonic_texts:
            idx = txt.index("_")
            chars.append(txt[idx + 1].lower())
        self.assertEqual(len(chars), 20)
        self.assertEqual(
            set(chars),
            {
                "w",
                "g",
                "t",
                "f",
                "m",
                "y",
                "p",
                "b",
                "n",
                "o",
                "s",
                "c",
                "a",
                "d",
                "u",
                "h",
                "q",
                "e",
                "k",
            },
        )
        self.assertEqual(self.app.snooze_btn.label, "_Break 5m")
        self.assertEqual(
            self.app.snooze_btn.tooltip_text,
            "Pause monitoring for 5 minutes with automatic resume (Ctrl+B)",
        )
        self.assertEqual(
            self.app.snooze_btn.get_accessible().description,
            "Start or end a 5-minute auto-resuming break",
        )

        # Alert banner starts hidden with no_show_all and ATK name.
        self.assertEqual(self.app.alert_banner.label, "")

    def test_settings_popover_contains_controls_and_default_goal_shows_tip(self):
        pop = self.app.settings_btn.get_popover()
        self.assertIsNotNone(pop)
        self.assertEqual(self.app.settings_btn.label, "_Settings")
        self.assertTrue(self.app.settings_btn.use_underline)
        pop_box = pop.child
        self.assertIn(self.app.alerts_heading, pop_box.children)
        self.assertIn(self.app.notify_chk, pop_box.children)
        self.assertIn(self.app.nudge_chk, pop_box.children)
        self.assertIn(self.app.sound_chk, pop_box.children)
        delay_rows = [
            row
            for row in pop_box.children
            if hasattr(row, "children")
            and self.app.grace_combo in row.children
        ]
        self.assertEqual(len(delay_rows), 1)
        self.assertIn(self.app.startup_heading, pop_box.children)
        self.assertIn(self.app.autostart_label, pop_box.children)
        self.assertIn(self.app.tips_heading, pop_box.children)
        self.assertIn(self.app.show_hint_btn, pop_box.children)
        self.assertIn(self.app.show_tutorial_btn, pop_box.children)
        self.assertIn(self.app.help_hint_label, pop_box.children)
        self.assertEqual(self.app.alerts_heading.label, "Alerts")
        self.assertEqual(self.app.startup_heading.label, "Startup")
        self.assertEqual(self.app.tips_heading.label, "Tips & Help")
        self.assertTrue(
            self.app.autostart_label.label.startswith("Autostart:")
        )
        self.assertEqual(self.app.feedback.label, "")

        default_app = gui.App(
            "focus guard python terminal",
            1.0,
            rules_path=self._make_rules_path(),
        )
        self.assertEqual(
            default_app.feedback.label,
            "Tip: Enter what you're working on above or pick a Quick start preset.",
        )
        self.assertEqual(self.app.alert_banner.xalign, 0.0)
        self.assertTrue(self.app.alert_banner.line_wrap)
        self.assertTrue(self.app.alert_banner.selectable)
        self.assertFalse(self.app.alert_banner.can_focus)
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
        self.app._on_task_entry_changed()
        non_escape = types.SimpleNamespace(keyval=gui.Gdk.KEY_a)
        self.assertFalse(handler(self.app.task_entry, non_escape))
        self.assertEqual(self.app.task_entry.get_text(), "unsaved edits")

        escape = types.SimpleNamespace(keyval=gui.Gdk.KEY_Escape)
        self.assertTrue(handler(self.app.task_entry, escape))
        self.assertEqual(self.app.task_entry.get_text(), "python terminal")
        self.assertEqual(self.app.feedback.label, "Edits reverted")

        # Clean entry: Escape is not consumed so it can fall through to hide.
        self.assertFalse(handler(self.app.task_entry, escape))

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
        self.assertEqual(cb_q, self.app._request_quit)

        self.assertIn((key_l, mods_l), by_key)
        flags_l, cb_l = by_key[(key_l, mods_l)]
        self.assertEqual(flags_l, gui.Gtk.AccelFlags.VISIBLE)
        before_focus = self.app.task_entry.grab_focus_calls
        self.assertTrue(cb_l(accel, self.app.win, key_l, mods_l))
        self.assertEqual(self.app.task_entry.grab_focus_calls, before_focus + 1)
        self.assertEqual(
            self.app.task_entry.selection,
            (0, len(self.app.task_entry.get_text())),
        )


class TestTaskApplication(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App(
            "python terminal", 1.0, rules_path=self._make_rules_path()
        )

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
                self.assertIn(
                    "Please enter what you're working on",
                    self.app.feedback.label,
                )

    def test_apply_task_unchanged_reports_to_feedback_without_resetting(self):
        orig_gen = self.app._generation
        self.app.items.append("keep me")
        self.app.task_entry.set_text("  python terminal  ")
        self.app._apply_task(None)

        self.assertEqual(self.app._generation, orig_gen)
        self.assertEqual(list(self.app.items), ["keep me"])
        self.assertEqual(
            self.app.feedback.label,
            "Goal unchanged: python terminal",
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
        self.assertEqual(list(self.app.items), ["stale sample"])
        self.assertIn("stale sample", _buf_text(self.app.text.get_buffer()))
        self.assertEqual(self.app.feedback.label, "Goal set — matching: python3")
        self.assertEqual(self.app.hero_state.label, "ON TASK")

    def test_feedback_preserved_across_on_sample_ticks(self):
        self.app.task_entry.set_text("---")
        self.app._apply_task(None)
        self.assertIn("Please enter what you're working on", self.app.feedback.label)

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
        self.assertIn("Please enter what you're working on", self.app.feedback.label)
        self.assertEqual(self.app.hero_state.label, "ON TASK")
        self.assertTrue(self.app.why_label.label.startswith("Why: "))
        self.assertEqual(
            self.app.window_label.label, "Window: python terminal (bash)"
        )

    def test_starter_preset_buttons_apply_goal_and_reset_detector(self):
        coding_btn = next(
            b for b in self.mocks["buttons"] if b.label == "Coding"
        )
        orig_gen = self.app._generation
        orig_detector = self.app.detector
        clicked_cbs = [cb for sig, cb in coding_btn.connected if sig == "clicked"]
        clicked_cbs[0](coding_btn)

        self.assertEqual(self.app.task_entry.get_text(), "python code terminal")
        self.assertEqual(self.app.task_keywords, "python code terminal")
        self.assertEqual(self.app._generation, orig_gen + 1)
        self.assertIsNot(self.app.detector, orig_detector)
        self.assertEqual(
            self.app.feedback.label,
            "Goal set — matching: code, python, terminal",
        )

    def test_preset_buttons_highlight_the_current_goal(self):
        for label in ("Coding", "Writing", "Studying", "Terminal"):
            btn = self.app.preset_buttons[label]
            self.assertNotIn("fg-preset-active", btn.get_style_context().classes)
            self.assertEqual(btn.get_accessible().name, f"Preset: {label}")

        self.app._apply_preset("python code terminal")
        coding = self.app.preset_buttons["Coding"]
        writing = self.app.preset_buttons["Writing"]
        self.assertIn("fg-preset-active", coding.get_style_context().classes)
        self.assertNotIn("fg-preset-active", writing.get_style_context().classes)
        self.assertEqual(
            coding.tooltip_text, "Current goal preset: python code terminal"
        )
        self.assertIn("Current goal preset", coding.get_accessible().description)

        self.app._apply_preset("writing docs notes")
        self.assertNotIn("fg-preset-active", coding.get_style_context().classes)
        self.assertIn("fg-preset-active", writing.get_style_context().classes)

        self.app.task_entry.set_text("rust cargo")
        self.app._apply_task(None)
        for label in ("Coding", "Writing", "Studying", "Terminal"):
            btn = self.app.preset_buttons[label]
            self.assertNotIn("fg-preset-active", btn.get_style_context().classes)
            self.assertTrue(btn.tooltip_text.startswith("Set goal to: "))

    def test_initial_preset_goal_is_marked_active_on_launch(self):
        mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App(
            "python code terminal", 1.0, rules_path=self._make_rules_path()
        )
        self.assertIn(
            "fg-preset-active",
            app.preset_buttons["Coding"].get_style_context().classes,
        )

    def test_snoozed_and_preset_css_use_accessible_palette_colors(self):
        self.assertIn(b"#0969da", gui._CSS)
        self.assertIn(b"color: #ffffff", gui._CSS)
        self.assertIn(b"@theme_selected_bg_color", gui._CSS)
        self.assertIn(b".fg-preset-active", gui._CSS)

    def test_update_app_buttons_contextual_labels(self):
        self.app._last_sample = {
            "win_id": "0x2",
            "title": "Mozilla Firefox",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": None,
            "url": None,
            "idle_ms": 0,
        }
        self.app._update_app_buttons()
        self.assertEqual(self.app.trust_btn.label, '_Trust "firefox"')
        self.assertEqual(self.app.flag_btn.label, '_Flag "firefox"')
        self.assertTrue(self.app.trust_btn.sensitive)
        self.assertTrue(self.app.flag_btn.sensitive)

        self.app._last_sample = None
        self.app._update_app_buttons()
        self.assertEqual(self.app.trust_btn.label, "_Trust this app")
        self.assertEqual(self.app.flag_btn.label, "_Flag as distraction")
        self.assertFalse(self.app.trust_btn.sensitive)
        self.assertFalse(self.app.flag_btn.sensitive)

    def test_natural_language_goal_antigravity_terminal_stays_on_task_in_xfce4_terminal(self):
        app = gui.App(
            "be in the antigravity terminal",
            1.0,
            rules_path=self._make_rules_path(),
        )
        sample = {
            "win_id": "0x2",
            "title": "omar@dev: ~/programming/focus-guard",
            "cls": "xfce4-terminal",
            "proc": "xfce4-terminal",
            "cwd": "/home/omar/programming/focus-guard",
            "url": None,
            "idle_ms": 100,
        }
        app._on_sample(app._generation, sample)
        self.assertEqual(app.hero_state.label, "ON TASK")
        self.assertIn("terminal", app.why_label.label)
        self.assertEqual(
            app.window_label.label,
            "Window: omar@dev: ~/programming/focus-guard (xfce4-terminal)",
        )
        self.assertFalse(app.alert_banner.visible)


class TestTrustPrecedence(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App("python coding", 1.0, rules_path=self._make_rules_path())

    def _sample(self, **overrides):
        sample = {
            "win_id": "0x42",
            "title": "Cat Videos - YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com/watch?v=1",
            "idle_ms": 100,
        }
        sample.update(overrides)
        return sample

    def test_builtin_keyword_block_disables_trust_and_handler_refuses(self):
        sample = self._sample()
        self.app._on_sample(self.app._generation, sample)

        self.assertFalse(self.app.trust_btn.sensitive)
        self.assertIn("(blocked)", self.app.trust_btn.label)
        self.assertIn("youtube", self.app.trust_btn.tooltip_text)
        self.assertIn(
            "keyword", self.app.trust_btn.get_accessible().description
        )
        self.assertEqual(self.app.rules.list_rules()["trusted_apps"], [])

        # Even a direct/stale callback cannot add the misleading app rule.
        self.app._on_trust_app()
        self.app._on_trust_app("firefox")
        self.assertEqual(self.app.rules.list_rules()["trusted_apps"], [])
        self.assertIn("Blocked by keyword 'youtube'", self.app.feedback.label)

        # Trusting the keyword removes the blocker and re-enables app trust.
        self.app.rules.trust_keyword("youtube")
        self.app._reevaluate_last_sample(reset_to_on_task=True)
        self.assertTrue(self.app.trust_btn.sensitive)
        self.assertNotIn("(blocked)", self.app.trust_btn.label)

    def test_trust_keyword_button_grants_keyword_and_undo_restores(self):
        sample = self._sample()
        self.app._on_sample(self.app._generation, sample)
        self.assertTrue(self.app.trust_keyword_btn.visible)
        self.assertEqual(
            self.app.trust_keyword_btn.label, 'Trust _keyword "youtube"'
        )
        self.assertEqual(
            self.app.trust_keyword_btn.get_accessible().name,
            "Trust keyword youtube",
        )
        self.assertIn("Trust keyword", self.app.trust_btn.tooltip_text)

        self.app._on_trust_keyword()
        rules = self.app.rules.list_rules()
        self.assertIn("youtube", rules["trusted_keywords"])
        self.assertEqual(rules["flagged_keywords"], [])
        self.assertEqual(self.app.feedback.label, "Trusted keyword 'youtube'")
        self.assertFalse(self.app.trust_keyword_btn.visible)
        self.assertTrue(self.app.trust_btn.sensitive)
        self.assertEqual(self.app.hero_state.label, "ON TASK")
        self.assertIsNotNone(self.app._rule_undo)
        self.assertTrue(self.app.undo_btn.visible)

        self.assertTrue(self.app._on_undo_rule())
        self.assertEqual(
            self.app.rules.list_rules()["trusted_keywords"], []
        )
        self.assertEqual(self.app.feedback.label, "Undone: Trust keyword 'youtube'")

    def test_trust_keyword_replaces_flagged_keyword_and_hides_without_blocker(self):
        self.assertFalse(self.app.trust_keyword_btn.visible)
        self.app._on_trust_keyword()
        self.assertEqual(self.app.feedback.label, "No blocking keyword to trust")
        self.assertFalse(self.app.trust_keyword_btn.visible)

        self.app.rules.flag_keyword("forum")
        sample = self._sample(
            title="Off Topic Forum",
            url=None,
            proc="firefox",
            cls="firefox",
        )
        self.app._on_sample(self.app._generation, sample)
        self.assertTrue(self.app.trust_keyword_btn.visible)
        self.assertEqual(
            self.app.trust_keyword_btn.label, 'Trust _keyword "forum"'
        )
        self.app._on_trust_keyword()
        rules = self.app.rules.list_rules()
        self.assertEqual(rules["flagged_keywords"], [])
        self.assertIn("forum", rules["trusted_keywords"])

    def test_flagged_keyword_block_disables_trust(self):
        self.app.rules.flag_keyword("forum")
        sample = self._sample(
            title="Off Topic Forum",
            url=None,
            proc="firefox",
            cls="firefox",
        )
        self.app._on_sample(self.app._generation, sample)
        self.assertFalse(self.app.trust_btn.sensitive)
        self.assertIn("(blocked)", self.app.trust_btn.label)
        self.assertIn("forum", self.app.trust_btn.tooltip_text)

        self.app._on_trust_app()
        rules = self.app.rules.list_rules()
        self.assertEqual(rules["trusted_apps"], [])
        self.assertEqual(rules["flagged_keywords"], ["forum"])

    def test_flagged_app_remains_trustable(self):
        self.app.rules.flag_app("firefox")
        sample = self._sample(title="Mozilla Firefox", url=None)
        self.app._on_sample(self.app._generation, sample)
        self.assertTrue(self.app.trust_btn.sensitive)
        self.assertNotIn("(blocked)", self.app.trust_btn.label)

        self.app._on_trust_app()
        rules = self.app.rules.list_rules()
        self.assertIn("firefox", rules["trusted_apps"])
        self.assertEqual(rules["flagged_apps"], [])

    def test_trust_undo_restores_rules_and_hides_button(self):
        sample = self._sample(
            title="Mozilla Firefox", cls="firefox", proc="firefox", url=None
        )
        self.app._on_sample(self.app._generation, sample)
        self.assertFalse(self.app.undo_btn.visible)
        self.assertIsNone(self.app._rule_undo)

        self.app._on_trust_app()
        self.assertEqual(
            self.app.rules.list_rules()["trusted_apps"], ["firefox"]
        )
        self.assertTrue(self.app.undo_btn.visible)
        self.assertIn("Undo: Trust 'firefox'", self.app.undo_btn.tooltip_text)
        self.assertIn(
            "Trust 'firefox'", self.app.undo_btn.get_accessible().description
        )

        self.assertTrue(self.app._on_undo_rule())
        self.assertEqual(self.app.rules.list_rules()["trusted_apps"], [])
        self.assertFalse(self.app.undo_btn.visible)
        self.assertIsNone(self.app._rule_undo)
        self.assertEqual(self.app.feedback.label, "Undone: Trust 'firefox'")
        self.assertEqual(
            RuleStore(self.app.rules.path).list_rules()["trusted_apps"], []
        )

        # Second undo with nothing pending is a harmless no-op.
        self.assertFalse(self.app._on_undo_rule())
        self.assertEqual(self.app.feedback.label, "Nothing to undo")

    def test_flag_undo_restores_opposite_rule(self):
        self.app.rules.trust_app("firefox")
        sample = self._sample(
            title="Mozilla Firefox", cls="firefox", proc="firefox", url=None
        )
        self.app._on_sample(self.app._generation, sample)
        self.app._on_flag_app()
        rules = self.app.rules.list_rules()
        self.assertEqual(rules["trusted_apps"], [])
        self.assertEqual(rules["flagged_apps"], ["firefox"])
        self.assertTrue(self.app.undo_btn.visible)

        self.assertTrue(self.app._accel_undo_rule())
        restored = self.app.rules.list_rules()
        self.assertEqual(restored["trusted_apps"], ["firefox"])
        self.assertEqual(restored["flagged_apps"], [])
        self.assertEqual(self.app.feedback.label, "Undone: Flag 'firefox'")

    def test_undo_save_failure_keeps_undo_available(self):
        sample = self._sample(
            title="Mozilla Firefox", cls="firefox", proc="firefox", url=None
        )
        self.app._on_sample(self.app._generation, sample)
        self.app._on_trust_app()
        self.assertIsNotNone(self.app._rule_undo)
        with mock.patch.object(
            self.app.rules,
            "restore",
            side_effect=OSError("disk full"),
        ):
            self.assertFalse(self.app._on_undo_rule())
        self.assertIsNotNone(self.app._rule_undo)
        self.assertTrue(self.app.undo_btn.visible)
        self.assertIn("Couldn't save rules", self.app.feedback.label)

    def test_manage_rules_changes_clear_pending_undo(self):
        sample = self._sample(
            title="Mozilla Firefox", cls="firefox", proc="firefox", url=None
        )
        self.app._on_sample(self.app._generation, sample)
        self.app._on_trust_app()
        self.assertIsNotNone(self.app._rule_undo)
        self.app.rules.remove_rule("trusted_apps", "firefox")
        self.app._clear_rule_undo()
        self.assertIsNone(self.app._rule_undo)
        self.assertFalse(self.app.undo_btn.visible)

    def test_nudge_copy_is_disabled_for_keyword_block(self):
        sample = self._sample()
        res = {
            "on_task": False,
            "score": 0.0,
            "reason": "Distraction detected: youtube",
            "matched_by": "builtin_distraction",
            "blocked_kind": "builtin_distraction",
            "blocked_value": "youtube",
        }
        copy = self.app._build_nudge_copy(sample, res, 8.0, 1)
        self.assertFalse(copy.trust_enabled)
        self.assertIn("youtube", copy.trust_hint)


class TestSamplingAndAlerts(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()
        self.app = gui.App(
            "python terminal", 1.0, grace_sec=8.0, rules_path=self.rules_path
        )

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
        orig_hero = self.app.hero_state.label

        rc = self.app._on_sample(1, sample)

        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(self.app.hero_state.label, orig_hero)

    def test_on_sample_skips_when_no_active_window_or_idle_and_deduplicates_labels(self):
        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        self.app.grace_bar.show()
        self.app._collecting = True
        rc = self.app._on_sample(self.app._generation, {"win_id": None, "idle_ms": 0})
        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(self.app.hero_state.label, "NO ACTIVE WINDOW")
        self.assertEqual(self.app.why_label.label, "Why: No active window detected")
        self.assertEqual(self.app.window_label.label, "Window: (none)")
        self.app.win.set_title.assert_called_with(
            "focus-guard 0.5.1 — No active window"
        )
        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(self.app.alert_banner.label, "")
        self.assertFalse(self.app.grace_bar.visible)
        calls_after_first_wait = len(self.app.hero_state.set_label_calls)

        # Second consecutive no-active-window tick does not re-call set_label.
        self.app._collecting = True
        self.app._on_sample(self.app._generation, {"win_id": None, "idle_ms": 0})
        self.assertEqual(
            len(self.app.hero_state.set_label_calls), calls_after_first_wait
        )

        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        self.app.grace_bar.show()
        self.app._collecting = True
        rc = self.app._on_sample(
            self.app._generation,
            {"win_id": "0x10", "title": "anything", "idle_ms": 35000},
        )
        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 0)
        self.assertEqual(self.app.hero_state.label, "IDLE — PAUSED")
        self.assertEqual(
            self.app.why_label.label, "Why: No user input for over 30s"
        )
        self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Idle")
        self.assertFalse(self.app.alert_banner.visible)
        self.assertEqual(self.app.alert_banner.label, "")
        self.assertFalse(self.app.grace_bar.visible)
        calls_after_first_idle = len(self.app.hero_state.set_label_calls)

        # Second consecutive idle tick does not re-call set_label.
        self.app._collecting = True
        self.app._on_sample(
            self.app._generation,
            {"win_id": "0x10", "title": "anything", "idle_ms": 40000},
        )
        self.assertEqual(
            len(self.app.hero_state.set_label_calls), calls_after_first_idle
        )

    def test_on_sample_updates_detector_and_enqueues_alert_after_grace(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        # First tick at t=1000.0, then t=1008.0 (>= grace_sec=8.0) -> strayed
        timestamps = iter([1000.0, 1004.0, 1008.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        self.app.sound = True

        out = io.StringIO()
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(out),
        ):
            for _ in range(3):
                self.app._collecting = True
                self.assertFalse(self.app._on_sample(self.app._generation, off_task))

        self.assertFalse(self.app._collecting)
        self.assertEqual(len(self.app.items), 2)
        self.assertEqual(self.app.hero_state.label, "DISTRACTED")
        self.assertEqual(
            self.app.why_label.label, "Why: Distraction detected: youtube"
        )
        self.assertEqual(
            self.app.window_label.label, "Window: Cat Videos (firefox)"
        )
        self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Distracted")
        self.assertIn("state: strayed", out.getvalue())

        # Activity log contains plain-English entries for transitions only
        log_text = _buf_text(self.app.text.get_buffer())
        self.assertIn("OFF TASK — firefox: Distraction detected: youtube", log_text)
        self.assertIn("DISTRACTED — firefox: Distraction detected: youtube", log_text)

        # The nudge card shows the drift copy; sound-only queue entry remains.
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        self.assertEqual(nudge.copy.header, "Off task for 8s")
        self.assertEqual(nudge.copy.goal, "Goal: python terminal")
        self.assertEqual(nudge.copy.app_label, "youtube.com in firefox")
        self.assertEqual(nudge.copy.why, "Distraction detected: youtube")
        self.assertEqual(nudge.copy.window_title, "Cat Videos")
        self.assertEqual(nudge.copy.back_label, "Back to task")
        self.assertEqual(nudge.copy.break_label, "Take a 5m break")
        self.assertEqual(
            nudge.copy.toast_title, "Focus Guard — You've drifted"
        )
        self.assertEqual(
            nudge.copy.toast_body,
            "youtube.com in firefox · off for 8s · Distraction detected: youtube",
        )
        self.assertEqual(self.app._alert_q.qsize(), 1)
        (
            toast_title,
            msg,
            notify_flag,
            sound_flag,
            urgency,
            alert_app,
            snooze_label,
        ) = self.app._alert_q.get_nowait()
        self.assertEqual(toast_title, "Focus Guard — You've drifted")
        self.assertIn("youtube.com in firefox", msg)
        self.assertIn("Distraction detected: youtube", msg)
        self.assertFalse(notify_flag)
        self.assertTrue(sound_flag)
        self.assertEqual(urgency, "normal")
        self.assertEqual(alert_app, "firefox")
        self.assertEqual(snooze_label, "Snooze 5m")

    def test_wall_clock_jump_does_not_disrupt_grace_or_session_timing(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        mono_ts = iter([100.0, 104.0, 106.0, 108.0])
        wall_jumps = [5000.0, 1000.0, 999999.0, 500.0]
        wall_val = {"v": wall_jumps[0]}
        fake_time = types.SimpleNamespace(
            time=lambda: wall_val["v"],
            monotonic=lambda: next(mono_ts),
            strftime=time.strftime,
        )

        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            wall_val["v"] = wall_jumps[0]
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_state.label, "OFF TASK")
            self.assertAlmostEqual(self.app._off_sec, 0.0)

            wall_val["v"] = wall_jumps[1]
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_state.label, "OFF TASK")
            self.assertAlmostEqual(self.app._off_sec, 4.0)
            self.assertFalse(self.app.alert_banner.visible)

            wall_val["v"] = wall_jumps[2]
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_state.label, "OFF TASK")
            self.assertAlmostEqual(self.app._off_sec, 6.0)
            self.assertFalse(self.app.alert_banner.visible)

            wall_val["v"] = wall_jumps[3]
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_state.label, "DISTRACTED")
            self.assertAlmostEqual(self.app._off_sec, 8.0)
            self.assertEqual(self.app._alert_count, 1)
            self.assertTrue(self.app.alert_banner.visible)

    def test_trust_and_flag_buttons_reevaluate_immediately_and_persist(self):
        sample = {
            "win_id": "0x20",
            "title": "Weather Forecast",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://example.com",
            "idle_ms": 100,
        }
        timestamps = iter([2000.0, 2008.0, 2009.0, 2010.0, 2018.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            # Drive into DISTRACTED
            self.app._on_sample(self.app._generation, sample)
            self.app._on_sample(self.app._generation, sample)
            self.assertEqual(self.app.hero_state.label, "DISTRACTED")
            self.assertTrue(self.app.alert_banner.visible)

            # Click "Trust this app" -> immediately ON TASK
            self.app._on_trust_app()
            self.assertEqual(self.app.hero_state.label, "ON TASK")
            self.assertEqual(self.app.why_label.label, "Why: Trusted app: firefox")
            self.assertEqual(self.app.feedback.label, "Trusted app 'firefox'")
            self.assertFalse(self.app.alert_banner.visible)

            # Verify persisted on disk
            reloaded = RuleStore(path=self.rules_path)
            self.assertIn("firefox", reloaded.list_rules()["trusted_apps"])

            # Click "Flag as distraction" -> removes from trusted, adds to flagged, re-evaluates
            self.app._on_flag_app()
            self.assertEqual(self.app.why_label.label, "Why: Flagged app: firefox")
            self.assertEqual(
                self.app.feedback.label, "Flagged app 'firefox' as distraction"
            )
            reloaded2 = RuleStore(path=self.rules_path)
            self.assertNotIn("firefox", reloaded2.list_rules()["trusted_apps"])
            self.assertIn("firefox", reloaded2.list_rules()["flagged_apps"])

            # After grace period, transitions to DISTRACTED with Flagged app reason
            self.app._on_sample(self.app._generation, sample)
            self.assertEqual(self.app.hero_state.label, "DISTRACTED")
            self.assertEqual(self.app.why_label.label, "Why: Flagged app: firefox")

    def test_manage_rules_dialog_lists_and_removes_rules(self):
        self.app.rules.trust_app("gimp")
        self.app._last_sample = {
            "win_id": "0x30",
            "title": "GNU Image Manipulation Program",
            "cls": "gimp",
            "proc": "gimp",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        self.app._on_manage_rules()

        self.assertEqual(len(self.mocks["dialogs"]), 1)
        dlg = self.mocks["dialogs"][0]
        self.assertTrue(dlg.shown)
        self.assertTrue(dlg.ran)
        self.assertTrue(dlg.destroyed)

        scw = dlg.get_content_area().children[0]
        self.assertIsInstance(scw, _FakeScrolledWindow)
        self.assertEqual(scw.hscrollbar_policy, gui.Gtk.PolicyType.NEVER)
        self.assertEqual(scw.vscrollbar_policy, gui.Gtk.PolicyType.AUTOMATIC)
        rules_box = scw.child
        self.assertEqual(len(rules_box.children), 1)
        row = rules_box.children[0]
        row_label, rm_btn = row.children
        self.assertEqual(row_label.label, "Trusted app: gimp")
        self.assertEqual(rm_btn.get_accessible().name, "Remove trusted app: gimp")

        # Simulate clicking Remove
        rm_cbs = [cb for sig, cb in rm_btn.connected if sig == "clicked"]
        self.assertEqual(len(rm_cbs), 1)
        rm_cbs[0](rm_btn)

        self.assertEqual(self.app.rules.list_rules()["trusted_apps"], [])
        self.assertEqual(self.app.feedback.label, "Removed rule: gimp")

    def test_show_summary_dialog_reads_log_and_formats_reports(self):
        summary_btn = [
            b for b in self.mocks["buttons"] if b.label == "Focus summar_y…"
        ][0]
        self.assertTrue(summary_btn.mnemonic)
        self.assertEqual(
            summary_btn.tooltip_text,
            "View today's and 7-day focus summary",
        )
        self.assertEqual(
            summary_btn.get_accessible().description,
            "Open dialog showing focus summary from activity logs",
        )
        clicked_cbs = [
            cb for sig, cb in summary_btn.connected if sig == "clicked"
        ]
        self.assertEqual(len(clicked_cbs), 1)

        now = time.time()
        records = [
            {
                "ts": now - 60.0,
                "on_task": True,
                "proc": "vim",
                "title": "editor",
                "alert": False,
            },
            {
                "ts": now - 3 * 86400.0,
                "on_task": False,
                "proc": "firefox",
                "title": "Cat Videos",
                "alert": True,
            },
        ]
        with open(self.app.monitor._log_file, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")

        with (
            mock.patch.object(
                gui.summary,
                "read_log_records",
                wraps=gui.summary.read_log_records,
            ) as read_spy,
            mock.patch.object(
                gui.summary,
                "summarize",
                wraps=gui.summary.summarize,
            ) as sum_spy,
            mock.patch.object(
                gui.summary,
                "summary_rows",
                wraps=gui.summary.summary_rows,
            ) as fmt_spy,
        ):
            clicked_cbs[0](summary_btn)

        read_spy.assert_called_once_with(log_file=self.app.monitor._log_file)
        self.assertEqual(sum_spy.call_count, 2)
        self.assertEqual(sum_spy.call_args_list[0].kwargs["days"], 1)
        self.assertEqual(sum_spy.call_args_list[1].kwargs["days"], 7)
        self.assertEqual(fmt_spy.call_count, 2)

        self.assertEqual(len(self.mocks["dialogs"]), 1)
        dlg = self.mocks["dialogs"][0]
        self.assertEqual(dlg.title, "Focus Summary")
        self.assertIs(dlg.transient_for, self.app.win)
        self.assertEqual(
            dlg.flags,
            gui.Gtk.DialogFlags.MODAL | gui.Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.assertIn(("Close", gui.Gtk.ResponseType.CLOSE), dlg.buttons)
        self.assertTrue(dlg.shown)
        self.assertTrue(dlg.ran)
        self.assertTrue(dlg.destroyed)

        content_children = dlg.get_content_area().children
        self.assertEqual(content_children[0].label, "Copy summary")
        scw = content_children[1]
        self.assertIsInstance(scw, _FakeScrolledWindow)
        self.assertEqual(scw.hscrollbar_policy, gui.Gtk.PolicyType.NEVER)
        self.assertEqual(scw.vscrollbar_policy, gui.Gtk.PolicyType.AUTOMATIC)

        def all_labels(widget):
            found = []
            if isinstance(widget, _FakeLabel):
                found.append(widget)
            child = getattr(widget, "child", None)
            if child is not None:
                found.extend(all_labels(child))
            for child in getattr(widget, "children", ()):
                found.extend(all_labels(child))
            return found

        texts = [lbl.label for lbl in all_labels(scw)]
        self.assertIn("Today", texts)
        self.assertIn("Last 7 days", texts)
        self.assertIn("Focus rate", texts)
        self.assertIn("Top distractions", texts)
        self.assertTrue(any("100.0%" in t for t in texts))
        self.assertTrue(any("(none)" in t for t in texts))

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
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 8.0,
                    "alert": True,
                    "reason": "Distraction detected: cat",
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
        self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Paused")
        self.assertEqual(self.app.hero_state.label, "PAUSED")
        self.assertEqual(self.app.why_label.label, "Why: Monitoring paused by user")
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
        self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — On task")
        self.assertEqual(self.app.hero_state.label, "ON TASK")
        self.assertEqual(self.app.why_label.label, "Why: Monitoring resumed")

        # Stale pre-pause generation is still dropped after resume.
        self.assertFalse(self.app._on_sample(orig_gen, sample))
        self.assertEqual(len(self.app.items), 0)

    def test_apply_task_while_snoozed_preserves_snoozed_visual_state(self):
        self.app.task_entry.set_text("rust compiler")
        with mock.patch.object(
            self.app.monitor, "snooze_remaining", return_value=120.0
        ):
            self.app._apply_task(None)
        self.assertEqual(self.app.hero_state.label, "SNOOZED")
        self.assertIn("fg-snoozed", self.app.hero_state.get_style_context().classes)

    def test_snooze_while_paused_starts_snooze_before_untoggling_pause(self):
        self.app._paused = True
        self.app.pause_btn.set_active(True)
        seen_labels = []
        orig_set_active = self.app.pause_btn.set_active

        def sync_toggle(val):
            self.assertTrue(self.app._updating_pause_btn)
            orig_set_active(val)
            self.app._on_pause_toggled(self.app.pause_btn)
            seen_labels.append(self.app.hero_state.label)

        with mock.patch.object(
            self.app.pause_btn, "set_active", side_effect=sync_toggle
        ):
            self.app._on_snooze_clicked()

        self.assertFalse(self.app._updating_pause_btn)
        self.assertGreater(self.app.monitor.snooze_remaining(), 0.0)
        self.assertEqual(seen_labels, ["READY"])
        self.assertTrue(self.app.hero_state.label.startswith("SNOOZED"))

    def test_on_destroy_guards_mark_stopped_source_remove_and_main_level(self):
        self.app._sample_timeout_id = 999999
        self.app._activation_timeout_id = None
        self.mocks["source_remove"].reset_mock()
        self.mocks["main_quit"].reset_mock()
        self.mocks["main_level"].return_value = 0
        with mock.patch.object(
            self.app.monitor, "mark_stopped", side_effect=OSError("disk error")
        ):
            self.app._on_destroy()
        self.mocks["source_remove"].assert_not_called()
        self.app.win.destroy.assert_called_once()
        self.mocks["main_quit"].assert_not_called()

    def test_on_trust_app_stopped_guard_and_cls_fallback(self):
        self.app._stopped = True
        self.app._last_sample = {"win_id": "0x2", "proc": "vim", "title": "code"}
        self.assertFalse(self.app._on_trust_app("firefox"))
        self.assertNotIn("firefox", self.app.rules.list_rules()["trusted_apps"])

        self.app._stopped = False
        self.app.nudge_enabled = False
        self.app.grace_sec = 0.0
        self.app.detector.grace_sec = 0.0
        sample = {
            "win_id": "0x3",
            "pid": os.getpid() + 1,
            "title": "Reddit",
            "cls": "Chromium",
            "proc": "",
            "idle_ms": 0,
        }
        self.app._on_sample(self.app._generation, sample)
        item = self.app._alert_q.get_nowait()
        self.assertEqual(item[5], "Chromium")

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
        clear_btn = [
            b for b in self.mocks["buttons"] if b.label == "_Clear activity log"
        ][0]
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
        self.assertEqual(
            self.app.feedback.label,
            "Activity log cleared (totals and drift state unchanged)",
        )

    def test_alert_banner_shows_on_strayed_and_hides_on_recovery_or_apply_task(self):
        sample = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 8.0,
                    "alert": False,
                    "reason": "Distraction detected: youtube",
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, sample)

        self.assertTrue(self.app.alert_banner.visible)
        self.assertEqual(
            self.app.alert_banner.label,
            "ALERT: Strayed from 'python terminal' — Distraction detected: youtube",
        )

        # Returning to on_task hides and clears the banner.
        with (
            mock.patch.object(
                self.app.detector,
                "update",
                return_value={
                    "state": "on_task",
                    "on_task": True,
                    "off_task_sec": 0.0,
                    "alert": False,
                    "reason": "Matched goal keyword 'python'",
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
        self.app._alert_q.put(("drift msg", False, True, "normal"))
        self.app._alert_q.put(None)
        with (
            mock.patch.object(gui, "notify_actionable", return_value=True) as notify_m,
            mock.patch.object(gui, "bell", return_value=True) as bell_m,
        ):
            self.app._alert_loop()
        notify_m.assert_not_called()
        bell_m.assert_called_once_with()
        self.mocks["idle_add"].assert_not_called()

        # 2. Notify returns False and bell raises -> dispatches _on_alert_error.
        self.mocks["idle_add"].reset_mock()
        self.app._alert_q.put(("drift msg 2", True, True, "normal"))
        self.app._alert_q.put(None)
        with (
            mock.patch.object(gui, "notify_actionable", return_value=False) as notify_m,
            mock.patch.object(gui, "bell", side_effect=OSError("no pulse")),
        ):
            self.app._alert_loop()
        notify_m.assert_called_once()
        self.assertEqual(notify_m.call_args[0], ("focus-guard", "drift msg 2"))
        self.assertEqual(notify_m.call_args[1]["urgency"], "normal")
        self.assertTrue(callable(notify_m.call_args[1]["on_trust"]))
        self.assertTrue(callable(notify_m.call_args[1]["on_snooze"]))
        self.mocks["idle_add"].assert_called_once()
        cb, err_text = self.mocks["idle_add"].call_args[0]
        self.assertEqual(cb, self.app._on_alert_error)
        self.assertIn("Desktop notification unavailable", err_text)
        self.assertIn("Alert sound unavailable", err_text)

        # Invoking _on_alert_error sets feedback and returns False.
        self.assertFalse(cb(err_text))
        self.assertEqual(self.app.feedback.label, err_text)

    def test_repeat_alert_formats_still_off_task_with_critical_urgency_and_actionable_callbacks(self):
        sample = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "pid": 2222,
        }
        outcome = {
            "eval": {"on_task": False, "reason": "Distraction detected: youtube"},
            "info": {
                "on_task": False,
                "state": "strayed",
                "phase": "strayed",
                "off_task_sec": 125.0,
                "grace_sec": 30.0,
                "alert": True,
                "alert_count": 2,
                "urgency": "critical",
            },
            "trigger_alert": True,
            "state_changed": False,
        }
        self.app._apply_evaluated_outcome(sample, outcome, now_mono=100.0)
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        self.assertEqual(nudge.copy.header, "Still off task · 2m 5s")
        self.assertEqual(
            nudge.copy.toast_title, "Focus Guard — Still off task"
        )
        self.assertEqual(
            nudge.copy.toast_body,
            "Still off task for 2m 5s · youtube.com in firefox"
            " · Distraction detected: youtube",
        )
        self.assertTrue(self.app._alert_q.empty())

        # With the nudge card disabled, the upgraded toast fallback is queued.
        self.app.nudge_enabled = False
        self.app._apply_evaluated_outcome(sample, outcome, now_mono=100.0)
        self.assertEqual(self.app._alert_q.qsize(), 1)
        (
            toast_title,
            msg,
            notify_flag,
            sound_flag,
            urgency,
            alert_app,
            snooze_label,
        ) = self.app._alert_q.get_nowait()
        self.assertEqual(toast_title, "Focus Guard — Still off task")
        self.assertEqual(
            msg,
            "Still off task for 2m 5s · youtube.com in firefox"
            " · Distraction detected: youtube",
        )
        self.assertTrue(notify_flag)
        self.assertEqual(sound_flag, self.app.sound)
        self.assertEqual(urgency, "critical")
        self.assertEqual(alert_app, "firefox")
        self.assertEqual(snooze_label, "Snooze 5m")

        self.app._alert_q.put(
            (
                toast_title,
                msg,
                notify_flag,
                sound_flag,
                urgency,
                alert_app,
                snooze_label,
            )
        )
        self.app._alert_q.put(None)
        with (
            mock.patch.object(gui, "notify_actionable", return_value=True) as notify_m,
            mock.patch.object(gui, "bell", return_value=True),
        ):
            self.app._alert_loop()
        notify_m.assert_called_once()
        self.assertEqual(
            notify_m.call_args[0], ("Focus Guard — Still off task", msg)
        )
        self.assertEqual(notify_m.call_args[1]["urgency"], "critical")
        self.assertEqual(notify_m.call_args[1]["snooze_label"], "Snooze 5m")
        self.mocks["idle_add"].reset_mock()
        notify_m.call_args[1]["on_trust"]()
        notify_m.call_args[1]["on_snooze"]()
        self.assertEqual(
            [c[0][0] for c in self.mocks["idle_add"].call_args_list],
            [self.app._on_trust_app, self.app._start_snooze],
        )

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
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 8.0,
                    "alert": True,
                    "reason": "No match",
                },
            ),
            mock.patch.object(
                self.app._alert_q, "put_nowait", side_effect=queue.Full
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc = self.app._on_sample(self.app._generation, off_task)

        self.assertFalse(rc)
        self.assertEqual(len(self.app.items), 1)

    def test_on_sample_ignores_own_pid_and_preserves_strayed_state(self):
        external = {
            "win_id": "0x10",
            "pid": os.getpid() + 9999,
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
                    "state": "strayed",
                    "on_task": False,
                    "off_task_sec": 8.0,
                    "alert": True,
                    "reason": "No match",
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, external)

        expected_why = "Why: 'Cat Videos' doesn't match goal 'python terminal'"
        self.assertEqual(self.app.hero_state.label, "DISTRACTED")
        self.assertTrue(self.app.alert_banner.visible)
        self.assertEqual(self.app.why_label.label, expected_why)
        self.assertEqual(
            self.app.window_label.label, "Window: Cat Videos (firefox)"
        )
        self.assertIs(self.app._last_sample, external)
        items_before = list(self.app.items)

        own_sample = {
            "win_id": "0x99",
            "pid": os.getpid(),
            "title": "focus-guard 0.5.1 — Strayed",
            "cls": "python3",
            "proc": "python3",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 50,
        }
        self.app._collecting = True
        with (
            mock.patch.object(self.app.evaluator, "evaluate") as eval_m,
            mock.patch.object(self.app.detector, "update") as det_m,
        ):
            rc = self.app._on_sample(self.app._generation, own_sample)

        self.assertFalse(rc)
        self.assertFalse(self.app._collecting)
        eval_m.assert_not_called()
        det_m.assert_not_called()
        self.assertIs(self.app._last_sample, external)
        self.assertEqual(self.app.hero_state.label, "DISTRACTED")
        self.assertTrue(self.app.alert_banner.visible)
        self.assertEqual(self.app.why_label.label, expected_why)
        self.assertEqual(
            self.app.window_label.label, "Window: Cat Videos (firefox)"
        )
        self.assertEqual(list(self.app.items), items_before)

    def test_grace_combo_updates_detector_live_and_preserves_across_apply_task(
        self,
    ):
        app = gui.App(
            "python terminal", 1.0, rules_path=self._make_rules_path()
        )
        self.assertEqual(app.grace_combo.items, ["15s", "30s", "45s", "60s"])
        self.assertEqual(app.grace_combo.get_active_text(), "30s")

        changed_handlers = [
            cb
            for sig, cb in app.grace_combo.connected
            if sig == "changed"
        ]
        self.assertEqual(len(changed_handlers), 1)
        handler = changed_handlers[0]

        app.grace_combo.set_active(3)
        handler(app.grace_combo)
        self.assertEqual(app.detector.grace_sec, 60.0)
        self.assertEqual(app.grace_sec, 60.0)
        self.assertEqual(app.feedback.label, "Alert delay set to 60s")

        app.task_entry.set_text("rust cargo")
        app._apply_task(None)
        self.assertEqual(app.detector.grace_sec, 60.0)

    def test_custom_grace_value_is_displayed_selected_and_applied(self):
        app = gui.App(
            "python terminal",
            1.0,
            grace_sec=10.0,
            rules_path=self._make_rules_path(),
        )
        self.assertEqual(
            app.grace_combo.items,
            ["15s", "30s", "45s", "60s", "10s"],
        )
        self.assertEqual(app.grace_combo.get_active_text(), "10s")
        self.assertEqual(app.grace_sec, 10.0)
        self.assertEqual(app.detector.grace_sec, 10.0)

        handler = [
            cb for sig, cb in app.grace_combo.connected if sig == "changed"
        ][0]
        app.grace_combo.set_active(1)  # 30s preset
        handler(app.grace_combo)
        self.assertEqual(app.grace_sec, 30.0)
        self.assertEqual(app.detector.grace_sec, 30.0)
        self.assertEqual(app.feedback.label, "Alert delay set to 30s")

    def test_unchanged_goal_does_not_reset_detector_or_grace(self):
        app = gui.App(
            "python terminal",
            1.0,
            grace_sec=60.0,
            rules_path=self._make_rules_path(),
        )
        off_sample = {
            "win_id": "0x1",
            "title": "YouTube",
            "cls": "firefox",
            "proc": "firefox",
            "idle_ms": 100,
        }
        app.monitor.step(off_sample, now_mono=100.0)
        app.monitor.step(off_sample, now_mono=120.0)
        detector = app.detector
        off_since = detector._off_since
        generation = app._generation
        app.task_entry.set_text("  python terminal  ")
        app._apply_task(None)
        self.assertEqual(app.feedback.label, "Goal unchanged: python terminal")
        self.assertIs(app.detector, detector)
        self.assertEqual(app.detector._off_since, off_since)
        self.assertEqual(app.detector.grace_sec, 60.0)
        self.assertEqual(app._generation, generation)

    def test_css_applied_when_screen_present(self):
        fake_screen = object()
        with mock.patch.object(
            gui.Gdk.Screen, "get_default", return_value=fake_screen
        ):
            mocks = self._enter_gtk_patches(spawn_threads=False)
            gui.App("python terminal", 1.0, rules_path=self._make_rules_path())

        self.assertEqual(len(mocks["css_providers"]), 1)
        prov = mocks["css_providers"][0]
        for cls_name in (
            b".fg-card",
            b".fg-badge",
            b".fg-on",
            b".fg-grace",
            b".fg-strayed",
            b".fg-paused",
            b".fg-muted",
            b".fg-alert-banner",
        ):
            self.assertIn(cls_name, prov.data)
        mocks["StyleContext"].add_provider_for_screen.assert_called_once_with(
            fake_screen,
            prov,
            gui.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def test_grace_phase_shows_off_task_and_grace_bar(self):
        off_task = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        self.assertTrue(self.app.grace_bar.no_show_all)
        self.assertFalse(self.app.grace_bar.visible)
        self.assertTrue(self.app.grace_bar.show_text)
        self.assertEqual(
            self.app.grace_bar.get_accessible().name, "Grace countdown"
        )

        timestamps = iter([1000.0, 1004.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, off_task)
            self.app._on_sample(self.app._generation, off_task)

        self.assertEqual(self.app.hero_state.label, "OFF TASK")
        self.assertNotIn("ON TASK", self.app.hero_state.label)
        self.assertIn("fg-grace", self.app.hero_state.get_style_context().classes)
        self.assertEqual(
            self.app.why_label.label, "Why: Distraction detected: youtube"
        )
        self.assertTrue(self.app.grace_bar.visible)
        self.assertAlmostEqual(self.app.grace_bar.fraction, 0.5)
        self.assertEqual(self.app.grace_bar.text, "Grace countdown: 4s / 8s")
        self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Off task (4s)")
        self.assertFalse(self.app.alert_banner.visible)

    def test_transition_only_activity_logging(self):
        on_task = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        off_task = {
            "win_id": "0x2",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        timestamps = iter([1000.0, 1001.0, 1002.0, 1003.0, 1004.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, on_task)
            self.app._on_sample(self.app._generation, on_task)
            self.app._on_sample(self.app._generation, on_task)
            self.assertEqual(len(self.app.items), 1)

            # Transition to off_task appends a new entry.
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(len(self.app.items), 2)

            # Clearing history resets _last_log_key so next identical sample logs.
            self.app._clear_activity_log()
            self.assertEqual(len(self.app.items), 0)
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(len(self.app.items), 1)

    def test_session_counters_accumulate_bounded_and_reset_on_apply_task(self):
        self.assertEqual(
            self.app.session_label.label,
            "Session: 0s focused · 0s off-task · 0 alerts",
        )
        self.assertEqual(self.app.session_label.xalign, 0.0)
        self.assertEqual(
            self.app.session_label.get_accessible().name, "Session summary"
        )

        on_task = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        off_task = {
            "win_id": "0x2",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        # dt between 1000->1004 is 4s; 1004->1065 is clamped to 5s; 1065->1073 is clamped to 5s.
        timestamps = iter([1000.0, 1004.0, 1065.0, 1073.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, on_task)
            self.app._on_sample(self.app._generation, on_task)
            self.assertAlmostEqual(self.app._focused_sec, 4.0)
            self.assertAlmostEqual(self.app._off_sec, 0.0)

            self.app._on_sample(self.app._generation, off_task)
            self.assertAlmostEqual(self.app._off_sec, 5.0)
            self.app._on_sample(self.app._generation, off_task)
            self.assertAlmostEqual(self.app._off_sec, 10.0)

        # Preserved on _apply_task (only _last_eval_ts is cleared)
        items_before = list(self.app.items)
        self.app.task_entry.set_text("rust cargo")
        self.app._apply_task(None)
        self.assertAlmostEqual(self.app._focused_sec, 4.0)
        self.assertAlmostEqual(self.app._off_sec, 10.0)
        self.assertEqual(self.app._alert_count, 1)
        self.assertEqual(list(self.app.items), items_before)
        self.assertIsNone(self.app._last_eval_ts)
        self.assertEqual(
            self.app.session_label.label,
            "Session: 4s focused · 10s off-task · 1 alert",
        )

    def test_trust_and_flag_button_sensitivity_reflects_last_sample(self):
        # Initially no sample -> disabled
        self.assertFalse(self.app.trust_btn.sensitive)
        self.assertFalse(self.app.flag_btn.sensitive)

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
        self.assertTrue(self.app.trust_btn.sensitive)
        self.assertTrue(self.app.flag_btn.sensitive)

        # No active window -> disabled again
        self.app._on_sample(self.app._generation, {"win_id": None, "idle_ms": 0})
        self.assertFalse(self.app.trust_btn.sensitive)
        self.assertFalse(self.app.flag_btn.sensitive)

    def test_on_sample_handles_snoozed_outcome_and_resumes_after_expiry(self):
        sample = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        timestamps = iter([1005.0, 1031.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        self.app.monitor.start_snooze(30.0, now_mono=1000.0)

        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertFalse(self.app._on_sample(self.app._generation, sample))
            self.assertEqual(self.app.hero_state.label, "SNOOZED (0m 25s)")
            self.assertIn(
                "fg-snoozed", self.app.hero_state.get_style_context().classes
            )
            self.assertEqual(
                self.app.why_label.label,
                "Why: On a 5-minute break — monitoring auto-resumes when timer ends",
            )
            self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Snoozed")
            self.assertFalse(self.app.alert_banner.visible)
            self.assertFalse(self.app.grace_bar.visible)

            # Once snooze expires, sample is evaluated normally and resets break button.
            self.app.snooze_btn.set_label("End _Break")
            self.assertFalse(self.app._on_sample(self.app._generation, sample))
            self.assertEqual(self.app.hero_state.label, "OFF TASK")
            self.assertEqual(self.app.snooze_btn.label, "_Break 5m")
            self.assertEqual(
                self.app.feedback.label, "Break ended — monitoring resumed"
            )

    def test_snooze_button_toggles_5m_break_and_auto_resumes(self):
        clicked_cbs = [
            cb for sig, cb in self.app.snooze_btn.connected if sig == "clicked"
        ]
        self.assertEqual(len(clicked_cbs), 1)

        self.app.alert_banner.set_label("ALERT: Strayed")
        self.app.alert_banner.show()
        self.app.grace_bar.show()

        with (
            mock.patch.object(
                self.app.monitor,
                "snooze_remaining",
                side_effect=[0.0, 295.0, 295.0, 0.0],
            ),
            mock.patch.object(
                self.app.monitor, "start_snooze"
            ) as start_m,
            mock.patch.object(
                self.app.monitor, "cancel_snooze"
            ) as cancel_m,
        ):
            # Start 5-minute break
            clicked_cbs[0](self.app.snooze_btn)
            start_m.assert_called_once_with(gui.SNOOZE_SEC)
            self.assertEqual(gui.SNOOZE_SEC, 300)
            self.assertEqual(self.app.snooze_btn.label, "End _Break")
            self.assertFalse(self.app.alert_banner.visible)
            self.assertFalse(self.app.grace_bar.visible)
            self.assertEqual(self.app.hero_state.label, "SNOOZED (5m 00s)")
            self.assertIn(
                "fg-snoozed", self.app.hero_state.get_style_context().classes
            )
            self.assertEqual(
                self.app.why_label.label,
                "Why: On a 5-minute break — auto-resumes automatically",
            )
            self.assertEqual(
                self.app.feedback.label,
                "Break started (5m) — monitoring will auto-resume",
            )
            self.app.win.set_title.assert_called_with("focus-guard 0.5.1 — Snoozed")

            # End break manually
            clicked_cbs[0](self.app.snooze_btn)
            cancel_m.assert_called_once_with()
            self.assertEqual(self.app.snooze_btn.label, "_Break 5m")
            self.assertEqual(self.app.hero_state.label, "ON TASK")
            self.assertIn(
                "fg-on", self.app.hero_state.get_style_context().classes
            )
            self.assertEqual(
                self.app.why_label.label,
                "Why: Break ended — monitoring resumed",
            )
            self.assertEqual(
                self.app.feedback.label, "Break ended — monitoring resumed"
            )

        # Auto-resume via _on_sample outcome["snooze_resumed"] resets button & feedback.
        self.app.snooze_btn.set_label("End _Break")
        sample = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        with mock.patch.object(
            self.app.monitor,
            "step",
            return_value={
                "kind": "no_window",
                "snooze_resumed": True,
            },
        ):
            self.app._on_sample(self.app._generation, sample)
        self.assertEqual(self.app.snooze_btn.label, "_Break 5m")
        self.assertEqual(
            self.app.feedback.label, "Break ended — monitoring resumed"
        )


class TestNudgeCardFlow(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()
        self.app = gui.App(
            "python terminal", 1.0, grace_sec=8.0, rules_path=self.rules_path
        )
        self.sample = {
            "win_id": "0x10",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://www.youtube.com/watch?v=1",
            "idle_ms": 100,
        }

    def _make_nudge_outcome(
        self,
        *,
        trigger_alert=True,
        alert=True,
        alert_count=1,
        off_task_sec=40.0,
        urgency="normal",
        on_task=False,
        recovering=False,
        phase="strayed",
        state=None,
        reason="Distraction detected: youtube",
    ):
        if state is None:
            state = "on_task" if (on_task and not recovering) else "strayed"
        return {
            "eval": {"on_task": on_task, "reason": reason},
            "info": {
                "on_task": on_task,
                "state": state,
                "phase": phase,
                "off_task_sec": off_task_sec,
                "grace_sec": 8.0,
                "alert": alert,
                "recovering": recovering,
                "alert_count": alert_count,
                "urgency": urgency,
            },
            "trigger_alert": trigger_alert,
            "state_changed": False,
        }

    def test_card_shows_updates_dismisses_and_reappears_on_repeat(self):
        self.app.snooze_combo.set_active(2)  # 15m break
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=10.0
        )
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        self.assertEqual(nudge.copy.header, "Off task for 40s")
        self.assertEqual(nudge.copy.break_label, "Take a 15m break")
        self.assertEqual(nudge.copy.toast_snooze_label, "Snooze 15m")

        # Back to task dismisses until the next repeat alert.
        nudge.click_back()
        self.assertFalse(nudge.visible)
        self.assertTrue(self.app._nudge_episode.dismissed)
        self.app._apply_evaluated_outcome(
            self.sample,
            self._make_nudge_outcome(
                trigger_alert=False, alert=False, off_task_sec=45.0
            ),
            now_mono=11.0,
        )
        self.assertFalse(nudge.visible)

        # Repeat alert re-shows the card with updated duration.
        self.app._apply_evaluated_outcome(
            self.sample,
            self._make_nudge_outcome(
                alert_count=2, off_task_sec=220.0, urgency="critical"
            ),
            now_mono=12.0,
        )
        self.assertTrue(nudge.visible)
        self.assertEqual(nudge.copy.header, "Still off task · 3m 40s")
        self.assertEqual(nudge.copy.toast_title, "Focus Guard — Still off task")
        self.assertFalse(self.app._nudge_episode.dismissed)

    def test_card_hides_on_recovery_pause_break_idle_and_self_window(self):
        # Recovery hides on the first on-task confirmation sample.
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=10.0
        )
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        self.app._apply_evaluated_outcome(
            self.sample,
            self._make_nudge_outcome(
                trigger_alert=False,
                alert=False,
                on_task=True,
                recovering=True,
                state="strayed",
                reason="Matched goal keyword 'python'",
            ),
            now_mono=11.0,
        )
        self.assertFalse(nudge.visible)
        self.assertFalse(self.app._nudge_episode.visible)

        # Pause hides and clears the episode.
        self.app._nudge_episode.on_alert()
        self.assertTrue(self.app._present_nudge(nudge.copy))
        self.assertTrue(nudge.visible)
        self.app.pause_btn.set_active(True)
        self.app._on_pause_toggled(self.app.pause_btn)
        self.assertFalse(nudge.visible)

        # Break start hides the card.
        self.app._nudge_episode.on_alert()
        self.assertTrue(self.app._present_nudge(nudge.copy))
        self.assertTrue(nudge.visible)
        self.app._on_snooze_clicked()
        self.assertFalse(nudge.visible)
        self.assertGreater(self.app.monitor.snooze_remaining(), 0.0)
        self.app._on_snooze_clicked()  # end break

        # Idle / no active window hide the card through visual state.
        self.app._nudge_episode.on_alert()
        self.assertTrue(self.app._present_nudge(nudge.copy))
        with mock.patch.object(
            self.app.monitor,
            "step",
            return_value={"kind": "idle", "snooze_resumed": False},
        ):
            self.app._on_sample(self.app._generation, self.sample)
        self.assertFalse(nudge.visible)

        # Focusing Focus Guard itself hides the card.
        self.app._nudge_episode.on_alert()
        self.assertTrue(self.app._present_nudge(nudge.copy))
        with mock.patch.object(
            self.app.monitor,
            "step",
            return_value={"kind": "self_window"},
        ):
            self.app._on_sample(
                self.app._generation, {"pid": os.getpid(), "win_id": "0x1"}
            )
        self.assertFalse(nudge.visible)

    def test_escape_precedence_and_nudge_focus_shortcut(self):
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=10.0
        )
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)

        accel = self.mocks["accel_groups"][0]
        by_key = {(k, m): cb for k, m, _flags, cb in accel.bindings}
        key_n, mods_n = gui.Gtk.accelerator_parse("<Control><Shift>n")
        self.assertIn((key_n, mods_n), by_key)
        self.assertTrue(
            by_key[(key_n, mods_n)](accel, self.app.win, key_n, mods_n)
        )
        self.assertEqual(nudge.focus_calls, 1)

        key_esc, mods_esc = gui.Gtk.accelerator_parse("Escape")
        self.assertIn((key_esc, mods_esc), by_key)
        escape_cb = by_key[(key_esc, mods_esc)]

        # 1) Dirty goal edit wins: revert the entry, keep the nudge card.
        self.app.task_entry.set_text("rust cargo")
        self.app._on_task_entry_changed()
        self.assertTrue(self.app._goal_dirty)
        with mock.patch.object(self.app, "_hide_to_tray") as hide_m:
            self.app._tray = object()
            try:
                self.assertTrue(
                    escape_cb(accel, self.app.win, key_esc, mods_esc)
                )
                self.assertEqual(
                    self.app.task_entry.get_text(), "python terminal"
                )
                self.assertFalse(self.app._goal_dirty)
                self.assertTrue(nudge.visible)
                hide_m.assert_not_called()

                # 2) Clean edit with active nudge: Escape dismisses the card.
                self.assertTrue(
                    escape_cb(accel, self.app.win, key_esc, mods_esc)
                )
                self.assertFalse(nudge.visible)
                self.assertTrue(self.app._nudge_episode.dismissed)
                hide_m.assert_not_called()

                # 3) No nudge active: Escape hides to the tray.
                self.assertTrue(
                    escape_cb(accel, self.app.win, key_esc, mods_esc)
                )
                hide_m.assert_called_once_with()
            finally:
                self.app._tray = None

    def test_trust_and_break_card_buttons_and_settings_toggle(self):
        # Trust button uses the last sampled app and flips the verdict.
        self.app.detector.grace_sec = 0.0
        self.app.grace_sec = 0.0
        sample = {
            "win_id": "0x20",
            "title": "Weather Forecast",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": "https://example.com",
            "idle_ms": 100,
        }
        self.app._on_sample(self.app._generation, sample)
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        nudge.click_trust()
        self.assertEqual(self.app.hero_state.label, "ON TASK")
        self.assertIn("firefox", self.app.rules.list_rules()["trusted_apps"])
        self.assertFalse(nudge.visible)

        # Break button starts break and hides the card.
        self.app.detector.grace_sec = 8.0
        self.app._nudge_episode.on_alert()
        self.app._nudge_episode.on_strayed()
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=20.0
        )
        self.assertTrue(nudge.visible)
        nudge.click_break()
        self.assertGreater(self.app.monitor.snooze_remaining(), 0.0)
        self.assertFalse(nudge.visible)
        self.app._on_snooze_clicked()  # end break

        # Settings toggle disables the card and hides it immediately.
        toggled = [
            cb for sig, cb in self.app.nudge_chk.connected if sig == "toggled"
        ]
        self.assertEqual(len(toggled), 1)
        self.app.nudge_enabled = True
        self.app._nudge_episode.on_alert()
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=21.0
        )
        self.assertTrue(nudge.visible)
        self.app.nudge_chk.set_active(False)
        toggled[0](self.app.nudge_chk)
        self.assertFalse(self.app.nudge_enabled)
        self.assertFalse(nudge.visible)

    def test_toast_fallback_when_nudge_disabled_or_presentation_fails(self):
        # Disabled card queues the upgraded toast with selected snooze label.
        self.app.snooze_combo.set_active(2)
        self.app.nudge_enabled = False
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=30.0
        )
        self.assertEqual(len(self.mocks["nudge_windows"]), 0)
        self.assertEqual(self.app._alert_q.qsize(), 1)
        item = self.app._alert_q.get_nowait()
        self.assertEqual(item[0], "Focus Guard — You've drifted")
        self.assertIn("youtube.com in firefox", item[1])
        self.assertIn("off for 40s", item[1])
        self.assertTrue(item[2])
        self.assertEqual(item[6], "Snooze 15m")

        # Presentation failure or exception falls back to the toast.
        self.app.nudge_enabled = True
        self.app._apply_evaluated_outcome(
            self.sample, self._make_nudge_outcome(), now_mono=30.5
        )
        nudge = self.mocks["nudge_windows"][-1]
        self.assertTrue(nudge.visible)
        for failure in ("return_false", "raise"):
            with self.subTest(failure=failure):
                nudge.show_result = True
                nudge.show_exc = None
                self.app._apply_evaluated_outcome(
                    self.sample, self._make_nudge_outcome(), now_mono=31.0
                )
                self.assertTrue(nudge.visible)
                nudge.show_result = failure != "return_false"
                nudge.show_exc = (
                    RuntimeError("no display") if failure == "raise" else None
                )
                # Force a fresh alert after a new episode.
                self.app._nudge_episode.clear()
                self.app._apply_evaluated_outcome(
                    self.sample, self._make_nudge_outcome(), now_mono=32.0
                )
                self.assertFalse(nudge.visible)
                self.assertEqual(self.app._alert_q.qsize(), 1)
                fallback = self.app._alert_q.get_nowait()
                self.assertTrue(fallback[2])


class TestBrandIcons(_HeadlessGuiMixin, unittest.TestCase):
    def test_window_uses_installed_focus_guard_icon_name(self):
        self._enter_gtk_patches(spawn_threads=False)
        with mock.patch.object(
            gui, "_theme_has_icon", side_effect=lambda name: name == "focus-guard"
        ):
            gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        win = gui.Gtk.Window.return_value
        win.set_icon_name.assert_called_once_with("focus-guard")
        win.set_icon_from_file.assert_not_called()

    def test_window_uses_base_svg_when_theme_missing(self):
        self._enter_gtk_patches(spawn_threads=False)
        with mock.patch.object(
            gui.icons, "base_icon_path", return_value="/tmp/focus-guard.svg"
        ):
            gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        win = gui.Gtk.Window.return_value
        win.set_icon_from_file.assert_called_once_with("/tmp/focus-guard.svg")
        win.set_icon_name.assert_not_called()

    def test_resolve_tray_icon_theme_then_path_then_fallback(self):
        self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        with mock.patch.object(
            gui,
            "_theme_has_icon",
            side_effect=lambda name: name == "focus-guard-strayed",
        ):
            self.assertEqual(
                app._resolve_tray_icon("fg-strayed", "dialog-warning"),
                "focus-guard-strayed",
            )
        with mock.patch.object(
            gui.icons,
            "state_icon_path",
            return_value="/tmp/focus-guard-on.svg",
        ):
            self.assertEqual(
                app._resolve_tray_icon("fg-on", "emblem-default"),
                "/tmp/focus-guard-on.svg",
            )
        self.assertEqual(
            app._resolve_tray_icon("fg-snoozed", "appointment-soon"),
            "appointment-soon",
        )

    def test_status_icon_uses_file_path_for_asset_icons(self):
        self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        fake_icon = _FakeStatusIcon()
        app._tray = {"kind": "status_icon", "status_icon": fake_icon}
        app._update_tray("Focus Guard — Distracted", "/tmp/focus-guard-strayed.svg")
        self.assertEqual(fake_icon.icon_file, "/tmp/focus-guard-strayed.svg")
        self.assertEqual(fake_icon.tooltip_text, "Focus Guard — Distracted")

    def test_initial_tray_prefers_state_icon_name(self):
        with mock.patch.object(
            gui.Gdk.Screen, "get_default", return_value=object()
        ):
            mocks = self._enter_gtk_patches(spawn_threads=False)
            with mock.patch.object(
                gui,
                "_theme_has_icon",
                side_effect=lambda name: name == "focus-guard-paused",
            ):
                app = gui.App(
                    "python terminal", 1.0, rules_path=self._make_rules_path()
                )
        self.assertEqual(app._tray["kind"], "indicator")
        indicator_cls = mocks["AyatanaAppIndicator3"].Indicator
        self.assertEqual(
            indicator_cls.new.call_args.args[1], "focus-guard-paused"
        )


class TestBufferScrollAndDestroy(_HeadlessGuiMixin, unittest.TestCase):
    def test_append_item_incremental_without_set_text_and_trims_max_items(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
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
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())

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
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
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
            app = gui.App(
                "python terminal", 1.0, rules_path=self._make_rules_path()
            )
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


class TestTrayAndWindowVisibility(_HeadlessGuiMixin, unittest.TestCase):
    def test_delete_event_returns_false_without_tray_and_hides_with_tray(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        self.assertIsNone(app._tray)

        # Without tray, delete-event returns False so destroy quits normally.
        self.assertFalse(app._on_delete_event())
        app.win.hide.assert_not_called()

        # With tray present, delete-event hides window and returns True.
        app._tray = {"kind": "status_icon", "status_icon": _FakeStatusIcon()}
        self.assertTrue(app._on_delete_event())
        app.win.hide.assert_called_once_with()

    def test_toggle_window_visibility_hides_or_shows_and_presents(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())

        app.win.get_visible.return_value = True
        app._toggle_window_visibility()
        app.win.hide.assert_called_once_with()
        app.win.present.assert_not_called()

        app.win.reset_mock()
        app.win.get_visible.return_value = False
        app._toggle_window_visibility()
        app.win.show_all.assert_called_once_with()
        app.win.present.assert_called_once_with()
        app.win.hide.assert_not_called()

    def test_init_tray_indicator_and_status_icon_fallback_and_cleanup(self):
        fake_screen = object()
        with mock.patch.object(
            gui.Gdk.Screen, "get_default", return_value=fake_screen
        ):
            mocks = self._enter_gtk_patches(spawn_threads=False)
            app = gui.App(
                "python terminal", 1.0, rules_path=self._make_rules_path()
            )

        self.assertIsNotNone(app._tray)
        self.assertEqual(app._tray["kind"], "indicator")
        self.assertEqual(len(mocks["menus"]), 1)
        menu = mocks["menus"][0]
        self.assertTrue(menu.shown)
        self.assertEqual(
            [item.label for item in menu.items],
            [
                "Hide Window",
                "Pause monitoring",
                "Break 5m",
                "Quit",
            ],
        )
        # Dynamic tray menu labels update on pause and snooze
        app.pause_btn.set_active(True)
        app._on_pause_toggled(app.pause_btn)
        self.assertEqual(app._tray_pause_item.label, "Resume monitoring")
        app.pause_btn.set_active(False)
        app._on_pause_toggled(app.pause_btn)
        self.assertEqual(app._tray_pause_item.label, "Pause monitoring")

        app._on_snooze_clicked()
        self.assertEqual(app._tray_snooze_item.label, "End Break")
        app._on_snooze_clicked()
        self.assertEqual(app._tray_snooze_item.label, "Break 5m")
        ind = app._tray["indicator"]
        app._update_tray("Focus Guard — Distracted", icon_name="dialog-warning")
        ind.set_icon_full.assert_called_with(
            "dialog-warning", "Focus Guard — Distracted"
        )
        app._stopped = False
        app._on_destroy()
        ind.set_status.assert_called_with(
            mocks["AyatanaAppIndicator3"].IndicatorStatus.PASSIVE
        )
        self.assertIsNone(app._tray)

        # Fallback to Gtk.StatusIcon when AyatanaAppIndicator3 is unavailable
        with mock.patch.object(
            gui.gi, "require_version", side_effect=ValueError("missing")
        ):
            tray = app._init_tray()
        self.assertIsNotNone(tray)
        self.assertEqual(tray["kind"], "status_icon")
        app._tray = tray
        status_icon = tray["status_icon"]
        self.assertTrue(status_icon.visible)
        self.assertEqual(status_icon.icon_name, "appointment-soon")
        app._update_tray("Focus Guard — Paused", icon_name="media-playback-pause")
        self.assertEqual(status_icon.icon_name, "media-playback-pause")
        self.assertEqual(status_icon.tooltip_text, "Focus Guard — Paused")
        app._stopped = False
        app._on_destroy()
        self.assertFalse(status_icon.visible)
        self.assertIsNone(app._tray)

    def test_minimized_start_hides_window_when_tray_available(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        fake_tray = {"kind": "status_icon", "status_icon": _FakeStatusIcon()}
        with (
            mock.patch.object(gui.Gdk.Screen, "get_default", return_value=object()),
            mock.patch.object(gui.App, "_init_tray", return_value=fake_tray),
        ):
            app = gui.App(
                "python terminal",
                1.0,
                rules_path=self._make_rules_path(),
                start_minimized=True,
            )
        win = self.mocks["Window"].return_value
        win.show_all.assert_not_called()
        self.assertEqual(app.task_entry.grab_focus_calls, 0)
        self.assertIs(app._tray, fake_tray)
        self.assertIn("Minimized to tray", app.feedback.label)

    def test_minimized_start_falls_back_to_visible_window_without_tray(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        with mock.patch.object(gui.Gdk.Screen, "get_default", return_value=None):
            app = gui.App(
                "python terminal",
                1.0,
                rules_path=self._make_rules_path(),
                start_minimized=True,
            )
        win = self.mocks["Window"].return_value
        win.show_all.assert_called_once_with()
        self.assertEqual(app.task_entry.grab_focus_calls, 1)
        self.assertIsNone(app._tray)


class TestSettingsPersistence(_HeadlessGuiMixin, unittest.TestCase):
    def _make_settings_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return os.path.join(tmp.name, "settings.json")

    def test_app_initializes_from_saved_settings_and_persists_changes(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        loaded = dict(gui.settings_store.DEFAULTS)
        loaded.update(
            {
                "task": "python coding",
                "grace_sec": 45.0,
                "break_minutes": 2,
                "sound": False,
                "notify": False,
                "show_nudge_card": False,
                "first_run_hint_dismissed": True,
                "locale": "ar",
            }
        )
        gui.settings_store.save_settings(loaded, settings_path)
        app = gui.App(
            "python coding",
            1.0,
            rules_path=self._make_rules_path(),
            sound=False,
            notify_enabled=False,
            grace_sec=45.0,
            nudge_enabled=False,
            settings=loaded,
            settings_path=settings_path,
        )
        self.assertEqual(app.grace_combo.get_active_text(), "45s")
        self.assertEqual(app.snooze_combo.get_active_text(), "2m")
        self.assertFalse(app.notify_chk.get_active())
        self.assertFalse(app.nudge_chk.get_active())
        self.assertFalse(app.sound_chk.get_active())

        app.task_entry.set_text("rust cargo")
        app._apply_task(None)
        saved = gui.settings_store.load_settings(settings_path)
        self.assertEqual(saved["task"], "rust cargo")
        self.assertIs(saved["first_run_hint_dismissed"], True)

        app.grace_combo.set_active(3)  # 60s
        app._on_grace_changed(app.grace_combo)
        self.assertEqual(
            gui.settings_store.load_settings(settings_path)["grace_sec"], 60.0
        )

        app.snooze_combo.set_active(2)  # 15m
        app._on_snooze_duration_changed(app.snooze_combo)
        self.assertEqual(
            gui.settings_store.load_settings(settings_path)["break_minutes"], 15
        )

        app.notify_chk.set_active(True)
        app._on_notify_toggled(app.notify_chk)
        app.nudge_chk.set_active(True)
        app._on_nudge_toggled(app.nudge_chk)
        app.sound_chk.set_active(True)
        app._on_sound_toggled(app.sound_chk)
        saved = gui.settings_store.load_settings(settings_path)
        self.assertIs(saved["notify"], True)
        self.assertIs(saved["show_nudge_card"], True)
        self.assertIs(saved["sound"], True)
        self.assertEqual(saved["task"], "rust cargo")
        self.assertEqual(saved["grace_sec"], 60.0)
        self.assertEqual(saved["break_minutes"], 15)
        self.assertIs(saved["first_run_hint_dismissed"], True)
        self.assertEqual(saved["locale"], "ar")

        app._apply_preset("writing docs notes")
        self.assertEqual(
            gui.settings_store.load_settings(settings_path)["task"],
            "writing docs notes",
        )
        self.assertTrue(app._settings["task"] == "writing docs notes")

    def test_persist_errors_do_not_crash_ui_updates(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        app = gui.App(
            "python coding",
            1.0,
            rules_path=self._make_rules_path(),
            settings=dict(gui.settings_store.DEFAULTS),
            settings_path=settings_path,
        )
        with mock.patch.object(
            gui.settings_store,
            "update_settings",
            side_effect=OSError("disk full"),
        ):
            app.notify_chk.set_active(False)
            app._on_notify_toggled(app.notify_chk)
            app.grace_combo.set_active(1)
            app._on_grace_changed(app.grace_combo)
        self.assertFalse(app.notify_enabled)
        self.assertEqual(app.grace_sec, 30.0)
        self.assertFalse(app._settings["notify"])
        self.assertIn("Couldn't save settings", app.feedback.label)
        self.assertIn("this session only", app.feedback.label)

    def test_persist_error_on_goal_change_warns_and_keeps_live_goal(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        app = gui.App(
            "python coding",
            1.0,
            rules_path=self._make_rules_path(),
            settings=dict(gui.settings_store.DEFAULTS),
            settings_path=settings_path,
        )
        with mock.patch.object(
            gui.settings_store,
            "update_settings",
            side_effect=OSError("disk full"),
        ):
            app.task_entry.set_text("rust cargo")
            app._apply_task(None)
        self.assertEqual(app.task_keywords, "rust cargo")
        self.assertEqual(app._settings["task"], "rust cargo")
        self.assertIn("Couldn't save settings", app.feedback.label)


class TestPersistenceFailures(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()

    def test_rule_save_errors_are_reported_without_crashing(self):
        app = gui.App("python coding", 1.0, rules_path=self.rules_path)
        app._last_sample = {
            "win_id": "0x1",
            "title": "Docs",
            "cls": "firefox",
            "proc": "firefox",
            "idle_ms": 0,
        }
        app._update_app_buttons()
        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            app._on_trust_app()
        self.assertIn("Couldn't save rules", app.feedback.label)
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])

        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            app._on_flag_app()
        self.assertIn("Couldn't save rules", app.feedback.label)
        self.assertEqual(app.rules.list_rules()["flagged_apps"], [])

    def test_manage_rules_add_and_remove_save_errors_are_reported(self):
        app = gui.App("python coding", 1.0, rules_path=self.rules_path)
        app.rules.trust_app("gimp")
        app._on_manage_rules()
        dlg = self.mocks["dialogs"][0]
        content = dlg.get_content_area()
        scw = content.children[0]
        rules_box = scw.child
        add_row = content.children[1]
        status_label = content.children[2]
        _type_lbl, _kind_combo, _value_lbl, rule_entry, add_btn = add_row.children
        add_cb = [cb for sig, cb in add_btn.connected if sig == "clicked"][0]
        rule_entry.set_text("pytest")

        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            add_cb(add_btn)
        self.assertIn("Couldn't save rules", app.feedback.label)
        self.assertIn("Couldn't save rules", status_label.label)
        self.assertNotIn("pytest", app.rules.list_rules()["trusted_apps"])

        rm_btn = rules_box.children[0].children[1]
        rm_cb = [cb for sig, cb in rm_btn.connected if sig == "clicked"][0]
        with mock.patch.object(
            app.rules, "save", side_effect=OSError("read-only")
        ):
            rm_cb(rm_btn)
        self.assertIn("Couldn't save rules", app.feedback.label)
        self.assertIn("Couldn't save rules", status_label.label)
        self.assertIn("gimp", app.rules.list_rules()["trusted_apps"])

    def test_monitor_persist_error_warning_is_throttled(self):
        app = gui.App(
            "python coding",
            1.0,
            grace_sec=60.0,
            rules_path=self.rules_path,
        )
        sample = {
            "win_id": "0x1",
            "title": "python coding",
            "cls": "Alacritty",
            "proc": "python",
            "idle_ms": 50,
        }
        timestamps = iter([1000.0, 1001.0, 1061.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            mock.patch(
                "focus_guard.state.write_state",
                side_effect=OSError("disk full"),
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            app._on_sample(app._generation, sample)
            self.assertIn("Couldn't save Focus Guard data", app.feedback.label)
            app.feedback.set_label("sentinel")
            app._on_sample(app._generation, sample)
            self.assertEqual(app.feedback.label, "sentinel")
            app._on_sample(app._generation, sample)
            self.assertIn("Couldn't save Focus Guard data", app.feedback.label)


class TestManageRulesDialog(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()

    def test_labels_status_accessibility_and_empty_validation(self):
        app = gui.App("python coding", 1.0, rules_path=self.rules_path)
        app._on_manage_rules()
        dlg = self.mocks["dialogs"][0]
        content = dlg.get_content_area()
        add_row = content.children[1]
        status_label = content.children[2]
        self.assertEqual(status_label.get_accessible().name, "Rules status")
        self.assertTrue(status_label.get_accessible().description)

        type_lbl, kind_combo, value_lbl, rule_entry, add_btn = add_row.children
        self.assertEqual(type_lbl.label, "_Type:")
        self.assertIs(type_lbl.mnemonic_widget, kind_combo)
        self.assertEqual(value_lbl.label, "_Value:")
        self.assertIs(value_lbl.mnemonic_widget, rule_entry)
        self.assertEqual(kind_combo.get_accessible().name, "Rule type")
        self.assertEqual(rule_entry.get_accessible().name, "Rule value")
        self.assertEqual(add_btn.get_accessible().name, "Add rule")

        add_cb = [cb for sig, cb in add_btn.connected if sig == "clicked"][0]
        add_cb(add_btn)
        self.assertEqual(status_label.label, "Enter a rule value")
        self.assertEqual(app.feedback.label, "Enter a rule value")
        self.assertGreater(rule_entry.grab_focus_calls, 0)
        self.assertEqual(app.rules.list_rules()["trusted_apps"], [])

    def test_add_remove_update_status_and_restore_focus_and_scroll(self):
        app = gui.App("python coding", 1.0, rules_path=self.rules_path)
        app.rules.trust_app("gimp")
        app.rules.flag_app("steam")
        app.rules.trust_keyword("pytest")
        app._on_manage_rules()

        dlg = self.mocks["dialogs"][0]
        content = dlg.get_content_area()
        scw = content.children[0]
        rules_box = scw.child
        add_row = content.children[1]
        status_label = content.children[2]
        _type_lbl, kind_combo, _value_lbl, rule_entry, add_btn = add_row.children

        rows = rules_box.children
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            [r.children[1].get_accessible().name for r in rows],
            [
                "Remove trusted app: gimp",
                "Remove flagged app: steam",
                "Remove trusted keyword: pytest",
            ],
        )

        adj = scw.get_vadjustment()
        adj.set_upper(400.0)
        adj.set_page_size(100.0)
        adj.set_value(37.0)

        rm_steam = rows[1].children[1]
        steam_cb = [
            cb for sig, cb in rm_steam.connected if sig == "clicked"
        ][0]
        steam_cb(rm_steam)
        self.assertEqual(status_label.label, "Removed rule: steam")
        self.assertEqual(app.feedback.label, "Removed rule: steam")
        remaining_rows = rules_box.children
        self.assertEqual(len(remaining_rows), 2)
        # Next row (pytest) takes the removed row's index and focus.
        self.assertGreaterEqual(
            remaining_rows[1].children[1].grab_focus_calls, 1
        )
        self.assertEqual(adj.get_value(), 37.0)

        rm_pytest = remaining_rows[1].children[1]
        pytest_cb = [
            cb for sig, cb in rm_pytest.connected if sig == "clicked"
        ][0]
        pytest_cb(rm_pytest)
        self.assertEqual(status_label.label, "Removed rule: pytest")
        last_row = rules_box.children
        self.assertEqual(len(last_row), 1)
        # No next row: previous row (gimp) gets focus.
        self.assertGreaterEqual(last_row[0].children[1].grab_focus_calls, 1)

        rm_gimp = last_row[0].children[1]
        gimp_cb = [cb for sig, cb in rm_gimp.connected if sig == "clicked"][0]
        gimp_cb(rm_gimp)
        self.assertEqual(status_label.label, "Removed rule: gimp")
        self.assertEqual(rules_box.children[0].label, "No custom rules saved yet.")
        self.assertGreater(rule_entry.grab_focus_calls, 0)

        before_focus = rule_entry.grab_focus_calls
        kind_combo.set_active(2)  # Trust keyword
        rule_entry.set_text("pytest")
        add_cb = [cb for sig, cb in add_btn.connected if sig == "clicked"][0]
        add_cb(add_btn)
        self.assertEqual(status_label.label, "Added rule: pytest")
        self.assertEqual(app.feedback.label, "Added rule: pytest")
        self.assertGreater(rule_entry.grab_focus_calls, before_focus)
        self.assertIn("pytest", app.rules.list_rules()["trusted_keywords"])


class TestFirstRunHint(_HeadlessGuiMixin, unittest.TestCase):
    def _make_settings_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return os.path.join(tmp.name, "settings.json")

    def test_hint_visible_by_default_with_copy_and_accessibility(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        self.assertTrue(app.hint_card.visible)
        self.assertIn("fg-hint", app.hint_card.get_style_context().classes)
        self.assertEqual(app.hint_card.get_accessible().name, "First-run tips")
        self.assertTrue(app.hint_card.get_accessible().description)

        self.assertTrue(app.hint_dismiss_btn.can_focus)
        self.assertEqual(app.hint_dismiss_btn.label, "Got it")
        self.assertEqual(
            app.hint_dismiss_btn.tooltip_text, "Dismiss these first-run tips"
        )
        self.assertEqual(app.hint_dismiss_btn.get_accessible().name, "Got it")
        self.assertTrue(app.hint_dismiss_btn.get_accessible().description)

        labels = [lbl.label for lbl in self.mocks["labels"]]
        self.assertIn("Three things to know", labels)
        self.assertIn(
            "1. Type what you're working on, or pick a preset below — "
            "you can change it anytime.",
            labels,
        )
        self.assertIn(
            "2. Closing this window keeps Focus Guard running in the system "
            "tray. Use Quit (or Ctrl+Q) to stop it.",
            labels,
        )
        self.assertIn(
            "3. When it says you drifted, the 'Why?' line explains exactly "
            "what matched.",
            labels,
        )

    def test_hint_hidden_when_saved_dismissed(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        loaded = dict(gui.settings_store.DEFAULTS)
        loaded["first_run_hint_dismissed"] = True
        app = gui.App(
            "python terminal",
            1.0,
            rules_path=self._make_rules_path(),
            settings=loaded,
            settings_path=settings_path,
        )
        self.assertFalse(app.hint_card.visible)
        self.assertTrue(app.hint_card.no_show_all)

    def test_dismiss_hides_persists_and_survives_restart(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        loaded = dict(gui.settings_store.DEFAULTS)
        app = gui.App(
            "python terminal",
            1.0,
            rules_path=self._make_rules_path(),
            settings=loaded,
            settings_path=settings_path,
        )
        self.assertTrue(app.hint_card.visible)
        dismiss_cbs = [
            cb for sig, cb in app.hint_dismiss_btn.connected if sig == "clicked"
        ]
        self.assertEqual(len(dismiss_cbs), 1)
        dismiss_cbs[0](app.hint_dismiss_btn)
        self.assertFalse(app.hint_card.visible)
        self.assertTrue(app.hint_card.no_show_all)
        self.assertTrue(
            gui.settings_store.load_settings(settings_path)[
                "first_run_hint_dismissed"
            ]
        )

        reloaded = gui.settings_store.load_settings(settings_path)
        restarted = gui.App(
            "python terminal",
            1.0,
            rules_path=self._make_rules_path(),
            settings=reloaded,
            settings_path=settings_path,
        )
        self.assertFalse(restarted.hint_card.visible)
        self.assertTrue(restarted.hint_card.no_show_all)

    def test_show_first_run_tips_restores_hint_and_persists(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        settings_path = self._make_settings_path()
        loaded = dict(gui.settings_store.DEFAULTS)
        loaded["first_run_hint_dismissed"] = True
        app = gui.App(
            "python terminal",
            1.0,
            rules_path=self._make_rules_path(),
            settings=loaded,
            settings_path=settings_path,
        )
        self.assertIn(app.show_hint_btn, app.settings_btn.get_popover().child.children)
        self.assertEqual(
            app.show_hint_btn.get_accessible().name, "Show first-run tips"
        )
        self.assertFalse(app.hint_card.visible)
        show_cb = [
            cb for sig, cb in app.show_hint_btn.connected if sig == "clicked"
        ][0]
        show_cb(app.show_hint_btn)
        self.assertTrue(app.hint_card.visible)
        self.assertFalse(app.hint_card.no_show_all)
        # GTK show() does not show children skipped by an earlier show_all()
        # under no_show_all=True; the card must be shown with show_all().
        self.assertEqual(app.hint_card.show_all_calls, 1)
        self.assertFalse(
            gui.settings_store.load_settings(settings_path)[
                "first_run_hint_dismissed"
            ]
        )
        self.assertEqual(app.feedback.label, "First-run tips shown")

        # Compact mode still hides the hint until compact mode is turned off.
        app.compact_btn.set_active(True)
        app._on_compact_toggled(app.compact_btn)
        self.assertFalse(app.hint_card.visible)
        show_cb(app.show_hint_btn)
        self.assertFalse(app.hint_card.visible)
        self.assertEqual(app.hint_card.show_all_calls, 1)
        app.compact_btn.set_active(False)
        app._on_compact_toggled(app.compact_btn)
        self.assertTrue(app.hint_card.visible)
        self.assertEqual(app.hint_card.show_all_calls, 2)

    def test_compact_hides_hint_and_dismissal_wins_after_toggling(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        self.assertTrue(app.hint_card.visible)

        app.compact_btn.set_active(True)
        app._on_compact_toggled(app.compact_btn)
        self.assertFalse(app.hint_card.visible)
        app.compact_btn.set_active(False)
        app._on_compact_toggled(app.compact_btn)
        self.assertTrue(app.hint_card.visible)

        app._on_dismiss_hint()
        self.assertFalse(app.hint_card.visible)
        app.compact_btn.set_active(True)
        app._on_compact_toggled(app.compact_btn)
        app.compact_btn.set_active(False)
        app._on_compact_toggled(app.compact_btn)
        self.assertFalse(app.hint_card.visible)


class TestShowRequestActivation(_HeadlessGuiMixin, unittest.TestCase):
    def test_poll_show_request_presents_window_with_started_at_floor(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App(
            "python terminal",
            1.0,
            rules_path=self._make_rules_path(),
            started_at=123.0,
        )
        app.win.show_all.reset_mock()
        with mock.patch.object(
            gui.state, "consume_show_request", return_value=True
        ) as consume_mock:
            self.assertTrue(app._poll_show_request())
        consume_mock.assert_called_once_with(min_ts=123.0)
        app.win.show_all.assert_called_once_with()
        app.win.present.assert_called_once_with()

    def test_poll_show_request_without_request_does_not_present(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        app.win.reset_mock()
        with mock.patch.object(
            gui.state, "consume_show_request", return_value=False
        ):
            self.assertTrue(app._poll_show_request())
        app.win.show_all.assert_not_called()

    def test_poll_show_request_stops_when_destroyed(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        app = gui.App("python terminal", 1.0, rules_path=self._make_rules_path())
        app._stopped = True
        app.win.reset_mock()
        with mock.patch.object(
            gui.state, "consume_show_request", return_value=True
        ) as consume_mock:
            self.assertFalse(app._poll_show_request())
        consume_mock.assert_not_called()
        app.win.show_all.assert_not_called()

    def test_minimized_gtk_window_restored_by_show_request(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        with mock.patch.object(
            gui.App, "_init_tray", return_value={"kind": "status_icon"}
        ), mock.patch.object(
            gui.Gdk.Screen, "get_default", return_value=object()
        ), mock.patch.object(
            gui.state, "consume_show_request", return_value=True
        ), mock.patch.object(gui.Gdk, "CURRENT_TIME", 0, create=True):
            app = gui.App(
                "python terminal",
                1.0,
                rules_path=self._make_rules_path(),
                start_minimized=True,
            )
            app.win.reset_mock()
            app._poll_show_request()
        app.win.show_all.assert_called_once_with()
        app.win.present_with_time.assert_called_once_with(0)


class TestStateAndLockIntegration(_HeadlessGuiMixin, unittest.TestCase):
    def test_on_sample_writes_state_and_log_and_on_destroy_marks_stopped(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        rules_path = self._make_rules_path()
        state_dir = os.path.dirname(rules_path)
        state_file = os.path.join(state_dir, "state.json")
        log_file = os.path.join(state_dir, "log.jsonl")

        app = gui.App("python terminal", 1.0, rules_path=rules_path)
        sample = {
            "win_id": 123,
            "pid": os.getpid() + 1,
            "title": "python3 - terminal",
            "cls": "xfce4-terminal",
            "proc": "python3",
            "cwd": "/tmp",
            "idle_ms": 0,
        }
        app._on_sample(app._generation, sample)

        self.assertTrue(os.path.exists(state_file))
        with open(state_file, "r") as f:
            st = json.load(f)
        self.assertEqual(st["status"], "running")
        self.assertEqual(st["title"], "python3 - terminal")
        self.assertTrue(st["on_task"])

        self.assertTrue(os.path.exists(log_file))
        with open(log_file, "r") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["title"], "python3 - terminal")

        app._stopped = False
        app._on_destroy()
        with open(state_file, "r") as f:
            st_after = json.load(f)
        self.assertEqual(st_after["status"], "stopped")

    def test_main_when_lock_held_requests_show_and_returns_0(self):
        stderr = io.StringIO()
        loaded = dict(gui.settings_store.DEFAULTS)
        with (
            mock.patch.object(
                gui.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui.state, "acquire_lock", return_value=None),
            mock.patch.object(gui.state, "get_instance_kind", return_value="gui"),
            mock.patch.object(gui.state, "request_show") as request_mock,
            mock.patch.object(gui, "App") as app_cls,
            contextlib.redirect_stderr(stderr),
        ):
            rc = gui.main(["--task", "python coding"])
        self.assertEqual(rc, 0)
        request_mock.assert_called_once_with()
        app_cls.assert_not_called()
        self.assertEqual(stderr.getvalue(), "")

    def test_main_when_lock_held_and_show_request_fails_returns_1(self):
        stderr = io.StringIO()
        loaded = dict(gui.settings_store.DEFAULTS)
        with (
            mock.patch.object(
                gui.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui.state, "acquire_lock", return_value=None),
            mock.patch.object(gui.state, "get_instance_kind", return_value=""),
            mock.patch.object(
                gui.state, "request_show", side_effect=OSError("read-only")
            ),
            mock.patch.object(gui, "App") as app_cls,
            contextlib.redirect_stderr(stderr),
        ):
            rc = gui.main(["--task", "python coding"])
        self.assertEqual(rc, 1)
        app_cls.assert_not_called()
        self.assertIn("another instance is already running", stderr.getvalue())

    def test_main_when_lock_held_by_cli_reports_error_without_request(self):
        stderr = io.StringIO()
        loaded = dict(gui.settings_store.DEFAULTS)
        with (
            mock.patch.object(
                gui.settings_store, "load_settings", return_value=loaded
            ),
            mock.patch.object(gui.state, "acquire_lock", return_value=None),
            mock.patch.object(gui.state, "get_instance_kind", return_value="cli"),
            mock.patch.object(gui.state, "request_show") as request_mock,
            mock.patch.object(gui, "App") as app_cls,
            contextlib.redirect_stderr(stderr),
        ):
            rc = gui.main(["--task", "python coding"])
        self.assertEqual(rc, 1)
        request_mock.assert_not_called()
        app_cls.assert_not_called()
        self.assertIn("CLI monitor (focus-guard start)", stderr.getvalue())


class TestBugFixes(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App(
            "python coding",
            2.0,
            rules_path=self._make_rules_path(),
            notify_enabled=True,
            sound=False,
        )

    def test_end_break_while_paused_clears_paused_state(self):
        self.app._paused = True
        self.app.pause_btn.set_active(True)
        with (
            mock.patch.object(
                self.app.monitor, "snooze_remaining", side_effect=[120.0, 0.0]
            ),
            mock.patch.object(self.app.monitor, "cancel_snooze"),
        ):
            self.app._on_snooze_clicked()
        self.assertFalse(self.app._paused)
        self.assertFalse(self.app.pause_btn.get_active())
        self.assertEqual(self.app.hero_state.label, "ON TASK")

    def test_apply_task_while_paused_preserves_paused_visual_state(self):
        self.app._paused = True
        self.app.task_entry.set_text("rust compiler")
        self.app._apply_task(None)
        self.assertEqual(self.app.hero_state.label, "PAUSED")
        self.assertIn("fg-paused", self.app.hero_state.get_style_context().classes)

    def test_reevaluate_last_sample_skips_when_paused_or_snoozed(self):
        self.app._last_sample = {"win_id": "0x1", "proc": "firefox", "title": "YT"}
        with mock.patch.object(self.app.monitor, "reevaluate") as reeval_m:
            self.app._paused = True
            self.app._reevaluate_last_sample()
            reeval_m.assert_not_called()

            self.app._paused = False
            with mock.patch.object(
                self.app.monitor, "snooze_remaining", return_value=60.0
            ):
                self.app._reevaluate_last_sample()
            reeval_m.assert_not_called()

    def test_resume_from_pause_while_snoozed_shows_snoozed_and_syncs_btn(self):
        self.app._paused = True
        self.app.pause_btn.set_active(False)
        with mock.patch.object(
            self.app.monitor, "snooze_remaining", return_value=120.0
        ):
            self.app._on_pause_toggled(self.app.pause_btn)
        self.assertEqual(self.app.hero_state.label, "SNOOZED")
        self.assertIn("fg-snoozed", self.app.hero_state.get_style_context().classes)
        self.assertNotIn("fg-paused", self.app.hero_state.get_style_context().classes)
        self.assertEqual(self.app.snooze_btn.label, "End _Break")

        with mock.patch.object(
            self.app.monitor, "snooze_remaining", return_value=0.0
        ):
            self.app._update_tray_labels()
        self.assertEqual(self.app.snooze_btn.label, "_Break 5m")

    def test_notification_callbacks_start_snooze_and_capture_app(self):
        with (
            mock.patch.object(
                self.app.monitor, "snooze_remaining", return_value=100.0
            ),
            mock.patch.object(self.app.monitor, "cancel_snooze") as cancel_m,
        ):
            self.assertFalse(self.app._start_snooze())
            cancel_m.assert_not_called()

        self.app._last_sample = {"win_id": "0x2", "proc": "vim", "title": "code"}
        self.app._on_trust_app("firefox")
        self.assertIn("firefox", self.app.rules.list_rules()["trusted_apps"])
        self.assertNotIn("vim", self.app.rules.list_rules()["trusted_apps"])

    def test_dialogs_are_modal_and_guard_destroy_when_stopped(self):
        self.app._on_manage_rules()
        dlg = self.mocks["dialogs"][-1]
        self.assertEqual(
            dlg.flags,
            gui.Gtk.DialogFlags.MODAL | gui.Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )

        self.app._stopped = True
        with mock.patch.object(
            self.mocks["dialogs"][0].__class__, "destroy"
        ) as destroy_m:
            self.app._on_show_summary()
            destroy_m.assert_not_called()

    def test_on_destroy_idempotent_removes_timeout_and_destroys_win(self):
        with mock.patch.object(gui.GLib, "source_remove") as rm_m:
            self.app._on_destroy()
            rm_m.assert_called_once()
            self.app.win.destroy.assert_called_once()
            self.app._on_destroy()
            rm_m.assert_called_once()

    def test_init_tray_clears_items_when_backends_fail(self):
        with (
            mock.patch.object(
                gui.gi, "require_version", side_effect=ValueError("no indicator")
            ),
            mock.patch.object(
                gui.Gtk.StatusIcon,
                "new_from_icon_name",
                side_effect=RuntimeError("no status icon"),
            ),
        ):
            tray = self.app._init_tray()
        self.assertIsNone(tray)
        self.assertIsNone(self.app._tray_pause_item)
        self.assertIsNone(self.app._tray_snooze_item)


class TestUiUxImprovements(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.app = gui.App(
            "python terminal", 1.0, grace_sec=8.0, rules_path=self._make_rules_path()
        )

    def test_updates_button_opens_deb_download_and_falls_back(self):
        updates_btn = [b for b in self.mocks["buttons"] if b.label == "_Updates"][0]
        self.assertTrue(updates_btn.mnemonic)
        self.assertIn("latest .deb", updates_btn.tooltip_text)
        self.assertIn(
            "Download the latest .deb",
            updates_btn.get_accessible().description,
        )
        clicked_cbs = [
            cb for sig, cb in updates_btn.connected if sig == "clicked"
        ]
        self.assertEqual(len(clicked_cbs), 1)
        current_time = getattr(gui.Gdk, "CURRENT_TIME", 0)

        with (
            mock.patch.object(gui, "is_debian_family", return_value=True),
            mock.patch.object(
                gui.Gtk, "show_uri_on_window", return_value=True
            ) as show_uri,
        ):
            clicked_cbs[0](updates_btn)
        show_uri.assert_called_once_with(
            self.app.win, gui.LINUX_DEB_URL, current_time
        )
        self.assertIn("latest .deb", self.app.feedback.label)

        # Primary download link fails -> fall back to the Releases page.
        with (
            mock.patch.object(gui, "is_debian_family", return_value=True),
            mock.patch.object(
                gui.Gtk,
                "show_uri_on_window",
                side_effect=[False, True],
            ) as show_uri,
        ):
            clicked_cbs[0](updates_btn)
        self.assertEqual(
            [call.args[1] for call in show_uri.call_args_list],
            [gui.LINUX_DEB_URL, gui.RELEASES_URL],
        )
        self.assertIn("Releases page", self.app.feedback.label)

        with (
            mock.patch.object(gui, "is_debian_family", return_value=True),
            mock.patch.object(
                gui.Gtk,
                "show_uri_on_window",
                side_effect=RuntimeError("no handler"),
            ),
        ):
            clicked_cbs[0](updates_btn)
        self.assertIn("Could not open browser", self.app.feedback.label)

    def test_updates_button_non_debian_opens_releases_page(self):
        updates_btn = [b for b in self.mocks["buttons"] if b.label == "_Updates"][0]
        clicked_cb = [cb for sig, cb in updates_btn.connected if sig == "clicked"][0]
        current_time = getattr(gui.Gdk, "CURRENT_TIME", 0)
        with (
            mock.patch.object(gui, "is_debian_family", return_value=False),
            mock.patch.object(
                gui.Gtk, "show_uri_on_window", return_value=True
            ) as show_uri,
        ):
            self.assertTrue(clicked_cb(updates_btn))
        show_uri.assert_called_once_with(
            self.app.win, gui.RELEASES_URL, current_time
        )
        self.assertIn("Releases page", self.app.feedback.label)
        self.assertIn("Linux distribution", self.app.feedback.label)

    def test_is_debian_family_detects_os_release(self):
        cases = (
            ("ID=ubuntu\nID_LIKE=debian\n", True),
            ("ID=debian\nVERSION_CODENAME=bookworm\n", True),
            ('ID=linuxmint\nID_LIKE="ubuntu debian"\n', True),
            ("ID=fedora\nID_LIKE=\"rhel fedora\"\n", False),
            ("ID=arch\n", False),
            ("", False),
        )
        for content, expected in cases:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "os-release")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                self.assertIs(gui.is_debian_family(path), expected)
        self.assertFalse(
            gui.is_debian_family(
                os.path.join(tempfile.gettempdir(), "does-not-exist-os-release")
            )
        )

    def test_dirty_goal_state_toggles_apply_button_class_and_feedback(self):
        self.assertFalse(self.app.apply_btn.sensitive)
        self.assertNotIn(
            "suggested-action", self.app.apply_btn.get_style_context().classes
        )
        changed_cbs = [
            cb for sig, cb in self.app.task_entry.connected if sig == "changed"
        ]
        self.assertEqual(len(changed_cbs), 1)

        self.app.task_entry.set_text("rust compiler")
        changed_cbs[0](self.app.task_entry)
        self.assertTrue(self.app.apply_btn.sensitive)
        self.assertIn(
            "suggested-action", self.app.apply_btn.get_style_context().classes
        )
        self.assertEqual(
            self.app.feedback.label, "Unsaved goal — press Enter to apply"
        )

        self.app.task_entry.set_text("   ")
        changed_cbs[0](self.app.task_entry)
        self.assertTrue(self.app.apply_btn.sensitive)
        self.assertIn(
            "suggested-action", self.app.apply_btn.get_style_context().classes
        )
        self.assertIn("Enter what you're working on", self.app.feedback.label)

        self.app.task_entry.set_text("rust compiler")
        changed_cbs[0](self.app.task_entry)
        self.app._apply_task(None)
        self.assertFalse(self.app.apply_btn.sensitive)
        self.assertNotIn(
            "suggested-action", self.app.apply_btn.get_style_context().classes
        )
        self.assertEqual(self.app._active_task_text, "rust compiler")

    def test_tray_show_item_label_deiconify_present_with_time_and_hide_feedback(self):
        self.app.win.get_visible.return_value = True
        self.app._tray = self.app._init_tray()
        self.assertEqual(self.app._tray_show_item.label, "Hide Window")

        self.app.win.get_visible.return_value = False
        self.app._hide_to_tray()
        self.app.win.hide.assert_called_once_with()
        self.assertEqual(
            self.app.feedback.label,
            "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.",
        )
        self.assertEqual(self.app._tray_show_item.label, "Show Window")

        self.app.win.get_visible.return_value = True
        self.app._show_window()
        self.app.win.deiconify.assert_called_once_with()
        self.app.win.present_with_time.assert_called_once_with(
            getattr(gui.Gdk, "CURRENT_TIME", 0)
        )
        self.assertEqual(self.app._tray_show_item.label, "Hide Window")

    def test_hero_card_anchors_alert_banner_and_updates_semantic_icons(self):
        hero_frame = next(
            frame
            for frame in self.mocks["frames"]
            if self.app.grace_bar
            in getattr(getattr(frame, "child", None), "children", ())
        )
        hero_box = hero_frame.child
        self.assertIn(self.app.alert_banner, hero_box.children)
        self.assertGreater(
            hero_box.children.index(self.app.alert_banner),
            hero_box.children.index(self.app.grace_bar),
        )

        self.assertEqual(self.app.hero_icon.icon_name, "media-playback-pause")
        on_task = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "idle_ms": 100,
        }
        self.app._on_sample(self.app._generation, on_task)
        self.assertEqual(self.app.hero_icon.icon_name, "emblem-default")

        off_task = {
            "win_id": "0x2",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "url": "https://youtube.com",
            "idle_ms": 100,
        }
        timestamps = iter([1000.0, 1004.0, 1010.0])
        fake_time = types.SimpleNamespace(
            time=time.time,
            monotonic=lambda: next(timestamps),
            strftime=time.strftime,
        )
        with (
            mock.patch.object(gui, "time", fake_time),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, off_task)
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_icon.icon_name, "dialog-warning")
            self.app._on_sample(self.app._generation, off_task)
            self.assertEqual(self.app.hero_icon.icon_name, "dialog-error")

        self.app._on_snooze_clicked()
        self.assertEqual(self.app.hero_icon.icon_name, "appointment-soon")
        self.app._on_snooze_clicked()
        self.app.pause_btn.set_active(True)
        self.app._on_pause_toggled(self.app.pause_btn)
        self.assertEqual(self.app.hero_icon.icon_name, "media-playback-pause")

    def test_app_buttons_truncate_long_names_and_show_rule_state(self):
        long_proc = "very-long-application-name"
        self.app._last_sample = {
            "win_id": "0x5",
            "title": "Some Window",
            "cls": long_proc,
            "proc": long_proc,
            "idle_ms": 0,
        }
        self.app._update_app_buttons()
        self.assertEqual(
            self.app.trust_btn.label, f'_Trust "{long_proc[:17]}…"'
        )
        self.assertEqual(
            self.app.flag_btn.label, f'_Flag "{long_proc[:17]}…"'
        )

        self.app._on_trust_app()
        self.assertIn("Trusted ✓", self.app.trust_btn.label)
        self.assertNotIn("Flagged", self.app.flag_btn.label)

        self.app._on_flag_app()
        self.assertIn("Flagged", self.app.flag_btn.label)
        self.assertNotIn("Trusted ✓", self.app.trust_btn.label)

    def test_manage_rules_add_row_and_remove_reset_to_on_task_flag(self):
        self.app.rules.trust_app("gimp")
        self.app.rules.flag_app("steam")
        self.app._on_manage_rules()

        dlg = self.mocks["dialogs"][0]
        content = dlg.get_content_area()
        scw = content.children[0]
        rules_box = scw.child
        add_row = content.children[1]
        _type_lbl, kind_combo, _value_lbl, rule_entry, add_btn = add_row.children

        kind_combo.set_active(2)  # Trust keyword
        rule_entry.set_text("pytest")
        add_cbs = [cb for sig, cb in add_btn.connected if sig == "clicked"]
        add_cbs[0](add_btn)
        self.assertIn("pytest", self.app.rules.list_rules()["trusted_keywords"])

        # Removing trusted rule passes reset_to_on_task=False; flagged passes True
        with mock.patch.object(
            self.app, "_reevaluate_last_sample"
        ) as reeval_m:
            # First row is trusted_apps: gimp
            rm_trusted = rules_box.children[0].children[1]
            [cb for sig, cb in rm_trusted.connected if sig == "clicked"][0](
                rm_trusted
            )
            reeval_m.assert_called_with(reset_to_on_task=False)

            reeval_m.reset_mock()
            # Now first row is flagged_apps: steam
            rm_flagged = rules_box.children[0].children[1]
            [cb for sig, cb in rm_flagged.connected if sig == "clicked"][0](
                rm_flagged
            )
            reeval_m.assert_called_with(reset_to_on_task=True)

    def test_accel_group_wires_ctrl_p_ctrl_b_and_escape_hide(self):
        accel = self.mocks["accel_groups"][0]
        by_key = {(k, m): cb for k, m, _flags, cb in accel.bindings}

        kp, mp = gui.Gtk.accelerator_parse("<Control>p")
        kb, mb = gui.Gtk.accelerator_parse("<Control>b")
        ke, me = gui.Gtk.accelerator_parse("Escape")
        self.assertIn((kp, mp), by_key)
        self.assertIn((kb, mb), by_key)
        self.assertIn((ke, me), by_key)

        self.assertFalse(self.app._paused)
        self.assertTrue(by_key[(kp, mp)](accel, self.app.win, kp, mp))
        self.assertTrue(self.app._paused)

        self.assertTrue(by_key[(kb, mb)](accel, self.app.win, kb, mb))
        self.assertGreater(self.app.monitor.snooze_remaining(), 0.0)

        self.app._tray = None
        self.assertFalse(by_key[(ke, me)](accel, self.app.win, ke, me))
        self.app._tray = {"kind": "status_icon", "status_icon": _FakeStatusIcon()}
        self.assertTrue(by_key[(ke, me)](accel, self.app.win, ke, me))
        self.app.win.hide.assert_called_once_with()


class TestProductSenseImprovements(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()
        self.app = gui.App(
            "python terminal", 1.0, grace_sec=8.0, rules_path=self.rules_path
        )

    def test_no_window_diagnostic_for_wayland_and_missing_xprop(self):
        expected_diag = (
            "Why: X11 active window unavailable — Wayland is unsupported"
            " or x11-utils (xprop) is missing"
        )
        with mock.patch.object(
            self.app.monitor, "step", return_value={"kind": "no_window"}
        ):
            with (
                mock.patch.object(gui.shutil, "which", return_value=None),
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=False),
            ):
                self.app._on_sample(self.app._generation, {})
                self.assertEqual(self.app.why_label.label, expected_diag)

            with (
                mock.patch.object(gui.shutil, "which", return_value="/usr/bin/xprop"),
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=False),
            ):
                self.app._on_sample(self.app._generation, {})
                self.assertEqual(self.app.why_label.label, expected_diag)

            with (
                mock.patch.object(gui.shutil, "which", return_value="/usr/bin/xprop"),
                mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=False),
            ):
                self.app._on_sample(self.app._generation, {})
                self.assertEqual(self.app.why_label.label, "Why: No active window detected")

    def test_recovering_strayed_shows_confirming_on_grace_bar(self):
        sample = {
            "win_id": "0x1",
            "title": "python terminal",
            "cls": "xfce4-terminal",
            "proc": "bash",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        outcome = {
            "kind": "evaluated",
            "eval": {"on_task": True, "score": 1.0, "reason": "Matched: python"},
            "info": {
                "state": "strayed",
                "phase": "strayed",
                "on_task": True,
                "recovering": True,
                "off_task_sec": 0.0,
                "grace_sec": 8.0,
                "alert": False,
            },
            "trigger_alert": False,
            "state_changed": False,
            "snooze_resumed": False,
        }
        with mock.patch.object(self.app.monitor, "step", return_value=outcome):
            self.app._on_sample(self.app._generation, sample)
        self.assertTrue(self.app.grace_bar.visible)
        self.assertEqual(self.app.grace_bar.text, "Back on task — confirming…")

    def test_snooze_resumed_queues_low_urgency_notification_when_enabled(self):
        self.app.notify_enabled = True
        with mock.patch.object(
            self.app.monitor,
            "step",
            return_value={"kind": "no_window", "snooze_resumed": True},
        ):
            self.app._on_sample(self.app._generation, {})
        item = self.app._alert_q.get_nowait()
        self.assertEqual(item, ("Break ended — Focus Guard resumed", True, False, "low"))

        self.app.notify_enabled = False
        with mock.patch.object(
            self.app.monitor,
            "step",
            return_value={"kind": "no_window", "snooze_resumed": True},
        ):
            self.app._on_sample(self.app._generation, {})
        self.assertTrue(self.app._alert_q.empty())

    def test_format_session_text_uses_seconds_under_60s(self):
        self.app._focused_sec = 42.9
        self.app._off_sec = 5.0
        self.app._alert_count = 1
        self.assertEqual(
            self.app._format_session_text(),
            "Session: 42s focused · 5s off-task · 1 alert",
        )
        self.app._focused_sec = 125.0
        self.app._off_sec = 60.0
        self.app._alert_count = 2
        self.assertEqual(
            self.app._format_session_text(),
            "Session: 2m focused · 1m off-task · 2 alerts",
        )

    def test_break_duration_selector_updates_button_and_starts_selected_duration(self):
        self.assertEqual(self.app.snooze_combo.items, ["2m", "5m", "15m"])
        self.assertEqual(self.app.snooze_combo.get_active_text(), "5m")

        changed_cbs = [
            cb for sig, cb in self.app.snooze_combo.connected if sig == "changed"
        ]
        self.assertEqual(len(changed_cbs), 1)

        self.app.snooze_combo.set_active(0)  # 2m
        changed_cbs[0](self.app.snooze_combo)
        self.assertEqual(self.app.snooze_btn.label, "_Break 2m")

        with mock.patch.object(self.app.monitor, "start_snooze") as start_m:
            self.app._start_snooze()
            start_m.assert_called_once_with(120)
        self.assertEqual(self.app.hero_state.label, "SNOOZED (2m 00s)")
        self.assertEqual(
            self.app.feedback.label,
            "Break started (2m) — monitoring will auto-resume",
        )

        self.app.snooze_combo.set_active(2)  # 15m
        with (
            mock.patch.object(self.app.monitor, "snooze_remaining", return_value=0.0),
            mock.patch.object(self.app.monitor, "start_snooze") as start_m,
        ):
            self.app._on_snooze_clicked()
            start_m.assert_called_once_with(900)
        self.assertEqual(self.app.hero_state.label, "SNOOZED (15m 00s)")


class TestVisualDesignImprovements(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.rules_path = self._make_rules_path()
        self.app = gui.App(
            "python terminal", 1.0, grace_sec=8.0, rules_path=self.rules_path
        )

    def test_css_classes_and_typography_applied(self):
        self.assertIn("fg-snoozed", gui._HERO_CLASSES)
        for snippet in (
            b".fg-snoozed",
            b"@theme_base_color",
            b"@borders",
            b"0.80",
            b".fg-why",
            b".fg-meta",
            b".fg-mono",
            b"progressbar.fg-grace-bar progress",
            b"progressbar.fg-strayed-bar progress",
        ):
            self.assertIn(snippet, gui._CSS)
        self.assertIn("fg-why", self.app.why_label.get_style_context().classes)
        self.assertIn("fg-meta", self.app.session_label.get_style_context().classes)
        self.assertIn("fg-muted", self.app.session_label.get_style_context().classes)
        real_provider = gui.Gtk._real_mod.CssProvider()
        real_provider.load_from_data(gui._CSS)

    def test_hero_pill_halign_and_ctrl_box_separator(self):
        self.assertEqual(self.app.hero_state.halign, gui.Gtk.Align.START)
        ctrl_boxes = [
            b
            for b in self.mocks["boxes"]
            if self.app.pause_btn in b.children and self.app.trust_btn in b.children
        ]
        self.assertEqual(len(ctrl_boxes), 1)
        ctrl_box = ctrl_boxes[0]
        seps = [c for c in ctrl_box.children if isinstance(c, _FakeSeparator)]
        self.assertEqual(len(seps), 1)
        self.assertEqual(seps[0].orientation, gui.Gtk.Orientation.VERTICAL)
        self.assertGreater(
            ctrl_box.children.index(seps[0]),
            ctrl_box.children.index(self.app.snooze_combo),
        )
        self.assertLess(
            ctrl_box.children.index(seps[0]),
            ctrl_box.children.index(self.app.trust_btn),
        )

    def test_grace_bar_style_and_strayed_visibility(self):
        sample = {
            "win_id": "0x2",
            "title": "Cat Videos",
            "cls": "firefox",
            "proc": "firefox",
            "cwd": "/tmp",
            "url": None,
            "idle_ms": 100,
        }
        grace_outcome = {
            "kind": "evaluated",
            "eval": {"on_task": False, "score": 0.0, "reason": "Distraction"},
            "info": {
                "state": "grace",
                "phase": "grace",
                "on_task": False,
                "recovering": False,
                "off_task_sec": 3.0,
                "grace_sec": 8.0,
                "alert": False,
            },
            "trigger_alert": False,
            "state_changed": False,
            "snooze_resumed": False,
        }
        with mock.patch.object(self.app.monitor, "step", return_value=grace_outcome):
            self.app._on_sample(self.app._generation, sample)
        self.assertTrue(self.app.grace_bar.visible)
        self.assertIn("fg-grace-bar", self.app.grace_bar.get_style_context().classes)
        self.assertNotIn("fg-strayed-bar", self.app.grace_bar.get_style_context().classes)

        strayed_outcome = {
            "kind": "evaluated",
            "eval": {"on_task": False, "score": 0.0, "reason": "Distraction"},
            "info": {
                "state": "strayed",
                "phase": "strayed",
                "on_task": False,
                "recovering": False,
                "off_task_sec": 10.0,
                "grace_sec": 8.0,
                "alert": False,
            },
            "trigger_alert": False,
            "state_changed": True,
            "snooze_resumed": False,
        }
        with (
            mock.patch.object(self.app.monitor, "step", return_value=strayed_outcome),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.app._on_sample(self.app._generation, sample)
        self.assertFalse(self.app.grace_bar.visible)
        self.assertIn("fg-strayed-bar", self.app.grace_bar.get_style_context().classes)

    def test_snoozed_tray_icon_consistent_across_transitions(self):
        with mock.patch.object(self.app, "_update_tray") as tray_m:
            self.app._on_snooze_clicked()
            self.assertEqual(tray_m.call_args.kwargs["icon_name"], "appointment-soon")

            self.app.task_entry.set_text("rust compiler")
            with mock.patch.object(
                self.app.monitor, "snooze_remaining", return_value=120.0
            ):
                self.app._apply_task(None)
                self.assertEqual(
                    tray_m.call_args.kwargs["icon_name"], "appointment-soon"
                )

            with mock.patch.object(
                self.app.monitor,
                "step",
                return_value={"kind": "snoozed", "remaining_sec": 90.0},
            ):
                self.app._on_sample(self.app._generation, {})
                self.assertEqual(
                    tray_m.call_args.kwargs["icon_name"], "appointment-soon"
                )

    def test_compact_mode_toggle_accel_and_expander_sizing(self):
        self.assertEqual(self.app.scw.min_content_height, 140)
        self.assertEqual(
            self.app._vbox.child_packing[id(self.app.expander)], (False, False, 0)
        )
        notify_cbs = [
            cb
            for sig, cb in self.app.expander.connected
            if sig == "notify::expanded"
        ]
        self.assertEqual(len(notify_cbs), 1)
        self.app.expander.set_expanded(True)
        notify_cbs[0](self.app.expander, None)
        self.assertEqual(
            self.app._vbox.child_packing[id(self.app.expander)], (True, True, 0)
        )
        self.app.expander.set_expanded(False)
        notify_cbs[0](self.app.expander, None)
        self.assertEqual(
            self.app._vbox.child_packing[id(self.app.expander)], (False, False, 0)
        )

        accel = self.mocks["accel_groups"][0]
        by_key = {(k, m): cb for k, m, _flags, cb in accel.bindings}
        km, mm = gui.Gtk.accelerator_parse("<Control>m")
        self.assertIn((km, mm), by_key)

        self.assertTrue(self.app.preset_row.visible)
        self.assertTrue(self.app.fb_row.visible)
        self.assertTrue(self.app.expander.visible)
        self.assertTrue(self.app.hint_card.visible)

        self.assertTrue(by_key[(km, mm)](accel, self.app.win, km, mm))
        self.assertTrue(self.app.compact_btn.get_active())
        self.assertFalse(self.app.preset_row.visible)
        self.assertFalse(self.app.fb_row.visible)
        self.assertFalse(self.app.expander.visible)
        self.assertFalse(self.app.hint_card.visible)

        self.app.compact_btn.set_active(False)
        self.app._on_compact_toggled(self.app.compact_btn)
        self.assertTrue(self.app.preset_row.visible)
        self.assertTrue(self.app.fb_row.visible)
        self.assertTrue(self.app.expander.visible)
        self.assertTrue(self.app.hint_card.visible)

    def test_summary_dialog_uses_structured_sections_and_copy(self):
        now = time.time()
        with open(self.app.monitor._log_file, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now - 60.0, "on_task": True, "proc": "vim", "title": "editor"}) + "\n")
            f.write(json.dumps({"ts": now - 10.0, "on_task": True, "proc": "vim", "title": "editor"}) + "\n")
        self.app._on_show_summary()
        dlg = self.mocks["dialogs"][0]
        children = dlg.get_content_area().children
        self.assertEqual(children[0].label, "Copy summary")
        scw = children[1]
        self.assertIsInstance(scw, _FakeScrolledWindow)
        headings = [
            child.label
            for child in scw.child.children
            if isinstance(child, _FakeLabel)
        ]
        self.assertIn("Today", headings)
        self.assertIn("Last 7 days", headings)
        # No raw monospace blocks: rows are label/value boxes.
        self.assertTrue(
            any(isinstance(child, _FakeBox) for child in scw.child.children)
        )
        with mock.patch.object(
            self.app, "_copy_text", return_value=True
        ) as copy_m:
            cb = [c for sig, c in children[0].connected if sig == "clicked"][0]
            cb(children[0])
        copy_m.assert_called_once()
        self.assertIn("Copied focus summary", self.app.feedback.label)


if __name__ == "__main__":
    unittest.main()


class TestHelpChangelogAndTutorial(_HeadlessGuiMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.mocks = self._enter_gtk_patches(spawn_threads=False)
        self.settings_path = self._make_settings_path()
        self.app = gui.App(
            "python terminal",
            1.0,
            grace_sec=30.0,
            rules_path=self._make_rules_path(),
            settings=self._make_settings(),
            settings_path=self.settings_path,
        )

    def _make_settings_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return os.path.join(tmp.name, "settings.json")

    def _make_settings(self):
        loaded = dict(gui.settings_store.DEFAULTS)
        loaded["first_run_hint_dismissed"] = True
        return loaded

    def _new_dialog(self, callback):
        before = len(self.mocks["dialogs"])
        before_buttons = len(self.mocks["buttons"])
        callback()
        self.assertEqual(len(self.mocks["dialogs"]), before + 1)
        return self.mocks["dialogs"][-1], self.mocks["buttons"][before_buttons:]

    def _click(self, button):
        cbs = [cb for sig, cb in button.connected if sig == "clicked"]
        self.assertEqual(len(cbs), 1)
        return cbs[0](button)

    def test_version_title_chip_and_initial_hint_tour_controls(self):
        self.assertEqual(self.app.win.set_title.call_args[0][0], "focus-guard 0.5.1 — Ready")
        self.assertEqual(self.app.version_label.label, "v0.5.1")
        self.assertTrue(self.app.version_label.selectable)
        self.assertEqual(self.app.version_label.get_accessible().name, "Focus Guard version")
        self.assertEqual(self.app.hint_tour_btn.label, "_Take the tour")
        labels = [lbl.label for lbl in self.mocks["labels"]]
        self.assertIn(gui.FIRST_RUN_HINT_FIND_HELP, labels)
        self.assertIn("Tutorial…", [b.label for b in self.mocks["buttons"]])

    def test_help_menu_has_entries_and_opens_docs_changelog_about(self):
        self.assertEqual(self.app.help_btn.label, "_Help")
        for attr, label in (
            ("help_tutorial_btn", "Tutorial…"),
            ("help_faq_btn", "FAQ…"),
            ("help_shortcuts_btn", "Keyboard shortcuts…"),
            ("help_changelog_btn", "Changelog…"),
            ("help_docs_btn", "Documentation"),
            ("help_about_btn", "About Focus Guard…"),
        ):
            self.assertEqual(getattr(self.app, attr).label, label)
        with mock.patch.object(
            gui.Gtk, "show_uri_on_window", return_value=True
        ) as show_uri:
            self._click(self.app.help_docs_btn)
        show_uri.assert_called_once_with(
            self.app.win,
            gui.help_content.DOCS_URL,
            getattr(gui.Gdk, "CURRENT_TIME", 0),
        )

        dlg, _ = self._new_dialog(self.app._on_show_changelog)
        self.assertEqual(dlg.title, "Changelog")
        texts = [lbl.label for lbl in self.mocks["labels"]]
        self.assertTrue(any("Version 0.5.1" in t for t in texts))
        self.assertTrue(any("stable download" in t.lower() for t in texts))

        dlg, buttons = self._new_dialog(self.app._on_about)
        self.assertEqual(dlg.title, "About Focus Guard")
        about_texts = [lbl.label for lbl in self.mocks["labels"]]
        self.assertIn("Version 0.5.1", about_texts)
        self.assertIn("Offline · no telemetry", about_texts)
        self.assertIn("MIT License", about_texts)
        self.assertTrue(
            any(t.startswith("Data folder:") for t in about_texts)
        )
        copy_btn = [b for b in buttons if b.label == "Copy diagnostics"][0]
        with mock.patch.object(self.app, "_copy_text", return_value=True) as copy_m:
            self._click(copy_btn)
        copy_m.assert_called_once()
        text = copy_m.call_args[0][0]
        self.assertIn("Focus Guard 0.5.1", text)
        self.assertNotIn("python terminal", text)
        self.assertIn("Copied diagnostics", self.app.feedback.label)

        with mock.patch.object(
            gui.Gtk, "show_uri_on_window", return_value=True
        ) as show_uri:
            open_btn = [b for b in buttons if b.label == "Open data folder"][0]
            self._click(open_btn)
        self.assertTrue(show_uri.call_args[0][1].startswith("file://"))

    def test_tutorial_navigation_finish_persists_version(self):
        before = len(self.mocks["buttons"])
        self.app._on_show_tutorial()
        dlg = self.mocks["dialogs"][-1]
        buttons = self.mocks["buttons"][before:]
        self.assertEqual(dlg.title, "Tutorial — How Focus Guard works")
        self.assertEqual(self.app._tutorial_page, 0)
        next_btn = [b for b in buttons if b.label == "Next"][0]
        back_btn = [b for b in buttons if b.label == "Back"][0]
        skip_btn = [b for b in buttons if b.label == "Skip"][0]
        self.assertFalse(back_btn.sensitive)
        self._click(next_btn)
        self.assertEqual(self.app._tutorial_page, 1)
        self.assertEqual(next_btn.label, "Next")
        self.assertTrue(back_btn.sensitive)
        self._click(back_btn)
        self.assertEqual(self.app._tutorial_page, 0)
        for _ in range(5):
            self._click(next_btn)
        self.assertEqual(self.app._tutorial_page, 5)
        self.assertEqual(next_btn.label, "Finish")
        self._click(next_btn)
        self.assertEqual(
            gui.settings_store.load_settings(self.settings_path)[
                "tutorial_completed_version"
            ],
            gui.help_content.TUTORIAL_VERSION,
        )
        # Skip also marks the tutorial completed.
        before2 = len(self.mocks["buttons"])
        self.app._on_show_tutorial()
        buttons2 = self.mocks["buttons"][before2:]
        skip2 = [b for b in buttons2 if b.label == "Skip"][0]
        self._click(skip2)
        self.assertTrue(self.app._persist_setting("tutorial_completed_version", 1))

    def test_tutorial_never_autopens_and_f1_opens_it(self):
        self.assertEqual(len(self.mocks["dialogs"]), 0)
        self.assertTrue(self.app._accel_show_tutorial())
        self.assertEqual(self.mocks["dialogs"][-1].title, "Tutorial — How Focus Guard works")

    def test_faq_and_shortcuts_dialogs_have_content(self):
        dlg, _ = self._new_dialog(self.app._on_show_faq)
        self.assertEqual(dlg.title, "FAQ — Focus Guard")
        labels = [lbl.label for lbl in self.mocks["labels"]]
        for item in gui.help_content.FAQ_ITEMS:
            self.assertIn(item.question, labels)
        dlg, _ = self._new_dialog(self.app._on_show_shortcuts)
        self.assertEqual(dlg.title, "Keyboard shortcuts")
        labels = [lbl.label for lbl in self.mocks["labels"]]
        for sc in gui.help_content.SHORTCUTS:
            self.assertIn(sc.keys, labels)

    def test_d5_settings_headings_autostart_elapsed_and_log_empty_state(self):
        self.assertEqual(self.app.alerts_heading.label, "Alerts")
        self.assertEqual(self.app.startup_heading.label, "Startup")
        self.assertEqual(self.app.tips_heading.label, "Tips & Help")
        self.assertTrue(
            self.app.autostart_label.label.startswith("Autostart:")
        )
        self.assertEqual(self.app.elapsed_label.label, "Monitored 0s")
        self.app._update_elapsed(100.0)
        self.app._update_elapsed(161.0)
        self.assertEqual(self.app.elapsed_label.label, "Monitored 1m")
        self.assertTrue(self.app.log_empty_label.visible)
        self.app.items.append("item")
        self.app._update_log_empty_state()
        self.assertFalse(self.app.log_empty_label.visible)
        self.app.items.clear()
        self.app._update_log_empty_state()
        self.assertTrue(self.app.log_empty_label.visible)

    def test_quit_button_stops_cleanly(self):
        quit_btns = [b for b in self.mocks["buttons"] if b.label == "_Quit"]
        self.assertEqual(len(quit_btns), 1)
        self.assertIs(self.app.quit_btn, quit_btns[0])
        self.assertEqual(
            self.app.quit_btn.tooltip_text,
            "Stop monitoring and exit Focus Guard (Ctrl+Q)",
        )
        self.assertEqual(
            self.app.quit_btn.get_accessible().name, "Quit Focus Guard"
        )
        cbs = [cb for sig, cb in self.app.quit_btn.connected if sig == "clicked"]
        self.assertEqual(len(cbs), 1)
        cbs[0](self.app.quit_btn)
        self.assertTrue(self.app._stopped)

    def test_quit_guards_unsaved_goal_edit(self):
        self.app.task_entry.set_text("rust cargo")
        self.app._on_task_entry_changed()
        self.assertTrue(self.app._has_unsaved_goal_edit())

        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit", return_value=False
        ) as confirm:
            self.assertFalse(self.app._request_quit())
        confirm.assert_called_once()
        self.assertFalse(self.app._stopped)
        self.assertEqual(self.app.task_entry.get_text(), "rust cargo")
        self.assertEqual(
            self.app.feedback.label,
            "Unsaved goal — press Set Goal to apply or Esc to revert",
        )
        self.assertGreaterEqual(self.app.task_entry.grab_focus_calls, 1)

        quit_cb = [
            cb
            for sig, cb in self.app.quit_btn.connected
            if sig == "clicked"
        ][0]
        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit", return_value=False
        ):
            quit_cb(self.app.quit_btn)
        self.assertFalse(self.app._stopped)

        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit", return_value=True
        ) as confirm:
            self.assertTrue(self.app._request_quit())
        confirm.assert_called_once()
        self.assertTrue(self.app._stopped)

    def test_window_close_guards_unsaved_goal_when_not_hiding_to_tray(self):
        self.app.task_entry.set_text("rust cargo")
        self.app._on_task_entry_changed()
        self.app._tray = None

        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit", return_value=False
        ):
            self.assertTrue(self.app._on_delete_event())
        self.assertFalse(self.app._stopped)
        self.assertEqual(self.app.task_entry.get_text(), "rust cargo")
        self.assertIn("Unsaved goal", self.app.feedback.label)

        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit", return_value=True
        ):
            self.assertFalse(self.app._on_delete_event())

    def test_clean_goal_quits_without_confirmation(self):
        with mock.patch.object(
            self.app, "_confirm_discard_goal_edit"
        ) as confirm:
            self.assertTrue(self.app._request_quit())
        confirm.assert_not_called()
        self.assertTrue(self.app._stopped)

    def test_close_to_tray_setting_controls_window_close(self):
        chk = self.app.close_to_tray_chk
        self.assertEqual(chk.label, "Clos_e window hides to tray")
        self.assertTrue(chk.get_active())
        self.assertTrue(self.app._close_to_tray_enabled())
        self.app._tray = mock.Mock()
        self.app.win.hide.reset_mock()
        self.assertTrue(self.app._on_delete_event())
        self.app.win.hide.assert_called_once_with()
        self.assertEqual(self.app.feedback.label, "Minimized to tray — still monitoring. Click Quit or press Ctrl+Q to exit.")

        chk.set_active(False)
        self.app._on_close_to_tray_toggled(chk)
        self.assertFalse(self.app._close_to_tray_enabled())
        self.assertEqual(self.app.feedback.label, "Window close quits Focus Guard")
        loaded = gui.settings_store.load_settings(self.settings_path)
        self.assertFalse(loaded["close_to_tray"])
        self.assertFalse(self.app._on_delete_event())

        chk.set_active(True)
        self.app._on_close_to_tray_toggled(chk)
        self.assertTrue(self.app._close_to_tray_enabled())
        self.assertEqual(self.app.feedback.label, "Window close hides to tray")

    def test_feedback_severity_class_and_accessible_description(self):
        self.app._set_feedback("Saved", gui.FEEDBACK_SUCCESS)
        self.assertEqual(self.app.feedback.label, "Saved")
        self.assertIn(
            "fg-feedback-success",
            self.app.feedback.get_style_context().classes,
        )
        self.assertIn(
            "Success", self.app.feedback.get_accessible().description
        )
        self.mocks["timeout_add"].reset_mock()
        self.app._set_feedback("Could not save", gui.FEEDBACK_ERROR)
        self.assertIn(
            "fg-feedback-error",
            self.app.feedback.get_style_context().classes,
        )
        self.assertNotIn(
            "fg-feedback-success",
            self.app.feedback.get_style_context().classes,
        )
        self.assertIn("Error", self.app.feedback.get_accessible().description)
        self.mocks["timeout_add"].assert_not_called()
        self.app._set_feedback("")
        self.assertNotIn(
            "fg-feedback-error",
            self.app.feedback.get_style_context().classes,
        )
