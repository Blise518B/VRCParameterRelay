"""Hermetic test of What's new's "Take me there" (OscGoesPurrr's design):
each change is a title and a short text; one with a home in the window gets
a button that closes the panel, opens that spot and blinks an outline
around it (widgets.Spotlight).

No mDNS, no OSC sockets, a throwaway data folder: safe while VRChat is
open. Exits 0 on success. Optional: pass a folder to save screenshots.

Covers:
  * this version's page exists, its places are ones the window knows
  * the rows: icon, title, text under it; Take me there only where a change
    has a spot
  * guests: the panel closes, the guest list opens under the chip, and the
    outline sits around the chip, blinks once and goes
  * find / hide: the parameter panel opens; the outline lands on Find while
    VRChat is connected (on the filter box otherwise), on the Hiding line
    while something is hidden
  * from Help → What's new: Help closes too, so nothing covers the outline
  * the outline lets clicks through
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # readable screenshots
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-news-")
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6.QtCore import QRect, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from vrc_parameter_relay import __version__  # noqa: E402
from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.store import Store  # noqa: E402
from vrc_parameter_relay.tunnel import Tunnel  # noqa: E402
from vrc_parameter_relay.ui.main_window import HelpDialog, MainWindow  # noqa: E402
from vrc_parameter_relay.ui.theme import build_qss  # noqa: E402
from vrc_parameter_relay.ui.whats_new import (  # noqa: E402
    RELEASES, WhatsNewDialog, _parts, feature_release,
)
from vrc_parameter_relay.ui.widgets import Spotlight  # noqa: E402
from vrc_parameter_relay.webserver import GuestServer  # noqa: E402

AVATAR = "avtr_deadbeef-0000-4000-8000-c0ffee000021"
LIVE = [("Hat", "Bool", False), ("GestureLeft", "Int", 0), ("Viseme", "Int", 0),
        ("VF_Ab12Cd34_Socket", "Bool", False)]


class StubLink:
    on_param = on_avatar = on_full_sync = on_status = None

    def send_param(self, name, ptype, value) -> bool:
        return True

    def refetch(self) -> None:
        pass


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f"  [{detail}]" if detail else ""), flush=True)
        os._exit(1)
    print(f"OK   {desc}", flush=True)


def pump(ms: int) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def go_buttons(dialog: WhatsNewDialog, page: int = 0) -> dict:
    return {b.property("place"): b for b in dialog.pages[page].findChildren(QPushButton)
            if b.objectName() == "NewsGo"}


def around(spot: Spotlight, target, window) -> bool:
    """The outline sits just outside the target."""
    inner = QRect(target.mapTo(window, target.rect().topLeft()), target.size())
    return (spot.isVisible() and spot.geometry().contains(inner)
            and spot.geometry().adjusted(Spotlight.PAD, Spotlight.PAD,
                                         -Spotlight.PAD, -Spotlight.PAD) == inner)


def open_and_go(window, dialog: WhatsNewDialog, place: str) -> None:
    """Click a page's Take me there while the panel runs modally, as it does."""
    QTimer.singleShot(150, lambda: go_buttons(dialog)[place].click())
    dialog.exec()


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss("neon"))

    # -- the data ------------------------------------------------------------------
    newest = RELEASES[0]
    check("this version has its own page", newest.version == feature_release(__version__))
    places = {p for item in (newest.headline, *newest.also) if (p := _parts(item)[3])}
    check("its places are ones the window knows",
          places and places <= set(MainWindow.REVEAL_PLACES), str(places))
    check("every page's places are known", all(
        _parts(item)[3] in ("", *MainWindow.REVEAL_PLACES)
        for r in RELEASES for item in (r.headline, *r.also)))
    check("the headline is about the guest list", _parts(newest.headline)[3] == "guests")

    store = Store()
    core = AppCore(store, StubLink())
    window = MainWindow(core, Tunnel(store), GuestServer(core, 0))
    window.resize(1150, 720)
    window.show()
    pump(300)

    # -- the page -----------------------------------------------------------------------
    news = WhatsNewDialog(window, [newest])
    news.show()
    pump(150)
    buttons = go_buttons(news)
    check("Take me there where a change has a spot, and only there",
          set(buttons) == places, str(set(buttons)))
    titles = [lb.text() for lb in news.pages[0].findChildren(QLabel)
              if lb.objectName() == "NewsTitle"]
    texts = [lb.text() for lb in news.pages[0].findChildren(QLabel)
             if lb.objectName() == "NewsText"]
    check("each change: a title, and its text under it",
          titles == [_parts(i)[1] for i in newest.also]
          and texts == [_parts(i)[2] for i in newest.also])
    check("the window fits its page",
          news.close_btn.geometry().bottom() <= news.height()
          and news.height() >= news.layout().totalHeightForWidth(news.width()) - 1)
    check("Enter still closes (not a Take me there)",
          news.close_btn.isDefault() and not any(b.isDefault() for b in buttons.values()))
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
        news.grab().save(str(shots / "whats_new_1_7_neon.png"))
        app.setStyleSheet(build_qss("broker"))
        pump(100)
        news.grab().save(str(shots / "whats_new_1_7_midnight.png"))
        app.setStyleSheet(build_qss("neon"))
        pump(100)
    news.close()

    # -- guests ----------------------------------------------------------------------------
    news = WhatsNewDialog(window, [newest])
    open_and_go(window, news, "guests")
    check("Take me there closes the panel", not news.isVisible() and news.jumped == "guests")
    pump(60)
    spot = window.spotlight
    check("the guest list opens under the chip", window.guest_panel.isVisible())
    check("the outline sits around the guests chip", around(spot, window.guest_chip, window),
          f"{spot.geometry()} vs chip")
    check("...and lets clicks through", spot.testAttribute(Qt.WA_TransparentForMouseEvents))
    if shots:
        window.grab().save(str(shots / "whats_new_take_me_there_guests.png"))
    pump(520)
    check("it blinks: out for a moment", not spot.isVisible())
    pump(300)
    check("...lit again", spot.isVisible())
    pump(1900)
    check("...then gone", not spot.isVisible())
    window.guest_panel.close_panel()

    # -- find, with VRChat not connected: the filter box --------------------------------------
    window.params_dock.setVisible(False)
    pump(50)
    news = WhatsNewDialog(window, [newest])
    open_and_go(window, news, "find")
    pump(60)
    check("find: the parameter panel opens", window.params_dock.isVisible())
    check("find, VRChat not connected: the filter box beside it",
          spot.target is window.search and around(spot, window.search, window))

    # -- find and hide, with VRChat connected ------------------------------------------------------
    core._on_avatar_change(AVATAR)
    core._on_full_sync(AVATAR, LIVE)
    pump(400)
    check("(VRChat connected: Find is there)", window.find_btn.isVisible())
    news = WhatsNewDialog(window, [newest])
    open_and_go(window, news, "find")
    pump(60)
    check("find: the outline is on Find", spot.target is window.find_btn
          and around(spot, window.find_btn, window))
    if shots:
        window.grab().save(str(shots / "whats_new_take_me_there_find.png"))
    news = WhatsNewDialog(window, [newest])
    open_and_go(window, news, "hide")
    pump(60)
    check("(something is hidden: the Hiding line is there)", window.filter_fold.isVisible())
    check("hide: the outline is on the Hiding line", spot.target is window.filter_fold
          and around(spot, window.filter_fold, window))
    check("a second jump restarts the blink", spot.isVisible())

    # -- from Help ----------------------------------------------------------------------------------
    help_dlg = HelpDialog(window)

    def from_help() -> None:
        for dlg in QApplication.topLevelWidgets():
            if isinstance(dlg, WhatsNewDialog) and dlg.isVisible():
                go_buttons(dlg)["guests"].click()
                return
        QTimer.singleShot(50, from_help)

    news_btn = next(b for b in help_dlg.findChildren(QPushButton) if b.text() == "What's new")
    QTimer.singleShot(100, news_btn.click)
    QTimer.singleShot(250, from_help)
    help_dlg.exec()
    pump(60)
    check("from Help: Help closes too, the outline shows",
          not help_dlg.isVisible() and spot.isVisible() and spot.target is window.guest_chip)
    check("Help → What's new still has every page", len(WhatsNewDialog(window).pages) == len(RELEASES))

    print("\nall checks passed", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
