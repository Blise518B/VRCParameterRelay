"""Well-known avatar parameters, in named groups: the parameter panel's
"Hide:" chips, and the names Find never offers.

Ported from OscGoesPurrr's param_filters.py (same groups, names and tips,
so both apps sort an avatar the same way), with two changes for the relay:

  * VRCFury's newer tag. Since VRCFury 1.1490 a parameter is VF_<hash>_<name>
    as well as the older VF<n>_<name> (vrcfury_names.py); groups that look
    past the tag know both, and VRCFury's own internals include the new
    compressor's .../Latched copies and its version stamps (VF_1.1508.0).
  * No "VRCFury toggles" group. OGP lets you hide every VF<n>_ name; on a
    remote control board those are what you are here for.

The groups:

  * VRChat's own -- its documented built-in parameters.
  * GoGo Loco -- everything under ``Go/``.
  * Face tracking -- VRCFaceTracking matches a parameter by its name after
    any prefix ending in ``/v2/`` (``FT/v2/JawOpen``, the older bare
    ``v2/JawOpen``, a prefab's own ``EchoFT/v2/JawOpen``), sends a float
    also as binary bits (``Name1`` ``Name2`` ``Name4`` ... ``NameNegative``),
    and still answers its v1 (SRanipal) names unprefixed; its status Bools
    end in ``TrackingActive``. OSCmooth generates everything under ``OSCm/``.
    Jerry's VRCFT templates add a few toggles of their own.
  * VRCFury internals -- the debug Bools ``VF <part>`` and version stamps
    ``VF_<version>``, the Parameter Compressor's ``SyncPointer`` /
    ``SyncIndex<n>`` / ``SyncDataNum<n>`` / ``SyncDataBool<n>`` and
    ``<param>/LastSynced`` / ``<param>/Current`` / ``<param>/Latched``, the
    tracking conflict resolver's ``TC_...``, the world-scale detector's
    ``WSD - <name> - Rcv`` and the security lock's ``SecurityInput``.
  * Physics assets -- Marshmallow PB (``MPB_``).
  * PhysBone states -- VRChat's PhysBone suffixes.
  * ShockOSC -- everything under ``ShockOsc/`` (OpenShock's VRChat app).
  * OGP's own -- what OscGoesPurrr sends (``OGP/``).
  * SPS haptics -- ``OGB/``, ``VFH/``, ``TPS_Internal/``: contact values for
    haptics apps. Not the SPS socket toggles, which are VRCFury's
    (``VF_<hash>_Socket``) and stay listed.

A parameter belongs to one group at most -- the first in MATCH_ORDER that
claims it -- so the chips' counts add up and a PhysBone state on a physics
asset (``MPB_L_IsGrabbed``) is a PhysBone state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, FrozenSet, Iterable, Mapping, Optional, Tuple

from .vrcfury_names import vrcfury_tag

# The app setting that remembers the chips: {group key: hidden}. A group it
# doesn't name takes its default.
SETTING_KEY = "param_hidden_groups"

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


@dataclass(frozen=True)
class Group:
    """One chip. A name is in it when the name (or, with `under_vf`, the
    name past VRCFury's tag) is one of `exact`, starts with one of
    `prefixes`, ends with one of `suffixes`, contains one of `contains`, is
    a name in `bits` -- as it is or with a binary-bit suffix -- or matches
    `pattern`. `vf_prefixes` / `vf_suffixes` match only past a tag."""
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
        return self.under_vf and self._plain(rest)


# In the order the chips show.
GROUPS: Tuple[Group, ...] = (
    Group(VRCHAT, "VRChat's own",
          "Parameters VRChat drives itself: gestures, voice, movement, AFK, scale "
          "and the like.",
          exact=BUILTINS),
    Group(GOGO, "GoGo Loco",
          "GoGo Loco's locomotion parameters (Go/...): poses, flying, height.",
          prefixes=("Go/",), under_vf=True),
    Group(FACE, "Face tracking",
          "Face tracking: VRCFaceTracking's parameters (FT/v2/..., v2/..., their "
          "binary bits, the v1 names, ...TrackingActive) and OSCmooth's (OSCm/...).",
          prefixes=("v2/", "OSCm/", "OSCm_"), contains=("/v2/",),
          suffixes=("TrackingActive",), exact=_FT_TOGGLES, bits=_VRCFT_V1,
          under_vf=True),
    Group(VRCFURY, "VRCFury internals",
          "What VRCFury builds for itself: its Parameter Compressor's sync "
          "parameters and .../Latched copies, the tracking resolver's TC_..., "
          "world-scale detection, its version stamps and debug parameters.",
          prefixes=("VF ",), suffixes=("/Latched",), pattern=_VF_STAMP,
          vf_prefixes=("TC_", "SyncPointer", "SyncIndex", "SyncData", "WSD - ",
                       "SecurityInput"),
          vf_suffixes=("/LastSynced", "/Current")),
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
    Group(SPS, "SPS haptics",
          "SPS and TPS contact values for haptics apps (OGB/..., VFH/..., "
          "TPS_Internal/...). Not the socket toggles: those stay listed.",
          prefixes=("OGB/", "VFH/", "TPS_Internal/"), exact=frozenset({"OGB_ENABLED"})),
)

GROUP_KEYS: Tuple[str, ...] = tuple(g.key for g in GROUPS)
BY_KEY: Dict[str, Group] = {g.key: g for g in GROUPS}

# Which group claims a name first: the specific ones before the broad ones
# (VRCFury's internals before the groups that look past its tag, ShockOSC
# before PhysBone states, PhysBone states before physics assets).
MATCH_ORDER: Tuple[str, ...] = (VRCHAT, OGP, SPS, SHOCKOSC, VRCFURY, GOGO, FACE,
                                PHYSBONES, PHYSICS)
_ORDERED = tuple(BY_KEY[k] for k in MATCH_ORDER)
assert set(MATCH_ORDER) == set(GROUP_KEYS)

# Never what someone flips in a menu: Find leaves these out by name. GoGo
# Loco and face tracking have menu toggles of their own, so they stay in.
NEVER_FLIPPED: FrozenSet[str] = frozenset({VRCHAT, VRCFURY, PHYSICS, PHYSBONES,
                                           SHOCKOSC, OGP, SPS})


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
