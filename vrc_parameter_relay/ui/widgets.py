"""Reusable UI pieces: flow layout, control cards, category boxes."""
from __future__ import annotations

import time
from typing import Any, Optional

from PySide6.QtCore import (
    QEvent, QMimeData, QObject, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QDrag, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout,
    QLineEdit, QMainWindow, QMenu, QPushButton, QSlider, QSpinBox, QStyle,
    QStyledItemDelegate, QToolButton, QTreeWidget, QVBoxLayout, QWidget, QWidgetItem,
)

from ..core import VRCFURY_GLOBAL_TIP, int_switch_values, vrcfury_tag
from ..finder import BlinkGate, ListHold
from .theme import CATEGORY_COLOR_LABELS, CATEGORY_PALETTE

SLIDER_STEPS = 1000
MIME_CONTROL = "application/x-vrc-parameter-relay-control"      # move existing card
MIME_PARAM = "application/x-vrc-parameter-relay-param"          # new control from dock
MIME_CATEGORY = "application/x-vrc-parameter-relay-category"    # reorder category
CONTROL_H = 34  # uniform height for every control widget on a card

# While a drag is running, drop targets show a half-transparent copy of the
# dragged thing at the prospective landing spot. The pixmap travels through
# this module-level slot (drags never cross the process boundary).
_GHOST_PIXMAP: Optional[QPixmap] = None


def register_drag_ghost(source: QPixmap) -> None:
    global _GHOST_PIXMAP
    ghost = QPixmap(source.size())
    ghost.setDevicePixelRatio(source.devicePixelRatio())
    ghost.fill(Qt.transparent)
    painter = QPainter(ghost)
    painter.setOpacity(0.5)
    painter.drawPixmap(0, 0, source)
    painter.end()
    _GHOST_PIXMAP = ghost


def clear_drag_ghost() -> None:
    global _GHOST_PIXMAP
    _GHOST_PIXMAP = None


def drag_ghost() -> Optional[QPixmap]:
    return _GHOST_PIXMAP


class ParamTree(QTreeWidget):
    """Parameter list whose rows can be dragged into category boxes."""

    def startDrag(self, actions) -> None:  # noqa: N802
        item = self.currentItem()
        if item is None:
            return
        name = item.data(0, Qt.UserRole)
        ptype = item.data(1, Qt.UserRole) or "Float"
        # preview of the control this drop would create
        kind = {"Bool": "toggle", "Int": "int"}.get(ptype, "slider")
        preview = ControlCard({"id": "__ghost__", "param": name, "ptype": ptype,
                               "kind": kind, "label": name.split("/")[-1]})
        pixmap = preview.grab()
        preview.deleteLater()
        register_drag_ghost(pixmap)
        mime = QMimeData()
        mime.setData(MIME_PARAM, f"{name}\n{ptype}".encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(20, 20))
        drag.exec(Qt.CopyAction)
        clear_drag_ghost()


class RowBlink(QStyledItemDelegate):
    """Lights a parameter's row up when its value changes and lets it fade, so
    the eye finds what just happened. For a list whose rows carry the
    parameter's name (Qt.UserRole, first column)."""

    FADE = 1.2      # seconds
    ALPHA = 150     # of the accent, right after the change

    def __init__(self, view, accent: str) -> None:
        super().__init__(view)
        self._view = view
        self._gate = BlinkGate()
        self._lit: dict[str, float] = {}    # name -> when it changed
        self.set_accent(accent)
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self._tick)
        view.setItemDelegate(self)

    def set_accent(self, accent: str) -> None:
        self._color = QColor(accent)

    def hit(self, name: str, ptype: str) -> None:
        """`name` changed (its row is in the list right now)."""
        if self._gate.hit(name, ptype) and self._view.isVisible():
            self._lit[name] = time.monotonic()
            if not self._timer.isActive():
                self._timer.start()

    def level(self, name: str) -> float:
        """1 right after a change, down to 0 (dark)."""
        at = self._lit.get(name)
        return 0.0 if at is None else max(0.0, 1.0 - (time.monotonic() - at) / self.FADE)

    def _tick(self) -> None:
        self._lit = {name: at for name, at in self._lit.items() if self.level(name) > 0}
        self._view.viewport().update()
        if not self._lit:
            self._timer.stop()

    def paint(self, painter, option, index) -> None:
        level = self.level(index.siblingAtColumn(0).data(Qt.UserRole)) if self._lit else 0
        if level <= 0:
            super().paint(painter, option, index)
            return
        color = QColor(self._color)
        if option.state & QStyle.State_Selected:    # its own background would cover it
            super().paint(painter, option, index)
            color.setAlpha(int(self.ALPHA * level / 2))
            painter.fillRect(option.rect, color)
        else:
            color.setAlpha(int(self.ALPHA * level))
            painter.fillRect(option.rect, color)
            super().paint(painter, option, index)


class PointerHold(QObject):
    """finder.ListHold for a list view: `holding()` while the mouse is busy
    over it, so nothing re-sorts under a double-click or a drag."""

    _EVENTS = (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
               QEvent.MouseButtonDblClick)

    def __init__(self, view) -> None:
        super().__init__(view)
        self._hold = ListHold()
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def eventFilter(self, _obj, event) -> bool:  # noqa: N802
        if event.type() in self._EVENTS:
            self._hold.touch()
        return False

    def holding(self) -> bool:
        return self._hold.holding()


class TipToast(QFrame):
    """A quiet notice that fades in at the bottom of the window and goes
    away by itself - a tip shown once, not a dialog to click away. It lives
    inside the window, never as a window of its own, so a VR overlay that
    captures the window shows it too. The mouse over it keeps it up."""

    FADE_MS = 220
    AFTER_HOVER_MS = 6000

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("TipToast")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 12, 12)
        lay.setSpacing(14)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.title = QLabel(objectName="TipTitle")
        self.title.setWordWrap(True)
        self.body = QLabel(objectName="TipBody")
        self.body.setWordWrap(True)
        text.addWidget(self.title)
        text.addWidget(self.body)
        lay.addLayout(text, 1)
        self.ok_btn = QPushButton("Got it", objectName="TipBtn")
        self.ok_btn.setCursor(Qt.PointingHandCursor)
        self.ok_btn.clicked.connect(self.dismiss)
        lay.addWidget(self.ok_btn, 0, Qt.AlignVCenter)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.dismiss)
        self._effect = QGraphicsOpacityEffect(self, opacity=0.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(self.FADE_MS)
        self._fade.finished.connect(self._faded)
        self._leaving = False
        parent.installEventFilter(self)  # follow the window's size
        self.hide()

    def show_tip(self, title: str, text: str, ms: int = 20000) -> None:
        self.title.setText(title)
        self.body.setText(text)
        self._leaving = False
        self._place()
        self.raise_()
        self.show()
        self._fade_to(1.0)
        self._timer.start(ms)

    def dismiss(self) -> None:
        self._timer.stop()
        if self.isVisible() and not self._leaving:
            self._leaving = True
            self._fade_to(0.0)

    def _fade_to(self, opacity: float) -> None:
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(opacity)
        self._fade.start()

    def _faded(self) -> None:
        if self._leaving:
            self.hide()
            self._leaving = False

    def _place(self) -> None:
        """Bottom centre of the window, above its status bar."""
        parent = self.parentWidget()
        width = max(240, min(520, parent.width() - 32))
        self.setFixedWidth(width)
        height = self.layout().totalHeightForWidth(width)
        bottom = 0
        if isinstance(parent, QMainWindow) and parent.statusBar().isVisible():
            bottom = parent.statusBar().height()
        self.setFixedHeight(height)
        self.move((parent.width() - width) // 2, parent.height() - bottom - height - 16)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.parentWidget() and event.type() == QEvent.Resize and self.isVisible():
            self._place()
        return False

    def enterEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()  # reading it: stay
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self.isVisible() and not self._leaving:
            self._timer.start(self.AFTER_HOVER_MS)
        super().leaveEvent(event)


class Spotlight(QFrame):
    """An outline that blinks around a widget so the eye lands on it — where
    What's new's "Take me there" leads. Drawn over the window, not on the
    widget itself, so any button or field can be pointed at whatever its own
    style sheet says. Clicks go through it."""

    # (ms from the jump, lit?): lit, out for a blink, lit again, gone —
    # one beat pulls the eye without being a flashing light (OGP's timing)
    BEATS = ((0, True), (450, False), (700, True), (2400, False))
    PAD = 5

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Spotlight")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.target: Optional[QWidget] = None
        self._run = 0   # a newer point_at cancels the beats of an older one
        self.hide()

    def point_at(self, target: QWidget, accent: str) -> None:
        self.target = target
        self.setStyleSheet(
            f"#Spotlight {{ border: 2px solid {accent}; border-radius: 10px; "
            f"background: rgba(49,242,114,0.10); }}")
        self._run += 1
        for at_ms, lit in self.BEATS:
            QTimer.singleShot(at_ms, lambda run=self._run, lit=lit: self._beat(run, lit))

    def _beat(self, run: int, lit: bool) -> None:
        if run != self._run:
            return
        if not lit or self.target is None or not self.target.isVisible():
            self.hide()
            return
        window = self.parentWidget()
        spot = self.target.mapTo(window, QPoint(0, 0))
        self.setGeometry(QRect(spot, self.target.size()).adjusted(
            -self.PAD, -self.PAD, self.PAD, self.PAD))
        self.raise_()
        self.show()


def block_question(guest: dict, restart: str = "restart the app") -> tuple[str, str, str]:
    """(title, what happens, who else is affected) for Block's confirmation.
    `guest` is an entry of the guests event's list (GuestServer._guest_list).
    The admin panel words it the same way (admin.js blockQuestion)."""
    name = guest.get("name") or "this guest"
    address, browser = bool(guest.get("address")), bool(guest.get("browser"))
    if address and browser:
        where = " from this browser or this internet address"
        escape = "With another browser on another network they could join again."
    elif browser:
        where = " from this browser"
        escape = "In another browser or on another device they could join again."
    elif address:
        where = " from this internet address"
        escape = "From another internet address they could join again."
    else:   # a fixed-link page from before Block existed: nothing to hold on to
        where = ""
        escape = "Their page is an older version, so a reload lets them back in."
    text = (f"They're disconnected and can't rejoin{where} until you unblock "
            f"them or {restart}. {escape}")
    others = guest.get("same_address") or []
    also = (f"Also on that internet address: {', '.join(others)}. They stay "
            "connected, but couldn't rejoin either." if others else "")
    return f"Block {name}?", text, also


class GuestPanel(QFrame):
    """Who's connected, dropping down from the guests chip: per guest
    ✕ Disconnect and ⊘ Block, and the blocked list with Unblock. Block asks
    first, right here. Lives inside the window like TipToast — never a
    window of its own — so a VR overlay that captures the window shows it.
    A click anywhere else or Esc closes it."""

    kick = Signal(int)
    block = Signal(int)
    unblock = Signal(int)
    WIDTH = 400

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("GuestPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._body: Optional[QWidget] = None   # rebuilt whole on every change
        self._lay = QVBoxLayout()
        self._guests: list = []
        self._blocked: list = []
        self._asking: Optional[dict] = None   # the guest Block is asking about
        self._anchor: Optional[QWidget] = None
        self.hide()

    # -- public -----------------------------------------------------------------

    def toggle(self, anchor: QWidget) -> None:
        if self.isVisible():
            self.close_panel()
            return
        self._anchor = anchor
        self._asking = None
        self._rebuild()
        self.raise_()
        self.show()
        QApplication.instance().installEventFilter(self)

    def close_panel(self) -> None:
        QApplication.instance().removeEventFilter(self)
        self._asking = None
        self.hide()

    def set_guests(self, guests: list, blocked: list) -> None:
        self._guests, self._blocked = list(guests), list(blocked)
        if self._asking is not None and not any(
                g.get("id") == self._asking.get("id") for g in self._guests):
            self._asking = None   # they left while Block was asking
        if self.isVisible():
            self._rebuild()

    # -- drawing ----------------------------------------------------------------

    def _rebuild(self) -> None:
        """A fresh body, shown before measuring: widgets added to a panel
        that is already on screen would only show on the next pass, and be
        left out of its height."""
        if self._body is not None:
            self._body.hide()
            self._body.deleteLater()   # its button may be mid-click
        self._body = QWidget(self)
        self._lay = QVBoxLayout(self._body)
        self._lay.setContentsMargins(12, 10, 12, 12)
        self._lay.setSpacing(6)
        if self._asking is not None:
            self._build_question(self._asking)
        else:
            self._build_list()
        self.layout().addWidget(self._body)
        self._body.show()
        self._place()

    def _build_list(self) -> None:
        self._lay.addWidget(QLabel("CONNECTED", objectName="GuestHead"))
        if not self._guests:
            self._lay.addWidget(QLabel("No guests connected", objectName="GuestNote"))
        for guest in self._guests:
            name = QLabel(guest.get("name", ""), objectName="GuestName")
            name.setToolTip("On the fixed link" if guest.get("via") == "fixed"
                            else "On the web link")
            kick = QPushButton("✕ Disconnect", objectName="GuestBtn")
            kick.setToolTip("Send them away now. A reload of their page brings them back.")
            kick.setCursor(Qt.PointingHandCursor)
            kick.clicked.connect(lambda _=False, gid=guest["id"]: self.kick.emit(gid))
            block = QPushButton("⊘ Block", objectName="GuestBlock")
            block.setToolTip("Send them away and keep them out for now (asks first).")
            block.setCursor(Qt.PointingHandCursor)
            block.clicked.connect(lambda _=False, g=guest: self._ask(g))
            self._lay.addLayout(_row(name, kick, block))
        if self._blocked:
            self._lay.addSpacing(4)
            self._lay.addWidget(QLabel("BLOCKED · UNTIL THE APP RESTARTS",
                                       objectName="GuestHead"))
            for entry in self._blocked:
                name = QLabel(entry.get("name", ""), objectName="GuestBlockedName")
                lift = QPushButton("Unblock", objectName="GuestBtn")
                lift.setToolTip("Let them join again")
                lift.setCursor(Qt.PointingHandCursor)
                lift.clicked.connect(lambda _=False, bid=entry["id"]: self.unblock.emit(bid))
                self._lay.addLayout(_row(name, lift))

    def _build_question(self, guest: dict) -> None:
        title, text, also = block_question(guest)
        ask = QLabel(title, objectName="GuestAsk")
        ask.setWordWrap(True)
        self._lay.addWidget(ask)
        for line in (text, also):
            if line:
                label = QLabel(line, objectName="GuestNote")
                label.setWordWrap(True)
                self._lay.addWidget(label)
        cancel = QPushButton("Cancel", objectName="GuestBtn")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self._cancel)
        confirm = QPushButton("⊘ Block", objectName="GuestBlock")
        confirm.setCursor(Qt.PointingHandCursor)
        confirm.clicked.connect(lambda: self._confirm(guest))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        self._lay.addSpacing(4)
        self._lay.addLayout(buttons)

    def _ask(self, guest: dict) -> None:
        self._asking = guest
        self._rebuild()

    def _cancel(self) -> None:
        self._asking = None
        self._rebuild()

    def _confirm(self, guest: dict) -> None:
        self._asking = None
        self.block.emit(int(guest["id"]))
        self._rebuild()

    def _place(self) -> None:
        """Under the chip, kept inside the window."""
        parent = self.parentWidget()
        width = min(self.WIDTH, parent.width() - 16)
        self.setFixedWidth(width)
        # the list has nothing that wraps: no height-for-width there (Qt
        # would answer -1 plus the frame)
        lay = self.layout()
        self.setFixedHeight(lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                            else lay.totalSizeHint().height())
        if self._anchor is not None:
            spot = self._anchor.mapTo(parent, QPoint(0, self._anchor.height() + 6))
        else:
            spot = QPoint(8, 8)
        self.move(max(8, min(spot.x(), parent.width() - width - 8)), spot.y())

    # -- closing on a click elsewhere / Esc -----------------------------------------

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if not self.isVisible():
            return False
        kind = event.type()
        if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.close_panel()
            return True
        if kind == QEvent.MouseButtonPress:
            spot = event.globalPosition().toPoint()
            inside = self.rect().contains(self.mapFromGlobal(spot))
            on_chip = self._anchor is not None and self._anchor.rect().contains(
                self._anchor.mapFromGlobal(spot))
            if not inside and not on_chip:   # the chip's own click toggles it
                self.close_panel()
        elif kind == QEvent.Resize and obj is self.parentWidget():
            self._place()
        return False


def _row(label: QLabel, *buttons: QPushButton) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(label, 1)
    for button in buttons:
        row.addWidget(button)
    return row


class FlowLayout(QLayout):
    """Left-to-right wrap layout (from the Qt flow layout example)."""

    def __init__(self, parent: Optional[QWidget] = None, margin: int = 14, spacing: int = 12) -> None:
        super().__init__(parent)
        self._items: list[QWidgetItem] = []
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing

    def addItem(self, item) -> None:
        self._items.append(item)

    def insert_widget(self, index: int, widget: QWidget) -> None:
        """Add a widget at a specific position (used for the drop ghost)."""
        self.addWidget(widget)  # appends + reparents
        self._items.insert(index, self._items.pop())
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), dry=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, dry=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if item.isEmpty():
                continue  # hidden widgets (e.g. a card mid-drag) take no space
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _arrange(self, rect: QRect, dry: bool) -> int:
        m = self.contentsMargins()
        x, y = rect.x() + m.left(), rect.y() + m.top()
        line_height = 0
        right = rect.right() - m.right()
        for item in self._items:
            if item.isEmpty():
                continue  # hidden widgets (e.g. a card mid-drag) take no space
            hint = item.sizeHint()
            if x + hint.width() > right and line_height > 0:
                x = rect.x() + m.left()
                y += line_height + self._spacing
                line_height = 0
            if not dry:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_height = max(line_height, hint.height())
        return y + line_height + m.bottom() - rect.y()


class _BoardSpinBox(QSpinBox):
    """Stepper that ignores the mouse wheel: scrolling the board over a card
    used to spin the value instead — and send every step to VRChat."""

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)  # no focus grab by wheel either

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()  # falls through to the board's scroll area


class _BoardSlider(QSlider):
    """Slider that ignores the mouse wheel, for the same reason."""

    def __init__(self) -> None:
        super().__init__(Qt.Horizontal)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class ControlCard(QFrame):
    """One control on the board. Draggable between categories."""

    set_value = Signal(str, object)          # control_id, value
    edit_requested = Signal(str)             # control_id
    repoint_requested = Signal(str)          # control_id
    remove_requested = Signal(str)

    def __init__(self, control: dict[str, Any], value: Any = None,
                 missing: bool = False) -> None:
        super().__init__()
        self.control = control
        # the avatar doesn't have this card's parameter (anymore)
        self.missing = missing
        self.setObjectName("Card")
        self.setProperty("missing", missing)
        self.setFixedWidth(210)
        self._updating = False
        self._invert = bool(control.get("invert"))
        # Int toggle / hold button: ON means "parameter == this value"
        self._on_value: Optional[int] = None
        if control.get("ptype") == "Int" and control["kind"] in ("toggle", "button"):
            self._on_value = int_switch_values(control)[0]
        self._press_pos: QPoint | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 8, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        grip = QLabel("⠿")
        grip.setObjectName("CardGrip")
        grip.setToolTip("Drag to another category")
        grip.setCursor(Qt.OpenHandCursor)
        top.addWidget(grip)
        self.label = QLabel(control.get("label") or control["param"])
        self.label.setObjectName("CardLabel")
        self.label.setToolTip(f'{control["param"]}  ({control["ptype"]})')
        top.addWidget(self.label, 1)
        if self._invert:
            inv_mark = QLabel("⇄", objectName="CardInv")
            inv_mark.setToolTip("Inverted — ON sends the parameter OFF")
            top.addWidget(inv_mark)
        if self._on_value is not None:
            on, off = int_switch_values(control)
            val_mark = QLabel(f"={on}", objectName="CardValue")
            val_mark.setToolTip(
                f'{"ON" if control["kind"] == "toggle" else "Holding"} sets '
                f'{control["param"]} to {on}, '
                f'{"OFF" if control["kind"] == "toggle" else "letting go"} sets it to {off}')
            top.addWidget(val_mark)
        menu_btn = QToolButton()
        menu_btn.setObjectName("CardMenu")
        menu_btn.setText("⋯")
        menu_btn.setCursor(Qt.PointingHandCursor)
        menu_btn.clicked.connect(self._show_menu)
        top.addWidget(menu_btn)
        root.addLayout(top)

        kind = control["kind"]
        self.value_label: Optional[QLabel] = None
        if kind == "toggle":
            self._build_toggle(root)
        elif kind == "button":
            self._build_button(root)
        elif kind == "slider":
            self._build_slider(root)
        else:
            self._build_int(root)

        if value is not None:
            self.update_value(value)
        if missing:
            tip = (f'{control["param"]} isn\'t on this avatar anymore.\n'
                   "Drop a parameter from the list onto this card, or use\n"
                   "⋯ → Change parameter…, to point it at another one.")
            if vrcfury_tag(control["param"]):
                tip += "\n\n" + VRCFURY_GLOBAL_TIP
            self.setToolTip(tip)
            self.label.setToolTip(tip)
            for kind in (QPushButton, QSlider, QSpinBox):
                for widget in self.findChildren(kind):
                    widget.setEnabled(False)   # sending it would do nothing

    def set_drop_target(self, on: bool) -> None:
        """Outline the card while a parameter dragged over it would land here."""
        if bool(self.property("droptarget")) == on:
            return
        self.setProperty("droptarget", on)
        self.style().unpolish(self)
        self.style().polish(self)

    # -- builders -----------------------------------------------------------

    def _build_toggle(self, root: QVBoxLayout) -> None:
        self.switch = QPushButton("OFF")
        self.switch.setObjectName("Switch")
        self.switch.setCheckable(True)
        self.switch.setCursor(Qt.PointingHandCursor)
        self.switch.setFixedHeight(CONTROL_H)
        self.switch.toggled.connect(self._on_toggle)
        root.addWidget(self.switch)

    def _on_toggle(self, checked: bool) -> None:
        self.switch.setText("ON" if checked else "OFF")
        if not self._updating:
            self.set_value.emit(self.control["id"], checked)

    def _build_button(self, root: QVBoxLayout) -> None:
        btn = QPushButton("Hold")
        btn.setObjectName("Push")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(CONTROL_H)
        btn.pressed.connect(lambda: self.set_value.emit(self.control["id"], True))
        btn.released.connect(lambda: self.set_value.emit(self.control["id"], False))
        root.addWidget(btn)

    def _build_slider(self, root: QVBoxLayout) -> None:
        self.vmin = float(self.control.get("min", 0))
        self.vmax = float(self.control.get("max", 1))
        self.slider = _BoardSlider()
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.setFixedHeight(CONTROL_H)
        self.value_label = QLabel("–")
        self.value_label.setObjectName("CardValue")
        self.value_label.setFixedWidth(36)
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._throttle = QTimer(self, interval=60, singleShot=True)
        self._throttle.timeout.connect(self._send_slider)
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.sliderReleased.connect(self._send_slider)
        row = QHBoxLayout()  # value sits beside the slider so all cards match height
        row.setSpacing(6)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value_label)
        root.addLayout(row)

    def _slider_float(self) -> float:
        return self.vmin + (self.slider.value() / SLIDER_STEPS) * (self.vmax - self.vmin)

    def _on_slider(self) -> None:
        v = self._slider_float()
        self.value_label.setText(f"{v:.2f}")
        if not self._updating and not self._throttle.isActive():
            self._throttle.start()

    def _send_slider(self) -> None:
        if not self._updating:
            self.set_value.emit(self.control["id"], self._slider_float())

    def _build_int(self, root: QVBoxLayout) -> None:
        row = QHBoxLayout()
        self.spin = _BoardSpinBox()
        self.spin.setRange(int(self.control.get("min", 0)), int(self.control.get("max", 255)))
        self.spin.setButtonSymbols(QSpinBox.PlusMinus)
        self.spin.setFixedHeight(CONTROL_H)
        self._debounce = QTimer(self, interval=150, singleShot=True)
        self._debounce.timeout.connect(
            lambda: self.set_value.emit(self.control["id"], self.spin.value()))
        self.spin.valueChanged.connect(self._on_spin)
        row.addWidget(self.spin)
        root.addLayout(row)

    def _on_spin(self) -> None:
        if not self._updating:
            self._debounce.start()

    # -- inbound updates ------------------------------------------------------

    def update_value(self, value: Any) -> None:
        self._updating = True
        try:
            kind = self.control["kind"]
            if kind == "toggle":
                if self._on_value is not None:
                    self.switch.setChecked(value is not None and int(value) == self._on_value)
                else:
                    self.switch.setChecked(bool(value) != self._invert)  # value XOR invert
            elif kind == "slider":
                if not self.slider.isSliderDown():
                    span = (self.vmax - self.vmin) or 1
                    self.slider.setValue(round((float(value) - self.vmin) / span * SLIDER_STEPS))
                    self.value_label.setText(f"{float(value):.2f}")
            elif kind == "int":
                # Only hold off while the user's own change is still on its
                # way out (or half-typed). Skipping on mere focus froze the
                # stepper: a click gives it focus for good, so it stopped
                # following VRChat and the next +/- counted from a stale value.
                typing = (self.spin.hasFocus()
                          and self.spin.text() != self.spin.textFromValue(self.spin.value()))
                if not self._debounce.isActive() and not typing:
                    self.spin.setValue(int(value))
        except (TypeError, ValueError):
            pass
        finally:
            self._updating = False

    # -- menu ----------------------------------------------------------------

    def _show_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Edit…", lambda: self.edit_requested.emit(self.control["id"]))
        menu.addAction("Change parameter…",
                       lambda: self.repoint_requested.emit(self.control["id"]))
        menu.addSeparator()
        menu.addAction("Remove", lambda: self.remove_requested.emit(self.control["id"]))
        menu.exec(self.mapToGlobal(QPoint(self.width() - 10, 30)))

    # -- drag source ------------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (self._press_pos is not None
                and (event.position().toPoint() - self._press_pos).manhattanLength()
                >= QApplication.startDragDistance()):
            mime = QMimeData()
            mime.setData(MIME_CONTROL, self.control["id"].encode())
            pixmap = self.grab()
            register_drag_ghost(pixmap)
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(pixmap)
            drag.setHotSpot(self._press_pos)
            self._press_pos = None
            self.hide()  # the ghost shows where it lands; the original vanishes
            drag.exec(Qt.MoveAction)
            clear_drag_ghost()
            try:
                self.show()  # cancelled drag: put the card back
            except RuntimeError:
                pass  # a successful drop rebuilt the board and deleted us
            return  # don't touch self after a possible rebuild
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._press_pos = None
        super().mouseReleaseEvent(event)


class CategoryBox(QFrame):
    """Named group of controls with a guest lock; drop target for cards."""

    renamed = Signal(str, str)               # cat_id, new name
    lock_toggled = Signal(str, bool)         # cat_id, locked
    delete_requested = Signal(str)           # cat_id
    control_dropped = Signal(str, str, int)  # control_id, cat_id, index
    param_dropped = Signal(str, str, str, int)   # param, ptype, cat_id, index
    param_onto_card = Signal(str, str)       # control_id, param (re-point a grey card)
    category_dropped = Signal(str, str)      # dragged_cat_id, target_cat_id
    category_drag_over = Signal(str, str)    # dragged_cat_id, hovered_cat_id
    category_drag_done = Signal()            # drag ended (any outcome)
    copy_to_preset = Signal(str, str)        # cat_id, target_preset_id
    color_changed = Signal(str, str)         # cat_id, color key

    def __init__(self, category: dict[str, Any]) -> None:
        super().__init__()
        self.category = category
        self.setObjectName("Category")
        # picked up by the per-colour QSS variants in theme.py
        self.setProperty("catcolor", category.get("color") or "green")
        self.setAcceptDrops(True)
        self._cat_press: QPoint | None = None
        self._ghost: Optional[QLabel] = None
        self._ghost_at = -1
        self._ghost_pos: QPoint | None = None
        self._target_card: Optional[ControlCard] = None  # grey card under a param drag
        self._copy_targets: list[tuple[str, str]] = []  # (preset_id, name)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 10)
        root.setSpacing(8)

        header = QWidget(objectName="CatHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(8, 5, 6, 5)
        self.grip = QLabel("⠿", objectName="CatGrip")
        self.grip.setToolTip("Drag to reorder this category")
        self.grip.setCursor(Qt.OpenHandCursor)
        self.grip.installEventFilter(self)
        hl.addWidget(self.grip)
        self.name_edit = QLineEdit(category.get("name") or "")
        self.name_edit.setObjectName("CatName")
        self.name_edit.setPlaceholderText("Category name")
        self.name_edit.editingFinished.connect(
            lambda: self.renamed.emit(self.category["id"], self.name_edit.text()))
        hl.addWidget(self.name_edit, 1)

        self.lock_btn = QToolButton(objectName="CatLock")
        self.lock_btn.setCheckable(True)
        self.lock_btn.setChecked(bool(category.get("locked")))
        self.lock_btn.setText("🔒" if category.get("locked") else "🔓")
        self.lock_btn.setToolTip("Lock: guests can't use the controls in this category")
        self.lock_btn.setCursor(Qt.PointingHandCursor)
        self.lock_btn.toggled.connect(self._on_lock)  # connected after setChecked
        hl.addWidget(self.lock_btn)

        menu_btn = QToolButton(objectName="CardMenu")
        menu_btn.setText("⋯")
        menu_btn.setCursor(Qt.PointingHandCursor)
        menu_btn.clicked.connect(self._show_menu)
        hl.addWidget(menu_btn)
        root.addWidget(header)

        self.cards_host = QWidget()
        self.flow = FlowLayout(self.cards_host, margin=2, spacing=10)
        root.addWidget(self.cards_host)

        self.hint = QLabel("Drop controls here")
        self.hint.setObjectName("CatHint")
        self.hint.setAlignment(Qt.AlignCenter)
        root.addWidget(self.hint)

    def set_copy_targets(self, presets: list[tuple[str, str]]) -> None:
        """Other presets of this avatar, for the 'Copy to preset' submenu."""
        self._copy_targets = presets

    def add_card(self, card: ControlCard) -> None:
        self.flow.addWidget(card)

    def finalize(self) -> None:
        """Call after all cards are added."""
        self.hint.setVisible(self.flow.count() == 0)
        self.cards_host.setDisabled(self.lock_btn.isChecked())

    def _on_lock(self, checked: bool) -> None:
        self.lock_btn.setText("🔒" if checked else "🔓")
        self.cards_host.setDisabled(checked)
        self.lock_toggled.emit(self.category["id"], checked)

    def _show_menu(self) -> None:
        menu = QMenu(self)
        color_menu = menu.addMenu("Color")
        current = self.category.get("color") or "green"
        for key, label in CATEGORY_COLOR_LABELS.items():
            swatch = QPixmap(12, 12)
            swatch.fill(QColor(CATEGORY_PALETTE[key][0]))
            action = color_menu.addAction(QIcon(swatch), label)
            action.setCheckable(True)
            action.setChecked(key == current)
            action.triggered.connect(
                lambda _=False, k=key:
                self.color_changed.emit(self.category["id"], k))
        if self._copy_targets:
            copy_menu = menu.addMenu("Copy to preset")
            for preset_id, name in self._copy_targets:
                copy_menu.addAction(
                    name, lambda pid=preset_id:
                    self.copy_to_preset.emit(self.category["id"], pid))
        menu.addSeparator()
        menu.addAction("Delete category",
                       lambda: self.delete_requested.emit(self.category["id"]))
        menu.exec(self.mapToGlobal(QPoint(self.width() - 10, 34)))

    # -- category drag source (via the grip) -------------------------------------

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.grip:
            if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self._cat_press = event.position().toPoint()
            elif event.type() == QEvent.MouseMove and self._cat_press is not None:
                if ((event.position().toPoint() - self._cat_press).manhattanLength()
                        >= QApplication.startDragDistance()):
                    self._cat_press = None
                    mime = QMimeData()
                    mime.setData(MIME_CATEGORY, self.category["id"].encode())
                    pixmap = self.grab()
                    register_drag_ghost(pixmap)
                    drag = QDrag(self)
                    drag.setMimeData(mime)
                    drag.setPixmap(pixmap)
                    self.hide()  # the ghost shows the landing slot instead
                    drag.exec(Qt.MoveAction)
                    clear_drag_ghost()
                    try:
                        self.show()  # cancelled drag: bring the box back
                        self.category_drag_done.emit()
                    except RuntimeError:
                        pass  # successful drop rebuilt the board
                    return True
            elif event.type() == QEvent.MouseButtonRelease:
                self._cat_press = None
        return super().eventFilter(obj, event)

    # -- drop target -------------------------------------------------------------

    def _accepts(self, event) -> bool:
        md = event.mimeData()
        return (md.hasFormat(MIME_CONTROL) or md.hasFormat(MIME_PARAM)
                or md.hasFormat(MIME_CATEGORY))

    def dragEnterEvent(self, event) -> None:
        if self._accepts(event):
            event.acceptProposedAction()
            self._drag_update(event)

    def dragMoveEvent(self, event) -> None:
        if self._accepts(event):
            event.acceptProposedAction()
            self._drag_update(event)

    def dragLeaveEvent(self, event) -> None:
        self._remove_ghost()
        self._set_target_card(None)

    def _drag_update(self, event) -> None:
        md = event.mimeData()
        if md.hasFormat(MIME_CATEGORY):
            dragged = bytes(md.data(MIME_CATEGORY)).decode()
            self.category_drag_over.emit(dragged, self.category["id"])
            return
        pos = self.cards_host.mapFrom(self, event.position().toPoint())
        if md.hasFormat(MIME_PARAM):
            # over a grey card, a parameter re-points that card instead of
            # making a new one next to it
            card = self._card_at(pos)
            if card is not None and card.missing:
                self._remove_ghost()
                self._set_target_card(card)
                return
            self._set_target_card(None)
        self._show_ghost(pos)

    def _card_at(self, pos: QPoint) -> Optional[ControlCard]:
        for i in range(self.flow.count()):
            widget = self.flow.itemAt(i).widget()
            if (isinstance(widget, ControlCard) and widget.isVisible()
                    and widget.geometry().contains(pos)):
                return widget
        return None

    def _set_target_card(self, card: Optional[ControlCard]) -> None:
        if card is self._target_card:
            return
        if self._target_card is not None:
            try:
                self._target_card.set_drop_target(False)
            except RuntimeError:
                pass  # the board was rebuilt meanwhile
        self._target_card = card
        if card is not None:
            card.set_drop_target(True)

    def dropEvent(self, event) -> None:
        md = event.mimeData()
        self._remove_ghost()
        if md.hasFormat(MIME_CATEGORY):
            dragged = bytes(md.data(MIME_CATEGORY)).decode()
            event.acceptProposedAction()
            if dragged != self.category["id"]:
                self.category_dropped.emit(dragged, self.category["id"])
            return
        target, self._target_card = self._target_card, None
        if md.hasFormat(MIME_PARAM) and target is not None:
            param = bytes(md.data(MIME_PARAM)).decode().split("\n", 1)[0]
            event.acceptProposedAction()
            target.set_drop_target(False)
            self.param_onto_card.emit(target.control["id"], param)
            return
        pos = self.cards_host.mapFrom(self, event.position().toPoint())
        index = self._insert_index(pos)
        if md.hasFormat(MIME_CONTROL):
            control_id = bytes(md.data(MIME_CONTROL)).decode()
            event.acceptProposedAction()
            self.control_dropped.emit(control_id, self.category["id"], index)
        elif md.hasFormat(MIME_PARAM):
            param, ptype = bytes(md.data(MIME_PARAM)).decode().split("\n", 1)
            event.acceptProposedAction()
            self.param_dropped.emit(param, ptype, self.category["id"], index)

    def _insert_index(self, pos: QPoint) -> int:
        """Row-major insertion point among the visible cards in this box.

        The ghost label and a mid-drag hidden source card are skipped, so the
        index matches the model's sibling order.
        """
        index = 0
        for i in range(self.flow.count()):
            widget = self.flow.itemAt(i).widget()
            if widget is self._ghost or not widget.isVisible():
                continue
            r = widget.geometry()
            if pos.y() < r.top():
                return index
            if pos.y() <= r.bottom() and pos.x() < r.center().x():
                return index
            index += 1
        return index

    # -- drop-position ghost ------------------------------------------------------

    def _show_ghost(self, pos: QPoint) -> None:
        pixmap = drag_ghost()
        if pixmap is None:
            return
        index = self._insert_index(pos)
        if self._ghost is not None:
            if index == self._ghost_at:
                return
            # hysteresis: don't flip the ghost around for tiny cursor moves
            if (self._ghost_pos is not None
                    and (pos - self._ghost_pos).manhattanLength() < 10):
                return
        self._remove_ghost()
        label = QLabel()
        label.setPixmap(pixmap)
        # translate the visible-card index into a flow-item position
        flow_pos = self.flow.count()
        seen = 0
        for i in range(self.flow.count()):
            widget = self.flow.itemAt(i).widget()
            if not widget.isVisible():
                continue
            if seen == index:
                flow_pos = i
                break
            seen += 1
        self.flow.insert_widget(flow_pos, label)
        self._ghost, self._ghost_at, self._ghost_pos = label, index, pos
        self.hint.setVisible(False)

    def _remove_ghost(self) -> None:
        if self._ghost is not None:
            self.flow.removeWidget(self._ghost)
            self._ghost.deleteLater()
            self._ghost = None
            self._ghost_at = -1
            self._ghost_pos = None
