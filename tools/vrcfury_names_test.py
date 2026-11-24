"""Hermetic test of following VRCFury renaming — no OSC, no network.

VRCFury tags its parameters: VF<number>_Name up to 1.14xx, VF_<8-char
hash>_Name since 1.1490 (plus VF_<build>_VF_<obj>_Name/Latched helpers).
Either tag can change between avatar builds. Controls follow the renamed
parameter in the background: tagged to tagged only, and never by guessing
between copies that can't be told apart. A control that can't follow is
logged once, not on every 10 s poll. Safe to run while VRChat is open.
Exits 0 on success.
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-vrcfury-")

from vrc_parameter_relay.core import (  # noqa: E402
    AppCore, follow_vrcfury_rename, strip_vrcfury, vrcfury_tag,
)
from vrc_parameter_relay.store import Store  # noqa: E402

AVATAR = "avtr_deadbeef-0000-4000-8000-c0ffee000002"
AVATAR2 = "avtr_deadbeef-0000-4000-8000-c0ffee000003"
BUILTINS = [("GestureLeft", "Int", 0), ("VelocityX", "Float", 0.0)]
CANT_FOLLOW = "no clear new VRCFury name"


class LogLines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())

    def count(self, *parts: str) -> int:
        return sum(all(p in ln for p in parts) for ln in self.lines)


class StubLink:
    def __init__(self) -> None:
        self.on_param = self.on_avatar = self.on_full_sync = self.on_status = None

    def send_param(self, name, ptype, value) -> bool:
        return True


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f" ({detail})" if detail else ""))
        sys.exit(1)
    print(f"OK   {desc}")


def sync(core: AppCore, params: list, avatar: str = AVATAR) -> None:
    """What VRChat's OSCQuery tree reports for the worn avatar."""
    core._on_full_sync(avatar, BUILTINS + params)


def controls(core: AppCore) -> dict:
    return {c["id"]: c for c in core.board["controls"]}


def main() -> None:
    # -- the name rules ---------------------------------------------------------
    check("tag found", vrcfury_tag("VF12_Hoodie") == "VF12_"
          and vrcfury_tag("VF3_VF12_Hoodie") == "VF3_VF12_")
    check("tag stripped", strip_vrcfury("VF12_Hoodie") == "Hoodie"
          and strip_vrcfury("VF7_Toggles/Hat") == "Toggles/Hat")
    check("untagged and look-alikes have no tag",
          not any(vrcfury_tag(n) for n in ("Hoodie", "VFX_Glow", "MyVF12_Thing",
                                           "VFH/Zone/Head", "VF12_")))
    # VRCFury 1.1490+: VF_ + 8 base-62 characters
    check("hash tag found", vrcfury_tag("VF_x7Kq2LmA_Hoodie") == "VF_x7Kq2LmA_")
    check("nested hash tags found (the compressor's /Latched copies)",
          vrcfury_tag("VF_eRt5Yu1P_VF_x7Kq2LmA_Dress/Active/Latched")
          == "VF_eRt5Yu1P_VF_x7Kq2LmA_"
          and vrcfury_tag("VF3_VF_x7Kq2LmA_Hat") == "VF3_VF_x7Kq2LmA_")
    check("hash tag stripped", strip_vrcfury("VF_x7Kq2LmA_Clothing/Top") == "Clothing/Top"
          and strip_vrcfury("VF_eRt5Yu1P_VF_x7Kq2LmA_Dress/Active/Latched")
          == "Dress/Active/Latched")
    check("version stamps and look-alikes have no hash tag",
          not any(vrcfury_tag(n) for n in ("VF_1.1508.0", "VF_2022.3.22f1", "VF_3.10.6",
                                           "VF_EN", "VF_x7Kq2LmA_", "VF_Short_Hat",
                                           "VF_x7Kq2LmA9_Hat", "VF__x7Kq2LmA_Hat",
                                           "VF_x7Kq-LmA_Hat")))

    # -- following, as a pure function ----------------------------------------------
    check("one candidate is taken",
          follow_vrcfury_rename("VF12_Hoodie", ["Tail", "VF37_Hoodie"]) == "VF37_Hoodie")
    check("tagged follows tagged past a plain twin",
          follow_vrcfury_rename("VF39_AudioLinkOff", ["AudioLinkOff", "VF41_AudioLinkOff"])
          == "VF41_AudioLinkOff")
    check("tagged never lands on the plain name",
          follow_vrcfury_rename("VF39_AudioLinkOff", ["AudioLinkOff"]) is None)
    check("plain names never move",
          follow_vrcfury_rename("Hoodie", ["VF3_Hoodie"]) is None)
    before = ["VF220_Brush", "VF220_BrushColor", "VF220_BrushSize",
              "VF39_Brush", "VF39_Tail", "VF39_Ears", "VF39_Wings"]
    after = ["VF225_Brush", "VF225_BrushColor", "VF225_BrushSize",
             "VF40_Brush", "VF40_Tail", "VF40_Ears", "VF40_Wings"]
    check("multiples told apart by their group (VF220 -> VF225)",
          follow_vrcfury_rename("VF220_Brush", after, before) == "VF225_Brush")
    check("multiples told apart by their group (VF39 -> VF40)",
          follow_vrcfury_rename("VF39_Brush", after, before) == "VF40_Brush")
    check("multiples without the old list: not assigned",
          follow_vrcfury_rename("VF220_Brush", after) is None)
    copies_before = ["VF156_Clap", "VF156_In", "VF158_Clap", "VF158_In"]
    copies_after = ["VF256_Clap", "VF256_In", "VF258_Clap", "VF258_In"]
    check("identical copies: not assigned",
          follow_vrcfury_rename("VF156_Clap", copies_after, copies_before) is None)

    # -- the switch to VRCFury 1.1490+ names, and hash names changing ----------
    check("number -> hash, past the /Latched helper copy",
          follow_vrcfury_rename("VF144_Drip", ["VF_Qb3Nf8Tz_Drip",
                                               "VF_eRt5Yu1P_VF_Qb3Nf8Tz_Drip/Latched"])
          == "VF_Qb3Nf8Tz_Drip")
    check("hash -> hash (object renamed or moved in Unity)",
          follow_vrcfury_rename("VF_x7Kq2LmA_Hoodie", ["VF_Zz9Yy8Xx_Hoodie"])
          == "VF_Zz9Yy8Xx_Hoodie")
    check("hash never lands on the plain name",
          follow_vrcfury_rename("VF_x7Kq2LmA_Hoodie", ["Hoodie"]) is None)
    check("old socket toggles: the new ones are all just 'Socket' - not assigned",
          follow_vrcfury_rename("VF47_Socket_Hips", ["VF_Sk1aaaaa_Socket",
                                                     "VF_Sk2aaaaa_Socket"]) is None)
    check("hash socket copies: not assigned",
          follow_vrcfury_rename("VF_Sk1aaaaa_Socket",
                                ["VF_Sk3aaaaa_Socket", "VF_Sk4aaaaa_Socket"],
                                ["VF_Sk1aaaaa_Socket", "VF_Sk2aaaaa_Socket"]) is None)
    check("number -> hash multiples told apart by their group",
          follow_vrcfury_rename("VF220_Brush",
                                ["VF_Aaaaaaa2_Brush", "VF_Aaaaaaa2_BrushColor",
                                 "VF_Bbbbbbb2_Brush", "VF_Bbbbbbb2_Tail"],
                                ["VF220_Brush", "VF220_BrushColor",
                                 "VF39_Brush", "VF39_Tail"]) == "VF_Aaaaaaa2_Brush")
    check("hash -> hash multiples told apart by their group",
          follow_vrcfury_rename("VF_Bbbbbbb1_Brush",
                                ["VF_Aaaaaaa2_Brush", "VF_Aaaaaaa2_BrushColor",
                                 "VF_Bbbbbbb2_Brush", "VF_Bbbbbbb2_Tail"],
                                ["VF_Aaaaaaa1_Brush", "VF_Aaaaaaa1_BrushColor",
                                 "VF_Bbbbbbb1_Brush", "VF_Bbbbbbb1_Tail"])
          == "VF_Bbbbbbb2_Brush")

    # -- controls follow an avatar update -----------------------------------------
    store = Store()
    core = AppCore(store, StubLink())
    core._on_avatar_change(AVATAR)
    sync(core, [("VF12_Hoodie", "Bool", False), ("VF20_Outfit", "Int", 0),
                ("Tail", "Bool", False), ("VF30_Hat", "Bool", False),
                ("AudioLinkOff", "Bool", False), ("VF39_AudioLinkOff", "Bool", False),
                ("VF220_Brush", "Bool", False), ("VF220_BrushColor", "Float", 0.0),
                ("VF39_Brush", "Bool", False),
                ("VF156_Clap", "Bool", False), ("VF158_Clap", "Bool", False)])

    hoodie = core.add_control("VF12_Hoodie", "toggle")
    check("new control keeps the full name as label", hoodie["label"] == "VF12_Hoodie")
    out1 = core.add_control("VF20_Outfit", "toggle")
    out2 = core.add_control("VF20_Outfit", "toggle")
    named = core.add_control("VF30_Hat", "toggle", label="My hat")
    tail = core.add_control("Tail", "toggle")
    plain_al = core.add_control("AudioLinkOff", "toggle")
    tagged_al = core.add_control("VF39_AudioLinkOff", "toggle")
    brush = core.add_control("VF220_Brush", "toggle")
    clap = core.add_control("VF156_Clap", "toggle")

    # re-upload: same avatar ID, VRCFury handed out new numbers
    sync(core, [("VF37_Hoodie", "Bool", True), ("VF4_Outfit", "Int", 2),
                ("Tail", "Bool", False), ("VF31_Hat", "Bool", False),
                ("AudioLinkOff", "Bool", False), ("VF41_AudioLinkOff", "Bool", True),
                ("VF225_Brush", "Bool", False), ("VF225_BrushColor", "Float", 0.0),
                ("VF41_Brush", "Bool", False),
                ("VF256_Clap", "Bool", False), ("VF258_Clap", "Bool", False)])
    c = controls(core)
    check("toggle followed VF12 -> VF37", c[hoodie["id"]]["param"] == "VF37_Hoodie")
    check("its default label shows the new number", c[hoodie["id"]]["label"] == "VF37_Hoodie")
    check("both Int toggles followed together",
          c[out1["id"]]["param"] == c[out2["id"]]["param"] == "VF4_Outfit")
    check("Int toggle values kept", (c[out1["id"]]["on"], c[out2["id"]]["on"]) == (1, 2))
    check("custom label kept", c[named["id"]]["label"] == "My hat"
          and c[named["id"]]["param"] == "VF31_Hat")
    check("plain control untouched", c[tail["id"]]["param"] == "Tail")
    check("plain AudioLinkOff stays plain", c[plain_al["id"]]["param"] == "AudioLinkOff")
    check("VF39_AudioLinkOff followed to VF41, not to the plain one",
          c[tagged_al["id"]]["param"] == "VF41_AudioLinkOff")
    check("Brush followed its group VF220 -> VF225", c[brush["id"]]["param"] == "VF225_Brush")
    check("Clap copies: left as is", c[clap["id"]]["param"] == "VF156_Clap")
    check("old names are gone from the list",
          "VF12_Hoodie" not in core.params and "VF37_Hoodie" in core.params)
    check("the parameter list keeps the real names",
          "VF41_AudioLinkOff" in core.params and "AudioLinkOff" in core.params)
    check("the move is saved",
          any(x["param"] == "VF37_Hoodie"
              for x in store.load_profile(AVATAR)["presets"][0]["controls"]))
    check("values reach the board under the new name",
          core.board_values().get("VF37_Hoodie") is True)

    core._on_full_sync(AVATAR, [])   # VRChat mid-load
    check("empty tree drops nothing", "VF37_Hoodie" in core.params)

    # -- after a restart: the saved list is what the old numbers meant --------------
    core2 = AppCore(Store(), StubLink())
    core2._on_avatar_change(AVATAR)
    sync(core2, [("VF37_Hoodie", "Bool", True), ("VF4_Outfit", "Int", 2),
                 ("Tail", "Bool", False), ("VF31_Hat", "Bool", False),
                 ("AudioLinkOff", "Bool", False), ("VF41_AudioLinkOff", "Bool", True),
                 ("VF300_Brush", "Bool", False), ("VF300_BrushColor", "Float", 0.0),
                 ("VF42_Brush", "Bool", False)])
    check("multiples told apart from the saved list after a restart",
          controls(core2)[brush["id"]]["param"] == "VF300_Brush")

    # -- an avatar re-uploaded with VRCFury 1.1490+ (VF12_ -> VF_<hash>_) ---------
    lines = LogLines()
    logging.getLogger("vrc_parameter_relay.core").addHandler(lines)
    logging.getLogger("vrc_parameter_relay.core").setLevel(logging.INFO)
    events: list[dict] = []
    core3 = AppCore(Store(), StubLink())
    core3.add_listener(events.append)
    core3._on_avatar_change(AVATAR2)
    old_list = [("VF158_Clothing/Top", "Bool", False),
                ("VF165_Dress/Skirt_Off", "Bool", False),
                ("VF166_Dress/Arms_Off", "Bool", False),
                ("VF47_Socket_Hips", "Bool", False), ("VF47_Socket_Feet", "Bool", False),
                ("VF12_Hoodie", "Bool", False), ("Tail", "Bool", False)]
    sync(core3, old_list, AVATAR2)
    top = core3.add_control("VF158_Clothing/Top", "toggle")
    skirt = core3.add_control("VF165_Dress/Skirt_Off", "toggle", label="Skirt off")
    arms = core3.add_control("VF166_Dress/Arms_Off", "toggle")
    hips = core3.add_control("VF47_Socket_Hips", "toggle")
    feet = core3.add_control("VF47_Socket_Feet", "toggle")
    hoodie3 = core3.add_control("VF12_Hoodie", "toggle")

    new_list = [("VF_1.1508.0", "Bool", False),               # VRCFury's version stamp
                ("VF_Av0Wide0_SyncDataNum0", "Int", 0),       # avatar-wide helper
                ("VF_Top0Hash_Clothing/Top", "Bool", False),
                ("VF_Dress0Hh_Dress/Skirt_Off", "Bool", False),
                ("VF_Dress0Hh_Dress/Arms_Off", "Bool", False),
                ("VF_Sock1Hsh_Socket", "Bool", False), ("VF_Sock2Hsh_Socket", "Bool", False),
                ("VF_Hood0Hsh_Hoodie", "Bool", False), ("Tail", "Bool", False),
                ("VF_Build0Hh_VF_Top0Hash_Clothing/Top/Latched", "Bool", False),
                ("VF_Build0Hh_VF_Dress0Hh_Dress/Skirt_Off/Latched", "Bool", False)]
    events.clear()
    sync(core3, new_list, AVATAR2)
    c = controls(core3)
    check("1.1490 switch-over: Clothing/Top followed (not to its /Latched copy)",
          c[top["id"]]["param"] == "VF_Top0Hash_Clothing/Top")
    check("its default label shows the new name",
          c[top["id"]]["label"] == "VF_Top0Hash_Clothing/Top")
    check("a whole component followed, custom label kept",
          c[skirt["id"]]["param"] == "VF_Dress0Hh_Dress/Skirt_Off"
          and c[skirt["id"]]["label"] == "Skirt off"
          and c[arms["id"]]["param"] == "VF_Dress0Hh_Dress/Arms_Off")
    check("Hoodie followed", c[hoodie3["id"]]["param"] == "VF_Hood0Hsh_Hoodie")
    check("old socket toggles stay put (grey) - every new one is just 'Socket'",
          c[hips["id"]]["param"] == "VF47_Socket_Hips"
          and c[feet["id"]]["param"] == "VF47_Socket_Feet"
          and core3.missing_params() == {"VF47_Socket_Hips", "VF47_Socket_Feet"})
    followed = [e for e in events if e["t"] == "vrcfury_followed"]
    check("the window hears how many followed",
          len(followed) == 1 and followed[0]["controls"] == 4, str(followed))
    check("each control that can't follow is logged once",
          lines.count("VF47_Socket_Hips", CANT_FOLLOW) == 1
          and lines.count("VF47_Socket_Feet", CANT_FOLLOW) == 1, str(lines.lines))

    for _ in range(5):  # the 10 s fallback poll, nothing changed
        sync(core3, new_list, AVATAR2)
    check("the 10 s poll doesn't log them again",
          lines.count(CANT_FOLLOW) == 2, f"{lines.count(CANT_FOLLOW)} lines")

    newer_list = new_list + [("VF_Hat0Hash_Hat", "Bool", False)]
    sync(core3, newer_list, AVATAR2)
    sync(core3, newer_list, AVATAR2)
    check("a changed list logs them once more",
          lines.count(CANT_FOLLOW) == 4, f"{lines.count(CANT_FOLLOW)} lines")

    # next upload: the dress object was renamed in Unity, so its hash changed
    renamed = [p if "Dress0Hh" not in p[0] else (p[0].replace("Dress0Hh", "Dress1Hh"), *p[1:])
               for p in newer_list]
    sync(core3, renamed, AVATAR2)
    c = controls(core3)
    check("hash -> hash on the next upload",
          c[skirt["id"]]["param"] == "VF_Dress1Hh_Dress/Skirt_Off"
          and c[arms["id"]]["param"] == "VF_Dress1Hh_Dress/Arms_Off")
    check("unchanged hashes stay", c[top["id"]]["param"] == "VF_Top0Hash_Clothing/Top")

    print("\nall VRCFury follow checks passed")


if __name__ == "__main__":
    main()
