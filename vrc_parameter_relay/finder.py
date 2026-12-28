"""Find by using it: which parameter did the person just change in VRChat?

An avatar has hundreds to thousands of parameters and many of them move by
themselves: physbones and contacts, face tracking, positions, VRChat's own
gesture and velocity values, animations with a timer. A menu toggle is the
opposite: it sits still and changes exactly when someone clicks it. Since
VRCFury 1.1490 its SPS socket toggles are all called VF_<hash>_Socket, so
this is the only way left to tell them apart.

What moves by itself is learned twice:

  * before the search: note() keeps, for the last few minutes, in which
    stretches of time each parameter changed. One that changed in several of
    them (an ear that twitches every few seconds) is a mover;
  * while listening (LISTEN_SECONDS, the person keeps still): what changes
    then is left out of the search.

After that every parameter that changes is a candidate, in three tiers:

  CLICK  Bool / Int values that switch no faster than someone clicks;
  DIAL   floats that moved for a while and stopped (a dragged radial);
  MOVER  what moved by itself before the search, flickers, or never stops.

What changed just now (FRESH_SECONDS) is on top, where the person is looking:
clicks, then dials, newest first. What changed earlier follows by age, so
nothing that was flipped sinks below what only moves. Movers are last, in an
order that doesn't jump about.

Which of them are shown is up to the views: they leave out what the Filter
button hides (param_filters.ParamFilter). Values the relay itself sends are
left out here.

A search only sees what VRChat sends. silent() says when that is nothing at
all, so the views don't keep asking for a flip that can't arrive.

The person picks from the list; nothing is assigned here. Thread-safe:
note() runs on the OSC thread, the views read candidates() on the UI thread.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable, Optional

LISTEN_SECONDS = 2.0
CLICK, DIAL, MOVER = 0, 1, 2
# flickering: more switches than MAX_FLIPS within FLICKER_SECONDS (nobody
# clicks that fast), or more than MANY_FLIPS in one search
MAX_FLIPS = 12
FLICKER_SECONDS = 5.0
MANY_FLIPS = 40
# flipped before the listening was over: at most this often then, and at
# least this often since
EARLY_FLIPS = 2
EARLY_FLIPS_SINCE = 2
# before a search: changed in MOVER_SLOTS different stretches of
# IDLE_SLOT seconds, within the last IDLE_SLOTS of them
IDLE_SLOT = 10.0
IDLE_SLOTS = 18
MOVER_SLOTS = 4
# a float that keeps moving: changed in at least BUSY_SLOTS stretches of
# DIAL_SLOT seconds and in most of those since it first did
DIAL_SLOT = 2.0
BUSY_SLOTS = 5
BUSY_SHARE = 0.6
FRESH_SECONDS = 15.0
# this long into a search without a single value from VRChat = no connection
# (in VR something moves all the time; on a desktop the flip itself arrives)
SILENT_AFTER = 8.0

LISTEN_TEXT = "Keep still for a moment…"
FLIP_TEXT = "Now flip it in VRChat's menu, two or three times."
SILENT_TEXT = ("Nothing is coming in from VRChat. Flip it once more; if this stays, "
               "restart the relay, then VRChat.")


def _tier(rec: dict[str, Any], now: float) -> int:
    if rec["mover"]:
        return MOVER
    if rec["ptype"] in ("Bool", "Int"):
        return MOVER if rec["flickers"] or rec["changes"] > MANY_FLIPS else CLICK
    since = int(now // DIAL_SLOT) - rec["first_slot"] + 1
    busy = rec["slots"] >= BUSY_SLOTS and rec["slots"] >= BUSY_SHARE * since
    return MOVER if busy else DIAL


def _rank(rec: dict[str, Any], now: float) -> tuple:
    if rec["tier"] == MOVER:
        return (3, rec["nr"], 0, 0)
    newest = -int(rec["last"] * 2)
    if now - rec["last"] >= FRESH_SECONDS:
        return (2, newest, rec["nr"], 0)
    if rec["tier"] == CLICK:    # what switches together: the most flipped first
        return (0, newest, -rec["changes"], rec["nr"])
    return (1, -rec["last_slot"], rec["nr"], 0)


class ParamFinder:
    """One search at a time, shared by every view that shows it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 heard_ago: Optional[Callable[[], float]] = None) -> None:
        self._clock = clock
        self._heard_ago = heard_ago  # seconds since VRChat last sent anything
        self._lock = threading.Lock()
        self._started: Optional[float] = None  # None = not searching
        # outside a search: the stretches of time each parameter changed in
        self._idle: dict[str, deque] = {}
        self._movers: frozenset[str] = frozenset()
        # changed while the person kept still, and how often
        self._noise: dict[str, int] = {}
        self._sent: set[str] = set()    # the relay itself set these
        self._seen: dict[str, dict[str, Any]] = {}

    @property
    def active(self) -> bool:
        return self._started is not None

    def _clear(self) -> None:
        self._noise.clear()
        self._sent.clear()
        self._seen.clear()

    def start(self) -> None:
        """Begin a new search (a running one starts over)."""
        with self._lock:
            now = self._clock()
            oldest = int(now // IDLE_SLOT) - IDLE_SLOTS
            self._movers = frozenset(
                name for name, slots in self._idle.items()
                if sum(slot > oldest for slot in slots) >= MOVER_SLOTS)
            self._started = now
            self._clear()

    def stop(self) -> None:
        with self._lock:
            self._started = None
            self._clear()

    def forget(self) -> None:
        """Another avatar: what moved by itself on the last one says nothing."""
        with self._lock:
            self._started = None
            self._clear()
            self._idle.clear()

    def phase(self) -> Optional[str]:
        """None (no search), "listening" (keep still) or "watching"."""
        with self._lock:
            if self._started is None:
                return None
            return ("listening" if self._clock() - self._started < LISTEN_SECONDS
                    else "watching")

    def silent(self) -> bool:
        """Well into a search and VRChat hasn't sent one value since it began."""
        with self._lock:
            if self._started is None or self._heard_ago is None:
                return False
            searching = self._clock() - self._started
        return searching >= SILENT_AFTER and self._heard_ago() > searching

    def note(self, name: str, ptype: str, value: Any) -> None:
        """VRChat reported a new value for `name`."""
        with self._lock:
            now = self._clock()
            if self._started is None:
                slot = int(now // IDLE_SLOT)
                slots = self._idle.get(name)
                if slots is None:
                    slots = self._idle[name] = deque(maxlen=IDLE_SLOTS)
                if not slots or slots[-1] != slot:
                    slots.append(slot)
                return
            if now - self._started < LISTEN_SECONDS:
                self._noise[name] = self._noise.get(name, 0) + 1
                return
            if name in self._sent:
                return
            early = self._noise.get(name, 0)
            if early and (early > EARLY_FLIPS or ptype not in ("Bool", "Int")):
                return
            slot = int(now // DIAL_SLOT)
            rec = self._seen.get(name)
            if rec is None:
                rec = self._seen[name] = {
                    "name": name, "changes": 0, "early": bool(early),
                    "mover": name in self._movers, "flickers": False,
                    "nr": len(self._seen), "first_slot": slot, "last_slot": None,
                    "slots": 0, "times": deque(maxlen=MAX_FLIPS + 1)}
            rec.update(ptype=ptype, value=value, last=now)
            rec["changes"] += 1
            if rec["last_slot"] != slot:
                rec["last_slot"] = slot
                rec["slots"] += 1
            times = rec["times"]
            times.append(now)
            if len(times) > MAX_FLIPS and now - times[0] < FLICKER_SECONDS:
                rec["flickers"] = True

    def note_sent(self, name: str) -> None:
        """The relay set `name` itself (a card, a guest): not what the person
        is looking for in VRChat's menu, and no sign that it moves by itself."""
        with self._lock:
            self._idle.pop(name, None)
            if self._started is not None:
                self._sent.add(name)
                self._seen.pop(name, None)

    def candidates(self) -> list[dict[str, Any]]:
        """What changed since the listening phase, in the order to list it:
        [{"name", "ptype", "value", "changes", "last", "tier"}, ...]."""
        with self._lock:
            now = self._clock()
            out = [{**rec, "tier": _tier(rec, now)} for rec in self._seen.values()
                   if not rec["early"] or (rec["changes"] >= EARLY_FLIPS_SINCE
                                           and not rec["flickers"])]
        for rec in out:
            del rec["times"]
        return sorted(out, key=lambda rec: _rank(rec, now))


def best_match(cands: list[dict[str, Any]]) -> Optional[str]:
    """The one to preselect: the newest that was flipped more than once (a
    clock that ticks once in between is on top, but it isn't the match)."""
    clicked = [c for c in cands if c["tier"] == CLICK]
    again = [c for c in clicked if c["changes"] >= 2]
    return next((c["name"] for c in again or clicked or cands), None)


class ListHold:
    """Keeps a list from re-sorting under the pointer: hands off while the
    mouse moved or clicked over it a moment ago, so a double-click hits the
    row it was aimed at. A mouse that just lies there holds nothing."""

    SECONDS = 1.5

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._last = float("-inf")

    def touch(self) -> None:
        self._last = self._clock()

    def holding(self) -> bool:
        return self._clock() - self._last < self.SECONDS


class BlinkGate:
    """Which changes are worth a blink. A flip always is; what keeps moving
    blinks when it starts and then goes quiet, so the list isn't lit up by
    the things nobody is looking for."""

    RUN_SECONDS = 3.0                                   # then it's just moving
    PAUSE = {"Bool": 0.4, "Int": 0.4, "Float": 1.0}     # still this long = a new start

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._runs: dict[str, tuple[float, float]] = {}  # name -> (run began, last)

    def hit(self, name: str, ptype: str) -> bool:
        now = self._clock()
        began, last = self._runs.get(name, (now, float("-inf")))
        if now - last >= self.PAUSE.get(ptype, 1.0):
            began = now
        self._runs[name] = (began, now)
        return now - began < self.RUN_SECONDS
