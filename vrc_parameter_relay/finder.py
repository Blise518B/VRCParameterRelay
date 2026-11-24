"""Find by using it: which parameter did the person just change in VRChat?

An avatar has hundreds to thousands of parameters and most of them move by
themselves: physbones and contacts, face tracking, haptics receivers,
VRChat's own gesture and velocity values, VRCFury's sync carriers. A menu
toggle is the opposite: it sits still and changes exactly when someone
clicks it. Since VRCFury 1.1490 its SPS socket toggles are all called
VF_<hash>_Socket, so this is the only way left to tell them apart.

A search therefore starts by listening while the person keeps still
(LISTEN_SECONDS): whatever changes then is noise for the rest of the search.
After that every parameter that changes is a candidate, ranked by how much
it looks like a click:

  1. Bool / Int values that switched a few times (up to MAX_FLIPS), most
     switches first - the person is asked to flip it two or three times,
     so a clock that ticked once ranks below the toggle that flipped three
     times;
  2. Floats, fewest changes first (a dragged radial beats an arm swinging
     toward the menu);
  3. Bool / Int values that flickered more often than anyone clicks.

Some names are never candidates: VRChat's built-in parameters (gestures
change as soon as the hands go to the menu), OGB haptics receivers (only
ever set by contacts) and VRCFury's sync plumbing (SyncData / SyncIndex
carriers and the .../Latched copies that flip along with the real toggle).
Values the relay itself sends are left out as well.

The person picks from the list; nothing is assigned here. Thread-safe:
note() runs on the OSC thread, the views read candidates() on the UI thread.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable, Optional

LISTEN_SECONDS = 2.0
MAX_FLIPS = 12  # more switches than anyone clicks during one search

# https://creators.vrchat.com/avatars/animator-parameters/#parameters
VRCHAT_BUILTINS = frozenset({
    "IsLocal", "PreviewMode", "Viseme", "Voice", "GestureLeft", "GestureRight",
    "GestureLeftWeight", "GestureRightWeight", "AngularY", "VelocityX",
    "VelocityY", "VelocityZ", "VelocityMagnitude", "Upright", "Grounded",
    "Seated", "AFK", "TrackingType", "VRMode", "MuteSelf", "InStation",
    "Earmuffs", "IsOnFriendsList", "AvatarVersion", "IsAnimatorEnabled",
    "ScaleModified", "ScaleFactor", "ScaleFactorInverse", "EyeHeightAsMeters",
    "EyeHeightAsPercent",
})

# VRCFury's parameter compressor: VF_<hash>_SyncDataBool3, VF39_SyncIndex0, ...
_SYNC_PLUMBING = re.compile(r"(?:^|_)(?:SyncDataBool|SyncDataNum|SyncIndex)\d+$")


def never_a_candidate(name: str) -> bool:
    """Parameters nobody flips from a menu: left out of every search."""
    return (name in VRCHAT_BUILTINS or name.startswith("OGB/")
            or name.endswith("/Latched") or bool(_SYNC_PLUMBING.search(name)))


def _rank(rec: dict[str, Any]) -> tuple:
    if rec["ptype"] in ("Bool", "Int"):
        if rec["changes"] <= MAX_FLIPS:
            return (0, -rec["changes"], -rec["last"])  # most switches, newest
        return (2, rec["changes"], -rec["last"])        # flickering
    return (1, rec["changes"], -rec["last"])            # floats: calmest first


class ParamFinder:
    """One search at a time, shared by every view that shows it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._started: Optional[float] = None  # None = not searching
        self._noise: set[str] = set()   # changed while the person kept still
        self._sent: set[str] = set()    # the relay itself set these
        self._seen: dict[str, dict[str, Any]] = {}

    @property
    def active(self) -> bool:
        return self._started is not None

    def start(self) -> None:
        """Begin a new search (a running one starts over)."""
        with self._lock:
            self._started = self._clock()
            self._noise.clear()
            self._sent.clear()
            self._seen.clear()

    def stop(self) -> None:
        with self._lock:
            self._started = None
            self._noise.clear()
            self._sent.clear()
            self._seen.clear()

    def phase(self) -> Optional[str]:
        """None (no search), "listening" (keep still) or "watching"."""
        with self._lock:
            if self._started is None:
                return None
            return ("listening" if self._clock() - self._started < LISTEN_SECONDS
                    else "watching")

    def note(self, name: str, ptype: str, value: Any) -> None:
        """VRChat reported a new value for `name`."""
        with self._lock:
            if self._started is None or never_a_candidate(name):
                return
            now = self._clock()
            if now - self._started < LISTEN_SECONDS:
                self._noise.add(name)
                return
            if name in self._noise or name in self._sent:
                return
            rec = self._seen.get(name)
            if rec is None:
                rec = self._seen[name] = {"name": name, "changes": 0}
            rec.update(ptype=ptype, value=value, last=now)
            rec["changes"] += 1

    def note_sent(self, name: str) -> None:
        """The relay set `name` itself (a card, a guest): not what the person
        is looking for in VRChat's menu."""
        with self._lock:
            if self._started is not None:
                self._sent.add(name)
                self._seen.pop(name, None)

    def candidates(self) -> list[dict[str, Any]]:
        """What changed since the listening phase, best match first:
        [{"name", "ptype", "value", "changes", "last"}, ...]."""
        with self._lock:
            return [dict(rec) for rec in sorted(self._seen.values(), key=_rank)]
