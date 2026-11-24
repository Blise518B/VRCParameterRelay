"""Hermetic test: "Find by using it" — which parameter did the person flip
in VRChat, on an avatar where most parameters move by themselves.

No mDNS, no OSC sockets — safe to run while VRChat is open. Exits 0 on success.
Optional: pass a folder to save screenshots of the dock and the picker.

Covers:
  * ParamFinder: noise learned while listening, built-ins / OGB / VRCFury sync
    plumbing never candidates, values the relay sent left out, ranking (a
    toggle flipped three times beats a clock that ticked once, floats after
    flips, flickering last), stop / restart
  * AppCore: only real VRChat-side changes count, the relay's own sends don't,
    an avatar change ends the search
  * the parameter dock: Find only while the worn avatar is shown, candidates
    on top with their count, best match preselected, a double-click adds the
    card and ends the search, the full list comes back in name order
  * ⋯ → Change parameter…: the "nothing has that name" hint for a grey SPS
    socket card, Find clears the name filter, the socket comes out on top,
    closing the picker ends the search
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # readable screenshots
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-find-")
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.finder import LISTEN_SECONDS, ParamFinder, never_a_candidate  # noqa: E402
from vrc_parameter_relay.store import Store  # noqa: E402
from vrc_parameter_relay.tunnel import Tunnel  # noqa: E402
from vrc_parameter_relay.ui.dialogs import ParamPickerDialog  # noqa: E402
from vrc_parameter_relay.ui.main_window import MainWindow  # noqa: E402
from vrc_parameter_relay.ui.theme import build_qss  # noqa: E402
from vrc_parameter_relay.webserver import GuestServer  # noqa: E402

AVATAR = "avtr_deadbeef-0000-4000-8000-c0ffee000007"
OTHER = "avtr_deadbeef-0000-4000-8000-c0ffee000008"

# a made-up avatar shaped like a real VRCFury 1.1490+ one
SOCKET_MOUTH = "VF_Ab12Cd34_Socket"
SOCKET_HIPS = "VF_Ef56Gh78_Socket"
SOCKET_HAND = "VF_Ij90Kl12_Socket"
LIVE = [
    ("GestureLeft", "Int", 0), ("VelocityX", "Float", 0.0), ("AFK", "Bool", False),
    (SOCKET_MOUTH, "Bool", False), (SOCKET_HIPS, "Bool", False), (SOCKET_HAND, "Bool", False),
    ("VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched", "Bool", False),
    ("VF_Zz99Yy88_SyncDataNum0", "Int", 0), ("VF_Zz99Yy88_SyncIndex0", "Int", 0),
    ("OGB/Socket/Mouth/TouchSelf", "Float", 0.0),
    ("Tail_Angle", "Float", 0.0), ("Tail_IsGrabbed", "Bool", False),
    ("Arm_Contact", "Float", 0.0), ("Blink_Contact", "Bool", False),
    ("v2/JawOpen", "Float", 0.0), ("HW_TimeM", "Int", 41), ("Hoodie", "Bool", False),
]


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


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


def noisy_avatar(feed, clock: Clock, flips: list[tuple[str, str]]) -> None:
    """Listening phase full of noise, then the flips (see flipping)."""
    listening(feed, clock)
    flipping(feed, clock, flips)


def listening(feed, clock: Clock) -> None:
    """The person keeps still right after Find, the avatar doesn't: physbones,
    face tracking, contacts. Ends just after the listening phase."""
    start = clock.t
    for i in range(19):
        clock.t = start + 0.1 * (i + 1)
        feed("Tail_Angle", "Float", (i + 1) / 19)
        feed("v2/JawOpen", "Float", ((i + 1) % 3) / 3)
        feed("VelocityX", "Float", (i + 1) / 50)
    clock.t = start + 1.0
    feed("Tail_IsGrabbed", "Bool", True)
    clock.t = start + LISTEN_SECONDS + 0.2


def flipping(feed, clock: Clock, flips: list[tuple[str, str]]) -> None:
    """The person flips `flips` (name, ptype pairs; three times each) while
    the avatar keeps moving and the hand goes to the menu."""
    for i in range(40):  # the arm reaching for the menu: a float that wiggles
        clock.t += 0.02
        feed("Arm_Contact", "Float", (i % 7) / 7)
        feed("Tail_Angle", "Float", (i % 5) / 5)  # noise from the listen: ignored
    for i in range(30):  # a contact that flickers while the hand is near
        clock.t += 0.02
        feed("Blink_Contact", "Bool", i % 2 == 0)
    feed("GestureLeft", "Int", 3)  # the hand making a gesture at the menu
    feed("OGB/Socket/Mouth/TouchSelf", "Float", 0.4)
    feed("VF_Zz99Yy88_SyncDataNum0", "Int", 17)
    feed("VF_Zz99Yy88_SyncIndex0", "Int", 2)
    clock.t += 0.5
    feed("HW_TimeM", "Int", 42)  # the minute ticks once, by chance right now
    for name, ptype in flips:
        for value in (True, False, True):  # flipped three times
            clock.t += 0.6
            feed(name, ptype, value)
            if name == SOCKET_MOUTH:  # VRCFury's compressor copy flips along
                feed("VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched", "Bool", value)


def finder_logic() -> None:
    clock = Clock()
    finder = ParamFinder(clock=clock)
    check("no search: phase is None", finder.phase() is None and not finder.active)
    finder.note(SOCKET_MOUTH, "Bool", True)
    check("changes outside a search are ignored", finder.candidates() == [])

    for name in ("GestureLeft", "VelocityX", "AFK", "OGB/Socket/Mouth/TouchSelf",
                 "VF_Zz99Yy88_SyncDataNum0", "VF_Zz99Yy88_SyncIndex0",
                 "VF39_SyncDataBool3", "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched",
                 "Tail_Angle", "Tail_IsGrabbed", "MPB_L_Squish1", "ShockOsc/Collar",
                 "OGP/ToyConnected", "VF_1.1508.0"):
        check(f"never a candidate: {name}", never_a_candidate(name))
    for name in (SOCKET_MOUTH, "Hoodie", "HW_TimeM", "LowestBatterySync", "Go/Locomotion",
                 "FacialExpressionsDisabled", "Arm_Contact"):
        check(f"can be a candidate: {name}", not never_a_candidate(name))

    finder.start()
    check("listening first", finder.phase() == "listening")
    noisy_avatar(finder.note, clock, [(SOCKET_MOUTH, "Bool")])
    check("then watching", finder.phase() == "watching")
    names = [c["name"] for c in finder.candidates()]
    check("the flipped socket is the best match", names[:1] == [SOCKET_MOUTH], str(names))
    check("a clock that ticked once comes right after it",
          names[1:2] == ["HW_TimeM"], str(names))
    check("a wiggling float after the flips, a flickering contact last",
          names[2:] == ["Arm_Contact", "Blink_Contact"], str(names))
    check("noise from the listening phase never shows up",
          not {"Tail_Angle", "v2/JawOpen", "Tail_IsGrabbed"} & set(names))
    check("built-ins, OGB and VRCFury sync plumbing never show up",
          not {"GestureLeft", "VelocityX", "OGB/Socket/Mouth/TouchSelf",
               "VF_Zz99Yy88_SyncDataNum0", "VF_Zz99Yy88_SyncIndex0",
               "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched"} & set(names))
    best = finder.candidates()[0]
    check("a candidate carries its count, type and latest value",
          (best["changes"], best["ptype"], best["value"]) == (3, "Bool", True), str(best))

    finder.note_sent(SOCKET_HIPS)
    clock.t += 0.5
    finder.note(SOCKET_HIPS, "Bool", True)
    check("a value the relay sent itself is left out",
          SOCKET_HIPS not in [c["name"] for c in finder.candidates()])
    finder.note_sent(SOCKET_MOUTH)
    check("sending a candidate takes it off the list",
          SOCKET_MOUTH not in [c["name"] for c in finder.candidates()])

    finder.start()
    check("starting again begins a fresh search",
          finder.phase() == "listening" and finder.candidates() == [])
    clock.t += LISTEN_SECONDS + 0.1
    finder.note(SOCKET_HIPS, "Bool", True)
    check("what was sent in the last search counts again",
          [c["name"] for c in finder.candidates()] == [SOCKET_HIPS])
    finder.stop()
    check("stop clears everything", finder.phase() is None and finder.candidates() == [])


def core_logic(core: AppCore, clock: Clock) -> None:
    core.finder.start()
    clock.t += LISTEN_SECONDS + 0.1
    core._on_osc_param(SOCKET_HAND, "Bool", True)
    core._on_osc_param(SOCKET_HAND, "Bool", True)  # VRChat repeating the same value
    cands = core.finder.candidates()
    check("only real changes from VRChat count",
          [(c["name"], c["changes"]) for c in cands] == [(SOCKET_HAND, 1)], str(cands))
    core.set_param_direct(SOCKET_MOUTH, "Bool", True)
    core._on_osc_param(SOCKET_MOUTH, "Bool", False)
    check("a parameter the relay set is not what the person flipped",
          SOCKET_MOUTH not in [c["name"] for c in core.finder.candidates()])
    core._on_avatar_change(OTHER)
    check("switching avatars ends the search", not core.finder.active)
    core._on_avatar_change(AVATAR)
    core._on_full_sync(AVATAR, LIVE)


def dock(window: MainWindow, core: AppCore, clock: Clock, shots: Path | None) -> None:
    btn = window.find_btn
    check("Find shows while the worn avatar is on screen", not btn.isHidden())
    core.open_avatar(OTHER)
    pump(100)
    check("…and hides for an avatar opened offline", btn.isHidden())
    core.open_avatar(AVATAR)
    pump(100)
    check("…and comes back with the worn one", not btn.isHidden())

    total = window.tree.topLevelItemCount()
    btn.click()
    pump(250)
    check("Find starts a search", core.finder.active and btn.text() == "Stop")
    check("it says to keep still", window.find_status.text() == "Keep still for a moment…")
    check("the count column shows", not window.tree.isColumnHidden(3))
    check("the filter line steps aside", window.filter_area.isHidden())
    visible = [window.tree.topLevelItem(i) for i in range(total)
               if not window.tree.topLevelItem(i).isHidden()]
    check("nothing is listed while listening", not visible, str(len(visible)))

    listening(core._on_osc_param, clock)
    pump(250)
    check("then it asks for the flip",
          window.find_status.text() == "Now flip it in VRChat's menu, two or three times.")
    flipping(core._on_osc_param, clock, [(SOCKET_HIPS, "Bool")])
    pump(300)
    top = window.tree.topLevelItem(0)
    check("the flipped socket is on top", top.text(0) == SOCKET_HIPS, top.text(0))
    check("with how often it changed", top.text(3) == "3×", top.text(3))
    check("and preselected", window.tree.currentItem() is top)
    rows = [window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())]
    shown = [r.text(0) for r in rows if not r.isHidden()]
    check("only what changed since Find is listed",
          shown == [SOCKET_HIPS, "HW_TimeM", "Arm_Contact", "Blink_Contact"], str(shown))
    check("it says what to do with it",
          window.find_status.text().startswith("Best match on top"))
    if shots:
        window.grab().save(str(shots / "find_dock.png"))

    window._add_from_item(top)
    pump(200)
    check("double-click adds the card", any(c["param"] == SOCKET_HIPS
                                            for c in core.board["controls"]))
    check("…and ends the search", not core.finder.active and btn.text() == "Find"
          and window.find_status.isHidden() and window.tree.isColumnHidden(3))
    rows = [window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())]
    names = [r.text(0) for r in rows]
    check("the full list is back in name order, the Hide: filters as they were",
          names == sorted(names)
          and all(r.isHidden() == (window._filtered_out(r.text(0)) is not None)
                  for r in rows), str(names[:5]))
    check("Find hid the filter line while it ran; it's back",
          not window.filter_area.isHidden())

    btn.click()
    pump(100)
    core.open_avatar(OTHER)
    pump(150)
    check("leaving the worn avatar ends a running search",
          not core.finder.active and btn.isHidden())
    core.open_avatar(AVATAR)
    core._on_full_sync(AVATAR, LIVE)  # VRChat refills the list of the worn avatar
    pump(100)

    grey = core.add_control("VF39_Hand", "toggle", "Hand")
    btn.click()
    pump(100)
    window._param_onto_card(grey["id"], SOCKET_HAND)
    pump(100)
    c = next(c for c in core.board["controls"] if c["id"] == grey["id"])
    check("dropping a found parameter onto a grey card re-points it and ends the search",
          c["param"] == SOCKET_HAND and not core.finder.active and btn.text() == "Find",
          f"{c['param']} active={core.finder.active} btn={btn.text()} live={core.is_live}")


def picker(window: MainWindow, core: AppCore, clock: Clock, shots: Path | None) -> None:
    core._on_full_sync(AVATAR, LIVE)  # VRChat's list again after the avatar hopping
    # a card from before VRCFury 1.1490: the socket's name was the parameter
    card = core.add_control("VF39_Mouth", "toggle", "Mouth")
    check("the old socket card is grey", "VF39_Mouth" in core.missing_params())
    dlg = ParamPickerDialog(window, core.param_snapshot(), "VF39_Mouth", missing=True,
                            finder=core.finder)
    dlg.show()
    pump(100)
    check("the old name now only matches the socket's haptics value, not a toggle",
          dlg.chosen() == "OGB/Socket/Mouth/TouchSelf", str(dlg.chosen()))
    check("so the picker says to use Find",
          not dlg.status.isHidden()
          and dlg.status.text() == "No VRCFury parameter has that name anymore. "
                                   "Press Find and flip it in VRChat.", dlg.status.text())
    dlg.find_btn.click()
    pump(100)
    check("Find clears the name filter and starts listening",
          dlg.filter.text() == "" and core.finder.phase() == "listening"
          and dlg.status.text() == "Keep still for a moment…")
    noisy_avatar(core._on_osc_param, clock, [(SOCKET_MOUTH, "Bool")])
    pump(300)
    check("the flipped socket comes out on top and is picked",
          dlg.chosen() == SOCKET_MOUTH and dlg.list.item(0).data(256) == SOCKET_MOUTH,
          str(dlg.chosen()))
    check("its row says type, value and count",
          dlg.list.item(0).text() == f"3×   {SOCKET_MOUTH}    (Bool) · true",
          dlg.list.item(0).text())
    if shots:
        dlg.grab().save(str(shots / "find_picker.png"))
    dlg.accept()
    pump(50)
    check("closing the picker ends the search", not core.finder.active)
    core.repoint_control(card["id"], dlg.chosen())
    c = next(c for c in core.board["controls"] if c["id"] == card["id"])
    check("the grey card now points at the socket and keeps its label",
          c["param"] == SOCKET_MOUTH and c["label"] == "Mouth")

    snapshot = core.param_snapshot()
    dlg = ParamPickerDialog(window, snapshot, SOCKET_MOUTH, missing=False,
                            finder=core.finder)
    dlg.find_btn.click()
    pump(50)
    dlg.find_btn.click()
    pump(50)
    rows = [dlg.list.item(i).data(256) for i in range(dlg.list.count())]
    check("Stop ends it and restores the list", not core.finder.active
          and rows == sorted((n for n in snapshot if n != SOCKET_MOUTH),
                             key=lambda n: (n.lower(), n))
          and all(not dlg.list.item(i).isHidden() for i in range(dlg.list.count()))
          and "×" not in "".join(dlg.list.item(i).text() for i in range(dlg.list.count())))
    dlg.reject()

    dlg = ParamPickerDialog(window, core.param_snapshot(), SOCKET_MOUTH, missing=False)
    check("without VRChat (no finder) the picker has no Find", dlg.find_btn.isHidden())
    dlg.reject()


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    finder_logic()

    store = Store()
    core = AppCore(store, StubLink())
    clock = Clock()
    core.finder._clock = clock
    core._on_avatar_change(AVATAR)
    core._on_full_sync(AVATAR, LIVE)
    core_logic(core, clock)

    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss("neon"))
    web = GuestServer(core, 0)
    window = MainWindow(core, Tunnel(store), web)
    window.resize(1150, 700)
    window.show()
    pump(300)
    dock(window, core, clock, shots)
    picker(window, core, clock, shots)
    print("ALL OK")


if __name__ == "__main__":
    main()
