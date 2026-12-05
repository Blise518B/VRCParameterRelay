"""VRCFury's parameter naming, shared by the core (controls follow a renamed
parameter), the parameter filters and Find.

VRCFury puts a tag in front of the parameters it builds. Up to 1.14xx it
was "VF<number>_" (VF12_Hoodie), the number handed out per build. Since
1.1490 (Nov 2026) it is "VF_<8 letters/digits>_" (VF_x7Kq2LmA_Hoodie): a
hash of the avatar's ID and the object's place in the hierarchy, or a
random one per build for its internal helpers (VF_<build>_VF_<obj>_X/Latched).
Either way an avatar update can rename a parameter and every saved control
on it would go dead. The parameter list keeps showing the real names;
controls follow the new name in the background (core.follow_vrcfury_rename).

A creator who ticks "Use a global parameter" (VRCFury toggles, SPS sockets
since 1.1513, a Full Controller's Global Parameters) gets a plain name of
their own that never changes; controls follow that switch too
(core.follow_to_global).
"""
from __future__ import annotations

import re

_VRCFURY_TAG = re.compile(r"^(?:VF\d+_|VF_[0-9A-Za-z]{8}_)+")
_HASH_TAG = re.compile(r"(?:VF_[0-9A-Za-z]{8}_)+")


def vrcfury_tag(name: str) -> str:
    """VRCFury's VF<number>_ / VF_<hash>_ tag(s) at the start of a name
    ("" = none)."""
    match = _VRCFURY_TAG.match(name)
    return match.group(0) if match and match.end() < len(name) else ""


def strip_vrcfury(name: str) -> str:
    """The parameter name without VRCFury's tag(s)."""
    return name[len(vrcfury_tag(name)):]


def is_hash_name(name: str) -> bool:
    """A VRCFury 1.1490+ name (VF_<hash>_...). Its hash stands for one object
    of the avatar and stays the same from upload to upload; the old VF<n>_
    numbers were handed out afresh on every build."""
    tag = vrcfury_tag(name)
    return bool(tag) and _HASH_TAG.fullmatch(tag) is not None
