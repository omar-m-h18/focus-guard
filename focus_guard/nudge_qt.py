"""Qt6 (PySide6) drift nudge card for Focus Guard on Windows."""

from PySide6 import QtCore, QtGui, QtWidgets

from . import icons

NUDGE_WIDTH = 420
NUDGE_MARGIN = 16

_NUDGE_QSS = """
QWidget#fgNudge {
    background-color: palette(window);
    border: 2px solid #cf222e;
    border-radius: 10px;
}
QLabel#fgNudgeHeader {
    font-size: 16pt;
    font-weight: bold;
}
QLabel#fgNudgeGoal {
    color: palette(placeholder-text);
}
QLabel#fgNudgeApp {
    font-size: 12pt;
    font-weight: 600;
}
QLabel#fgNudgeTitle {
    color: palette(placeholder-text);
    font-size: 9pt;
}
"""


class NudgeWindow(QtWidgets.QWidget):
    """Frameless always-on-top drift card that does not steal focus."""

    def __init__(self, on_back=None, on_trust=None, on_break=None, parent=None):
        super().__init__(parent)
        self._on_back = on_back
        self._on_trust = on_trust
        self._on_break = on_break
        self._visible = False

        self.setWindowTitle("Focus Guard — Drift nudge")
        self.setWindowFlags(
            QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("fgNudge")
        self.setStyleSheet(_NUDGE_QSS)
        self.setFixedWidth(NUDGE_WIDTH)
        self.setAccessibleName("Drift nudge card")

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        header_row = QtWidgets.QHBoxLayout()
        header_row.setSpacing(8)
        self._icon = QtWidgets.QLabel()
        shield_path = icons.base_icon_path()
        shield_icon = QtGui.QIcon(shield_path) if shield_path else QtGui.QIcon()
        if not shield_icon.isNull():
            self.setWindowIcon(shield_icon)
            self._icon.setPixmap(shield_icon.pixmap(24, 24))
        else:
            self._icon.setPixmap(
                self.style()
                .standardIcon(QtWidgets.QStyle.StandardPixmap.SP_MessageBoxWarning)
                .pixmap(24, 24)
            )
        header_row.addWidget(self._icon)
        self._header = QtWidgets.QLabel("")
        self._header.setObjectName("fgNudgeHeader")
        self._header.setWordWrap(True)
        self._header.setAccessibleName("Drift status")
        header_row.addWidget(self._header, 1)
        layout.addLayout(header_row)

        self._goal = QtWidgets.QLabel("")
        self._goal.setObjectName("fgNudgeGoal")
        self._goal.setWordWrap(True)
        layout.addWidget(self._goal)

        self._app = QtWidgets.QLabel("")
        self._app.setObjectName("fgNudgeApp")
        self._app.setWordWrap(True)
        self._app.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._app.setAccessibleName("Off-task application")
        layout.addWidget(self._app)

        self._why = QtWidgets.QLabel("")
        self._why.setWordWrap(True)
        self._why.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._why.setAccessibleName("Reason for drift alert")
        layout.addWidget(self._why)

        self._title = QtWidgets.QLabel("")
        self._title.setObjectName("fgNudgeTitle")
        self._title.setWordWrap(True)
        layout.addWidget(self._title)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        self._back_btn = QtWidgets.QPushButton("Back to task")
        self._back_btn.setToolTip("Dismiss this nudge until the next alert")
        self._back_btn.setAccessibleName("Back to task")
        self._back_btn.setAccessibleDescription(
            "Dismiss this nudge until the next alert"
        )
        self._back_btn.clicked.connect(self._handle_back)
        buttons.addWidget(self._back_btn)

        self._trust_btn = QtWidgets.QPushButton("Trust this app")
        self._trust_btn.setToolTip("Always treat the active application as on-task")
        self._trust_btn.setAccessibleName("Trust this app")
        self._trust_btn.setAccessibleDescription(
            "Always treat the active application as on-task"
        )
        self._trust_btn.clicked.connect(self._handle_trust)
        buttons.addWidget(self._trust_btn)

        buttons.addStretch(1)
        self._break_btn = QtWidgets.QPushButton("Take a 5m break")
        self._break_btn.setToolTip("Pause drift detection for a timed break")
        self._break_btn.setAccessibleName("Take a break")
        self._break_btn.setAccessibleDescription(
            "Pause drift detection for a timed break"
        )
        self._break_btn.clicked.connect(self._handle_break)
        buttons.addWidget(self._break_btn)
        layout.addLayout(buttons)

    def _handle_back(self, *_args):
        if callable(self._on_back):
            self._on_back()

    def _handle_trust(self, *_args):
        if callable(self._on_trust):
            self._on_trust()

    def _handle_break(self, *_args):
        if callable(self._on_break):
            self._on_break()

    def show_copy(self, copy):
        """Update the card with *copy*, place it top-right, and show it."""
        self._header.setText(copy.header)
        self._goal.setText(copy.goal)
        self._app.setText(copy.app_label)
        self._why.setText(copy.why)
        self._title.setText(copy.window_title)
        self._title.setVisible(bool(copy.window_title))
        self._back_btn.setText(copy.back_label)
        self._trust_btn.setText(copy.trust_label)
        trust_enabled = bool(getattr(copy, "trust_enabled", True))
        trust_hint = getattr(copy, "trust_hint", "") or (
            "Always treat the active application as on-task"
        )
        self._trust_btn.setEnabled(trust_enabled)
        self._trust_btn.setToolTip(trust_hint)
        self._trust_btn.setAccessibleName(
            copy.trust_label if trust_enabled else f"{copy.trust_label} (blocked)"
        )
        try:
            self._trust_btn.setAccessibleDescription(trust_hint)
        except Exception:
            pass
        self._break_btn.setText(copy.break_label)
        self.adjustSize()
        self._place_top_right()
        self.show()
        self.raise_()
        self._visible = True
        return True

    def focus_card(self):
        """Bring the card forward and focus its Back-to-task button."""
        if not self._visible:
            return False
        self.show()
        self.raise_()
        self.activateWindow()
        self._back_btn.setFocus(QtCore.Qt.FocusReason.ShortcutFocusReason)
        return True

    def _place_top_right(self):
        try:
            screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos())
            if screen is None:
                screen = QtGui.QGuiApplication.primaryScreen()
            if screen is None:
                return
            geo = screen.availableGeometry()
            x = max(geo.x(), geo.x() + geo.width() - self.width() - NUDGE_MARGIN)
            y = geo.y() + NUDGE_MARGIN
            self.move(x, y)
        except Exception:
            pass

    def hide(self):
        super().hide()
        self._visible = False
