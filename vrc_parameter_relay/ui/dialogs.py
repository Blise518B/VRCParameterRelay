"""Dialogs: share/link settings and the add/edit-control form."""
from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QRadioButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from ..core import VRCFURY_GLOBAL_TIP, strip_vrcfury, vrcfury_tag
from ..finder import FLIP_TEXT, LISTEN_TEXT, SILENT_TEXT, best_match
from ..param_filters import ParamFilter
from ..webserver import compose_public_url, lan_ip, normalize_public_url
from .theme import accent_of
from .widgets import PointerHold, RowBlink

KIND_CHOICES = {
    "Bool": [("Toggle switch", "toggle"), ("Hold button", "button")],
    "Int": [("Number stepper", "int"), ("Slider", "slider"),
            ("Toggle switch", "toggle"), ("Hold button", "button")],
    "Float": [("Slider", "slider")],
}

# Int toggles/buttons send a value instead of true/false; the labels say
# which moment each value belongs to.
_SWITCH_VALUE_LABELS = {
    "toggle": ("Value when ON", "Value when OFF"),
    "button": ("Value while held", "Value on release"),
}


class ControlDialog(QDialog):
    """Add or edit a control for a parameter."""

    def __init__(self, parent: QWidget, param: str, ptype: str,
                 existing: Optional[dict] = None,
                 categories: Optional[list[dict]] = None,
                 suggested_on: int = 1) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit control" if existing else "Add control")
        self.setMinimumWidth(340)
        form = QFormLayout(self)
        form.setSpacing(10)

        form.addRow(QLabel(f"<b>{param}</b> <span style='color:#8b8b9e'>({ptype})</span>"))

        self.label_edit = QLineEdit((existing or {}).get("label") or param.split("/")[-1])
        form.addRow("Label", self.label_edit)

        self.kind_combo = QComboBox()
        for text, kind in KIND_CHOICES.get(ptype, [("Slider", "slider")]):
            self.kind_combo.addItem(text, kind)
        if existing:
            idx = self.kind_combo.findData(existing.get("kind"))
            if idx >= 0:
                self.kind_combo.setCurrentIndex(idx)
        form.addRow("Control", self.kind_combo)

        self.cat_combo: Optional[QComboBox] = None
        if categories and not existing:  # existing cards move via drag & drop
            self.cat_combo = QComboBox()
            for cat in categories:
                self.cat_combo.addItem(cat.get("name") or "Category", cat["id"])
            form.addRow("Category", self.cat_combo)

        self.invert_check: Optional[QCheckBox] = None
        if ptype == "Bool":
            self.invert_check = QCheckBox("Invert — ON sends the parameter OFF (and vice versa)")
            self.invert_check.setChecked(bool((existing or {}).get("invert")))
            form.addRow("", self.invert_check)

        self.min_spin = QDoubleSpinBox(decimals=2, minimum=-9999, maximum=9999)
        self.max_spin = QDoubleSpinBox(decimals=2, minimum=-9999, maximum=9999)
        self.min_spin.setValue(float((existing or {}).get("min", 0)))
        self.max_spin.setValue(float((existing or {}).get("max", 1 if ptype == "Float" else 255)))
        form.addRow("Min", self.min_spin)
        form.addRow("Max", self.max_spin)

        self._ptype = ptype
        self._form = form
        self.on_spin = QSpinBox(minimum=0, maximum=255)
        self.off_spin = QSpinBox(minimum=0, maximum=255)
        self.on_spin.setValue(int((existing or {}).get("on", suggested_on)))
        self.off_spin.setValue(int((existing or {}).get("off", 0)))
        self.on_spin.setToolTip(f"What {param} is set to when the control is on.\n"
                                "Several toggles on one number work like VRChat's "
                                "menu: Outfit = 1, Outfit = 2, …")
        self.off_spin.setToolTip(f"What {param} goes back to (usually 0).")
        form.addRow(_SWITCH_VALUE_LABELS["toggle"][0], self.on_spin)
        form.addRow(_SWITCH_VALUE_LABELS["toggle"][1], self.off_spin)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self.kind_combo.currentIndexChanged.connect(self._update_range_enabled)
        self._update_range_enabled()

    def _int_switch(self) -> bool:
        return self._ptype == "Int" and self.kind_combo.currentData() in ("toggle", "button")

    def _update_range_enabled(self) -> None:
        kind = self.kind_combo.currentData()
        ranged = kind in ("slider", "int")
        self.min_spin.setEnabled(ranged)
        self.max_spin.setEnabled(ranged)
        switch = self._int_switch()
        self._form.setRowVisible(self.on_spin, switch)
        self._form.setRowVisible(self.off_spin, switch)
        if switch:
            on_text, off_text = _SWITCH_VALUE_LABELS[kind]
            self._form.labelForField(self.on_spin).setText(on_text)
            self._form.labelForField(self.off_spin).setText(off_text)
        self.adjustSize()

    def result_dict(self) -> dict:
        kind = self.kind_combo.currentData()
        out = {"label": self.label_edit.text().strip(), "kind": kind}
        if kind in ("slider", "int"):
            out["min"] = self.min_spin.value()
            out["max"] = self.max_spin.value()
        if self._int_switch():
            out["on"] = self.on_spin.value()
            out["off"] = self.off_spin.value()
        if self.cat_combo is not None:
            out["category"] = self.cat_combo.currentData()
        if self.invert_check is not None:
            out["invert"] = self.invert_check.isChecked()
        return out


class ParamPickerDialog(QDialog):
    """⋯ → Change parameter…: point a card at another parameter of the
    avatar. For a card whose parameter is gone, the filter starts on its
    name without the VRCFury tag, so the renamed candidates are on top.

    With a `finder` (only while the worn avatar is shown) it also offers
    Find: flip the thing in VRChat and what changed comes to the top - the
    way to find a VRCFury SPS socket, whose new name has nothing to filter
    on (VF_<hash>_Socket). `filters` is what the parameter panel's Filter
    button is set to; Find leaves the same things out here, the plain list
    has everything."""

    def __init__(self, parent: QWidget, params: dict[str, dict], current: str,
                 missing: bool, finder=None,
                 filters: Optional[ParamFilter] = None,
                 accent: str = accent_of()) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change parameter")
        self.setMinimumSize(380, 440)
        self._finder = finder
        self._filters = filters or ParamFilter()
        self._finding = False
        self._find_cands: dict[str, dict] = {}
        self._find_order: list[str] = []
        self._find_best: Optional[str] = None
        self._find_picked = False  # a row was clicked: leave the selection alone
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        now = QLabel(
            f"<b>{html.escape(current)}</b> isn't on this avatar anymore." if missing
            else f"Now: <b>{html.escape(current)}</b>")
        now.setWordWrap(True)
        lay.addWidget(now)
        keep = QLabel("The card keeps its label, category and values.")
        keep.setStyleSheet("color:#8ba58f; font-size:12px;")
        lay.addWidget(keep)
        if vrcfury_tag(current):  # a name VRCFury made up: say how to fix it for good
            tip = QLabel(VRCFURY_GLOBAL_TIP.replace("\n", " "))
            tip.setObjectName("VrcfTip")
            tip.setWordWrap(True)
            tip.setStyleSheet("color:#8ba58f; font-size:12px;")
            lay.addWidget(tip)
        row = QHBoxLayout()
        self.filter = QLineEdit(placeholderText="Filter parameters…")
        self.filter.setClearButtonEnabled(True)
        row.addWidget(self.filter, 1)
        self.find_btn = QPushButton("Find", objectName="FindBtn", checkable=True)
        self.find_btn.setCursor(Qt.PointingHandCursor)
        self.find_btn.setToolTip("Flip it in VRChat's menu and see which parameter it is")
        self.find_btn.clicked.connect(self._toggle_find)
        self.find_btn.setVisible(finder is not None)
        row.addWidget(self.find_btn)
        lay.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#eafff0; font-size:12px; font-weight:600;")
        self.status.setVisible(False)
        lay.addWidget(self.status)
        self.left_out = QLabel()  # what Find found and the filter hides
        self.left_out.setWordWrap(True)
        self.left_out.setStyleSheet("color:#8ba58f; font-size:12px;")
        self.left_out.setVisible(False)
        lay.addWidget(self.left_out)
        self.list = QListWidget()
        self._blink = RowBlink(self.list, accent)
        self._pointer = PointerHold(self.list)
        self.list.itemPressed.connect(self._row_picked)
        self._items: dict[str, QListWidgetItem] = {}
        for name in sorted(params, key=lambda n: (n.lower(), n)):
            if name == current:
                continue
            text = f"{name}    ({params[name].get('ptype') or '?'})"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, name)
            item.setData(Qt.UserRole + 1, text)  # the text outside a search
            item.setToolTip(name)
            self.list.addItem(item)
            self._items[name] = item
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        lay.addWidget(self.list, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self._tick_find)
        self.filter.textChanged.connect(self._apply_filter)
        self.list.currentItemChanged.connect(self._update_ok)
        self.filter.setText(strip_vrcfury(current) if missing else "")
        self._apply_filter()
        # no VRCFury parameter carries the old name anymore (an SPS socket is
        # just VF_<hash>_Socket since VRCFury 1.1490; what the filter still
        # shows is then something else, OGB/Socket/<name>/... say): point at Find
        base = strip_vrcfury(current)
        renamed_away = missing and bool(vrcfury_tag(current)) and not any(
            vrcfury_tag(n) and strip_vrcfury(n) == base for n in params)
        if renamed_away or (missing and self.filter.text() and not self.chosen()):
            hint = ("No VRCFury parameter has that name anymore." if renamed_away
                    else "Nothing has that name anymore.")
            if finder is not None:
                hint += " Press Find and flip it in VRChat."
            self.status.setText(hint)
            self.status.setVisible(True)
        self.filter.setFocus()

    def _apply_filter(self) -> None:
        needle = self.filter.text().lower().strip()
        first = None
        for i in range(self.list.count()):
            item = self.list.item(i)
            name = item.data(Qt.UserRole)
            hidden = bool(needle) and needle not in name.lower()
            if self._finding:  # only what changed since Find
                hidden = hidden or name not in self._find_cands
            item.setHidden(hidden)
            if not hidden and first is None:
                first = item
        current = self.list.currentItem()
        if current is None or current.isHidden():
            self.list.setCurrentItem(first)
        self._update_ok()

    # -- Find by using it -----------------------------------------------------

    def _toggle_find(self) -> None:
        if self._finding:
            self._finder.stop()
            self._end_find()
            return
        self._finder.start()
        self._finding = True
        self._find_cands, self._find_order, self._find_best = {}, [], None
        self._find_picked = False
        self.find_btn.setText("Stop")
        self.find_btn.setChecked(True)
        self.status.setVisible(True)
        # the name filter would hide what the search finds (VF_<hash>_Socket)
        self.filter.setText("")
        self._apply_filter()
        self._tick_find()
        self._timer.start()

    def _tick_find(self) -> None:
        if not self._finder.active:  # stopped elsewhere (avatar change)
            self._end_find()
            return
        phase = self._finder.phase()
        cands, note = self._filters.split(
            self._finder.candidates() if phase == "watching" else [])
        if phase == "listening":
            self.status.setText(LISTEN_TEXT)
        elif not cands and self._finder.silent():
            self.status.setText(SILENT_TEXT)
        elif not cands:
            self.status.setText(FLIP_TEXT)
        else:
            self.status.setText("What changed last is on top: pick it and press OK.")
        self.left_out.setText(note)
        self.left_out.setVisible(bool(note))
        cands = [c for c in cands if c["name"] in self._items]
        for c in cands:
            name, before = c["name"], self._find_cands.get(c["name"])
            if before is None or before["changes"] != c["changes"]:
                self._blink.hit(name, c["ptype"])
            # the count first: long names would push it out of sight
            self._items[name].setText(
                f"{c['changes']}×   {name}    ({c['ptype']}) · {_short_value(c['value'])}")
        self._find_cands = {c["name"]: c for c in cands}
        order = [c["name"] for c in cands]
        if order == self._find_order:
            return
        if self._find_order and self._pointer.holding():
            return  # the mouse is on its way to a row: don't move it away
        current = self.list.currentItem()
        for pos, name in enumerate(order):  # candidates to the top, best first
            item = self._items[name]
            row = self.list.row(item)
            if row != pos:
                self.list.takeItem(row)
                self.list.insertItem(pos, item)
        new_top = order[:1] != self._find_order[:1]
        self._find_order = order
        best = best_match(cands)
        if best and best != self._find_best and not self._find_picked:
            self._find_best = best  # preselect a new best match
            current = self._items[best]
        self._apply_filter()
        if current is not None and not current.isHidden():
            self.list.setCurrentItem(current)
        if new_top:
            self.list.scrollToTop()

    def _row_picked(self, *_args) -> None:
        self._find_picked = self._finding

    def _end_find(self) -> None:
        self._timer.stop()
        if not self._finding:
            return
        self._finding = False
        chosen = self.chosen()
        self._find_cands, self._find_order, self._find_best = {}, [], None
        self.find_btn.setChecked(False)
        self.find_btn.setText("Find")
        self.status.setVisible(False)
        self.left_out.setVisible(False)
        # back to name order, the texts as they were
        items = sorted(self._items.items(), key=lambda kv: (kv[0].lower(), kv[0]))
        for row, (_name, item) in enumerate(items):
            item.setText(item.data(Qt.UserRole + 1))
            index = self.list.row(item)
            if index != row:
                self.list.takeItem(index)
                self.list.insertItem(row, item)
        self._apply_filter()
        if chosen in self._items and not self._items[chosen].isHidden():
            self.list.setCurrentItem(self._items[chosen])

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        if self._finding:
            self._finder.stop()
            self._finding = False
        self._timer.stop()
        super().done(result)

    def _update_ok(self, *_args) -> None:
        item = self.list.currentItem()
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(
            item is not None and not item.isHidden())

    def chosen(self) -> Optional[str]:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None and not item.isHidden() else None


def _short_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def _fold_button() -> QPushButton:
    """A flat ▸/▾ header that opens and closes a section of a window."""
    btn = QPushButton(objectName="FoldBtn")
    btn.setCursor(Qt.PointingHandCursor)
    btn.setStyleSheet(
        "#FoldBtn { text-align:left; border:none; background:transparent; "
        "color:#94a698; padding:4px 0; font-weight:600; } "
        "#FoldBtn:hover { color:#31f272; }")
    return btn


class _EnterLineEdit(QLineEdit):
    """Enter applies the field — without also pressing a dialog button."""

    def keyPressEvent(self, event) -> None:
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            event.accept()


class _FitsContents:
    """For dialogs with word-wrapped text and fold-outs: always tall enough
    for what's in them (mix in before QDialog)."""

    def _fit(self, shrink: bool = False) -> None:
        """Make the window tall enough for everything in it.

        adjustSize() alone comes up short here: it measures the word-wrapped
        text at one width and may then narrow the window to fit the screen,
        and the contents change after it runs (the own address fills in
        _refresh(), tunnel and admin states arrive later, even while the
        window is closed). Too short a window squeezes the fold-outs into
        each other. ``shrink`` also drops leftover height (fold closed)."""
        lay = self.layout()
        lay.activate()
        if shrink:
            self.adjustSize()
        width = self.width()
        need = (lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                else lay.totalSizeHint().height())
        need = max(need, lay.totalMinimumSize().height())   # no squeezed fields
        screen = self.screen()
        if screen is not None:
            need = min(need, screen.availableGeometry().height())
        if need > self.height():
            self.resize(width, need)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        self._fit(shrink=True)  # whatever changed while it was closed

    def event(self, event) -> bool:  # noqa: N802 (Qt override)
        handled = super().event(event)
        # a label's text or a row's visibility changed while open: grow (never
        # shrink, so a window the user made bigger stays that way)
        if event.type() == QEvent.Type.LayoutRequest and self.isVisible():
            self._fit()
        return handled


class ShareDialog(_FitsContents, QDialog):
    def __init__(self, main) -> None:  # main: MainWindow
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Share remote control")
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        self.intro = QLabel()
        self.intro.setWordWrap(True)
        self.intro.setStyleSheet("color:#94a698;")
        lay.addWidget(self.intro)

        self.state_label = QLabel("Sharing is off.")
        lay.addWidget(self.state_label)

        self.progress = QProgressBar(maximum=100)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)

        row = QHBoxLayout()
        self.url_edit = QLineEdit(readOnly=True, placeholderText="Share link appears here")
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self._copy)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.copy_btn)
        self.oneclick_btn = QPushButton("Copy one-click link")
        self.oneclick_btn.setToolTip(
            "Carries the token, so it skips the password. The app strips it "
            "from the address bar on arrival — but it is a live secret while "
            "it sits in a chat.")
        self.oneclick_btn.clicked.connect(self._copy_oneclick)
        row.addWidget(self.oneclick_btn)
        lay.addLayout(row)

        # Own address: it carries no secret — guests type this once and their
        # browser stays signed in (docs/REMOTE-ACCESS.md).
        self.pw_box = QWidget()
        pw_row = QHBoxLayout(self.pw_box)
        pw_row.setContentsMargins(0, 0, 0, 0)
        pw_row.addWidget(QLabel("Password"))
        self.pw_label = QLabel()
        self.pw_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.pw_label.setStyleSheet("font-weight:700; letter-spacing:0.5px;")
        pw_row.addWidget(self.pw_label, 1)
        pw_copy = QPushButton("Copy")
        pw_copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(
            self.main.core.share_password()))
        pw_row.addWidget(pw_copy)
        pw_new = QPushButton("New password")
        pw_new.setToolTip("Future sign-ins need the new one; browsers already "
                          "signed in stay in — “Reset link” is what kicks them.")
        pw_new.clicked.connect(self._rotate_password)
        pw_row.addWidget(pw_new)
        lay.addWidget(self.pw_box)

        btns = QHBoxLayout()
        self.start_btn = QPushButton("Start sharing", objectName="Primary")
        self.start_btn.clicked.connect(self._toggle)
        self.reset_btn = QPushButton("Reset link", objectName="Danger")
        self.reset_btn.setToolTip(
            "Invalidates every link you've handed out and kicks all guests.\n"
            "Fixed link: you get a new fixed link. Cloudflare: also picks a "
            "new random URL. ngrok and your own address: the address stays, "
            "the secret changes.")
        self.reset_btn.clicked.connect(self._reset)
        btns.addWidget(self.start_btn)
        btns.addWidget(self.reset_btn)
        btns.addStretch(1)
        self.guests_label = QLabel("")
        btns.addWidget(self.guests_label)
        lay.addLayout(btns)

        self.autostart = QCheckBox("Resume sharing automatically when the app starts")
        self.autostart.setChecked(bool(main.core.store.settings.get("share_autostart")))
        self.autostart.toggled.connect(
            lambda on: main.core.store.set("share_autostart", bool(on)))
        lay.addWidget(self.autostart)

        self.require_names = QCheckBox("Guests must enter a name before they can use the board")
        self.require_names.setToolTip(
            "Nameless guests see a name prompt and their inputs are ignored\n"
            "until they introduce themselves. Applies to guests already connected.")
        self.require_names.setChecked(bool(main.core.store.settings.get("require_guest_names")))
        self.require_names.toggled.connect(
            lambda on: main.core.set_require_names(bool(on)))
        lay.addWidget(self.require_names)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#5f6f63; font-size:11px;")
        lay.addWidget(self.note)

        # -- folded away: the other ways to share, and the admin panel --------
        # The fixed link is all most people need, so the window opens on just
        # that. The rest sits behind two folds at the bottom; the methods fold
        # starts open for someone already sharing another way.
        self.more_btn = _fold_button()
        self.more_btn.clicked.connect(lambda: self._fold("more"))
        lay.addWidget(self.more_btn)
        self.more_box = QWidget()
        ml = QVBoxLayout(self.more_box)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)

        method_row = QHBoxLayout()
        self.settings_btn = QPushButton("Link settings…")
        self.settings_btn.clicked.connect(self._open_settings)
        method_row.addWidget(self.settings_btn)
        method_hint = QLabel("Switch between the fixed link, a Cloudflare quick "
                             "tunnel and ngrok.")
        method_hint.setWordWrap(True)
        method_hint.setStyleSheet("color:#94a698; font-size:12px;")
        method_row.addWidget(method_hint, 1)
        ml.addLayout(method_row)

        # Your own domain instead: the one field it takes. Whatever routes the
        # address to this PC is the user's business (port forward, reverse
        # proxy, Cloudflare Tunnel) — see docs/REMOTE-ACCESS.md.
        own_row = QHBoxLayout()
        own_row.addWidget(QLabel("Your own address"))
        self.own_edit = _EnterLineEdit(main.own_address())
        self.own_edit.setPlaceholderText("optional — e.g. https://relay.yourdomain.com")
        self.own_edit.setClearButtonEnabled(True)
        self.own_edit.editingFinished.connect(self._apply_own_address)
        own_row.addWidget(self.own_edit, 1)
        ml.addLayout(own_row)
        self.own_hint = QLabel()
        self.own_hint.setWordWrap(True)
        self.own_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ml.addWidget(self.own_hint)

        self.local_label = QLineEdit(readOnly=True)
        self.local_label.setStyleSheet("color:#5f6f63; font-size:11px;")
        ml.addWidget(self.local_label)
        lay.addWidget(self.more_box)

        # -- admin panel (edit the board from a browser) ----------------------
        self.admin_btn = _fold_button()
        self.admin_btn.clicked.connect(lambda: self._fold("admin"))
        lay.addWidget(self.admin_btn)
        admin_box = QGroupBox()
        self.admin_box = admin_box
        al = QVBoxLayout(admin_box)
        al.setSpacing(6)
        admin_hint = QLabel(
            "Edit the board from a browser — the same avatar, presets, categories "
            "and controls as this window. Useful when the relay runs headless or "
            "on another machine. This link is <b>not</b> the guest link: it grants "
            "full control, so share it with nobody.")
        admin_hint.setWordWrap(True)
        admin_hint.setStyleSheet("color:#94a698; font-size:12px;")
        al.addWidget(admin_hint)
        arow = QHBoxLayout()
        self.admin_edit = QLineEdit(readOnly=True)
        admin_copy = QPushButton("Copy")
        admin_copy.clicked.connect(self._copy_admin)
        admin_open = QPushButton("Open")
        admin_open.clicked.connect(self._open_admin)
        admin_reset = QPushButton("New link", objectName="Danger")
        admin_reset.setToolTip("Invalidate the current admin link and make a new one")
        admin_reset.clicked.connect(self._reset_admin)
        arow.addWidget(self.admin_edit, 1)
        arow.addWidget(admin_copy)
        arow.addWidget(admin_open)
        arow.addWidget(admin_reset)
        al.addLayout(arow)

        self.admin_public = QCheckBox("Allow the admin panel over the internet")
        self.admin_public.setToolTip(
            "Off (default): the admin panel is reachable only on this PC and "
            "your LAN — anyone coming in through your tunnel or reverse proxy "
            "is refused, even with the admin link.\n"
            "On: the admin panel is reachable from anywhere with the admin "
            "link. Only turn this on to administer a headless relay remotely.")
        self.admin_public.setChecked(bool(main.core.store.settings.get("admin_public")))
        self.admin_public.toggled.connect(
            lambda on: main.core.store.set("admin_public", bool(on)))
        al.addWidget(self.admin_public)
        self.admin_public_note = QLabel(
            "🔒 Admin stays on your PC and LAN; the public guest link can’t reach it.")
        self.admin_public_note.setWordWrap(True)
        self.admin_public_note.setStyleSheet("color:#5f6f63; font-size:11px;")
        al.addWidget(self.admin_public_note)
        self.admin_public.toggled.connect(self._refresh_admin_scope_note)
        self._refresh_admin_scope_note(self.admin_public.isChecked())

        lay.addWidget(admin_box)

        self._more_open = main.share_method() != "fixed"
        self._admin_open = False
        self._show_folds()
        self._refresh()

    def _fold(self, which: str) -> None:
        if which == "more":
            self._more_open = not self._more_open
        else:
            self._admin_open = not self._admin_open
        self._show_folds()

    def _show_folds(self) -> None:
        self.more_btn.setText(("▾  " if self._more_open else "▸  ") + "Other sharing methods")
        self.more_box.setVisible(self._more_open)
        self.admin_btn.setText(("▾  " if self._admin_open else "▸  ")
                               + "Admin panel — edit the board from a browser")
        self.admin_box.setVisible(self._admin_open)
        self._fit(shrink=True)

    def _refresh_admin_scope_note(self, public: bool) -> None:
        self.admin_public_note.setText(
            "⚠ Admin panel is reachable from the internet with the admin link — "
            "keep that link secret." if public else
            "🔒 Admin stays on your PC and LAN; the public guest link can’t reach it.")

    # -- actions ---------------------------------------------------------------

    def _toggle(self) -> None:
        # the actual start/stop lives on the main window, shared with the
        # board's STOP/RESUME button and the tray menu
        if not self.main.core.sharing_enabled:
            if not self.main.start_sharing():
                self.state_label.setText("Web server not ready yet — try again in a second.")
        else:
            self.main.stop_sharing()
        self._refresh()

    def _reset(self) -> None:
        self.main.core.regenerate_token()   # the fixed link's new link is just this
        tunnel = self.main.tunnel
        if (self.main.share_method() == "tunnel" and tunnel.provider() == "cloudflare"
                and tunnel.state in ("starting", "online")):
            tunnel.restart(self.main.web.port)  # quick tunnels: new random URL too
        self._refresh()

    def _open_settings(self) -> None:
        dlg = LinkSettingsDialog(self.main)
        dlg.exec()
        self._refresh()

    def admin_url(self) -> str:
        port = self.main.web.port or self.main.web.requested_port
        return f"http://127.0.0.1:{port}/admin?k={self.main.core.admin_token()}"

    def _copy_admin(self) -> None:
        QGuiApplication.clipboard().setText(self.admin_url())

    def _open_admin(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(self.admin_url()))

    def _reset_admin(self) -> None:
        if QMessageBox.question(
                self, "New admin link",
                "Make a new admin link? Any browser tab using the old one "
                "loses access.") == QMessageBox.Yes:
            self.main.core.regenerate_admin_token()
            self._refresh()

    def _oneclick_url(self) -> str:
        """The link WITH the token — skips the password; a secret while shared."""
        token = self.main.core.guest_token()
        if self.main.own_address_active():
            return compose_public_url(self.main.own_address(), token)
        if self.main.share_method() == "fixed":
            return self.main.fixed.url()
        tunnel = self.main.tunnel
        return f"{tunnel.url}/?k={token}" if tunnel.state == "online" else ""

    def _copy_oneclick(self) -> None:
        url = self._oneclick_url()
        if url:
            QGuiApplication.clipboard().setText(url)

    def _apply_own_address(self) -> None:
        raw = self.own_edit.text().strip()
        if raw and not normalize_public_url(raw):
            self._show_own_hint("⚠ That isn't a web address — it should look "
                                "like https://relay.yourdomain.com", warn=True)
            return
        self.own_edit.setText(self.main.set_own_address(raw))  # cleaned form
        self._refresh()

    def _rotate_password(self) -> None:
        self.main.core.regenerate_share_password()
        self._refresh()

    def _copy(self) -> None:
        if self.url_edit.text():
            QGuiApplication.clipboard().setText(self.url_edit.text())
            self.copy_btn.setText("Copied!")
            self.copy_btn.setEnabled(False)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1200, lambda: (self.copy_btn.setText("Copy"),
                                             self.copy_btn.setEnabled(True)))

    # -- state ------------------------------------------------------------------

    def update_tunnel(self, st: dict) -> None:
        self._refresh()

    def refresh_state(self) -> None:
        self._refresh()

    def _show_own_hint(self, text: str, warn: bool = False) -> None:
        self.own_hint.setText(text)
        self.own_hint.setStyleSheet(
            f"color:{'#b3813a' if warn else '#5f6f63'}; font-size:11px;")

    def _refresh_own_hint(self) -> None:
        address = self.main.own_address()
        if not self.own_edit.hasFocus():  # never yank text out from under typing
            self.own_edit.setText(address)
        if not address:
            self._show_own_hint(
                "Leave empty to share with your fixed link (or the tunnel "
                "picked in Link settings). Have your own domain? Enter it here "
                "and it becomes the link instead.")
            return
        port = self.main.web.port or self.main.web.requested_port
        ip = lan_ip() or "this PC"
        back = ("the tunnel" if self.main.core.store.settings.get("share_method") == "tunnel"
                else "your fixed link")
        text = (f"Point {address.split('://', 1)[1]} at http://{ip}:{port} — with "
                f"a router port forward, a reverse proxy or a Cloudflare Tunnel. "
                f"Empty the field to go back to {back}.")
        if address.startswith("http://"):
            self._show_own_hint(
                text + "\n⚠ Plain http:// — the password crosses the internet "
                "unencrypted. Use https:// if anything in front of the app "
                "can do it.", warn=True)
        else:
            self._show_own_hint(text)

    def _refresh(self) -> None:
        tunnel = self.main.tunnel
        sharing = self.main.core.sharing_enabled
        state = tunnel.state
        provider = tunnel.provider()
        token = self.main.core.guest_token()

        self._refresh_admin()
        self._refresh_own_hint()
        self.pw_box.setVisible(False)
        self.oneclick_btn.setVisible(False)
        # the fixed link needs no footnote; the other methods each explain theirs
        self.note.setVisible(self.main.share_method() != "fixed")
        if self.main.own_address_active():
            self.intro.setText(
                "Sharing on your own address — no tunnel. Pausing keeps everyone "
                "connected but shows them a “paused” screen and blocks their "
                "inputs; “Reset link” logs everyone out.")
            self._refresh_own_address(sharing, token)
            return
        if self.main.share_method() == "fixed":
            self._refresh_fixed(sharing, token)
            return
        self.intro.setText(
            "Creates a public link so friends can use your board from anywhere — no "
            "port forwarding needed. Pausing keeps everyone connected but shows them a "
            "“paused” screen and blocks their inputs; the link keeps working until you "
            "hit “Reset link”.")

        self.progress.setVisible(state == "downloading")
        if state == "downloading":
            self.progress.setValue(int(100 * tunnel.progress))

        if state == "downloading":
            name = "ngrok" if provider == "ngrok" else "cloudflared"
            self.state_label.setText(f"Downloading {name} (one-time)…")
            self.start_btn.setText("Cancel")
        elif state == "starting":
            self.state_label.setText("Starting tunnel…")
            self.start_btn.setText("Cancel")
        elif state == "online" and sharing:
            self.state_label.setText("✅ Sharing is live — send this link to your friends:")
            self.start_btn.setText("Pause sharing")
        elif state == "online" and not sharing:
            self.state_label.setText("⏸ Paused — guests are blocked, the link below stays valid.")
            self.start_btn.setText("Resume sharing")
        elif state == "error":
            self.state_label.setText(f"⚠️ {tunnel.error or 'Tunnel error'}")
            self.start_btn.setText("Start sharing")
        else:
            self.state_label.setText("Sharing is off.")
            self.start_btn.setText("Start sharing")

        self.url_edit.setText(f"{tunnel.url}/?k={token}" if state == "online" else "")
        port = self.main.web.port or self.main.web.requested_port
        self.local_label.setText(f"local test: http://127.0.0.1:{port}/?k={token}")
        if provider == "ngrok":
            self.note.setText("Static link (ngrok): the URL survives app restarts. "
                              "Guests may see a one-time ngrok interstitial page.")
        else:
            self.note.setText("Quick tunnel (no account): the link stays the same while "
                              "the app runs; a new one is made after a restart or Reset. "
                              "For more options, open Link settings.")

    def _refresh_fixed(self, sharing: bool, token: str) -> None:
        """The fixed link: one link that never changes, shown even before
        sharing starts — it is already the link it will be."""
        fixed = self.main.fixed
        state = fixed.state
        self.intro.setText(
            "Your fixed link stays the same every time. Friends open it in any "
            "browser — nothing to install. “Reset link” makes a new one.")
        self.progress.setVisible(False)
        if state == "error":
            self.state_label.setText(f"⚠️ {fixed.error or 'The fixed link failed'}")
            self.start_btn.setText("Pause sharing" if sharing else "Start sharing")
        elif sharing and state == "online":
            self.state_label.setText("✅ Sharing is live — send this link to your friends:")
            self.start_btn.setText("Pause sharing")
        elif sharing:
            self.state_label.setText("Connecting to iroh's relays…")
            self.start_btn.setText("Pause sharing")
        elif state in ("starting", "online"):
            self.state_label.setText("⏸ Paused — guests are blocked, the link below stays valid.")
            self.start_btn.setText("Resume sharing")
        else:
            self.state_label.setText("Sharing is off — this is your link; it works as soon "
                                     "as you start sharing:")
            self.start_btn.setText("Start sharing")
        self.url_edit.setText(fixed.url())
        self.url_edit.setCursorPosition(0)   # show where it goes, not the token's tail
        port = self.main.web.port or self.main.web.requested_port
        self.local_label.setText(f"local test: http://127.0.0.1:{port}/?k={token}")

    def _refresh_admin(self) -> None:
        if hasattr(self, "admin_edit"):
            self.admin_edit.setText(self.admin_url())

    def _refresh_own_address(self, sharing: bool, token: str) -> None:
        """Own address: no tunnel — the link is the user's own domain, live
        the moment sharing is on (there is nothing to start or wait for)."""
        self.progress.setVisible(False)
        if sharing:
            self.state_label.setText("✅ Sharing is live — give your friends this "
                                     "address and the password:")
            self.start_btn.setText("Pause sharing")
        else:
            self.state_label.setText("⏸ Not sharing — guests are blocked, the "
                                     "address below stays yours.")
            self.start_btn.setText("Start sharing")

        # What you HAND OUT is the bare address — no secret in it. The token
        # link is the separate "one-click" button.
        self.url_edit.setText(self.main.own_address())
        self.pw_label.setText(self.main.core.share_password())
        self.pw_box.setVisible(True)
        self.oneclick_btn.setVisible(True)
        port = self.main.web.port or self.main.web.requested_port
        # to test from a phone on the same Wi-Fi, before the domain works
        ip = lan_ip()
        local = f"local test: http://127.0.0.1:{port}/?k={token}"
        if ip:
            local += f"    ·    on this network: http://{ip}:{port}/?k={token}"
        self.local_label.setText(local)
        self.note.setText("Your own address never changes. Guests type the "
                          "password once and their browser remembers it.")

    def update_guests(self, n: int, names: Optional[list] = None) -> None:
        text = f"{n} guest{'s' if n != 1 else ''} connected"
        if names:
            text += " — " + ", ".join(names)
        self.guests_label.setText(text)
        self.guests_label.setToolTip(", ".join(names) if names else "")


class LinkSettingsDialog(_FitsContents, QDialog):
    def __init__(self, main) -> None:  # main: MainWindow
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Link settings")
        self.setMinimumWidth(500)
        settings = main.core.store.settings
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # -- how the link reaches this PC ---------------------------------------
        lay.addWidget(QLabel("<b>How friends reach your board</b>"))

        def _choice(text: str, hint: str) -> QRadioButton:
            radio = QRadioButton(text)
            lay.addWidget(radio)
            label = QLabel(hint)
            label.setWordWrap(True)
            label.setStyleSheet("color:#94a698; font-size:12px;")
            # a real margin, not CSS: QLabel counts it when it works out how
            # tall its wrapped text is (CSS margins made the layout too short)
            label.setContentsMargins(26, 0, 0, 0)
            lay.addWidget(label)
            return radio

        self.fixed_radio = _choice(
            "Fixed link (recommended)",
            "The same link every time — across restarts, until you Reset it. "
            "Peer-to-peer through iroh's free relays, end-to-end encrypted. "
            "Nothing to install, no account.")
        self.cf_radio = _choice(
            "Cloudflare quick tunnel",
            "A new link every session. Downloads cloudflared once.")

        self.adv_check = QCheckBox(
            "Enable advanced settings (permanent ngrok link)")
        self.adv_check.setChecked(bool(settings.get("advanced_link")))
        self.adv_check.toggled.connect(self._update_visible)
        lay.addWidget(self.adv_check)

        # -- advanced: ngrok + its fields -------------------------------------
        self.adv_box = QWidget()
        adv = QVBoxLayout(self.adv_box)
        adv.setContentsMargins(0, 4, 0, 0)
        adv.setSpacing(10)

        self.ngrok_radio = QRadioButton("ngrok static domain — the same URL forever")
        adv.addWidget(self.ngrok_radio)
        if settings.get("share_method") != "tunnel":
            self.fixed_radio.setChecked(True)
        elif settings.get("tunnel_provider") == "ngrok":
            self.ngrok_radio.setChecked(True)
        else:
            self.cf_radio.setChecked(True)

        # ngrok section
        self.ngrok_box = QGroupBox("ngrok static domain")
        nl = QVBoxLayout(self.ngrok_box)
        help_label = QLabel(
            'Free: create an account at '
            '<a href="https://ngrok.com" style="color:#3af08b;">ngrok.com</a>, copy your '
            '<b>authtoken</b> and your assigned <b>*.ngrok-free.app domain</b> '
            '(Dashboard → Domains), and paste both below. If the free limits are '
            'ever exceeded the tunnel just stops — nothing is billed.')
        help_label.setWordWrap(True)
        help_label.setOpenExternalLinks(True)
        help_label.setStyleSheet("color:#94a698; font-size:12px;")
        nl.addWidget(help_label)
        form = QFormLayout()
        self.token_edit = QLineEdit(settings.get("ngrok_authtoken") or "")
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.domain_edit = QLineEdit(settings.get("ngrok_domain") or "")
        self.domain_edit.setPlaceholderText("yourname.ngrok-free.app")
        form.addRow("Authtoken", self.token_edit)
        form.addRow("Static domain", self.domain_edit)
        nl.addLayout(form)
        adv.addWidget(self.ngrok_box)

        lay.addWidget(self.adv_box)

        own = QLabel("Have your own domain? Enter it as <b>Your own address</b> in the "
                     "Share window — it takes over from all of these.")
        own.setWordWrap(True)
        own.setStyleSheet("color:#94a698; font-size:12px;")
        lay.addWidget(own)

        note = QLabel("Switching applies right away; guests on the old link are "
                      "disconnected.")
        note.setStyleSheet("color:#5f6f63; font-size:11px;")
        lay.addWidget(note)

        # -- VRChat on another device + fixed ports (folded away) --------------
        self.net_btn = _fold_button()
        self.net_btn.clicked.connect(self._toggle_net)
        lay.addWidget(self.net_btn)
        self.net_box = QWidget()
        net = QVBoxLayout(self.net_box)
        net.setContentsMargins(0, 0, 0, 0)
        net.setSpacing(8)
        self.remote_check = QCheckBox(
            "VRChat on another device (Quest standalone / Android phone)")
        self.remote_check.setChecked(bool(settings.get("osc_remote")))
        net.addWidget(self.remote_check)
        remote_hint = QLabel(
            "Listens on your network instead of only this PC, so VRChat on a "
            "Quest or phone on the same Wi-Fi finds the relay. Desktop VRChat "
            "doesn't need it — it only ever talks to programs on its own PC. "
            "Windows may ask to let the app through its firewall: allow it on "
            "private networks.")
        remote_hint.setWordWrap(True)
        remote_hint.setStyleSheet("color:#94a698; font-size:12px;")
        remote_hint.setContentsMargins(26, 0, 0, 0)
        net.addWidget(remote_hint)
        ports = QFormLayout()

        def _port_spin(value: int, automatic: bool) -> QSpinBox:
            spin = QSpinBox(minimum=0 if automatic else 1, maximum=65535)
            if automatic:
                spin.setSpecialValueText("automatic")
            spin.setValue(int(value or 0) if automatic else int(value or 3080))
            return spin

        self.lan_check = QCheckBox("Web server reachable from your network")
        self.lan_check.setChecked(bool(settings.get("web_lan")))
        net.addWidget(self.lan_check)
        lan_hint = QLabel(
            "Open the admin panel from a phone or another computer at home. "
            "Off = this PC only. Never through the public link either way.")
        lan_hint.setWordWrap(True)
        lan_hint.setStyleSheet("color:#94a698; font-size:12px;")
        lan_hint.setContentsMargins(26, 0, 0, 0)
        net.addWidget(lan_hint)
        self.osc_port_spin = _port_spin(settings.get("osc_in_port"), True)
        self.oq_port_spin = _port_spin(settings.get("oscquery_port"), True)
        self.web_port_spin = _port_spin(settings.get("web_port"), False)
        ports.addRow("OSC port", self.osc_port_spin)
        ports.addRow("OSCQuery port", self.oq_port_spin)
        ports.addRow("Web server port", self.web_port_spin)
        net.addLayout(ports)
        ports_hint = QLabel(
            "Fixed ports are for firewalls that open ports rather than programs "
            "(ufw, firewalld): open the OSC port (UDP) and the OSCQuery port "
            "(TCP). <i>Automatic</i> picks a free port each start. The web "
            "server port is what a reverse proxy or port forward points at.")
        ports_hint.setWordWrap(True)
        ports_hint.setStyleSheet("color:#94a698; font-size:12px;")
        net.addWidget(ports_hint)
        self.net_status = QLabel()
        self.net_status.setWordWrap(True)
        self.net_status.setStyleSheet("color:#5f6f63; font-size:11px;")
        net.addWidget(self.net_status)
        lay.addWidget(self.net_box)
        # open by itself when something in it isn't the default
        self._net_open = bool(settings.get("osc_remote") or settings.get("osc_in_port")
                              or settings.get("oscquery_port") or settings.get("web_lan")
                              or int(settings.get("web_port") or 3080) != 3080)
        self._refresh_net_status()

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        # one choice across both groups (ngrok sits in the advanced box)
        self.method_group = QButtonGroup(self)
        for radio in (self.fixed_radio, self.cf_radio, self.ngrok_radio):
            self.method_group.addButton(radio)
            radio.toggled.connect(self._update_visible)
        self._update_visible()

    def _update_visible(self) -> None:
        advanced = self.adv_check.isChecked()
        if not advanced and self.ngrok_radio.isChecked():
            self.cf_radio.setChecked(True)   # hidden options never stay picked
        self.adv_box.setVisible(advanced)
        self.ngrok_box.setVisible(advanced and self.ngrok_radio.isChecked())
        # "&&": a single & would turn into a keyboard-shortcut underline
        self.net_btn.setText(("▾  " if self._net_open else "▸  ")
                             + "Network && ports — Quest / phone, firewall, LAN")
        self.net_box.setVisible(self._net_open)
        self._fit(shrink=True)

    def _toggle_net(self) -> None:
        self._net_open = not self._net_open
        self._update_visible()

    def _refresh_net_status(self) -> None:
        """What the connection uses right now (a taken port shows here)."""
        link = self.main.core.link
        status = link.status() if callable(getattr(link, "status", None)) else {}
        if not status.get("osc_port"):
            self.net_status.setText("")
            return
        where = ("your network (every interface)" if status.get("remote")
                 else "this PC only")
        text = (f"Now: listening on {where} — OSC port {status.get('osc_port')}, "
                f"OSCQuery port {status.get('oscquery_port')}.")
        warnings = status.get("port_warnings") or []
        if warnings:
            text += "<br><span style='color:#facc15;'>⚠ " + "<br>⚠ ".join(warnings) + "</span>"
        self.net_status.setText(text)

    def _save(self) -> None:
        store = self.main.core.store
        advanced = self.adv_check.isChecked()

        method = "fixed" if self.fixed_radio.isChecked() else "tunnel"
        provider = store.settings.get("tunnel_provider") or "cloudflare"
        if self.ngrok_radio.isChecked():
            provider = "ngrok"
            if not (self.token_edit.text().strip() and self.domain_edit.text().strip()):
                QMessageBox.warning(self, "Missing info",
                                    "ngrok needs both the authtoken and the static domain.")
                return
        elif self.cf_radio.isChecked() or (provider == "ngrok" and not advanced):
            provider = "cloudflare"   # hidden options never stay active

        problem = self._check_ports()
        if problem:
            QMessageBox.warning(self, "Check the ports", problem)
            return

        provider_changed = provider != (store.settings.get("tunnel_provider") or "cloudflare")
        store.set("advanced_link", advanced)
        store.set("share_method", method)
        store.set("tunnel_provider", provider)
        store.set("ngrok_authtoken", self.token_edit.text().strip())
        store.set("ngrok_domain", self.domain_edit.text().strip())

        def apply_links(port_moved: bool = False) -> None:
            # a tunnel only learns the web port when it starts: restart it
            # if the port moved
            self.main.apply_link_settings(provider_changed=provider_changed or port_moved)

        # VRChat connection + ports: only what changed is re-applied
        net = {"osc_remote": self.remote_check.isChecked(),
               "osc_in_port": self.osc_port_spin.value(),
               "oscquery_port": self.oq_port_spin.value()}
        if any(store.settings.get(k) != v for k, v in net.items()):
            for key, value in net.items():
                store.set(key, value)
            self.main.restart_vrchat_link()
        web_port = self.web_port_spin.value()
        port_changed = web_port != int(store.settings.get("web_port") or 3080)
        lan_changed = self.lan_check.isChecked() != bool(store.settings.get("web_lan"))
        if port_changed or lan_changed:
            store.set("web_port", web_port)
            store.set("web_lan", self.lan_check.isChecked())
            # the listener first, then the link: one Save that switches to
            # the tunnel AND moves the port starts the tunnel once, on the
            # new port
            self.main.change_web_listener(web_port if port_changed else None,
                                          then=apply_links)
        else:
            apply_links()
        self.accept()

    def _check_ports(self) -> str:
        """What's wrong with the port fields ("" = fine)."""
        osc, oq, web = (self.osc_port_spin.value(), self.oq_port_spin.value(),
                        self.web_port_spin.value())
        stored = self.main.core.store.settings
        for name, port, key in (("OSC", osc, "osc_in_port"), ("OSCQuery", oq, "oscquery_port"),
                                ("web server", web, "web_port")):
            # a low port already in settings.json was set on purpose: keep it
            if port and port < 1024 and port != int(stored.get(key) or 0):
                return (f"The {name} port must be 1024 or higher (lower ports "
                        f"need administrator rights on Linux).")
        if osc in (9000, 9001):
            return (f"The OSC port can't be {osc} — that's VRChat's own OSC "
                    f"port. Leave it on automatic or pick another one.")
        if oq and oq == web:
            return "The OSCQuery port and the web server port can't be the same."
        return ""
