"""Hermetic test: the one-time notice the first time someone clicks a
parameter VRCFury named (VF12_ / VF_<hash>_) in the parameter panel -
"VRCFury made up this name … Use a global parameter". A quiet strip at the
bottom of the window (widgets.TipToast), inside the window, gone by itself.

No mDNS, no OSC sockets - safe to run while VRChat is open. Exits 0 on
success. Optional: pass a folder to save screenshots (Neon and Midnight).

Covers:
  * a press on a plain parameter shows nothing; on a VRCFury one it shows
    the notice and remembers that (settings "vrcfury_tip_seen")
  * a real mouse press on the row (click / double-click / drag all start so)
  * placed at the bottom centre, above the status bar, inside the window;
    follows a resize
  * Got it fades it out; it goes by itself; the mouse over it keeps it
  * never twice - not on the next VRCFury parameter, not after a restart
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # readable screenshots
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-notice-")
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vrc_parameter_relay.core import (  # noqa: E402
    VRCFURY_NOTICE_TEXT, VRCFURY_NOTICE_TITLE, AppCore,
)
from vrc_parameter_relay.store import DEFAULT_SETTINGS, Store  # noqa: E402
from vrc_parameter_relay.tunnel import Tunnel  # noqa: E402
from vrc_parameter_relay.ui.main_window import MainWindow  # noqa: E402
from vrc_parameter_relay.ui.theme import build_qss  # noqa: E402
from vrc_parameter_relay.webserver import GuestServer  # noqa: E402

AVATAR = "avtr_deadbeef-0000-4000-8000-c0ffee000011"
LIVE = [("Hat", "Bool", False), ("Tail", "Bool", False),
        ("VF_Ef56Gh78_Clothing/Hoodie", "Bool", False), ("VF_Ab12Cd34_Socket", "Bool", False),
        ("VF12_Outfit", "Int", 0), ("GestureLeft", "Int", 0)]


class StubLink:
    on_param = on_avatar = on_full_sync = on_status = None

    def send_param(self, name, ptype, value) -> bool:
        return True

    def refetch(self) -> None:
        pass


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f"  [{detail}]" if detail else ""))
        sys.exit(1)
    print(f"OK   {desc}")


def pump(ms: int) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def make_window(store: Store) -> MainWindow:
    core = AppCore(store, StubLink())
    core._on_avatar_change(AVATAR)
    core._on_full_sync(AVATAR, LIVE)
    window = MainWindow(core, Tunnel(store), GuestServer(core, 0))
    window.resize(1150, 700)
    window.show()
    pump(300)
    window.params_dock.setVisible(True)
    pump(200)
    return window


def press_row(window: MainWindow, name: str) -> None:
    """A real left-button press on the parameter's row."""
    item = window.param_items[name]
    window.tree.scrollToItem(item)
    rect = window.tree.visualItemRect(item)
    QTest.mousePress(window.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
    QTest.mouseRelease(window.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
    pump(50)


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    check("the store knows the setting (off)", DEFAULT_SETTINGS["vrcfury_tip_seen"] is False)

    store = Store()
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss("neon"))
    window = make_window(store)
    toast = window.tip_toast
    check("hidden at the start", not toast.isVisible())
    check("the VRCFury rows are in the list",
          all(n in window.param_items and not window.param_items[n].isHidden()
              for n in ("Hat", "VF_Ef56Gh78_Clothing/Hoodie", "VF_Ab12Cd34_Socket")))

    press_row(window, "Hat")
    check("a plain parameter: nothing", not toast.isVisible()
          and not store.settings.get("vrcfury_tip_seen"))

    press_row(window, "VF_Ef56Gh78_Clothing/Hoodie")
    check("a VRCFury parameter: the notice", toast.isVisible())
    check("its words", toast.title.text() == VRCFURY_NOTICE_TITLE
          and toast.body.text() == VRCFURY_NOTICE_TEXT
          and "Use a global parameter" in toast.body.text())
    check("remembered", store.settings.get("vrcfury_tip_seen") is True)
    pump(400)
    check("faded in", toast._effect.opacity() > 0.95, str(toast._effect.opacity()))

    def placed() -> bool:
        geo = toast.geometry()
        bar_top = window.statusBar().geometry().top()
        return (window.rect().contains(geo) and geo.bottom() < bar_top
                and abs(geo.center().x() - window.width() // 2) <= 1
                and bar_top - geo.bottom() <= 24 and geo.width() <= 520)
    check("bottom centre, above the status bar", placed(), str(toast.geometry()))
    check("tall enough for its text",
          toast.height() >= toast.layout().totalHeightForWidth(toast.width()) - 1)
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
        window.grab().save(str(shots / "vrcfury_notice_neon.png"))
        app.setStyleSheet(build_qss("broker"))
        pump(100)
        window.grab().save(str(shots / "vrcfury_notice_midnight.png"))
        app.setStyleSheet(build_qss("neon"))
        pump(100)

    window.resize(820, 560)
    pump(150)
    check("follows a resize", placed(), str(toast.geometry()))

    # the mouse over it keeps it up; leaving gives it a few more seconds
    QApplication.sendEvent(toast, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    check("hovered: stays", not toast._timer.isActive())
    QApplication.sendEvent(toast, QEvent(QEvent.Leave))
    check("left: goes after a while", toast._timer.isActive()
          and toast._timer.remainingTime() <= toast.AFTER_HOVER_MS)

    toast.ok_btn.click()
    pump(450)
    check("Got it: gone", not toast.isVisible())

    press_row(window, "VF_Ab12Cd34_Socket")
    press_row(window, "VF12_Outfit")
    check("never twice", not toast.isVisible())

    # goes by itself
    toast.show_tip("t", "x", ms=250)
    pump(150)
    check("up", toast.isVisible())
    pump(700)
    check("gone by itself", not toast.isVisible())

    # a restart: the setting holds
    window.close()
    window2 = make_window(Store())
    press_row(window2, "VF_Ef56Gh78_Clothing/Hoodie")
    check("not after a restart either", not window2.tip_toast.isVisible())

    # a fresh install's first time, by double-click (the quick way to add a card)
    fresh = Store()
    fresh.set("vrcfury_tip_seen", False)
    window2.close()
    window3 = make_window(fresh)
    item = window3.param_items["VF_Ab12Cd34_Socket"]
    rect = window3.tree.visualItemRect(item)
    QTest.mouseDClick(window3.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
    pump(100)
    check("a double-click shows it as well", window3.tip_toast.isVisible()
          and fresh.settings.get("vrcfury_tip_seen") is True)
    print("ALL OK")


if __name__ == "__main__":
    main()
