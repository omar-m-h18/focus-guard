"""GTK3 drift nudge card for Focus Guard."""

from . import icons

NUDGE_WIDTH = 420
NUDGE_MARGIN = 16


def _add_style_class(widget, cls_name):
    ctx_fn = getattr(widget, "get_style_context", None)
    if ctx_fn is None:
        return
    try:
        ctx = ctx_fn()
    except Exception:
        return
    if ctx is not None:
        ctx.add_class(cls_name)


def _set_accessible_name(widget, name, description=None):
    acc_fn = getattr(widget, "get_accessible", None)
    if acc_fn is None:
        return
    try:
        acc = acc_fn()
    except Exception:
        return
    if acc is not None:
        acc.set_name(name)
        if description is not None:
            set_description = getattr(acc, "set_description", None)
            if callable(set_description):
                set_description(description)


def _set_label_text(label, text):
    setter = getattr(label, "set_label", None)
    if callable(setter):
        setter(text)
    else:
        label.set_text(text)


class NudgeWindow:
    """Small always-on-top drift card built with the passed GTK modules."""

    def __init__(self, gtk, gdk, on_back=None, on_trust=None, on_break=None):
        self._gtk = gtk
        self._gdk = gdk
        self._visible = False
        self._on_back = on_back
        self._on_trust = on_trust
        self._on_break = on_break

        win = gtk.Window()
        self._win = win
        win.set_title("Focus Guard — Drift nudge")
        base_icon = icons.base_icon_path()
        if base_icon:
            setter = getattr(win, "set_icon_from_file", None)
            if callable(setter):
                try:
                    setter(base_icon)
                except Exception:
                    pass
        for setter, value in (
            ("set_decorated", False),
            ("set_resizable", False),
            ("set_keep_above", True),
            ("set_skip_taskbar_hint", True),
            ("set_skip_pager_hint", True),
            ("set_accept_focus", True),
            ("set_focus_on_map", False),
        ):
            fn = getattr(win, setter, None)
            if callable(fn):
                fn(value)
        set_can_focus = getattr(win, "set_can_focus", None)
        if callable(set_can_focus):
            set_can_focus(True)
        try:
            win.set_type_hint(gdk.WindowTypeHint.NOTIFICATION)
        except Exception:
            pass
        try:
            win.set_default_size(NUDGE_WIDTH, -1)
        except Exception:
            pass
        _add_style_class(win, "fg-nudge-window")

        outer = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        outer.set_border_width(14)
        self._outer = outer
        win.add(outer)

        header_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        base_icon = icons.base_icon_path()
        new_from_file = getattr(gtk.Image, "new_from_file", None)
        if base_icon and callable(new_from_file):
            try:
                self._icon = new_from_file(base_icon)
                if hasattr(self._icon, "set_pixel_size"):
                    self._icon.set_pixel_size(24)
            except Exception:
                self._icon = gtk.Image.new_from_icon_name(
                    "dialog-warning", gtk.IconSize.LARGE_TOOLBAR
                )
        else:
            self._icon = gtk.Image.new_from_icon_name(
                "dialog-warning", gtk.IconSize.LARGE_TOOLBAR
            )
        header_row.pack_start(self._icon, False, False, 0)
        self._header = gtk.Label(label="")
        self._header.set_xalign(0.0)
        self._header.set_line_wrap(True)
        _add_style_class(self._header, "fg-nudge-header")
        _set_accessible_name(self._header, "Drift status")
        header_row.pack_start(self._header, True, True, 0)
        outer.pack_start(header_row, False, False, 0)

        self._goal = gtk.Label(label="")
        self._goal.set_xalign(0.0)
        self._goal.set_line_wrap(True)
        _add_style_class(self._goal, "fg-muted")
        outer.pack_start(self._goal, False, False, 0)

        self._app = gtk.Label(label="")
        self._app.set_xalign(0.0)
        self._app.set_line_wrap(True)
        self._app.set_selectable(True)
        self._app.set_can_focus(False)
        _add_style_class(self._app, "fg-nudge-app")
        _set_accessible_name(self._app, "Off-task application")
        outer.pack_start(self._app, False, False, 0)

        self._why = gtk.Label(label="")
        self._why.set_xalign(0.0)
        self._why.set_line_wrap(True)
        self._why.set_selectable(True)
        self._why.set_can_focus(False)
        _set_accessible_name(self._why, "Reason for drift alert")
        outer.pack_start(self._why, False, False, 0)

        self._title = gtk.Label(label="")
        self._title.set_xalign(0.0)
        self._title.set_line_wrap(True)
        _add_style_class(self._title, "fg-muted")
        no_show_all = getattr(self._title, "set_no_show_all", None)
        if callable(no_show_all):
            no_show_all(True)
        self._title.hide()
        outer.pack_start(self._title, False, False, 0)

        buttons = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self._back_btn = gtk.Button(label="Back to task")
        self._back_btn.set_can_focus(True)
        self._back_btn.connect("clicked", self._handle_back)
        _set_accessible_name(
            self._back_btn,
            "Back to task",
            "Dismiss this nudge until the next alert",
        )
        buttons.pack_start(self._back_btn, False, False, 0)

        self._trust_btn = gtk.Button(label="Trust this app")
        self._trust_btn.set_can_focus(True)
        self._trust_btn.connect("clicked", self._handle_trust)
        _set_accessible_name(
            self._trust_btn,
            "Trust this app",
            "Always treat the active application as on-task",
        )
        buttons.pack_start(self._trust_btn, False, False, 0)

        self._break_btn = gtk.Button(label="Take a 5m break")
        self._break_btn.set_can_focus(True)
        self._break_btn.connect("clicked", self._handle_break)
        _set_accessible_name(
            self._break_btn,
            "Take a break",
            "Pause drift detection for a timed break",
        )
        buttons.pack_end(self._break_btn, False, False, 0)
        outer.pack_start(buttons, False, False, 0)

    def _handle_back(self, *_args):
        if callable(self._on_back):
            self._on_back()
        return True

    def _handle_trust(self, *_args):
        if callable(self._on_trust):
            self._on_trust()
        return True

    def _handle_break(self, *_args):
        if callable(self._on_break):
            self._on_break()
        return True

    def show_copy(self, copy):
        """Update the card with *copy*, position it top-right, and show it."""
        _set_label_text(self._header, copy.header)
        _set_label_text(self._goal, copy.goal)
        _set_label_text(self._app, copy.app_label)
        _set_label_text(self._why, copy.why)
        _set_label_text(self._title, copy.window_title)
        _set_label_text(self._back_btn, copy.back_label)
        _set_label_text(self._trust_btn, copy.trust_label)
        trust_enabled = bool(getattr(copy, "trust_enabled", True))
        trust_hint = getattr(copy, "trust_hint", "") or (
            "Always treat the active application as on-task"
        )
        self._trust_btn.set_sensitive(trust_enabled)
        self._trust_btn.set_tooltip_text(trust_hint)
        _set_accessible_name(
            self._trust_btn,
            copy.trust_label if trust_enabled else f"{copy.trust_label} (blocked)",
            trust_hint,
        )
        _set_label_text(self._break_btn, copy.break_label)
        self._place_top_right()
        self._win.show_all()
        if copy.window_title:
            self._title.show()
        else:
            self._title.hide()
        self._visible = True
        return True

    def focus_card(self):
        """Present the card and focus its Back-to-task button on request."""
        if not self._visible:
            return False
        present = getattr(self._win, "present", None)
        if callable(present):
            try:
                present()
            except Exception:
                pass
        self._back_btn.grab_focus()
        return True

    def _place_top_right(self):
        try:
            screen = self._gdk.Screen.get_default()
            if screen is None:
                return
            monitor = None
            x = y = None
            display = self._gdk.Display.get_default()
            if display is not None:
                get_seat = getattr(display, "get_default_seat", None)
                if callable(get_seat):
                    seat = get_seat()
                    pointer = seat.get_pointer() if seat is not None else None
                    if pointer is not None:
                        pos = pointer.get_position()
                        if isinstance(pos, tuple) and len(pos) == 3:
                            first, px, py = pos
                            if px is not None and py is not None:
                                if isinstance(first, bool):
                                    if first:
                                        x, y = px, py
                                else:
                                    x, y = px, py
            if x is not None and hasattr(screen, "get_monitor_at_point"):
                monitor = screen.get_monitor_at_point(x, y)
            if monitor is None and hasattr(screen, "get_n_monitors"):
                n = screen.get_n_monitors()
                if n and n > 0:
                    monitor = screen.get_monitor(0)
            if monitor is None and hasattr(screen, "get_primary_monitor"):
                monitor = screen.get_primary_monitor()
            if monitor is None:
                return
            wa = monitor.get_workarea()
            x_pos = max(wa.x, wa.x + wa.width - NUDGE_WIDTH - NUDGE_MARGIN)
            y_pos = wa.y + NUDGE_MARGIN
            self._win.move(x_pos, y_pos)
        except Exception:
            pass

    def hide(self):
        try:
            self._win.hide()
        finally:
            self._visible = False

    def destroy(self):
        try:
            self._win.destroy()
        except Exception:
            pass
        finally:
            self._visible = False
