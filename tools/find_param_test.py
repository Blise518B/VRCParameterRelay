"""Hermetic test: "Find by using it" — which parameter did the person flip
in VRChat, on an avatar where most parameters move by themselves.

No mDNS, no OSC sockets — safe to run while VRChat is open. Exits 0 on success.
Optional: pass a folder to save screenshots of the dock and the picker.

Covers:
  * ParamFinder: noise learned while listening and before the search, values
    the relay sent left out, the order (what changed last on top, earlier flips
    right below, movers last and in a steady order), stop / restart, someone
    who flips before the listening is over, and silent(): VRChat sends nothing
    at all
  * what the Filter button hides stays out of Find, a GoGo Loco switch that was
    flipped is named, a filter turned off lists its group, "Show only: SPS"
  * the blink (a flip always, a mover only when it starts) and the list holding
    still under the mouse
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

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay import param_filters as pf  # noqa: E402
from vrc_parameter_relay.finder import (  # noqa: E402
    CLICK, DIAL, FRESH_SECONDS, LISTEN_SECONDS, MOVER, SILENT_AFTER, SILENT_TEXT,
    BlinkGate, ListHold, ParamFinder, best_match)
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
    ("v2/JawOpen", "Float", 0.0), ("Clock_Minute", "Int", 41), ("Hoodie", "Bool", False),
]


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class StubLink:
    on_param = on_avatar = on_full_sync = on_status = None
    last_received = 0.0  # when VRChat last sent something: never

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
    feed("Clock_Minute", "Int", 42)  # the minute ticks once, by chance right now
    for name, ptype in flips:
        for value in (True, False, True):  # flipped three times
            clock.t += 0.6
            feed(name, ptype, value)
            if name == SOCKET_MOUTH:  # VRCFury's compressor copy flips along
                feed("VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched", "Bool", value)


def listed(finder: ParamFinder, filters: pf.ParamFilter | None = None) -> list[str]:
    """What a view shows: the candidates the Filter button lets through."""
    return [c["name"] for c in (filters or pf.ParamFilter()).split(finder.candidates())[0]]


def finder_logic() -> None:
    clock = Clock()
    finder = ParamFinder(clock=clock)
    never_a_candidate = pf.ParamFilter().left_out
    check("no search: phase is None", finder.phase() is None and not finder.active)
    finder.note(SOCKET_MOUTH, "Bool", True)
    check("changes outside a search are ignored", finder.candidates() == [])

    for name in ("GestureLeft", "VelocityX", "AFK", "OGB/Socket/Mouth/TouchSelf",
                 "VF_Zz99Yy88_SyncDataNum0", "VF_Zz99Yy88_SyncIndex0",
                 "VF39_SyncDataBool3", "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched",
                 "Tail_Angle", "Tail_IsGrabbed", "MPB_L_Squish1", "ShockOsc/Collar",
                 "OGP/ToyConnected", "VF_1.1508.0", "GPSAdvanced/Pos_SenderLocalPositionY",
                 "PetPlay/Origin/PosXNeg", "NativeFT/Gaze/LeftYaw",
                 "OSCm/Proxy/FT/v2/EyeLeftX", "VelocityMagnitude",
                 "VF_Q1w2E3r4_WSD_-_Mouth_-_Rcv"):
        check(f"left out by the filter: {name}", bool(never_a_candidate(name)))
    for name in (SOCKET_MOUTH, "Hoodie", "Clock_Minute", "Arm_Contact"):
        check(f"can be a candidate: {name}", not never_a_candidate(name))

    finder.start()
    check("listening first", finder.phase() == "listening")
    noisy_avatar(finder.note, clock, [(SOCKET_MOUTH, "Bool")])
    check("then watching", finder.phase() == "watching")
    names = listed(finder)
    check("the flipped socket is on top and the best match", names[:1] == [SOCKET_MOUTH]
          and best_match(finder.candidates()) == SOCKET_MOUTH, str(names))
    check("a clock that ticked once comes right after it",
          names[1:2] == ["Clock_Minute"], str(names))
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


def newest_on_top() -> None:
    """What changed last is where the person looks; nothing they flipped gets
    lost at the bottom because something else moved since."""
    clock = Clock()
    finder = ParamFinder(clock=clock)
    ear = "Ears/Flick"          # an animation with a timer: every few seconds
    tail = "Tail_Wait_Speed"    # ... and a float it sets
    for i in range(20):         # the relay has been running for a while
        clock.t += 5
        finder.note(ear, "Int", i % 3)
        finder.note(tail, "Float", i / 20)
    clock.t += 1
    finder.note(SOCKET_HAND, "Bool", True)  # flipped once before pressing Find
    finder.start()
    clock.t += LISTEN_SECONDS + 0.1

    def flip(name: str, times: int, gap: float = 0.8) -> None:
        for i in range(times):
            clock.t += gap
            finder.note(name, "Bool", i % 2 == 0)

    flip(SOCKET_MOUTH, 3)
    flip(SOCKET_HIPS, 10)
    flip(SOCKET_HAND, 1)
    check("one flip is enough to be on top, the earlier ones right below",
          listed(finder) == [SOCKET_HAND, SOCKET_HIPS, SOCKET_MOUTH], str(listed(finder)))
    check("what's preselected was flipped more than once",
          best_match(finder.candidates()) == SOCKET_HIPS)
    flip(SOCKET_MOUTH, 1)
    check("flipping an earlier one again brings it back up",
          listed(finder)[0] == SOCKET_MOUTH, str(listed(finder)))
    finder.note(ear, "Int", 9)
    finder.note(tail, "Float", 0.9)
    check("what moved by itself before Find goes last, however new it is",
          listed(finder)[-2:] == [ear, tail]
          and [c["tier"] for c in finder.candidates()][-2:] == [MOVER, MOVER],
          str(listed(finder)))

    clock.t += FRESH_SECONDS
    for i in range(30):         # a radial being dragged
        clock.t += 0.05
        finder.note("Hue", "Float", i / 30)
    names = listed(finder)
    check("a radial dragged now is above what was flipped a while ago",
          names[0] == "Hue" and finder.candidates()[0]["tier"] == DIAL, str(names))
    check("...which stays right below it, newest first",
          names[1:4] == [SOCKET_MOUTH, SOCKET_HAND, SOCKET_HIPS], str(names))
    flip(SOCKET_HIPS, 25)
    check("flipping something 35 times is still flipping, not flickering",
          listed(finder)[0] == SOCKET_HIPS
          and finder.candidates()[0]["tier"] == CLICK, str(listed(finder)))
    for i in range(150):        # a float that never stops, and a Bool gone wild
        clock.t += 0.2
        finder.note("Breathing", "Float", i % 7)
        finder.note("Glitch", "Bool", i % 2 == 0)
    order = listed(finder)
    check("what never stops moving ends up last",
          {"Breathing", "Glitch"} <= set(order[-4:]), str(order))
    for i in range(5):
        clock.t += 0.2
        finder.note("Glitch", "Bool", i % 2 == 0)
        finder.note("Breathing", "Float", i / 9)
        check(f"...and doesn't shuffle the list ({i})", listed(finder) == order)

    finder.stop()
    finder.forget()
    finder.start()
    clock.t += LISTEN_SECONDS + 0.1
    finder.note(ear, "Int", 1)
    check("another avatar starts from scratch", finder.candidates()[0]["tier"] == CLICK)

    # the relay's own doing is no sign that something moves by itself
    finder.stop()
    for i in range(12):
        clock.t += 10
        finder.note("Hoodie", "Bool", i % 2 == 0)
        finder.note_sent("Hoodie")
    finder.start()
    clock.t += LISTEN_SECONDS + 0.1
    finder.note("Hoodie", "Bool", True)
    check("...nor is what a card or a guest switched",
          [c["tier"] for c in finder.candidates() if c["name"] == "Hoodie"] == [CLICK])


def filtered_find() -> None:
    clock = Clock()
    finder = ParamFinder(clock=clock)
    filters = pf.ParamFilter()
    finder.start()
    clock.t += LISTEN_SECONDS + 0.1

    def feed(name: str, *values, ptype: str = "Bool") -> None:
        for value in values:
            clock.t += 0.5
            finder.note(name, ptype, value)

    feed(SOCKET_MOUTH, True, False)
    feed("GPSAdvanced/Pos_SenderLocalPositionY", 0.1, 0.2, ptype="Float")
    feed("GestureLeft", 1, 2, ptype="Int")
    shown, note = filters.split(finder.candidates())
    check("the filter keeps positions and gestures out of Find",
          [c["name"] for c in shown] == [SOCKET_MOUTH], str(shown))
    check("...and says how many", note == "2 more changed that the filter hides.", note)
    feed("Go/Float", True, False)
    _shown, note = filters.split(finder.candidates())
    check("a hidden GoGo Loco switch that was flipped is named",
          note == "Go/Float changed too, but the “GoGo Loco” filter hides it.", note)
    feed(SOCKET_MOUTH, True)
    _shown, note = filters.split(finder.candidates())
    check("...until something listed was flipped after it", note.startswith("3 more"), note)
    filters.hidden.discard(pf.POSITIONS)
    check("a chip turned off brings its group into Find",
          "GPSAdvanced/Pos_SenderLocalPositionY" in listed(finder, filters))
    feed("Hoodie", True)
    filters.only = pf.ONLY_SPS
    check("Show only SPS: just the socket", listed(finder, filters) == [SOCKET_MOUTH],
          str(listed(finder, filters)))
    filters.on = False
    check("the filter off: everything that changed",
          len(listed(finder, filters)) == 5
          and filters.split(finder.candidates())[1] == "", str(listed(finder, filters)))


def blink_and_hold() -> None:
    clock = Clock()
    gate = BlinkGate(clock)

    def hits(name: str, ptype: str, count: int, gap: float) -> list[bool]:
        out = []
        for _ in range(count):
            clock.t += gap
            out.append(gate.hit(name, ptype))
        return out

    check("every flip blinks", all(hits(SOCKET_MOUTH, "Bool", 20, 0.6)))
    moving = hits("Breathing", "Float", 100, 0.1)
    check("what keeps moving lights up when it starts, then goes dark",
          all(moving[:25]) and not any(moving[35:]), str(moving))
    clock.t += 2
    check("...and again when it starts anew", gate.hit("Breathing", "Float"))
    check("a Bool gone wild goes dark too", not any(hits("Glitch", "Bool", 40, 0.3)[15:]))

    hold = ListHold(clock)
    check("the list doesn't hold still by itself", not hold.holding())
    hold.touch()
    clock.t += ListHold.SECONDS - 0.1
    check("it does while the mouse moves over it", hold.holding())
    clock.t += 0.2
    check("...but not for a mouse that just lies there", not hold.holding())


def flipped_too_early() -> None:
    clock = Clock()
    finder = ParamFinder(clock=clock)

    def flip(name: str, *values, ptype: str = "Bool") -> None:
        for value in values:
            clock.t += 0.3
            finder.note(name, ptype, value)

    def names() -> list[str]:
        return [c["name"] for c in finder.candidates()]

    finder.start()
    flip(SOCKET_HIPS, True)                       # didn't wait
    flip("Blink_Contact", True, False, True)      # moves by itself
    finder.note("Arm_Contact", "Float", 0.3)
    clock.t += LISTEN_SECONDS
    flip(SOCKET_HIPS, False)
    check("flipped while listening: one more change isn't enough", names() == [], str(names()))
    flip(SOCKET_HIPS, True)
    check("...flipped again it is listed", names() == [SOCKET_HIPS], str(names()))
    check("...counting only the flips since", finder.candidates()[0]["changes"] == 2)
    flip("Blink_Contact", False, True, False)
    flip("Arm_Contact", 0.1, 0.2, 0.4, ptype="Float")
    check("what moved more often while listening stays out, floats too",
          names() == [SOCKET_HIPS], str(names()))
    flip(SOCKET_MOUTH, True)
    flip(SOCKET_HIPS, False, True)
    clock.t += 1
    check("from then on it's like any other: the newest on top",
          names() == [SOCKET_HIPS, SOCKET_MOUTH], str(names()))
    flip(SOCKET_HIPS, *(i % 2 == 0 for i in range(20)))
    check("...and one that goes on flickering drops out again",
          names() == [SOCKET_MOUTH], str(names()))


def nothing_from_vrchat() -> None:
    clock = Clock()
    heard = {"at": clock.t - 60}
    finder = ParamFinder(clock=clock, heard_ago=lambda: clock.t - heard["at"])
    check("silent: not without a search", not finder.silent())
    finder.start()
    clock.t += SILENT_AFTER - 0.1
    check("silent: not right away", not finder.silent())
    clock.t += 0.2
    check("silent: VRChat hasn't sent anything since Find was pressed", finder.silent())
    heard["at"] = clock.t
    clock.t += 30
    check("silent: one value during the search and it's not that", not finder.silent())
    finder.stop()
    check("silent: not after Stop", not finder.silent())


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
    core._on_full_sync(AVATAR, LIVE)  # VRChat refills the list of the worn avatar
    pump(100)

    total = window.tree.topLevelItemCount()
    window.search.setText("hoodie")  # left over from looking something up
    note = window.filter_note.text()
    check("the line under the search says what the list hides",
          note == f"Hiding {sum(window.filters.left_out(n) is not None for n, *_ in LIVE)} "
                  "known parameters", note)
    btn.click()
    pump(250)
    check("Find starts a search", core.finder.active and btn.text() == "Stop")
    check("Find clears a leftover filter: it would hide the match",
          window.search.text() == "")
    check("it says to keep still", window.find_status.text() == "Keep still for a moment…")
    check("the count column shows", not window.tree.isColumnHidden(3))
    check("the line about the list steps aside", window.filter_note.isHidden())
    check("the Filter button stays within reach", not window.filter_btn.isHidden())
    visible = [window.tree.topLevelItem(i) for i in range(total)
               if not window.tree.topLevelItem(i).isHidden()]
    check("nothing is listed while listening", not visible, str(len(visible)))

    listening(core._on_osc_param, clock)
    pump(250)
    check("then it asks for the flip",
          window.find_status.text() == "Now flip it in VRChat's menu, two or three times.")
    core.finder._started -= SILENT_AFTER  # a while later, still nothing at all
    core.link.last_received = time.time() - 3600
    pump(250)
    check("nothing arrives from VRChat: it says so",
          window.find_status.text() == SILENT_TEXT, window.find_status.text())
    core.link.last_received = time.time()
    pump(250)
    check("...until something does", window.find_status.text().startswith("Now flip it"))
    flipping(core._on_osc_param, clock, [(SOCKET_HIPS, "Bool")])
    pump(300)
    top = window.tree.topLevelItem(0)
    check("the flipped socket is on top", top.text(0) == SOCKET_HIPS, top.text(0))
    check("with how often it changed", top.text(3) == "3×", top.text(3))
    check("and preselected", window.tree.currentItem() is top)
    rows = [window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())]
    shown = [r.text(0) for r in rows if not r.isHidden()]
    check("only what changed since Find is listed",
          shown == [SOCKET_HIPS, "Clock_Minute", "Arm_Contact", "Blink_Contact"], str(shown))
    check("it says what to do with it",
          window.find_status.text().startswith("What changed last is on top"))
    hidden = window.filter_note.text()
    check("…and that the filter kept something out",
          hidden.endswith("more changed that the filter hides."), hidden)
    check("the row it happened in is lit", window.blink.level(SOCKET_HIPS) > 0.3,
          str(window.blink.level(SOCKET_HIPS)))
    check("the type column says it's SPS", top.text(1) == "SPS"
          and top.data(1, 256) == "Bool", top.text(1))
    if shots:
        window.grab().save(str(shots / "find_dock.png"))

    # another one, while the mouse is on its way to a row
    def shown_now() -> list[str]:
        rows = [window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())]
        return [r.text(0) for r in rows if not r.isHidden()]

    before = shown_now()
    viewport = window.tree.viewport()
    QApplication.sendEvent(viewport, QMouseEvent(
        QEvent.MouseMove, QPointF(20, 20), viewport.mapToGlobal(QPointF(20, 20)),
        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    for value in (True, False):
        clock.t += 0.6
        core._on_osc_param(SOCKET_HAND, "Bool", value)
    pump(300)
    check("the rows stay put while the mouse moves over them", shown_now() == before,
          str(shown_now()))
    pump(int(ListHold.SECONDS * 1000) + 300)
    check("…and the new one comes up right after", shown_now()[0] == SOCKET_HAND,
          str(shown_now()))
    check("the new match is preselected",
          window.tree.currentItem().text(0) == SOCKET_HAND)
    window._find_row_picked()                       # a click on a row
    window.tree.setCurrentItem(window.param_items[SOCKET_HIPS])
    for value in (True, False):
        clock.t += 0.6
        core._on_osc_param(SOCKET_MOUTH, "Bool", value)
    pump(300)
    check("a row the person clicked stays selected",
          window.tree.currentItem().text(0) == SOCKET_HIPS
          and shown_now()[0] == SOCKET_MOUTH, str(shown_now()))
    window.only_chips[pf.ONLY_SPS].click()
    pump(300)
    check("Show only SPS narrows a running search",
          sorted(shown_now()) == sorted([SOCKET_HIPS, SOCKET_HAND, SOCKET_MOUTH]),
          str(shown_now()))
    check("…and the button says so", window.filter_btn.text() == "Filter: SPS")
    window.only_chips[pf.ONLY_SPS].click()
    pump(300)
    check("clicking it again ends that", "Clock_Minute" in shown_now()
          and window.filter_btn.text() == "Filter", str(shown_now()))
    top = window.param_items[SOCKET_HIPS]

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
          and all(r.isHidden() == (window.filters.left_out(r.text(0)) is not None)
                  for r in rows), str(names[:5]))
    check("the line about the list is back",
          window.filter_note.text().startswith("Hiding "), window.filter_note.text())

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
                            finder=core.finder, filters=window.filters)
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
    core.link.last_received = time.time() - 3600
    core.finder._started -= SILENT_AFTER
    pump(250)
    check("the picker says so too when nothing arrives from VRChat",
          dlg.status.text() == SILENT_TEXT, dlg.status.text())
    core.finder._started += SILENT_AFTER
    noisy_avatar(core._on_osc_param, clock, [(SOCKET_MOUTH, "Bool")])
    pump(300)
    check("the flipped socket comes out on top and is picked",
          dlg.chosen() == SOCKET_MOUTH and dlg.list.item(0).data(256) == SOCKET_MOUTH,
          str(dlg.chosen()))
    check("its row says type, value and count",
          dlg.list.item(0).text() == f"3×   {SOCKET_MOUTH}    (Bool) · true",
          dlg.list.item(0).text())
    check("what the filter keeps out is said here too", not dlg.left_out.isHidden()
          and dlg.left_out.text().endswith("more changed that the filter hides."),
          dlg.left_out.text())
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
    newest_on_top()
    filtered_find()
    blink_and_hold()
    flipped_too_early()
    nothing_from_vrchat()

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
