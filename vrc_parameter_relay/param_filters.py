"""Well-known avatar parameters, in named groups: what the parameter panel's
Filter button hides, in the list and in Find.

Ported from OscGoesPurrr's param_filters.py (same groups to begin with), with
these changes for the relay:

  * VRCFury's newer tag. Since VRCFury 1.1490 a parameter is VF_<hash>_<name>
    as well as the older VF<n>_<name> (vrcfury_names.py); groups that look
    past the tag know both, and VRCFury's own internals include the new
    compressor's .../Latched copies and its version stamps (VF_1.1508.0).
  * No "VRCFury toggles" to hide. OGP lets you hide every VF<n>_ name; on a
    remote control board those are what you are here for, so it is the other
    way round: KINDS narrow the list to VRCFury's toggles or to SPS.
  * More groups, for what moves by itself on a real avatar: positions and
    other contact readings, and the stats other programs write.

VRChat puts an underscore where a name has a space ("WSD - Pussy - Rcv"
arrives as WSD_-_Pussy_-_Rcv), so the patterns take either.

The groups:

  * VRChat's own -- its documented built-in parameters.
  * GoGo Loco -- everything under ``Go/``.
  * Face tracking -- VRCFaceTracking matches a parameter by its name after
    any prefix ending in ``/v2/`` (``FT/v2/JawOpen``, the older bare
    ``v2/JawOpen``, a prefab's own ``EchoFT/v2/JawOpen``), sends a float
    also as binary bits (``Name1`` ``Name2`` ``Name4`` ... ``NameNegative``),
    and still answers its v1 (SRanipal) names unprefixed; its status Bools
    end in ``TrackingActive``. OSCmooth generates everything under ``OSCm/``.
    Jerry's VRCFT templates add a few toggles of their own. ``NativeFT/`` is
    a headset's own eye tracking.
  * VRCFury internals -- the debug Bools ``VF <part>`` and version stamps
    ``VF_<version>``, the Parameter Compressor's ``SyncPointer`` /
    ``SyncIndex<n>`` / ``SyncDataNum<n>`` / ``SyncDataBool<n>`` and
    ``<param>/LastSynced`` / ``<param>/Current`` / ``<param>/Latched``, the
    tracking conflict resolver's ``TC_...``, the world-scale detector's
    ``WSD - <name> - Rcv``, the security lock's ``SecurityInput``, SPS depth
    contacts merged into one value (``<name>/Depth/Merged...``, before 1.1490
    ``<name>/Self/Contact/Root``) and the auto mode's ``AutoContact``.
  * Positions -- where something is or how fast it moves: the readings of
    VRChat's contacts (``..._SenderLocalPositionX``, ``..._SenderVelocityX``,
    ``..._PointSeparation``, ``..._CollisionTag_...``), GPS prefabs
    (``GPS.../``) and PetPlay's origin (``PetPlay/Origin/``).
  * PC and headset stats -- numbers another program writes: load, clock,
    batteries (``HW_CPU``, ``hmdBattery``), heart rate (``HRPercent``).
  * Physics assets -- Marshmallow PB (``MPB_``).
  * PhysBone states -- VRChat's PhysBone suffixes.
  * ShockOSC -- everything under ``ShockOsc/`` (OpenShock's VRChat app).
  * OGP's own -- what OscGoesPurrr sends (``OGP/``).
  * Haptics -- ``OGB/``, ``VFH/``, ``TPS_Internal/``, ``bOSC_``: contact
    values for haptics apps (SPS and TPS, bHaptics). Not the SPS socket
    toggles, which are VRCFury's (``VF_<hash>_Socket``) and stay listed.

A parameter belongs to one group at most -- the first in MATCH_ORDER that
claims it -- so the chips' counts add up and a PhysBone state on a physics
asset (``MPB_L_IsGrabbed``) is a PhysBone state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, FrozenSet, Iterable, Mapping, Optional, Tuple

from .finder import CLICK
from .vrcfury_names import vrcfury_tag

# The app setting that remembers the chips: {group key: hidden}. A group it
# doesn't name takes its default.
SETTING_KEY = "param_hidden_groups"
# ...and the one for the switch over all of them.
SETTING_ON = "param_filters_on"

# VRChat drives these itself: setting one over OSC does nothing, and the
# motion ones change every frame.
BUILTINS = frozenset({
    "IsLocal", "PreviewMode", "Viseme", "Voice", "GestureLeft", "GestureRight",
    "GestureLeftWeight", "GestureRightWeight", "AngularY", "VelocityX", "VelocityY",
    "VelocityZ", "VelocityMagnitude", "Upright", "Grounded", "Seated", "AFK",
    "TrackingType", "VRMode", "MuteSelf", "InStation", "Earmuffs", "IsOnFriendsList",
    "AvatarVersion", "IsAnimatorEnabled", "ScaleModified", "ScaleFactor",
    "ScaleFactorInverse", "EyeHeightAsMeters", "EyeHeightAsPercent",
})

VRCHAT = "vrchat"
GOGO = "gogo"
FACE = "face"
VRCFURY = "vrcfury"
PHYSICS = "physics"
PHYSBONES = "physbones"
SHOCKOSC = "shockosc"
OGP = "ogp"
SPS = "sps"
POSITIONS = "positions"
STATS = "stats"

# VRCFaceTracking's binary bits: a float sent as Name1, Name2, Name4 ... and
# NameNegative (BinaryBaseParameter). Longest first, so "16" wins over "6".
_BIT_SUFFIXES = ("Negative", "128", "64", "32", "16", "8", "4", "2", "1")

# VRCFaceTracking's v1 (SRanipal) names, still answered unprefixed: the eye
# and brow set, SRanipal's lip shapes and the merged ones. Each also as bits.
_VRCFT_V1 = frozenset({
    # eyes and brows
    "EyesX", "EyesY", "LeftEyeX", "LeftEyeY", "RightEyeX", "RightEyeY",
    "LeftEyeWiden", "RightEyeWiden", "EyeWiden", "LeftEyeSqueeze", "RightEyeSqueeze",
    "EyesSqueeze", "EyesDilation", "EyesPupilDiameter", "LeftEyeLid", "RightEyeLid",
    "CombinedEyeLid", "LeftEyeLidExpanded", "RightEyeLidExpanded", "EyeLidExpanded",
    "CombinedEyeLidExpanded", "LeftEyeLidExpandedSqueeze", "RightEyeLidExpandedSqueeze",
    "EyeLidExpandedSqueeze", "CombinedEyeLidExpandedSqueeze", "LeftEyeWidenToggle",
    "RightEyeWidenToggle", "EyesWidenToggle", "LeftEyeSqueezeToggle",
    "RightEyeSqueezeToggle", "EyesSqueezeToggle", "BrowsInnerUp", "BrowInnerUpLeft",
    "BrowInnerUpRight", "BrowsOuterUp", "BrowOuterUpLeft", "BrowOuterUpRight",
    "BrowsDown", "BrowDownLeft", "BrowDownRight", "MouthRaiserLower", "MouthRaiserUpper",
    "EyesSquint", "EyeSquintLeft", "EyeSquintRight", "CheeksSquint", "CheekSquintLeft",
    "CheekSquintRight", "MouthDimple", "MouthDimpleLeft", "MouthDimpleRight",
    "MouthPress", "MouthPressLeft", "MouthPressRight", "MouthStretch",
    "MouthStretchLeft", "MouthStretchRight", "MouthTightener", "MouthTightenerLeft",
    "MouthTightenerRight", "NoseSneer", "NoseSneerLeft", "NoseSneerRight",
    # SRanipal's lip shapes
    "JawRight", "JawLeft", "JawForward", "JawOpen", "MouthApeShape", "MouthUpperRight",
    "MouthUpperLeft", "MouthLowerRight", "MouthLowerLeft", "MouthUpperOverturn",
    "MouthLowerOverturn", "MouthPout", "MouthSmileRight", "MouthSmileLeft",
    "MouthSadRight", "MouthSadLeft", "CheekPuffRight", "CheekPuffLeft", "CheekSuck",
    "MouthUpperUpRight", "MouthUpperUpLeft", "MouthLowerDownRight", "MouthLowerDownLeft",
    "MouthUpperInside", "MouthLowerInside", "MouthLowerOverlay", "TongueLongStep1",
    "TongueLongStep2", "TongueDown", "TongueUp", "TongueRight", "TongueLeft",
    "TongueRoll", "TongueUpLeftMorph", "TongueUpRightMorph", "TongueDownLeftMorph",
    "TongueDownRightMorph",
    # merged lip shapes
    "JawX", "MouthUpper", "MouthLower", "MouthX", "SmileSadRight", "SmileSadLeft",
    "SmileSad", "TongueY", "TongueX", "PuffSuckRight", "PuffSuckLeft", "PuffSuck",
    "JawOpenApe", "JawOpenPuff", "JawOpenPuffRight", "JawOpenPuffLeft", "JawOpenSuck",
    "JawOpenForward", "JawOpenOverlay", "MouthUpperUpRightUpperInside",
    "MouthUpperUpRightPuffRight", "MouthUpperUpRightApe", "MouthUpperUpRightPout",
    "MouthUpperUpRightOverlay", "MouthUpperUpRightSuck", "MouthUpperUpLeftUpperInside",
    "MouthUpperUpLeftPuffLeft", "MouthUpperUpLeftApe", "MouthUpperUpLeftPout",
    "MouthUpperUpLeftOverlay", "MouthUpperUpLeftSuck", "MouthUpperUpUpperInside",
    "MouthUpperUpInside", "MouthUpperUpPuff", "MouthUpperUpPuffLeft",
    "MouthUpperUpPuffRight", "MouthUpperUpApe", "MouthUpperUpPout",
    "MouthUpperUpOverlay", "MouthUpperUpSuck", "MouthLowerDownRightLowerInside",
    "MouthLowerDownRightPuffRight", "MouthLowerDownRightApe", "MouthLowerDownRightPout",
    "MouthLowerDownRightOverlay", "MouthLowerDownRightSuck",
    "MouthLowerDownLeftLowerInside", "MouthLowerDownLeftPuffLeft",
    "MouthLowerDownLeftApe", "MouthLowerDownLeftPout", "MouthLowerDownLeftOverlay",
    "MouthLowerDownLeftSuck", "MouthLowerDownLowerInside", "MouthLowerDownInside",
    "MouthLowerDownPuff", "MouthLowerDownPuffLeft", "MouthLowerDownPuffRight",
    "MouthLowerDownApe", "MouthLowerDownPout", "MouthLowerDownOverlay",
    "MouthLowerDownSuck", "MouthUpperInsideOverturn", "MouthLowerInsideOverturn",
    "SmileRightUpperOverturn", "SmileRightLowerOverturn", "SmileRightOverturn",
    "SmileRightApe", "SmileRightOverlay", "SmileRightPout", "SmileLeftUpperOverturn",
    "SmileLeftLowerOverturn", "SmileLeftOverturn", "SmileLeftApe", "SmileLeftOverlay",
    "SmileLeftPout", "SmileUpperOverturn", "SmileLowerOverturn", "SmileOverturn",
    "SmileApe", "SmileOverlay", "SmilePout", "PuffRightUpperOverturn",
    "PuffRightLowerOverturn", "PuffRightOverturn", "PuffLeftUpperOverturn",
    "PuffLeftLowerOverturn", "PuffLeftOverturn", "PuffUpperOverturn",
    "PuffLowerOverturn", "PuffOverturn", "TongueSteps",
})

# Face-tracking toggles that aren't VRCFaceTracking's own: Jerry's VRCFT
# templates (the first four), and ones seen next to face tracking on real
# avatars from prefabs whose source isn't public.
_FT_TOGGLES = frozenset({
    "VisemesEnable", "EyeDilationEnable", "FacialExpressionsDisabled",
    "State/TrackingActive", "State/VisemesEnable",
    "EyePuppetActive", "TonguePuppetActive", "EyeDilationActive",
    "EyeLocalSmoothness", "FaceLocalSmoothness", "UserEyeTracking", "UserFaceTracking",
})

# VRCFury's version stamps (VF_1.1508.0, VF_2022.3.22f1) and its numbered
# helpers (VF_316237948_One): VF_ then a digit, never a VF_<hash>_ tag.
_VF_STAMP = re.compile(r"^VF_\d(?![0-9A-Za-z]{7}_)")

# Past VRCFury's tag, what it makes for itself (names from its source; a
# number at the end where it needed a second one).
_VF_HELPERS = re.compile(
    r"/Merged(?:_|$)|/Contact/(?:Root|Tip)$|[ _]-[ _]Rcv\d*$"
    r"|^(?:AutoContact|BlinkTriggerSynced|BlinkCounter|Compressor[ _](?:Code|Value))[ _]?\d*$")

_POSITIONS = re.compile(
    r"^GPS\w*/|_Sender(?:LocalPosition|LossyScale|Velocity)(?:[XYZ]|Magnitude)$"
    r"|_SenderType$|_PointSeparation$|_CollisionTag_")

_STATS = re.compile(
    r"^(?:HW|local)_(?:[CG]PU(?:_Temp|FrameTime)?|FPS|V?RAM_(?:Used|Total)|TimeH|TimeM"
    r"|DayOfWeek|Headset|(?:Left|Right)Controller|Tracker\d+|Notifications|HeadNotif"
    r"|NotifAlert|MicTalk|HeadDrift[XY])$"
    r"|^(?:hmdBattery|LowestBattery)(?:Sync)?$"
    r"|^(?:ones|tens|hundreds)HR$|^isHR(?:Connected|Active|Beat)$|^(?:Full)?HRPercent$|^HR$")


@dataclass(frozen=True)
class Group:
    """One chip. A name is in it when the name (or, with `under_vf`, the
    name past VRCFury's tag) is one of `exact`, starts with one of
    `prefixes`, ends with one of `suffixes`, contains one of `contains`, is
    a name in `bits` -- as it is or with a binary-bit suffix -- or matches
    `pattern`. `vf_prefixes` / `vf_suffixes` / `vf_pattern` match only past a
    tag."""
    key: str
    label: str
    tip: str
    hidden_by_default: bool = True
    exact: FrozenSet[str] = frozenset()
    prefixes: Tuple[str, ...] = ()
    suffixes: Tuple[str, ...] = ()
    contains: Tuple[str, ...] = ()
    bits: FrozenSet[str] = frozenset()
    pattern: Optional[re.Pattern] = None
    under_vf: bool = False
    vf_prefixes: Tuple[str, ...] = ()
    vf_suffixes: Tuple[str, ...] = ()
    vf_pattern: Optional[re.Pattern] = None

    def _plain(self, name: str) -> bool:
        if name in self.exact or name in self.bits:
            return True
        if self.prefixes and name.startswith(self.prefixes):
            return True
        if self.suffixes and name.endswith(self.suffixes):
            return True
        if any(c in name for c in self.contains):
            return True
        if self.pattern is not None and self.pattern.search(name):
            return True
        if self.bits:
            for s in _BIT_SUFFIXES:
                if name.endswith(s) and name[:-len(s)] in self.bits:
                    return True
        return False

    def matches(self, name: str) -> bool:
        if self._plain(name):
            return True
        tag = vrcfury_tag(name)
        if not tag:
            return False
        rest = name[len(tag):]
        if self.vf_prefixes and rest.startswith(self.vf_prefixes):
            return True
        if self.vf_suffixes and rest.endswith(self.vf_suffixes):
            return True
        if self.vf_pattern is not None and self.vf_pattern.search(rest):
            return True
        return self.under_vf and self._plain(rest)


# In the order the chips show.
GROUPS: Tuple[Group, ...] = (
    Group(VRCHAT, "VRChat's own",
          "Parameters VRChat drives itself: gestures, voice, how fast you move, "
          "AFK, scale and the like.",
          exact=BUILTINS),
    Group(GOGO, "GoGo Loco",
          "GoGo Loco's locomotion parameters (Go/...): poses, flying, height.",
          prefixes=("Go/",), under_vf=True),
    Group(FACE, "Face tracking",
          "Face tracking: VRCFaceTracking's parameters (FT/v2/..., v2/..., their "
          "binary bits, the v1 names, ...TrackingActive), OSCmooth's (OSCm/...) and "
          "a headset's own eye tracking (NativeFT/...).",
          prefixes=("v2/", "OSCm/", "OSCm_", "NativeFT/"), contains=("/v2/",),
          suffixes=("TrackingActive",), exact=_FT_TOGGLES, bits=_VRCFT_V1,
          under_vf=True),
    Group(VRCFURY, "VRCFury internals",
          "What VRCFury builds for itself: its Parameter Compressor's sync "
          "parameters and .../Latched copies, merged SPS contacts, the tracking "
          "resolver's TC_..., world-scale detection, version stamps and debug "
          "parameters.",
          prefixes=("VF ",), suffixes=("/Latched",), pattern=_VF_STAMP,
          vf_prefixes=("TC_", "SyncPointer", "SyncIndex", "SyncData", "WSD - ",
                       "WSD_-_", "SecurityInput", "SecurityDigit"),
          vf_suffixes=("/LastSynced", "/Current"), vf_pattern=_VF_HELPERS),
    Group(POSITIONS, "Positions (GPS)",
          "Where something is, not a switch: GPS and PetPlay's origin (GPS.../..., "
          "PetPlay/Origin/...) and what VRChat's contacts measure "
          "(..._SenderLocalPositionX, ..._PointSeparation).",
          prefixes=("PetPlay/Origin/",), pattern=_POSITIONS, under_vf=True),
    Group(PHYSICS, "Physics assets",
          "Physics assets' own parameters: Marshmallow PB (MPB_...).",
          prefixes=("MPB_",), under_vf=True),
    Group(PHYSBONES, "PhysBone states",
          "Every PhysBone's state: ..._IsGrabbed, _IsPosed, _Angle, _Stretch, _Squish.",
          suffixes=("_IsGrabbed", "_IsPosed", "_Angle", "_Stretch", "_Squish"),
          under_vf=True),
    Group(SHOCKOSC, "ShockOSC",
          "ShockOSC's parameters (ShockOsc/...): the contacts, PhysBones and "
          "feedback an avatar set up for OpenShock's VRChat app uses.",
          prefixes=("ShockOsc/",)),
    Group(OGP, "OGP's own",
          "The parameters OscGoesPurrr sends your avatar itself (OGP/...).",
          prefixes=("OGP/",)),
    Group(SPS, "Haptics",
          "Contact values for haptics apps: SPS and TPS (OGB/..., VFH/..., "
          "TPS_Internal/...) and bHaptics (bOSC_...). Not the SPS socket toggles: "
          "those stay listed.",
          prefixes=("OGB/", "VFH/", "TPS_Internal/", "bOSC_", "bHapticsOSC_"),
          exact=frozenset({"OGB_ENABLED"}), under_vf=True),
    Group(STATS, "PC and headset stats",
          "Numbers another program writes: PC load, clock, batteries, heart rate "
          "(HW_CPU, hmdBattery, HRPercent, ...).",
          pattern=_STATS, under_vf=True),
)

GROUP_KEYS: Tuple[str, ...] = tuple(g.key for g in GROUPS)
BY_KEY: Dict[str, Group] = {g.key: g for g in GROUPS}

# Which group claims a name first: the specific ones before the broad ones
# (VRCFury's internals before the groups that look past its tag, ShockOSC
# before PhysBone states, PhysBone states before physics assets).
MATCH_ORDER: Tuple[str, ...] = (VRCHAT, OGP, VRCFURY, SPS, SHOCKOSC, GOGO, FACE,
                                POSITIONS, PHYSBONES, PHYSICS, STATS)
_ORDERED = tuple(BY_KEY[k] for k in MATCH_ORDER)
assert set(MATCH_ORDER) == set(GROUP_KEYS)

# Hidden, but with switches of their own in VRChat's menu: when Find sees one
# of these flipped it says which filter hides it.
HAS_MENU: FrozenSet[str] = frozenset({GOGO, FACE})


@lru_cache(maxsize=16384)
def group_of(name: str) -> Optional[str]:
    """The key of the group a parameter belongs to, or None. Cached: the
    list asks again for every name on each refresh."""
    for g in _ORDERED:
        if g.matches(name):
            return g.key
    return None


def default_hidden() -> FrozenSet[str]:
    return frozenset(g.key for g in GROUPS if g.hidden_by_default)


def hidden_from_setting(saved: object) -> FrozenSet[str]:
    """The groups hidden, from the app setting (``{key: hidden}``; anything
    else, or a group it doesn't name, falls back to the defaults)."""
    saved = saved if isinstance(saved, Mapping) else {}
    out = set()
    for g in GROUPS:
        v = saved.get(g.key)
        if (bool(v) if isinstance(v, bool) else g.hidden_by_default):
            out.add(g.key)
    return frozenset(out)


def setting_from_hidden(hidden: Iterable[str]) -> Dict[str, bool]:
    """What the app setting stores for a set of hidden groups: every group,
    so a later change of default never flips a chip someone set."""
    hidden = set(hidden)
    return {g.key: g.key in hidden for g in GROUPS}


# -- "Show only" ---------------------------------------------------------------

ONLY_SPS = "only_sps"
ONLY_VRCFURY = "only_vrcfury"
# In the order the chips show: (key, label, tip).
KINDS: Tuple[Tuple[str, str, str], ...] = (
    (ONLY_SPS, "SPS",
     "List only SPS toggles, going by their names: VF_<code>_Socket, Sps..., "
     "SPS in the menu path, or the name of a socket on this avatar."),
    (ONLY_VRCFURY, "VRCFury toggles",
     "List only what VRCFury named (VF<number>_... and VF_<code>_...)."),
)
KIND_LABELS: Dict[str, str] = {key: label for key, label, _tip in KINDS}

_HAPTICS_ID = re.compile(r"^OGB/(?:Orf|Socket)/([^/]+)/")
_SPS_REST = re.compile(r"^(?:Socket[ _]?\d*$|Sps[A-Z])")
_SPS_WORD = re.compile(r"(?:^|/)SPS(?:[/_ ]|$)")


def socket_names(names: Iterable[str]) -> FrozenSet[str]:
    """The SPS sockets an avatar has, by what they are called in its haptics
    contacts (OGB/Orf/<socket>/...). Before VRCFury 1.1490 the toggle carried
    the same name (VF39_Blowjob)."""
    return frozenset(m.group(1) for m in map(_HAPTICS_ID.match, names) if m)


def is_sps_toggle(name: str, sockets: FrozenSet[str] = frozenset()) -> bool:
    """Whether a parameter switches something of SPS, going by its name.
    `sockets`: the avatar's socket_names()."""
    if group_of(name) is not None:
        return False
    tag = vrcfury_tag(name)
    rest = name[len(tag):]
    if tag and _SPS_REST.match(rest):
        return True
    return rest in sockets or _SPS_WORD.search(rest) is not None


class ParamFilter:
    """What the Filter button is set to: the switch over everything, the
    hidden groups (both remembered in the settings) and "Show only" (not
    remembered: a list narrowed last week would look broken today)."""

    def __init__(self, settings: Optional[Mapping[str, Any]] = None) -> None:
        settings = settings or {}
        self.on: bool = settings.get(SETTING_ON) is not False
        self.hidden = set(hidden_from_setting(settings.get(SETTING_KEY)))
        self.only: Optional[str] = None
        self.keep: FrozenSet[str] = frozenset()     # never hidden: on the board
        self.sockets: FrozenSet[str] = frozenset()  # see is_sps_toggle

    def is_kind(self, name: str, kind: str) -> bool:
        if kind == ONLY_SPS:
            return is_sps_toggle(name, self.sockets)
        return bool(vrcfury_tag(name)) and group_of(name) is None

    def left_out(self, name: str) -> Optional[str]:
        """What keeps `name` off the list: a hidden group's key, the "Show
        only" it isn't part of, or None (it's listed)."""
        if not self.on:
            return None
        if self.only is not None:
            return None if self.is_kind(name, self.only) else self.only
        group = group_of(name)
        return group if group in self.hidden and name not in self.keep else None

    def split(self, cands: list) -> Tuple[list, str]:
        """Find's candidates for the list, and a line about the ones the
        filter keeps out of it ("" = none). A GoGo Loco or face tracking
        switch that was clearly flipped is named: it's in VRChat's menu, so it
        may be the one the person is after."""
        listed, left = [], []
        for c in cands:
            (listed if self.left_out(c["name"]) is None else left).append(c)
        if not left:
            return listed, ""
        newest = max((c["last"] for c in listed if c["tier"] == CLICK), default=0.0)
        flipped = [c for c in left if c["tier"] == CLICK and c["changes"] >= 2
                   and c["last"] > newest and group_of(c["name"]) in HAS_MENU]
        if flipped and self.only is None:
            c = max(flipped, key=lambda c: c["last"])
            return listed, (f"{c['name']} changed too, but the "
                            f"“{BY_KEY[group_of(c['name'])].label}” filter hides it.")
        return listed, (f"{len(left)} more changed that the filter hides.")
