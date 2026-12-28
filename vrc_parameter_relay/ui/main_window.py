"""Main window: control board, live parameter dock, share dialog."""
from __future__ import annotations

import html
import logging
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QObject, QSize, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QDockWidget, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QRadioButton, QScrollArea, QSystemTrayIcon, QTextBrowser, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME, AUTHOR, GITHUB_URL, __version__, debug_export, resource_path, updater
from .. import param_filters as pf
from ..core import VRCFURY_NOTICE_TEXT, VRCFURY_NOTICE_TITLE, vrcfury_tag
from ..finder import FLIP_TEXT, LISTEN_TEXT, SILENT_TEXT, best_match
from ..fixed_link import FixedLink
from ..webserver import compose_public_url, normalize_public_url
from .dialogs import ControlDialog, ParamPickerDialog, ShareDialog
from .theme import (
    DEFAULT_FONT, DEFAULT_THEME, FONT_GROUPS, THEME_LABELS, THEME_ORDER,
    accent_of, build_qss,
)
from .whats_new import WhatsNewDialog
from .whats_new import should_show as whats_new_due
from .whats_new import unseen as unseen_news
from .widgets import (
    CategoryBox, ControlCard, FlowLayout, GuestPanel, ParamTree, PointerHold, RowBlink,
    Spotlight, TipToast, drag_ghost,
)

# settings whose change means: switch what carries the link
LINK_KEYS = {"public_url", "share_method", "tunnel_provider", "ngrok_authtoken",
             "ngrok_domain"}
# ...and: restart the VRChat connection
VRCHAT_KEYS = {"osc_remote", "osc_in_port", "oscquery_port"}

RELEASES_URL = f"{GITHUB_URL}/VRCParameterRelay/releases"


def pick_update_asset(assets: list, platform: Optional[str] = None) -> Optional[dict]:
    """The one release download that fits this OS, or None (-> releases page).

    Windows ships a stable `…-Windows.exe`; Linux ships a versioned
    `….AppImage` (whose `.zsync` sidecar must not match).
    """
    plat = platform or sys.platform
    suffix = ".exe" if plat.startswith("win") else (
        ".appimage" if plat.startswith("linux") else None)
    if suffix:
        for asset in assets or []:
            if str(asset.get("name", "")).lower().endswith(suffix):
                return asset
    return None


def _download_dir() -> Path:
    loc = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    path = Path(loc) if loc else Path.home() / "Downloads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _unique_path(folder: Path, name: str) -> Path:
    """`name`, or `name (2)` etc. — never overwrite an earlier download."""
    path = folder / name
    stem, dot, ext = name.rpartition(".")
    n = 2
    while path.exists():
        path = folder / (f"{stem} ({n}).{ext}" if dot else f"{name} ({n})")
        n += 1
    return path


def _reveal_file(path: Path) -> None:
    """Show the finished download: select it in Explorer / open its folder."""
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", f"/select,{path}"])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


class CoreBridge(QObject):
    """Marshals AppCore events (worker threads) onto the Qt main thread.

    VRChat can stream thousands of values a second, far more than anyone
    sees. The first one is shown at once, the ones after it are gathered (the
    newest value per parameter) and shown together every BATCH_MS, as one
    {"t": "params", "values": {name: (ptype, value)}} event."""
    event = Signal(object)
    _waiting = Signal()

    BATCH_MS = 50

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._values: dict[str, tuple[str, Any]] = {}
        self._timer = QTimer(self, singleShot=True, interval=self.BATCH_MS)
        self._timer.timeout.connect(self._show)
        self._waiting.connect(self._on_waiting)

    def post(self, event: dict) -> None:
        """AppCore's listener; called from any thread."""
        if event["t"] == "param":
            with self._lock:
                first = not self._values
                self._values[event["name"]] = (event["ptype"], event["value"])
            if first:
                self._waiting.emit()
            return
        self._send()    # what came before this event stays before it
        self.event.emit(event)

    def _send(self) -> bool:
        with self._lock:
            values, self._values = self._values, {}
        if values:
            self.event.emit({"t": "params", "values": values})
        return bool(values)

    def _on_waiting(self) -> None:
        if not self._timer.isActive():
            self._show()

    def _show(self) -> None:
        if self._send():
            self._timer.start()


HEADER_H = 58          # header and dock title share one height so borders align
ONE_COLUMN_BELOW = 540  # board viewport width where it collapses to one column


DOCK_TITLE_H = 42


class _TitleBar(QWidget):
    """QDockWidget sizes custom title bars by sizeHint, not fixed height."""

    def sizeHint(self) -> QSize:
        return QSize(200, DOCK_TITLE_H)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, DOCK_TITLE_H)


class MainWindow(QMainWindow):
    # (release info from updater.check_for_update or None, manual check?)
    update_checked = Signal(object, bool)
    activate_requested = Signal()  # another start was attempted (from a thread)

    def __init__(self, core, tunnel, web, fixed=None) -> None:
        super().__init__()
        self.core = core
        self.tunnel = tunnel
        self.web = web
        # the fixed link — made here when the caller has none (tests)
        self.fixed = fixed if fixed is not None else FixedLink(core.store, web)
        self.cards: dict[str, ControlCard] = {}      # control id -> card
        self.param_items: dict[str, QTreeWidgetItem] = {}
        # "Find by using it" in the parameter dock (core.finder does the work)
        self._finding = False
        self._find_cands: dict[str, dict] = {}
        self._find_order: Optional[list[str]] = []  # None = sort it again
        self._find_best: Optional[str] = None
        self._find_picked = False  # a row was clicked: leave the selection alone
        # the Filter button: what the list and Find leave out (param_filters)
        self.filters = pf.ParamFilter(core.store.settings)
        self.guest_count = 0
        self.guest_names: list[str] = []

        self.setWindowTitle(APP_NAME)
        self._restore_window_size()

        self.bridge = CoreBridge()
        self.bridge.event.connect(self._on_event)
        core.add_listener(self.bridge.post)
        tunnel.on_change = lambda st: core.emit({"t": "tunnel", **st})
        self.fixed.on_change = lambda st: core.emit({"t": "fixed_link", **st})

        self._build_header()
        self._build_board_area()
        self._build_params_dock()
        self.share_dialog = ShareDialog(self)
        self.web.share_link = self.current_share_url   # admin panel Settings
        # one-time tips at the bottom of the window (the first VRCFury parameter)
        self.tip_toast = TipToast(self)
        # who's connected, from the guests chip: Disconnect / Block / Unblock
        self.guest_panel = GuestPanel(self)
        self.guest_panel.kick.connect(lambda gid: self.web.kick_guest(gid))
        self.guest_panel.block.connect(lambda gid: self.web.block_guest(gid))
        self.guest_panel.unblock.connect(lambda bid: self.web.unblock(bid))
        # where What's new's "Take me there" points (reveal)
        self.spotlight = Spotlight(self)
        self.statusBar().showMessage("Starting…")
        self._update_info: Optional[dict] = None  # newest release, once known
        self.update_label = QLabel()
        self.update_label.setOpenExternalLinks(False)
        self.update_label.linkActivated.connect(lambda _href: self._open_update_dialog())
        self.update_label.setVisible(False)
        self.statusBar().addWidget(self.update_label)

        credit = QLabel(
            f'{APP_NAME} v{__version__} · made by <a href="{GITHUB_URL}" '
            f'style="color:#3af08b; text-decoration:none;">{AUTHOR}</a>&nbsp;')
        credit.setOpenExternalLinks(True)
        self.statusBar().addPermanentWidget(credit)

        self.update_checked.connect(self._on_update_checked)
        # queued across threads: the guard fires from its listener thread
        self.activate_requested.connect(self._tray_show)

        self._build_tray()
        self._rebuild_board()
        self._refresh_params(core.param_snapshot())
        self._refresh_pause_btn()
        self._refresh_find_btn()
        self._whats_new_checked = False  # shown on the window's first appearance
        self._start_update_check()

    # -- system tray -------------------------------------------------------------

    def _build_tray(self) -> None:
        self._quitting = False
        self._tray_notice_shown = False
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon_file = resource_path("assets/icon.ico")
        icon = QIcon(str(icon_file)) if icon_file.exists() else self.windowIcon()
        self.tray = QSystemTrayIcon(icon, self)
        self._tray_menu = QMenu()
        self._tray_menu.addAction("Open", self._tray_show)
        self._tray_pause = self._tray_menu.addAction("Pause sharing",
                                                     self._toggle_pause)
        self._tray_menu.addAction("Copy share link", self._tray_copy_link)
        self._tray_menu.addAction("Open board in browser", self._tray_open_browser)
        self._tray_menu.addAction("Open admin panel", self._tray_open_admin)
        self._tray_menu.addSeparator()
        self._tray_menu.addAction("Quit", self.quit_app)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.setToolTip(APP_NAME)
        self.tray.activated.connect(
            lambda reason: self._tray_show()
            if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def _tray_show(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _tray_copy_link(self) -> None:
        url = self.current_share_url()
        if url:
            QGuiApplication.clipboard().setText(url)
            if self.tray:
                if self.core.sharing_enabled:
                    self.tray.showMessage(APP_NAME, "Share link copied.",
                                          QSystemTrayIcon.Information, 2000)
                else:
                    # be honest about what the guest will see — a silently
                    # paused board looks like the app is broken
                    self.tray.showMessage(
                        APP_NAME,
                        "Share link copied — sharing is PAUSED, so guests "
                        "only see a paused board. Pick “Start/Resume "
                        "sharing” here (or ▶ in the app) to go live.",
                        QSystemTrayIcon.Warning, 4000)

    def _tray_open_browser(self) -> None:
        """Open the guest board here — the tray equivalent of the window."""
        url = self.current_share_url()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _tray_open_admin(self) -> None:
        """Open the admin web panel — full board editing without the window."""
        QDesktopServices.openUrl(QUrl(self.share_dialog.admin_url()))

    def current_share_url(self) -> str:
        """The link guests should use right now (own address, fixed link,
        tunnel or local)."""
        token = self.core.guest_token()
        method = self.share_method()
        if method == "own":
            return compose_public_url(self.own_address(), token)
        if method == "fixed" and self.fixed.url():
            return self.fixed.url()   # the same before and after it is up
        if self.tunnel.state == "online" and self.tunnel.url:
            return f"{self.tunnel.url}/?k={token}"
        port = self.web.port or self.web.requested_port
        return f"http://127.0.0.1:{port}/?k={token}"

    def quit_app(self) -> None:
        self._quitting = True
        self.close()

    # -- window geometry ---------------------------------------------------------

    #: fresh-install window size (no saved geometry yet) — a comfortable
    #: two-column fit
    DEFAULT_SIZE = (1280, 750)

    def _restore_window_size(self) -> None:
        saved = self.core.store.settings.get("window_size")
        try:
            w, h = int(saved[0]), int(saved[1])
            if w < 480 or h < 360:
                raise ValueError
            self.resize(w, h)
        except (TypeError, ValueError, IndexError):
            self.resize(*self.DEFAULT_SIZE)
        if self.core.store.settings.get("window_maximized"):
            self.setWindowState(Qt.WindowMaximized)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # after an update, the first time the window shows (a start in the
        # tray waits until it is opened): what changed, once
        if not self._whats_new_checked:
            self._whats_new_checked = True
            if whats_new_due(self.core.store.settings):
                QTimer.singleShot(500, self._show_whats_new)

    def _show_whats_new(self) -> None:
        pages = unseen_news(self.core.store.settings)  # before marking them seen
        self.core.store.set("last_seen_version", __version__)
        WhatsNewDialog(self, pages).exec()

    # Where What's new's "Take me there" can lead (whats_new.py names them).
    REVEAL_PLACES = ("guests", "find", "hide")

    def reveal(self, place: str) -> bool:
        """Open the spot a change lives in and blink an outline around it.
        False for a place this window doesn't have."""
        if place == "guests":
            if not self.guest_panel.isVisible():
                self.guest_panel.toggle(self.guest_chip)
            target = self.guest_chip
        elif place in ("find", "hide"):
            self.params_dock.setVisible(True)
            # Find shows only while VRChat is connected: otherwise the search
            # box beside it
            want = self.find_btn if place == "find" else self.filter_btn
            target = want if want.isVisibleTo(self) else self.search
        else:
            return False
        accent = accent_of(self.core.store.settings.get("theme") or "neon")
        self.spotlight.point_at(target, accent)
        return True

    def closeEvent(self, event) -> None:
        size = self.normalGeometry().size()  # pre-maximize size, not the screen's
        self.core.store.set("window_size", [size.width(), size.height()])
        self.core.store.set("window_maximized", self.isMaximized())
        # closing keeps the relay alive in the tray (unless quitting for real)
        if (not self._quitting and self.tray is not None
                and self.core.store.settings.get("close_to_tray", True)):
            event.ignore()
            self.hide()
            if not self._tray_notice_shown:
                self._tray_notice_shown = True
                self.tray.showMessage(
                    APP_NAME,
                    "Still running here — sharing stays up. "
                    "Right-click the icon for options.",
                    QSystemTrayIcon.Information, 4000)
            return
        super().closeEvent(event)

    # -- layout -----------------------------------------------------------------

    def _build_header(self) -> None:
        header = QWidget(objectName="Header")
        header.setFixedHeight(HEADER_H)
        lay = QHBoxLayout(header)
        lay.setContentsMargins(16, 6, 16, 6)

        left = QVBoxLayout()
        left.setSpacing(0)
        name_row = QHBoxLayout()
        name_row.setSpacing(2)
        self.board_name = QLineEdit(objectName="BoardName")
        self.board_name.setPlaceholderText("Avatar name")
        self.board_name.setToolTip("Name this avatar — named avatars are kept "
                                   "for offline editing")
        self.board_name.setMinimumWidth(110)
        self.board_name.setMaximumWidth(300)
        self.board_name.editingFinished.connect(
            lambda: self.core.rename_avatar(self.board_name.text()))
        name_row.addWidget(self.board_name)
        self.avatar_menu_btn = QToolButton(objectName="AvatarMenu")
        self.avatar_menu_btn.setText("▾")
        self.avatar_menu_btn.setToolTip("Open a saved avatar (● = worn in VRChat)")
        self.avatar_menu_btn.setCursor(Qt.PointingHandCursor)
        self.avatar_menu_btn.clicked.connect(self._show_avatar_menu)
        name_row.addWidget(self.avatar_menu_btn)
        name_row.addSpacing(6)
        self.live_badge = QLabel("", objectName="LiveBadge")
        self.live_badge.setFixedHeight(20)
        self.live_badge.setVisible(False)
        name_row.addWidget(self.live_badge, 0, Qt.AlignVCenter)
        name_row.addStretch(1)
        self.avatar_label = QLabel("waiting for VRChat…", objectName="AvatarId")
        self.avatar_label.setMinimumWidth(60)  # allow clipping instead of forcing width
        left.addLayout(name_row)
        left.addWidget(self.avatar_label)
        lay.addLayout(left, 1)

        self.preset_combo = QComboBox(objectName="PresetCombo")
        self.preset_combo.setToolTip("Preset — a separate board layout for this avatar")
        self.preset_combo.setMinimumWidth(110)
        self.preset_combo.setMaximumWidth(160)
        self.preset_combo.activated.connect(self._preset_chosen)
        lay.addWidget(self.preset_combo)
        preset_menu_btn = QToolButton(objectName="CardMenu")
        preset_menu_btn.setText("⋯")
        preset_menu_btn.setToolTip("Add, rename or delete presets")
        preset_menu_btn.setCursor(Qt.PointingHandCursor)
        preset_menu_btn.clicked.connect(self._show_preset_menu)
        lay.addWidget(preset_menu_btn)

        self.vrc_chip = QLabel("VRChat: searching", objectName="Chip")
        self.guest_chip = QPushButton("guests: 0", objectName="ChipBtn")
        self.guest_chip.setCursor(Qt.PointingHandCursor)
        self.guest_chip.setToolTip("Who's connected — disconnect or block someone there")
        self.guest_chip.clicked.connect(self._show_guest_list)
        lay.addWidget(self.vrc_chip)
        lay.addWidget(self.guest_chip)

        self.yolo_btn = QPushButton("⚡ YOLO", objectName="YoloToggle")
        self.yolo_btn.setCheckable(True)
        self.yolo_btn.setChecked(self.core.yolo_enabled)
        self.yolo_btn.setToolTip(
            "YOLO mode: guests get the full live parameter list and can set anything,\n"
            "ignoring category locks. Stays on until you turn it off — even after restarts.")
        self.yolo_btn.toggled.connect(lambda on: self.request_yolo(on, self.yolo_btn))

        sync_btn = QPushButton("⟳ Resync", objectName="SyncBtn")
        sync_btn.setToolTip("Re-sync avatar && parameters from VRChat now")
        sync_btn.clicked.connect(lambda: self.core.link.refetch())
        self.sync_btn = sync_btn  # placed in the parameter panel's title bar

        self.cat_btn = QPushButton("＋ Category")
        self.cat_btn.setToolTip("Add another category box to the board")
        self.cat_btn.clicked.connect(lambda: self.core.add_category())
        self.pause_btn = QPushButton("■ STOP", objectName="PauseBtn")  # in board toolbar
        self.pause_btn.setCursor(Qt.PointingHandCursor)
        self.pause_btn.clicked.connect(self._toggle_pause)
        share_btn = QPushButton("Share", objectName="Primary")
        share_btn.clicked.connect(self._open_share)
        help_btn = QPushButton("?", objectName="HelpBtn")
        help_btn.setFixedWidth(34)
        help_btn.setToolTip("Help")
        help_btn.clicked.connect(lambda: HelpDialog(self).exec())
        #  = Segoe MDL2 "Setting" — a flat monochrome pictogram, so it
        # matches the other header buttons instead of a colour emoji gear
        #  is Segoe MDL2 (Windows only); elsewhere use the plain
        # gear with a text-presentation selector so it is not a colour emoji
        gear_glyph = "" if sys.platform == "win32" else "⚙︎"
        self.gear_btn = QPushButton(gear_glyph, objectName="GearBtn")
        self.gear_btn.setFixedWidth(34)
        self.gear_btn.setToolTip("Settings — design && font")
        self.gear_btn.setCursor(Qt.PointingHandCursor)
        self.gear_btn.clicked.connect(self._open_settings)
        lay.addWidget(share_btn)
        lay.addWidget(help_btn)
        lay.addWidget(self.gear_btn)

        # chips are QLabels that would otherwise stretch to the header's height
        for widget in (self.vrc_chip, self.guest_chip, share_btn,
                       help_btn, self.gear_btn, self.preset_combo, preset_menu_btn):
            widget.setFixedHeight(34)

        # full-window header (above the dock too) so its width requirement
        # doesn't stack on top of the parameter panel's
        self.setMenuWidget(header)

        wrapper = QWidget()
        wl = QVBoxLayout(wrapper)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)

        # slim toolbar above the categories — board-level actions live here so
        # the header stays avatar/sharing state only
        self.board_toolbar = QWidget()
        bar = QHBoxLayout(self.board_toolbar)
        bar.setContentsMargins(14, 10, 14, 0)
        bar.setSpacing(8)
        bar.addWidget(self.cat_btn)
        bar.addWidget(self.yolo_btn)
        bar.addWidget(self.pause_btn)
        bar.addStretch(1)
        for widget in (self.cat_btn, self.yolo_btn, self.pause_btn):
            widget.setFixedHeight(32)
        left.addWidget(self.board_toolbar)

        self.board_scroll = QScrollArea(widgetResizable=True)
        self.board_container = QWidget(objectName="BoardArea")
        self.board_cols_layout = QHBoxLayout(self.board_container)
        self.board_cols_layout.setContentsMargins(14, 14, 14, 14)
        self.board_cols_layout.setSpacing(12)
        self.col_layouts: list[QVBoxLayout] = [QVBoxLayout(), QVBoxLayout()]
        for col in self.col_layouts:
            col.setSpacing(12)
            col.setAlignment(Qt.AlignTop)
            self.board_cols_layout.addLayout(col, 1)
        self.board_scroll.setWidget(self.board_container)
        left.addWidget(self.board_scroll, 1)

        self.empty_label = QLabel(
            "Waiting for VRChat…\n\nStart VRChat with OSC enabled and load into an avatar.",
            alignment=Qt.AlignCenter)
        self.empty_label.setStyleSheet("color:#6d6d82; font-size:14px;")
        left.addWidget(self.empty_label, 2)
        body.addLayout(left, 1)

        # pull-tab: < opens the parameter panel, > tucks it away; the dock
        # separator right of it is the full-height resize line
        self.dock_toggle = QPushButton(">", objectName="DockToggle")
        self.dock_toggle.setFixedSize(26, 84)
        self.dock_toggle.setCursor(Qt.PointingHandCursor)
        self.dock_toggle.setToolTip("Show/hide the avatar parameters panel\n"
                                    "(double-click a parameter there to add it)")
        self.dock_toggle.clicked.connect(
            lambda: self.params_dock.setVisible(not self.params_dock.isVisible()))
        tab_wrap = QVBoxLayout()
        tab_wrap.setContentsMargins(0, 0, 0, 0)
        tab_wrap.addStretch(1)
        tab_wrap.addWidget(self.dock_toggle)
        tab_wrap.addStretch(1)
        body.addLayout(tab_wrap)

        wl.addLayout(body, 1)
        self.setCentralWidget(wrapper)

    def _build_board_area(self) -> None:
        pass  # built inside _build_header's wrapper

    def _build_params_dock(self) -> None:
        self.params_dock = QDockWidget("Avatar parameters", self)
        self.params_dock.setFeatures(QDockWidget.NoDockWidgetFeatures)

        # custom title bar matching the header so the top border runs
        # continuously across the whole window
        title_bar = _TitleBar(objectName="DockTitle")
        tl = QHBoxLayout(title_bar)
        tl.setContentsMargins(14, 0, 14, 0)
        tl.addWidget(QLabel("Avatar parameters", objectName="DockTitleText"))
        tl.addStretch(1)
        self.sync_btn.setFixedHeight(30)
        self.sync_btn.setCursor(Qt.PointingHandCursor)
        tl.addWidget(self.sync_btn)
        self.params_dock.setTitleBarWidget(title_bar)

        inner = QWidget()
        lay = QVBoxLayout(inner)
        # no side margins: the parameter table runs edge to edge; the search
        # box and the hints below get their own inset instead
        lay.setContentsMargins(0, 10, 0, 10)
        lay.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setContentsMargins(12, 0, 12, 0)
        self.search = QLineEdit(placeholderText="Search parameters…")
        self.search.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search)
        # lit while it leaves something out; opens the panel under this row
        self.filter_btn = QPushButton("Filter", objectName="FilterBtn", checkable=True)
        self.filter_btn.setCursor(Qt.PointingHandCursor)
        self.filter_btn.setToolTip("Which parameters are left out of the list and of "
                                   "Find.\nA search still finds them.")
        self.filter_btn.clicked.connect(self._toggle_filter_panel)
        search_row.addWidget(self.filter_btn)
        # only while the worn avatar is shown: the search needs VRChat
        self.find_btn = QPushButton("Find", objectName="FindBtn", checkable=True)
        self.find_btn.setCursor(Qt.PointingHandCursor)
        self.find_btn.setToolTip("Flip something in VRChat's menu and see which "
                                 "parameter it is")
        self.find_btn.clicked.connect(self._toggle_find)
        self.find_btn.setVisible(False)
        search_row.addWidget(self.find_btn)
        lay.addLayout(search_row)
        self.find_status = QLabel(objectName="FindStatus")
        self.find_status.setWordWrap(True)
        self.find_status.setStyleSheet(
            "color:#eafff0; font-size:12px; font-weight:600; padding:0 12px;")
        self.find_status.setVisible(False)
        lay.addWidget(self.find_status)
        self._find_timer = QTimer(self, interval=200)
        self._find_timer.timeout.connect(self._tick_find)

        self._build_filter_panel(lay)

        self.tree = ParamTree()
        self.tree.setHeaderLabels(["Parameter", "Type", "Value", "×"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setTextElideMode(Qt.ElideRight)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QTreeWidget.DragOnly)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)  # name column absorbs resizes
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 52)
        self.tree.setColumnWidth(2, 76)
        self.tree.setColumnWidth(3, 40)
        self.tree.headerItem().setToolTip(3, "How often it changed since you pressed Find")
        self.tree.setColumnHidden(3, True)  # only while finding
        self.tree.itemDoubleClicked.connect(self._add_from_item)
        # a press starts a click, a double-click and a drag alike
        self.tree.itemPressed.connect(self._vrcfury_notice)
        self.tree.itemPressed.connect(self._find_row_picked)
        self.blink = RowBlink(self.tree, accent_of(
            self.core.store.settings.get("theme") or DEFAULT_THEME))
        self._pointer = PointerHold(self.tree)
        lay.addWidget(self.tree)

        hint = QLabel("Double-click or drag the parameters into a group.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8ba58f; font-size:12px; padding:0 12px;")
        lay.addWidget(hint)
        values_note = QLabel("Values update live from VRChat.")
        values_note.setStyleSheet("color:#6d6d82; font-size:11px; padding:0 12px;")
        lay.addWidget(values_note)

        self.params_dock.setWidget(inner)
        self.params_dock.setMinimumWidth(300)
        self.addDockWidget(Qt.RightDockWidgetArea, self.params_dock)
        self.params_dock.visibilityChanged.connect(
            lambda visible: self.dock_toggle.setText(">" if visible else "<"))

    def _build_filter_panel(self, lay: QVBoxLayout) -> None:
        """Under the search row: the line that says what is left out, and what
        the Filter button opens - one switch over everything, a chip per known
        group (VRChat's own, face tracking, positions, ...) and "Show only"."""
        self.filter_panel = QFrame(objectName="FilterPanel")
        pl = QVBoxLayout(self.filter_panel)
        pl.setContentsMargins(10, 8, 10, 10)
        pl.setSpacing(8)
        self.filter_switch = QCheckBox("Hide what nobody puts on a board")
        self.filter_switch.setCursor(Qt.PointingHandCursor)
        self.filter_switch.setToolTip("Off: list every parameter the avatar has. "
                                      "Your choice below is kept.")
        self.filter_switch.setChecked(self.filters.on)
        self.filter_switch.toggled.connect(self._set_filters_on)
        pl.addWidget(self.filter_switch)

        def chip_row(title: str) -> tuple[QWidget, FlowLayout]:
            box = QWidget()
            flow = FlowLayout(box, margin=0, spacing=6)
            label = QLabel(title)
            label.setStyleSheet("color:#8ba58f; font-size:12px;")
            label.setFixedHeight(24)
            flow.addWidget(label)
            pl.addWidget(box)
            return box, flow

        def chip(key: str, label: str, tip: str) -> QPushButton:
            btn = QPushButton(label, objectName="FilterChip", checkable=True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setVisible(False)
            return btn

        self.hide_box, flow = chip_row("Hide:")
        self.filter_chips: dict[str, QPushButton] = {}
        for group in pf.GROUPS:
            btn = chip(group.key, group.label,
                       f"{group.tip} Lit: left out of the list and of Find (a search "
                       "still finds them).")
            btn.setChecked(group.key in self.filters.hidden)
            btn.toggled.connect(lambda on, k=group.key: self._set_group_hidden(k, on))
            flow.addWidget(btn)
            self.filter_chips[group.key] = btn
        self.only_box, flow = chip_row("Show only:")
        self.only_chips: dict[str, QPushButton] = {}
        for key, label, tip in pf.KINDS:
            btn = chip(key, label, tip)
            btn.clicked.connect(lambda on, k=key: self._set_only(k if on else None))
            flow.addWidget(btn)
            self.only_chips[key] = btn

        self.filter_panel.setVisible(False)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(12, 0, 12, 0)
        wrap.addWidget(self.filter_panel)
        lay.addLayout(wrap)
        self.filter_note = QLabel(objectName="FilterNote")
        self.filter_note.setWordWrap(True)
        self.filter_note.setStyleSheet("color:#8ba58f; font-size:12px; padding:0 12px;")
        self.filter_note.setVisible(False)
        lay.addWidget(self.filter_note)
        self._summary_timer = QTimer(self, singleShot=True, interval=150)
        self._summary_timer.timeout.connect(self._params_changed)

    # -- responsive board columns -------------------------------------------------

    _board_cols = 2

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        target = 1 if self.board_scroll.viewport().width() < ONE_COLUMN_BELOW else 2
        if target != self._board_cols:
            self._board_cols = target
            self._rebuild_board()

    # -- core events --------------------------------------------------------------

    def _on_event(self, event: dict) -> None:
        t = event.get("t")
        if t == "params":
            values = event["values"]
            for name, (ptype, value) in values.items():
                self._update_param_row(name, ptype, value)
            for card in self.cards.values():
                if card.control["param"] in values:
                    card.update_value(values[card.control["param"]][1])
        elif t == "params_reset":
            self._refresh_params(event["params"])
        elif t == "vrcfury_followed":
            p, c = event.get("params", 0), event.get("controls", 0)
            self.statusBar().showMessage(
                f"VRCFury renamed {p} parameter{'s' if p != 1 else ''} — "
                f"{c} control{'s' if c != 1 else ''} followed", 20000)
        elif t in ("avatar", "board"):
            self._rebuild_board()
            self._refresh_find_btn()
        elif t == "vrc_status":
            self._update_vrc_chip(event)
            self._refresh_find_btn()
        elif t == "settings_changed":   # from the admin panel
            self.apply_changed_settings(event.get("keys") or ())
        elif t in ("tunnel", "fixed_link"):
            self.share_dialog.update_tunnel(event)
            self._refresh_pause_btn()
        elif t == "guests":
            self.guest_count = event["count"]
            self.guest_names = event.get("names") or []
            self.guest_chip.setText(f"guests: {self.guest_count}")
            self.guest_chip.setToolTip(
                "Connected: " + ", ".join(self.guest_names) if self.guest_names
                else "Who's connected — disconnect or block someone there")
            self.share_dialog.update_guests(self.guest_count, self.guest_names)
            self.guest_panel.set_guests(event.get("list") or [], event.get("blocked") or [])
        elif t == "token":
            self.share_dialog.refresh_state()
        elif t == "sharing":
            self.share_dialog.refresh_state()
            self._refresh_pause_btn()
        elif t == "yolo":
            self.yolo_btn.blockSignals(True)
            self.yolo_btn.setChecked(event["enabled"])
            self.yolo_btn.blockSignals(False)
            self.share_dialog.refresh_state()

    def _update_vrc_chip(self, st: dict) -> None:
        if st.get("vrchat_found") or st.get("receiving"):
            self.vrc_chip.setText("VRChat: connected")
            self.vrc_chip.setProperty("state", "ok")
        elif st.get("advertised"):
            self.vrc_chip.setText("VRChat: searching")
            self.vrc_chip.setProperty("state", "")
        else:
            self.vrc_chip.setText("VRChat: mDNS error")
            self.vrc_chip.setProperty("state", "bad")
        self.vrc_chip.style().unpolish(self.vrc_chip)
        self.vrc_chip.style().polish(self.vrc_chip)
        self.statusBar().showMessage(
            f"OSC in: {st.get('bind_host') or '127.0.0.1'}:{st.get('osc_port', '?')} "
            f"(via OSCQuery)   |   "
            f"OSC out: {st.get('send_target', '?')}   |   "
            f"advertised: {'yes' if st.get('advertised') else 'no'}   |   "
            f"web: 127.0.0.1:{self.web.port or '…'}")

    # -- board ---------------------------------------------------------------------

    def _rebuild_board(self) -> None:
        self.filters.keep = frozenset(c["param"] for c in self.core.board["controls"])
        if self.param_items:
            self._apply_filter()
        board = self.core.board
        self._refresh_avatar_header()

        self._cat_ghost = None  # cleared with the layouts below
        for col in self.col_layouts:
            while col.count():
                item = col.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        self.cards.clear()
        self.boxes: dict[str, CategoryBox] = {}

        has_avatar = self.core.avatar_id is not None
        self.empty_label.setVisible(not has_avatar)
        self.board_scroll.setVisible(has_avatar)
        self.board_toolbar.setVisible(has_avatar)
        if not has_avatar:
            return

        other_presets = [(p["id"], p["name"]) for p in self.core.list_presets()
                         if p["id"] != board.get("id")]
        values = self.core.board_values()
        missing = self.core.missing_params()   # drawn grey
        for i, category in enumerate(board["categories"]):
            box = CategoryBox(category)
            box.renamed.connect(self.core.rename_category)
            box.lock_toggled.connect(self.core.set_category_locked)
            box.delete_requested.connect(self._delete_category)
            box.control_dropped.connect(self.core.move_control_to_category)
            box.param_dropped.connect(self._param_dropped)
            box.param_onto_card.connect(self._param_onto_card)
            box.category_dropped.connect(self.core.move_category)
            box.category_drag_over.connect(self._show_cat_ghost)
            box.category_drag_done.connect(self._clear_cat_ghost)
            box.set_copy_targets(other_presets)
            box.copy_to_preset.connect(self.core.copy_category_to_preset)
            box.color_changed.connect(self.core.set_category_color)
            self.boxes[category["id"]] = box
            for control in board["controls"]:
                if control.get("cat") != category["id"]:
                    continue
                card = ControlCard(control, values.get(control["param"]),
                                   missing=control["param"] in missing)
                card.set_value.connect(self.core.set_control_value)
                card.remove_requested.connect(self.core.remove_control)
                card.edit_requested.connect(self._edit_control)
                card.repoint_requested.connect(self._repoint_control)
                box.add_card(card)
                self.cards[control["id"]] = card
            box.finalize()
            self.col_layouts[i % self._board_cols].addWidget(box)

        # in single-column mode the empty second column must not eat width
        self.board_cols_layout.setStretch(0, 1)
        self.board_cols_layout.setStretch(1, 1 if self._board_cols == 2 else 0)

    # -- avatar library + presets ---------------------------------------------------

    def _show_avatar_menu(self) -> None:
        menu = QMenu(self)
        for entry in self.core.list_avatars():
            live = entry["avatar_id"] == self.core.live_avatar_id
            label = ("● " if live else "   ") + entry["name"]
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(entry["avatar_id"] == self.core.avatar_id)
            action.triggered.connect(
                lambda _=False, aid=entry["avatar_id"]: self.core.open_avatar(aid))
        if menu.isEmpty():
            menu.addAction("No saved avatars yet").setEnabled(False)
        menu.exec(self.avatar_menu_btn.mapToGlobal(
            self.avatar_menu_btn.rect().bottomLeft()))

    def _preset_chosen(self, index: int) -> None:
        preset_id = self.preset_combo.itemData(index)
        if preset_id:
            self.core.switch_preset(preset_id)

    def _show_preset_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("＋ New preset", lambda: self.core.add_preset())
        menu.addAction("Rename preset…", self._rename_preset)
        menu.addSeparator()
        menu.addAction("Delete preset", self._delete_preset)
        menu.exec(self.cursor().pos())

    def _rename_preset(self) -> None:
        current = self.core.board
        name, ok = QInputDialog.getText(self, "Rename preset", "Preset name:",
                                        text=current.get("name", ""))
        if ok and name.strip():
            self.core.rename_preset(current["id"], name.strip())

    def _delete_preset(self) -> None:
        current = self.core.board
        if len(self.core.list_presets()) <= 1:
            QMessageBox.information(self, "Can't delete",
                                    "The avatar needs at least one preset.")
            return
        answer = QMessageBox.question(
            self, "Delete preset",
            f"Delete preset “{current.get('name')}” and everything on it?")
        if answer == QMessageBox.Yes:
            self.core.remove_preset(current["id"])

    def _refresh_avatar_header(self) -> None:
        self.board_name.setText(self.core.avatar_name)
        live = self.core.is_live
        avatar_id = self.core.avatar_id
        self.live_badge.setVisible(avatar_id is not None)
        if avatar_id is not None:
            self.live_badge.setText("● LIVE" if live else "✎ OFFLINE")
            self.live_badge.setProperty("state", "live" if live else "offline")
            self.live_badge.setToolTip(
                "You're wearing this avatar in VRChat — controls are live"
                if live else
                "Editing only — you're not wearing this avatar,\n"
                "nothing is sent to VRChat")
            self.live_badge.style().unpolish(self.live_badge)
            self.live_badge.style().polish(self.live_badge)
        if live:
            accent = accent_of(self.core.store.settings.get("theme", DEFAULT_THEME))
            self.avatar_label.setText(
                f'<span style="color:{accent}">●</span> {avatar_id}')
        elif avatar_id is not None:
            self.avatar_label.setText(
                f'<span style="color:#c9525f">{avatar_id}</span>')
        else:
            self.avatar_label.setText("waiting for VRChat…")
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for preset in self.core.list_presets():
            self.preset_combo.addItem(preset["name"], preset["id"])
        idx = self.preset_combo.findData(self.core.board.get("id"))
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    # -- category drag ghost (half-transparent landing preview) --------------------

    _cat_ghost: Optional[QLabel] = None

    def _show_cat_ghost(self, dragged_id: str, target_id: str) -> None:
        if dragged_id == target_id:
            self._clear_cat_ghost()
            return
        pixmap = drag_ghost()
        target_box = self.boxes.get(target_id)
        if pixmap is None or target_box is None:
            return
        # move_category() lands the box AFTER the target when it comes from an
        # earlier slot and BEFORE it otherwise — the preview must match that
        cats = self.core.board["categories"]
        src = next((i for i, c in enumerate(cats) if c["id"] == dragged_id), None)
        dst = next((i for i, c in enumerate(cats) if c["id"] == target_id), None)
        after = src is not None and dst is not None and src < dst
        for col in self.col_layouts:
            i = col.indexOf(target_box)
            if i == -1:
                continue
            if self._cat_ghost is not None:
                ghost_at = col.indexOf(self._cat_ghost)
                if ghost_at != -1 and ghost_at == (i + 1 if after else i - 1):
                    return  # already previewing this slot
            self._clear_cat_ghost()
            i = col.indexOf(target_box)  # removing the ghost may have shifted it
            label = QLabel()
            label.setPixmap(pixmap)
            col.insertWidget(i + 1 if after else i, label)
            self._cat_ghost = label
            return

    def _clear_cat_ghost(self) -> None:
        if self._cat_ghost is not None:
            try:
                self._cat_ghost.setParent(None)
                self._cat_ghost.deleteLater()
            except RuntimeError:
                pass  # already deleted by a board rebuild
            self._cat_ghost = None

    def _delete_category(self, cat_id: str) -> None:
        board = self.core.board
        has_controls = any(c.get("cat") == cat_id for c in board["controls"])
        if has_controls:
            answer = QMessageBox.question(
                self, "Delete category",
                "This category still has controls — they'll move to the first "
                "category. Delete it?")
            if answer != QMessageBox.Yes:
                return
        if not self.core.remove_category(cat_id):
            QMessageBox.information(self, "Can't delete",
                                    "The board needs at least one category.")

    def _edit_control(self, control_id: str) -> None:
        control = next((c for c in self.core.board["controls"] if c["id"] == control_id), None)
        if not control:
            return
        # offer what fits the parameter as VRChat reports it NOW — an avatar
        # update may have turned a Bool into an Int since the card was made
        ptype = self.core.param_type(control["param"]) or control["ptype"]
        dlg = ControlDialog(self, control["param"], ptype, existing=control,
                            suggested_on=self.core.next_on_value(control["param"], control_id))
        if dlg.exec() == QDialog.Accepted:
            self.core.update_control(control_id, **dlg.result_dict())

    def _repoint_control(self, control_id: str) -> None:
        """⋯ → Change parameter…"""
        control = next((c for c in self.core.board["controls"] if c["id"] == control_id), None)
        if not control:
            return
        dlg = ParamPickerDialog(self, self.core.param_snapshot(), control["param"],
                                missing=control["param"] in self.core.missing_params(),
                                finder=self.core.finder if self.core.is_live else None,
                                filters=self.filters,
                                accent=accent_of(self.core.store.settings.get("theme")
                                                 or DEFAULT_THEME))
        if dlg.exec() == QDialog.Accepted and dlg.chosen():
            self.core.repoint_control(control_id, dlg.chosen())

    # -- parameter dock ---------------------------------------------------------------

    def _refresh_params(self, params: dict[str, dict]) -> None:
        self.tree.clear()
        self.param_items.clear()
        self._find_order = []  # a search re-sorts the rebuilt list on its next tick
        self.filters.sockets = pf.socket_names(params)
        for name in sorted(params):
            self._update_param_row(name, params[name]["ptype"], params[name]["value"])
        self._apply_filter()

    def _update_param_row(self, name: str, ptype: str, value: Any) -> None:
        item = self.param_items.get(name)
        text = _fmt(value)
        if item is None:
            item = QTreeWidgetItem([name, ptype, text])
            item.setToolTip(0, name)  # long names elide in the stretch column
            item.setData(0, Qt.UserRole, name)
            item.setData(1, Qt.UserRole, ptype)
            self._show_type(item)
            self.tree.addTopLevelItem(item)
            self.param_items[name] = item
            self._apply_filter_item(item)
            self._summary_timer.start()
            return
        if item.data(1, Qt.UserRole) != ptype:
            item.setData(1, Qt.UserRole, ptype)
            self._show_type(item)
        if item.text(2) != text:
            item.setText(2, text)
            # in a search the row of a first flip only shows on the next tick
            if (self.filters.left_out(name) is None if self._finding
                    else not item.isHidden()):
                self.blink.hit(name, ptype)

    def _show_type(self, item: QTreeWidgetItem) -> None:
        """The Type column: SPS toggles say so, their own names don't tell
        (VF_<hash>_Socket)."""
        name, ptype = item.data(0, Qt.UserRole), item.data(1, Qt.UserRole)
        sps = self.filters.is_kind(name, pf.ONLY_SPS)
        item.setText(1, "SPS" if sps else ptype)
        item.setToolTip(1, f"An SPS toggle, going by its name ({ptype})" if sps else "")

    def _params_changed(self) -> None:
        """The avatar's list itself changed: which sockets it has, and with
        that which toggles are SPS."""
        sockets = pf.socket_names(self.param_items)
        if sockets != self.filters.sockets:
            self.filters.sockets = sockets
            for item in self.param_items.values():
                self._show_type(item)
            if self.filters.only:
                self._apply_filter()
                return
        self._update_filter_summary()

    def _apply_filter(self) -> None:
        for item in self.param_items.values():
            self._apply_filter_item(item)
        self._update_filter_summary()

    def _apply_filter_item(self, item: QTreeWidgetItem) -> None:
        name = item.data(0, Qt.UserRole)
        needle = self.search.text().lower().strip()
        match = not needle or needle in name.lower()
        if self._finding:  # only what changed since Find, on top of the search
            item.setHidden(not match or name not in self._find_cands)
            self._dim_row(item, None)
            return
        left_out = self.filters.left_out(name)
        # a hidden group stays out of the list; a search still finds it
        # (dimmed). "Show only" narrows the search too.
        dimmed = left_out if needle and left_out in pf.BY_KEY else None
        item.setHidden(not match or (left_out is not None and dimmed is None))
        self._dim_row(item, dimmed)

    # -- the Filter button -----------------------------------------------------------

    def _dim_row(self, item: QTreeWidgetItem, group: Optional[str]) -> None:
        name = item.data(0, Qt.UserRole)
        if group is None:
            for col in range(4):
                item.setData(col, Qt.ForegroundRole, None)
            item.setToolTip(0, name)
            return
        for col in range(4):
            item.setForeground(col, QColor("#5f6f64"))
        item.setToolTip(0, f"{name}\nLeft out by the “{pf.BY_KEY[group].label}” "
                           "filter, listed because it matches your search.")

    def _update_filter_summary(self) -> None:
        filters = self.filters
        counts: dict[Optional[str], int] = {}
        kinds = dict.fromkeys(self.only_chips, 0)
        hiding = 0
        for name in self.param_items:
            key = pf.group_of(name)
            counts[key] = counts.get(key, 0) + 1
            for kind in kinds:
                kinds[kind] += filters.is_kind(name, kind)
            hiding += filters.left_out(name) is not None
        for key, btn in self.filter_chips.items():
            n = counts.get(key, 0)
            btn.setText(f"{pf.BY_KEY[key].label} · {n}")
            btn.setVisible(n > 0)
            btn.setEnabled(filters.on and filters.only is None)
        for key, btn in self.only_chips.items():
            btn.setText(f"{pf.KIND_LABELS[key]} · {kinds[key]}")
            btn.setVisible(kinds[key] > 0 or filters.only == key)
            btn.setChecked(filters.only == key)
            btn.setEnabled(filters.on)
        self.hide_box.setVisible(any(counts.get(k, 0) for k in pf.GROUP_KEYS))
        self.only_box.setVisible(any(kinds.values()) or filters.only is not None)
        self.filter_btn.setChecked(filters.on and bool(hiding))
        only = f": {pf.KIND_LABELS[filters.only]}" if filters.on and filters.only else ""
        self.filter_btn.setText(f"Filter{only}")
        if self._finding:
            return  # _tick_find says what Find leaves out
        total = len(self.param_items)
        if not filters.on:
            note = "The filter is off: every parameter is listed." if total else ""
        elif filters.only:
            note = (f"Showing only {pf.KIND_LABELS[filters.only]}: "
                    f"{total - hiding:,} of {total:,} parameters")
        elif hiding:
            note = f"Hiding {hiding:,} known parameter{'s' if hiding != 1 else ''}"
        else:
            note = ""
        self._set_filter_note(note)

    def _set_filter_note(self, text: str) -> None:
        self.filter_note.setText(text)
        self.filter_note.setVisible(bool(text))

    def _toggle_filter_panel(self) -> None:
        self.filter_panel.setVisible(self.filter_panel.isHidden())
        self._update_filter_summary()  # the click toggled the button's light

    def _filter_changed(self) -> None:
        if self._finding:
            self._find_order = None
            self._tick_find()
        self._apply_filter()

    def _set_filters_on(self, on: bool) -> None:
        self.filters.on = bool(on)
        if not on:
            self.filters.only = None
        self.core.store.set(pf.SETTING_ON, self.filters.on)
        self._filter_changed()

    def _set_group_hidden(self, key: str, on: bool) -> None:
        if (key in self.filters.hidden) == bool(on):
            return
        if on:
            self.filters.hidden.add(key)
        else:
            self.filters.hidden.discard(key)
        self.core.store.set(pf.SETTING_KEY, pf.setting_from_hidden(self.filters.hidden))
        self._filter_changed()

    def _set_only(self, kind: Optional[str]) -> None:
        self.filters.only = kind
        self._filter_changed()

    # -- Find by using it ---------------------------------------------------------

    def _refresh_find_btn(self) -> None:
        live = self.core.is_live
        self.find_btn.setVisible(live)
        if not live and self._finding:
            self.core.finder.stop()
            self._end_find_view()

    def _toggle_find(self) -> None:
        if self._finding:
            self.core.finder.stop()
            self._end_find_view()
            return
        self.core.finder.start()
        self.search.clear()  # a leftover search would hide what Find finds
        self._finding = True
        self._find_cands, self._find_order, self._find_best = {}, [], None
        self._find_picked = False
        self.find_btn.setText("Stop")
        self.find_btn.setChecked(True)
        self.find_status.setVisible(True)
        self.tree.setColumnHidden(3, False)
        self._apply_filter()
        self._tick_find()
        self._find_timer.start()

    def _find_row_picked(self, *_args) -> None:
        self._find_picked = self._finding

    def _tick_find(self) -> None:
        finder = self.core.finder
        if not finder.active:  # stopped elsewhere (avatar change, the picker)
            self._end_find_view()
            return
        phase = finder.phase()
        cands, note = self.filters.split(
            finder.candidates() if phase == "watching" else [])
        if phase == "listening":
            self.find_status.setText(LISTEN_TEXT)
        elif not cands and finder.silent():
            self.find_status.setText(SILENT_TEXT)
        elif not cands:
            self.find_status.setText(FLIP_TEXT)
        else:
            self.find_status.setText("What changed last is on top: double-click it or "
                                     "drag it into a group.")
        self._set_filter_note(note)
        cands = [c for c in cands if c["name"] in self.param_items]
        for c in cands:
            self.param_items[c["name"]].setText(3, _times(c["changes"]))
        order = [c["name"] for c in cands]
        if order == self._find_order:
            return
        if self._find_order and self._pointer.holding():
            return  # the mouse is on its way to a row: don't move it away
        self._find_cands = {c["name"]: c for c in cands}
        current = self.tree.currentItem()
        for pos, name in enumerate(order):  # candidates to the top, in order
            item = self.param_items[name]
            index = self.tree.indexOfTopLevelItem(item)
            if index != pos:
                self.tree.takeTopLevelItem(index)
                self.tree.insertTopLevelItem(pos, item)
        new_top = order[:1] != (self._find_order or [])[:1]
        self._find_order = order
        self._apply_filter()
        best = best_match(cands)
        if best and best != self._find_best and not self._find_picked:
            self._find_best = best  # preselect a new best match
            current = self.param_items[best]
        if current is not None and not current.isHidden():
            self.tree.setCurrentItem(current)
        if new_top:
            self.tree.scrollToTop()

    def _end_find_view(self) -> None:
        self._find_timer.stop()
        was_finding = self._finding
        self._finding = False
        self._find_cands, self._find_order, self._find_best = {}, [], None
        self.find_btn.setChecked(False)
        self.find_btn.setText("Find")
        self.find_status.setVisible(False)
        self._set_filter_note("")
        self.tree.setColumnHidden(3, True)
        if was_finding:  # back to the full list in name order
            self._refresh_params(self.core.param_snapshot())

    def _vrcfury_notice(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        """The first time someone touches a parameter VRCFury named (VF12_ /
        VF_<hash>_): a quiet notice at the bottom on how to keep its name.
        Once - the grey cards and Change parameter… carry the tip after that."""
        name = item.data(0, Qt.UserRole) or ""
        if not vrcfury_tag(name) or self.core.store.settings.get("vrcfury_tip_seen"):
            return
        self.core.store.set("vrcfury_tip_seen", True)
        self.tip_toast.show_tip(VRCFURY_NOTICE_TITLE, VRCFURY_NOTICE_TEXT)

    def _add_from_item(self, item: QTreeWidgetItem) -> None:
        """Double-click: add instantly with defaults to the last-used category.

        Fine-tuning (control type, range, invert, label) is done afterwards
        via the card's ⋯ → Edit — the defaults are right almost every time.
        """
        name = item.data(0, Qt.UserRole)
        ptype = item.data(1, Qt.UserRole) or "Float"
        if not self.core.avatar_id:
            QMessageBox.information(
                self, "No avatar", "Waiting for VRChat — load into an avatar first.")
            return
        self.core.add_control(name, self.core.default_kind(ptype),
                              category=self._last_category())
        self._found_and_added()

    def _found_and_added(self) -> None:
        """A card made from a search ends it: the next search has to start
        from a fresh listen, or the parameter just found stays on top."""
        if self._finding:
            self.core.finder.stop()
            self._end_find_view()

    def _param_onto_card(self, control_id: str, param: str) -> None:
        """A parameter dropped onto a grey card re-points it."""
        self.core.repoint_control(control_id, param)
        self._found_and_added()

    def _param_dropped(self, param: str, ptype: str, cat_id: str, index: int) -> None:
        self._last_cat = cat_id
        self.core.add_control(param, self.core.default_kind(ptype),
                              category=cat_id, index=index)
        self._found_and_added()

    def _last_category(self) -> str:
        cats = self.core.board["categories"]
        ids = {c["id"] for c in cats}
        if getattr(self, "_last_cat", None) in ids:
            return self._last_cat
        return cats[0]["id"]

    # -- update check ---------------------------------------------------------------

    def _start_update_check(self, manual: bool = False) -> None:
        """Ask GitHub on a worker thread; the answer comes back through
        update_checked. Never blocks the window, never raises."""
        def worker() -> None:
            self.update_checked.emit(updater.check_for_update(__version__), manual)
        threading.Thread(target=worker, name="update-check", daemon=True).start()

    def check_updates_now(self) -> None:
        """Settings → Check for updates now (also reports 'up to date')."""
        self._start_update_check(manual=True)

    def _on_update_checked(self, info: Optional[dict], manual: bool) -> None:
        if info and info.get("available"):
            self._update_info = info
            self.update_label.setText(
                '<a href="#" style="color:#facc15; text-decoration:none;">'
                f'⬆ Update available: {html.escape(info["tag"])} — install it</a>')
            self.update_label.setVisible(True)
            # the launch check stays quiet about a version the user said
            # "don't remind me" to; asking by hand always shows the window
            if manual or self.core.store.settings.get("skip_update_version") != info["tag"]:
                self._open_update_dialog()
        if manual:
            settings = getattr(self, "settings_dialog", None)
            if settings is not None:
                settings.show_update_result(info)

    def _open_update_dialog(self) -> None:
        if self._update_info:
            UpdateDialog(self, self._update_info).exec()
        else:
            self.open_releases()

    def open_releases(self) -> None:
        QDesktopServices.openUrl(QUrl(RELEASES_URL))

    def skip_update(self, tag: str) -> None:
        self.core.store.set("skip_update_version", tag)
        self.update_label.setVisible(False)

    # -- sharing ------------------------------------------------------------------------

    def _show_guest_list(self) -> None:
        self.guest_panel.toggle(self.guest_chip)

    def own_address(self) -> str:
        """The user's own address from the Share window ("" = none)."""
        return self.core.store.settings.get("public_url") or ""

    def own_address_active(self) -> bool:
        return bool(self.own_address())

    def share_method(self) -> str:
        """What carries the link: "own" (your own address), "fixed" (the
        fixed link) or "tunnel" (Cloudflare / ngrok, from Link settings)."""
        if self.own_address_active():
            return "own"
        return "tunnel" if self.core.store.settings.get("share_method") == "tunnel" else "fixed"

    def _start_link(self) -> None:
        """Bring up whatever carries the link now (an own address has
        nothing to start)."""
        method = self.share_method()
        if method == "fixed":
            self.fixed.start()
        elif method == "tunnel" and self.tunnel.state in ("off", "error"):
            self.tunnel.start(self.web.port)

    def set_own_address(self, raw: str) -> str:
        """Switch sharing to (or back from) the user's own address.

        Applies at once: the listener opens to the LAN (or goes back to
        loopback) and, while sharing, the fixed link or tunnel stops or
        starts — the link guests need changes with it. Returns the cleaned
        address.
        """
        address = normalize_public_url(raw)
        if address == self.own_address():
            return address
        self.core.store.set("public_url", address)
        self.web.rebind()   # loopback <-> every interface
        if address:
            # the own address replaces the other links
            self.tunnel.stop()
            self.fixed.stop()
        elif self.core.sharing_enabled and self.web.port:
            self._start_link()
        self.share_dialog.refresh_state()
        self._refresh_pause_btn()
        return address

    def apply_link_settings(self, provider_changed: bool = False) -> None:
        """Link settings were saved: switch what carries the link right
        away, so the link in the Share window is the one that works."""
        method = self.share_method()
        if method != "fixed":
            self.fixed.stop()
        if method != "tunnel":
            self.tunnel.stop()
        elif provider_changed and self.tunnel.state != "off":
            self.tunnel.stop()   # Cloudflare <-> ngrok: a different link
        if self.core.sharing_enabled and self.web.port:
            self._start_link()
        self.share_dialog.refresh_state()
        self._refresh_pause_btn()

    def restart_vrchat_link(self) -> None:
        """Apply changed VRChat connection settings (other devices, ports)
        without freezing the window: a restart waits for mDNS to settle."""
        restart = getattr(self.core.link, "restart", None)
        if callable(restart):
            threading.Thread(target=restart, name="vrc-restart", daemon=True).start()

    def apply_changed_settings(self, keys) -> None:
        """Settings changed in the admin panel: apply them here the same way
        the Share window and Link settings would. The web server has already
        moved its listener (address/port) by the time this arrives."""
        keys = set(keys)
        if keys & (LINK_KEYS | {"web_port"}):
            # cloudflared / ngrok only learn the web port when they start
            self.apply_link_settings(provider_changed=bool(
                keys & {"tunnel_provider", "ngrok_authtoken", "ngrok_domain", "web_port"}))
        if keys & VRCHAT_KEYS:
            self.restart_vrchat_link()
        self.share_dialog.refresh_state()

    def change_web_listener(self, port: Optional[int] = None, then=None) -> None:
        """Move the web server (new port, or LAN on/off). Once it is listening
        again, ``then(port_moved)`` runs — by default: restart a running
        tunnel if the port moved (it only learns the port when it starts)."""
        old_port = self.web.port
        seq = self.web.rebind(port)
        deadline = time.time() + 5

        def default(moved: bool) -> None:
            if moved and self.share_method() == "tunnel" and self.tunnel.state != "off":
                self.tunnel.restart(self.web.port)

        def follow() -> None:
            # wait for THIS rebind (an earlier one may still be finishing)
            if (seq and getattr(self.web, "bound_seq", 0) >= seq) or time.time() > deadline:
                (then or default)(self.web.port != old_port)
                return
            QTimer.singleShot(50, follow)
        QTimer.singleShot(50, follow)

    def start_sharing(self) -> bool:
        """Same as Share -> "Start sharing": unpause AND bring the link up
        (the fixed link or tunnel — an own address has nothing to start)."""
        if not self.web.port:
            return False  # web server still binding — the Share dialog says so
        self.core.set_sharing(True)
        self._start_link()
        return True

    def stop_sharing(self) -> None:
        self.core.set_sharing(False)
        if self.tunnel.state in ("downloading", "starting"):
            self.tunnel.stop()  # nothing shared yet — full cancel
        # an online tunnel (or the fixed link) stays up so the link survives
        # the pause: guests see a paused board instead of an error

    def _toggle_pause(self) -> None:
        if self.core.sharing_enabled:
            self.stop_sharing()   # emergency stop — guests stay connected
        else:
            self.start_sharing()

    def _refresh_pause_btn(self) -> None:
        # Sharing is a plain on/off gate. The local link always exists and the
        # tray hands it out even before any tunnel runs, so when sharing is off
        # this button must SHOW the paused state and WORK — a tray-shared link
        # used to land guests on a paused board with this button dead.
        link_up = (self.tunnel.state in ("downloading", "starting", "online")
                   or self.fixed.state in ("starting", "online")
                   or self.own_address_active())
        if self.core.sharing_enabled:
            self.pause_btn.setText("■ STOP")  # filled red — the emergency stop
            self.pause_btn.setProperty("state", "active")
            self.pause_btn.setToolTip(
                "Emergency stop — pause sharing.\n"
                "Guests stay connected but all their input is blocked.")
        else:
            self.pause_btn.setText("▶ RESUME" if link_up else "▶ START")
            self.pause_btn.setProperty("state", "paused")
            self.pause_btn.setToolTip(
                "Sharing is paused — anyone opening a link sees a paused "
                "board.\nClick to " + ("resume" if link_up else
                                       "start sharing (same as Share → Start)"))
        self.pause_btn.setEnabled(True)
        self.pause_btn.style().unpolish(self.pause_btn)
        self.pause_btn.style().polish(self.pause_btn)
        if self.tray is not None:
            self._tray_pause.setText(
                "Pause sharing" if self.core.sharing_enabled
                else ("Resume sharing" if link_up else "Start sharing"))
            self._tray_pause.setEnabled(True)

    # -- settings / theme + font ----------------------------------------------------

    def _open_settings(self) -> None:
        # non-modal so the board keeps live-previewing behind it
        if getattr(self, "settings_dialog", None) is None:
            self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _apply_style(self) -> None:
        theme = self.core.store.settings.get("theme", DEFAULT_THEME)
        font = self.core.store.settings.get("font") or DEFAULT_FONT
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(theme, font))  # re-polishes every widget live
        self.blink.set_accent(accent_of(theme))
        self._refresh_avatar_header()  # the live dot uses the theme accent inline
        self.core.emit({"t": "style"})  # guests follow the host's look

    def _set_theme(self, key: str) -> None:
        if key == self.core.store.settings.get("theme"):
            return
        self.core.store.set("theme", key)
        self._apply_style()

    def _set_font(self, family: str) -> None:
        if family == self.core.store.settings.get("font"):
            return
        self.core.store.set("font", family)
        self._apply_style()

    def _open_share(self) -> None:
        self.share_dialog.show()
        self.share_dialog.raise_()
        self.share_dialog.activateWindow()

    def request_yolo(self, on: bool, widget) -> None:
        """Shared confirm flow for the header toggle and the Share dialog checkbox."""
        if on and not self.core.yolo_enabled:
            answer = QMessageBox.warning(
                self, "Enable YOLO mode?",
                "Everyone with the link will be able to see and change EVERY avatar "
                "parameter — not just your board, and category locks won't apply.\n\n"
                "It stays on until you turn it off, even after restarting the app. "
                "Enable?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                widget.blockSignals(True)
                widget.setChecked(False)
                widget.blockSignals(False)
                return
        self.core.set_yolo(on)


HELP_HTML = f"""
<h2 style="margin-top:0">Getting started</h2>
<p>Start VRChat with OSC enabled (<i>Action Menu → Options → OSC</i>). The app
finds it automatically and lists every parameter of your avatar in the right
panel (open/close with the green pull-tab). <b>Double-click</b> a parameter or
<b>drag it onto a category</b> to make a control — the type is picked
automatically, and you can fine-tune it via the card's ⋯ → Edit (label,
range, invert ⇄ for backwards logic).</p>
<p><b>Number parameters as toggles:</b> many avatars switch outfits with one
Int (Outfit&nbsp;=&nbsp;1, 2, 3 …) instead of separate on/off switches. Pick
<i>Toggle switch</i> or <i>Hold button</i> for an Int and set its value — the
card shows it as <b>=2</b>. Add the parameter once per value and the toggles
work like VRChat's own menu: switching one on turns the others off.</p>

<h2>Boards, categories &amp; presets</h2>
<p>Controls live in categories. Drag cards by their ⠿ grip to rearrange or
move them; drag a whole category by the grip in its header. The 🔒 on a
category blocks <i>guests</i> from using it (you still can). Each category
can have its own accent colour — pick one under ⋯ → <i>Color</i>. Each
avatar can have several <b>presets</b> (separate board layouts) — switch
with the dropdown in the header, manage with the ⋯ next to it, and copy a
category to another preset via the category's ⋯ menu.</p>

<h2>Avatar library</h2>
<p>Give an avatar a name (the big field top-left) and it's kept for offline
editing: click ▾ to open any saved avatar without VRChat running. The badge
next to the name shows the state — green <b>● LIVE</b> means you're wearing
this avatar and controls are live; red <b>✎ OFFLINE</b> means you're only
editing, and nothing is sent to VRChat.</p>

<h2>Sharing</h2>
<p><b>Share</b> shows your <b>fixed link</b> — the same link every time,
across restarts, with nothing to install and no account. <b>Start
sharing</b> and anyone with the link can use your board from any browser:
the page connects straight to this app (peer-to-peer through iroh's free
relays, end-to-end encrypted — no port forwarding). Guests see only your
board — in the same theme and category colours you're using — and can
set a display name so you know who's connected — click
the <b>guests</b> chip to see the list (unnamed guests show as
<i>Anonymous&nbsp;#N</i>). There, <b>✕&nbsp;Disconnect</b> sends someone away
(a reload brings them back) and <b>⊘&nbsp;Block</b> keeps them out — from
their browser and, where the app can see it, their internet address — until
you unblock them or restart the app. The red <b>STOP</b> button above the board is an
emergency stop: it pauses everyone instantly without disconnecting them,
then turns into <b>RESUME</b>. <b>Reset link</b> makes a new link and kicks
everyone on the old one. Prefer the old way? <i>Link settings</i> switches
to a Cloudflare quick tunnel (a new link each session) or, under
<b>advanced settings</b>, a free permanent ngrok link. Have your own domain?
Type it into <b>Your own address</b> in the Share window and it becomes the
link; guests type a password once. Point the domain at this PC (a
Cloudflare Tunnel, a reverse proxy or a port forward — the hint under the
field says where). Nothing ever bills you.</p>

<h2>⚡ YOLO mode</h2>
<p>The ⚡ YOLO button above the board gives guests the <i>full</i> parameter
list and control over everything, ignoring category locks (values stay
clamped to safe ranges). It stays on until you turn it off.</p>

<h2>Appearance</h2>
<p>The ⚙ gear in the top-right opens <b>Settings</b>, with two sections:
<b>Design</b> — the colour scheme (<i>Neon</i>, the brighter default, or
<i>Midnight</i>, a darker look with thinner borders) — and <b>Font</b>, a
live typeface picker (each row is shown in its own font). Changes apply
instantly and are remembered.</p>

<h2>Admin panel (edit from a browser)</h2>
<p><b>Share → Admin panel</b> gives you a link that opens the board editor in
a browser: the same avatars, presets, categories and controls as this
window, updating live in both directions. Handy on a second screen, from
the couch, or when the relay runs <code>--headless</code>. It has its own
secret, separate from the guest link — the guest link can never edit
anything, and this one grants full control, so keep it to yourself.
<b>New link</b> revokes it everywhere.</p>

<h2>Tray &amp; autostart</h2>
<p>Closing the window keeps the relay running in the <b>system tray</b> —
sharing stays up, and the tray menu has Open / Pause / Copy&nbsp;link /
Open&nbsp;board&nbsp;in&nbsp;browser / Open&nbsp;admin&nbsp;panel / Quit
(turn this off in ⚙ Settings).
There you can also enable <b>Start with Windows</b> or <b>Launch with
SteamVR</b>, both starting minimized to the tray. <code>--tray</code>
starts minimized manually; on systems without a tray it just opens the
window instead.</p>

<h2>Headless mode</h2>
<p>Start the exe with <code>--headless</code> and it runs without a window:
it connects to VRChat, loads your saved boards and starts sharing
automatically with whatever link you configured here (fixed link, tunnel or
your own address). Perfect for auto-starting with Windows. Progress
goes to the log file in the data folder; board edits made in a normally
started window are picked up live.</p>

<h2>Data &amp; updates</h2>
<p>Boards and settings live in <code>%APPDATA%\\VRCParameterRelay</code>.
On startup the app checks GitHub for a newer release. When there is one,
<b>Install now</b> downloads it, checks it against the release's fingerprint
and restarts into the new version — nothing is installed without that click,
and your boards stay as they are. ⚙ Settings → <i>Check for updates now</i>
asks again any time.</p>
<p>Something not working right? ⚙ Settings → <i>Export debug log</i> saves a
file to your Downloads folder with your avatar's parameters, your boards and
settings (passwords and share links left out) — send it to whoever is helping
you.</p>
"""


class HelpDialog(QDialog):
    def __init__(self, parent: "MainWindow") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — Help")
        self.resize(560, 520)
        lay = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(HELP_HTML)
        lay.addWidget(browser)
        row = QHBoxLayout()
        news = QPushButton("What's new")
        news.clicked.connect(lambda: self._open_news(parent))
        row.addWidget(news)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)

    def _open_news(self, main: "MainWindow") -> None:
        news = WhatsNewDialog(main)
        news.exec()
        if news.jumped:   # "Take me there": Help steps aside for the outline
            self.accept()


class SettingsDialog(QDialog):
    """App settings — design, font, startup behaviour; applied live."""

    def __init__(self, main: "MainWindow") -> None:
        super().__init__(main)
        self.main = main
        self.setWindowTitle(f"{APP_NAME} — Settings")
        self.setMinimumWidth(440)
        settings = main.core.store.settings

        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        lay.setContentsMargins(16, 16, 16, 16)

        # -- Design (theme) --------------------------------------------------
        design = QGroupBox("Design")
        dl = QVBoxLayout(design)
        dl.setSpacing(6)
        dl.setContentsMargins(12, 8, 12, 10)
        hint_d = QLabel("The overall colour scheme and shapes.", objectName="SettingsHint")
        dl.addWidget(hint_d)
        self._theme_group = QButtonGroup(self)
        current_theme = settings.get("theme", DEFAULT_THEME)
        for key in THEME_ORDER:
            radio = QRadioButton(THEME_LABELS.get(key, key))
            radio.setChecked(key == current_theme)
            radio.toggled.connect(lambda on, k=key: on and self.main._set_theme(k))
            self._theme_group.addButton(radio)
            dl.addWidget(radio)
        lay.addWidget(design)

        # -- Font ------------------------------------------------------------
        font_box = QGroupBox("Font")
        fl = QVBoxLayout(font_box)
        fl.setSpacing(6)
        fl.setContentsMargins(12, 8, 12, 10)
        hint_f = QLabel("Typeface for the whole app — each row is shown in its own font.",
                        objectName="SettingsHint")
        hint_f.setWordWrap(True)
        fl.addWidget(hint_f)

        # the list is long — scroll it so the dialog stays a sane height
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMaximumHeight(300)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("background: transparent;")
        scroll.viewport().setStyleSheet("background: transparent;")
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self._font_group = QButtonGroup(self)
        current_font = settings.get("font") or DEFAULT_FONT
        checked_radio = None
        for group_title, items in FONT_GROUPS:
            head = QLabel(group_title.upper(), objectName="FontGroupHead")
            hl.addWidget(head)
            for family, note in items:
                radio = QRadioButton(f"{family}  —  {note}")
                radio.setChecked(family == current_font)
                if family == current_font:
                    checked_radio = radio
                # each row previews its own font; a widget stylesheet outranks
                # the app-wide one, so the preview survives a font change
                radio.setStyleSheet(
                    "QRadioButton { font-family: '%s'; font-size: 13px; }" % family)
                radio.toggled.connect(lambda on, f=family: on and self.main._set_font(f))
                self._font_group.addButton(radio)
                hl.addWidget(radio)
        hl.addStretch(1)
        scroll.setWidget(holder)
        fl.addWidget(scroll)
        if checked_radio is not None:
            QTimer.singleShot(0, lambda: scroll.ensureWidgetVisible(checked_radio))
        lay.addWidget(font_box)

        # -- Startup & tray ---------------------------------------------------
        from .. import autostart, steamvr

        startup = QGroupBox("Startup && tray")
        sl = QVBoxLayout(startup)
        sl.setSpacing(6)
        sl.setContentsMargins(12, 8, 12, 10)

        tray_check = QCheckBox("Keep running in the tray when the window is closed")
        tray_check.setChecked(bool(settings.get("close_to_tray", True)))
        tray_check.toggled.connect(
            lambda on: main.core.store.set("close_to_tray", bool(on)))
        if main.tray is None:
            tray_check.setEnabled(False)
            tray_check.setToolTip("No system tray available on this system")
        sl.addWidget(tray_check)

        self._startup_hint = QLabel("", objectName="SettingsHint")
        self._startup_hint.setWordWrap(True)

        def _mode_combo(current: str) -> QComboBox:
            combo = QComboBox()
            combo.addItem("minimized to tray", "tray")
            combo.addItem("with the window open", "window")
            idx = combo.findData(current if current in ("tray", "window") else "tray")
            combo.setCurrentIndex(max(0, idx))
            combo.setMinimumWidth(170)
            return combo

        system_name = "Windows" if sys.platform == "win32" else "the desktop"
        win_row = QHBoxLayout()
        win_check = QCheckBox(f"Start with {system_name}")
        win_check.setChecked(autostart.is_enabled())
        self.win_mode = _mode_combo(settings.get("autostart_mode", "tray"))
        win_row.addWidget(win_check)
        win_row.addWidget(self.win_mode)
        win_row.addStretch(1)

        def _apply_winstart() -> None:
            mode = self.win_mode.currentData()
            main.core.store.set("autostart_mode", mode)
            error = autostart.set_enabled(win_check.isChecked(), mode)
            self._startup_hint.setText(error)
        win_check.toggled.connect(lambda _on: _apply_winstart())
        # changing the mode only rewrites the entry when it's actually on
        self.win_mode.activated.connect(
            lambda _i: _apply_winstart() if win_check.isChecked()
            else main.core.store.set("autostart_mode", self.win_mode.currentData()))
        sl.addLayout(win_row)

        vr_row = QHBoxLayout()
        vr_check = QCheckBox("Launch with SteamVR")
        vr_check.setChecked(bool(settings.get("steamvr_autolaunch")))
        self.vr_mode = _mode_combo(settings.get("steamvr_mode", "tray"))
        vr_row.addWidget(vr_check)
        vr_row.addWidget(self.vr_mode)
        vr_row.addStretch(1)

        def _apply_steamvr() -> None:
            mode = self.vr_mode.currentData()
            main.core.store.set("steamvr_mode", mode)
            on = vr_check.isChecked()
            main.core.store.set("steamvr_autolaunch", on)
            error = steamvr.apply(on, mode)
            self._startup_hint.setText(
                error if error else
                ("Registered with SteamVR." if on else "Removed from SteamVR."))
        vr_check.toggled.connect(lambda _on: _apply_steamvr())
        self.vr_mode.activated.connect(
            lambda _i: _apply_steamvr() if vr_check.isChecked()
            else main.core.store.set("steamvr_mode", self.vr_mode.currentData()))
        sl.addLayout(vr_row)
        sl.addWidget(self._startup_hint)
        lay.addWidget(startup)

        # -- Updates ---------------------------------------------------------
        updates = QGroupBox("Updates")
        ul = QVBoxLayout(updates)
        ul.setSpacing(6)
        ul.setContentsMargins(12, 8, 12, 10)
        how = ("New versions install with one click — the app downloads, checks "
               "and restarts itself; your boards stay as they are."
               if updater.is_self_updatable() else
               "New versions are offered as a download.")
        hint_u = QLabel(f"You're on v{__version__}. {how}", objectName="SettingsHint")
        hint_u.setWordWrap(True)
        ul.addWidget(hint_u)
        row = QHBoxLayout()
        self.check_btn = QPushButton("Check for updates now")
        self.check_btn.clicked.connect(self._check_updates)
        row.addWidget(self.check_btn)
        self.update_result = QLabel("", objectName="SettingsHint")
        self.update_result.setWordWrap(True)
        row.addWidget(self.update_result, 1)
        ul.addLayout(row)
        lay.addWidget(updates)

        # -- bottom row: debug log + Close ------------------------------------
        # (in the Close row, not a section of its own: one more section would
        # squeeze the font list to a single row on a 1080p screen)
        bottom = QHBoxLayout()
        self.debug_btn = QPushButton("Export debug log")
        self.debug_btn.setToolTip(
            "Something not working right? Saves a file to your Downloads folder "
            "with your avatar's parameters, your boards and settings — send it "
            "to whoever is helping you. Passwords and share links are left out.")
        self.debug_btn.clicked.connect(self._export_debug_log)
        bottom.addWidget(self.debug_btn)
        self.debug_result = QLabel("", objectName="SettingsHint")
        bottom.addWidget(self.debug_result, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self._debug_exported.connect(self._on_debug_exported)

    _debug_exported = Signal(str, str)  # saved path, error ("" = none)

    def _export_debug_log(self) -> None:
        """Save the debug log to Downloads (a worker thread: it asks VRChat's
        OSCQuery for its current list, which can take a few seconds)."""
        self.debug_btn.setEnabled(False)
        self.debug_result.setText("Collecting…")
        try:
            path = _unique_path(_download_dir(), debug_export.file_name())
        except OSError as exc:
            self._on_debug_exported("", str(exc))
            return
        core = self.main.core

        def worker() -> None:
            try:
                debug_export.export(core, path)
            except Exception as exc:  # noqa: BLE001 — reported in the dialog
                logging.getLogger(__name__).exception("debug log export failed")
                self._debug_exported.emit("", f"{type(exc).__name__}: {exc}")
                return
            self._debug_exported.emit(str(path), "")

        threading.Thread(target=worker, name="debug-export", daemon=True).start()

    def _on_debug_exported(self, path: str, error: str) -> None:
        self.debug_btn.setEnabled(True)
        if not path:
            self.debug_result.setText("Couldn't save it ✗")
            self.debug_result.setToolTip(error)
            return
        self.debug_result.setText("Saved to Downloads ✓")
        self.debug_result.setToolTip(path)
        _reveal_file(Path(path))  # Explorer opens with the file selected

    def _check_updates(self) -> None:
        self.check_btn.setEnabled(False)
        self.update_result.setText("Asking GitHub…")
        self.main.check_updates_now()

    def show_update_result(self, info: Optional[dict]) -> None:
        self.check_btn.setEnabled(True)
        if info is None:
            self.update_result.setText("Couldn't reach GitHub — try again later.")
        elif info.get("available"):
            self.update_result.setText(f"{info['tag']} is available.")
        else:
            self.update_result.setText("You're up to date.")


class UpdateDialog(QDialog):
    """A newer release is on GitHub.

    The one-file Windows exe installs it in place. Install now: download →
    check size + SHA-256 → hand the swap to a detached helper → quit. The
    helper waits for this process to exit, replaces the exe and starts the
    new one (see updater.py). A build that can't replace itself (the Linux
    AppImage, a source checkout) fetches its own download into the
    Downloads folder and shows it; with no fitting download there's the
    release page.
    """

    _progress = Signal(int, int)   # done bytes, total bytes (0 = unknown)
    _downloaded = Signal(str)      # verified update exe, "" when it failed
    _saved = Signal(str)           # file saved to Downloads, "" when it failed

    def __init__(self, main: "MainWindow", info: dict) -> None:
        super().__init__(main)
        self.main = main
        self.info = info
        self.tag = info["tag"]
        self.can_install = bool(info.get("asset")) and updater.is_self_updatable()
        self.download = (None if self.can_install
                         else pick_update_asset(info.get("assets") or []))
        self._busy = False
        self.setWindowTitle("Update available")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        tag = html.escape(self.tag)
        if self.can_install:
            how = ("<b>Install now</b> downloads it, checks it and restarts the app — "
                   "your boards and settings stay as they are.")
        elif self.download:
            how = (f"<b>Download</b> saves {html.escape(self.download['name'])} "
                   "to your Downloads folder.")
        else:
            how = "Get the new version from the release page."
        msg = QLabel(
            f"<b>{APP_NAME} {tag} is out.</b><br>You're on v{__version__}. "
            f'<a href="{html.escape(info.get("url") or RELEASES_URL)}">See what\'s new</a>.'
            f"<br><br>{how}")
        msg.setTextFormat(Qt.RichText)
        msg.setWordWrap(True)
        msg.setOpenExternalLinks(True)
        lay.addWidget(msg)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        lay.addWidget(self.status)

        self.dont_remind = QCheckBox(f"Don't remind me about {self.tag} again")
        lay.addWidget(self.dont_remind)

        # Enter means "Later": this window pops up on its own, and a keystroke
        # meant for another app must never install + restart mid-session.
        # Install now only reacts to a deliberate click.
        row = QHBoxLayout()
        row.addStretch(1)
        self.later_btn = QPushButton("Later")
        self.later_btn.setDefault(True)
        self.later_btn.clicked.connect(self.reject)
        row.addWidget(self.later_btn)
        has_action = self.can_install or bool(self.download)
        self.page_btn = QPushButton("Release page" if has_action else "Open release page")
        self.page_btn.setAutoDefault(False)
        self.page_btn.clicked.connect(self._open_page)
        row.addWidget(self.page_btn)
        self.install_btn: Optional[QPushButton] = None
        self.download_btn: Optional[QPushButton] = None
        if self.can_install:
            self.install_btn = QPushButton("Install now", objectName="Primary")
            self.install_btn.setAutoDefault(False)
            self.install_btn.setFocusPolicy(Qt.NoFocus)  # not reachable by Tab+Space either
            self.install_btn.clicked.connect(self._install)
            row.addWidget(self.install_btn)
        elif self.download:
            osname = "Windows" if sys.platform.startswith("win") else "Linux"
            self.download_btn = QPushButton(f"⬇ Download for {osname}", objectName="Primary")
            self.download_btn.setAutoDefault(False)
            self.download_btn.clicked.connect(self._save)
            row.addWidget(self.download_btn)
        else:
            self.page_btn.setObjectName("Primary")
        lay.addLayout(row)

        self._progress.connect(self._on_progress)
        self._downloaded.connect(self._on_downloaded)
        self._saved.connect(self._on_saved)

    def done(self, result: int) -> None:  # every close path ends here
        if self._busy:
            return  # mid-download: the window stays until it finishes or fails
        if self.dont_remind.isChecked():
            self.main.skip_update(self.tag)
        super().done(result)

    def _open_page(self) -> None:
        QDesktopServices.openUrl(QUrl(self.info.get("url") or RELEASES_URL))
        self.accept()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (self.later_btn, self.page_btn, self.install_btn,
                       self.download_btn, self.dont_remind):
            if widget is not None:
                widget.setEnabled(not busy)

    def _start(self, work) -> None:
        self._set_busy(True)
        self.status.setText("Downloading…")
        self.status.setVisible(True)
        threading.Thread(target=work, name="update-download", daemon=True).start()

    def _install(self) -> None:
        asset = self.info["asset"]

        def worker() -> None:
            path = updater.download_update(
                asset, progress=lambda done, total: self._progress.emit(done, total))
            self._downloaded.emit(path or "")
        self._start(worker)

    def _save(self) -> None:
        def worker() -> None:
            path = _save_download(
                self.download, progress=lambda done, total: self._progress.emit(done, total))
            self._saved.emit(path or "")
        self._start(worker)

    def _on_progress(self, done: int, total: int) -> None:
        mb = done / (1024 * 1024)
        self.status.setText(f"Downloading… {done * 100 // total}%  ({mb:.0f} MB)"
                            if total else f"Downloading… {mb:.0f} MB")

    def _on_downloaded(self, path: str) -> None:
        if not path:
            self._fail("The download failed or didn't check out — nothing was changed. "
                       "Try again, or get it from the release page.")
            return
        self.status.setText("Checked ✓ — restarting to install…")
        if not updater.apply_update(path):
            self._fail("Couldn't start the installer — nothing was changed. "
                       f"The new version was saved to {path}")
            return
        self._busy = False
        self.accept()
        # past close-to-tray, so this really ends the app; the helper swaps
        # the exe once we're gone and starts the new one
        self.main.quit_app()
        QApplication.quit()

    def _on_saved(self, path: str) -> None:
        if not path:
            self._fail("The download failed — nothing was saved. Try again, "
                       "or get it from the release page.")
            return
        self._busy = False
        _reveal_file(Path(path))
        self.accept()

    def _fail(self, text: str) -> None:
        self._set_busy(False)
        self.status.setText(text)
        for button in (self.install_btn, self.download_btn):
            if button is not None:
                button.setText("Try again")


def _save_download(asset: dict, progress=None) -> Optional[str]:
    """Fetch a release download into the Downloads folder (never over an
    earlier file). The saved path, or None — and no half-written file —
    when it failed."""
    dest = None
    try:
        dest = _unique_path(_download_dir(), asset["name"])
        req = urllib.request.Request(asset["url"], headers={"User-Agent": "VRCParameterRelay"})
        with urllib.request.urlopen(req, timeout=30) as res, open(dest, "wb") as out:
            total = int(res.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = res.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if dest.suffix.lower() == ".appimage":  # AppImages must be executable
            dest.chmod(dest.stat().st_mode | 0o755)
        return str(dest)
    except Exception:
        if dest is not None:
            try:
                dest.unlink(missing_ok=True)  # never leave half a download
            except OSError:
                pass
        return None


def _times(changes: int) -> str:
    """The × column is narrow, and past 99 the number says nothing more."""
    return f"{changes}×" if changes < 100 else "99+"


def _fmt(value: Any) -> str:
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)

