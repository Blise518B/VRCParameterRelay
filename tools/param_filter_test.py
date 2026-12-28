"""Hermetic test: the parameter panel's Filter button — known parameters
nobody puts on a board (param_filters.py, OGP's groups and a few more).

No mDNS, no OSC sockets — safe to run while VRChat is open. Exits 0 on success.
Optional: pass a folder to save a screenshot of the open chips.

Covers:
  * the groups on real names (OGP's list) and on VRCFury 1.1490+ names
    (VF_<hash>_ tags, .../Latched copies, version stamps); socket toggles
    and ordinary VRCFury toggles are in no group
  * the settings: defaults, overrides, round trip, the store's defaults
  * which toggles are SPS, going by their names
  * the dock: the known groups hidden by default, the line's count, a
    parameter on the board never hidden, a search still finding a hidden one
    (dimmed), the button opening the panel, the chips with their counts, a
    chip turned off and the switch over all of them (both remembered), Show
    only, the lit row, Find leaving out what the filter hides
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # readable screenshots
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-filters-")
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vrc_parameter_relay import param_filters as pf  # noqa: E402
from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.finder import LISTEN_SECONDS  # noqa: E402
from vrc_parameter_relay.store import DEFAULT_SETTINGS, Store  # noqa: E402
from vrc_parameter_relay.tunnel import Tunnel  # noqa: E402
from vrc_parameter_relay.ui.main_window import MainWindow  # noqa: E402
from vrc_parameter_relay.ui.theme import build_qss  # noqa: E402
from vrc_parameter_relay.webserver import GuestServer  # noqa: E402

AVATAR = "avtr_deadbeef-0000-4000-8000-c0ffee000009"

# OGP's real names (tests/test_param_filters.py there), plus VRCFury 1.1490+
REAL = {
    pf.VRCHAT: ["AFK", "Viseme", "Voice", "GestureLeft", "GestureRightWeight", "VelocityX",
                "AngularY", "Upright", "Grounded", "Seated", "TrackingType", "VRMode",
                "MuteSelf", "InStation", "Earmuffs", "IsOnFriendsList", "ScaleFactor",
                "EyeHeightAsMeters", "AvatarVersion", "IsLocal", "IsAnimatorEnabled"],
    pf.GOGO: ["Go/Locomotion", "Go/Stationary", "Go/Float", "Go/Height", "Go/PoseRadial",
              "Go/Jump&Fall", "Go/VRCEmote", "VF12_Go/Locomotion",
              "VF_x7Kq2LmA_Go/Locomotion"],
    pf.FACE: ["FT/v2/EyeLeftX", "FT/v2/JawOpen", "v2/EyeLidLeft", "FT/v2/EyeSquintLeft4",
              "v2/CheekPuffSuckLeftNegative", "EchoFT/v2/EyeLeftX", "OSCm/Binary/1",
              "EyeTrackingActive", "LipTrackingActive", "EyesY", "JawOpen",
              "MouthApeShape16", "TongueStepsNegative", "VisemesEnable",
              "FacialExpressionsDisabled", "VF12_EyeTrackingActive",
              "VF_Ab12Cd34_EyeTrackingActive", "NativeFT/Gaze/LeftYaw",
              "OSCm/Proxy/EchoFT/v2/EyeRightX"],
    pf.VRCFURY: ["VF 2022.3.22f1", "VF 1.1426.0", "VF73_TC_current_trackingEyes",
                 "VF56_SyncPointer", "VF57_SyncDataNum0", "VF57_SyncDataBool12",
                 "VF57_SyncIndex1", "VF56_Go/Float/LastSynced", "VF56_Go/VRCEmote/Current",
                 "VF31_WSD - Pussy - Rcv", "VF4_SecurityInput",
                 # VRCFury 1.1490+
                 "VF_UZpoSFLW_SyncIndex0", "VF_UZpoSFLW_SyncDataNum3",
                 "VF_UZpoSFLW_SyncDataBool12", "VF_R9nA5Coy_HW_Tracker4/Latched",
                 "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched", "FT/EyeSync/Latched",
                 "VF_1.1508.0", "VF_2022.3.22f1", "VF_316237948_One",
                 # VRChat turns spaces into underscores
                 "VF_Q1w2E3r4_WSD_-_Some_Socket_-_Rcv", "VF10_SFFix_BakedSpsSocket_-_Rcv3",
                 # merged SPS contacts, new and old, and the auto mode's distance
                 "VF_Q1w2E3r4_Mouth/Depth/Merged", "VF_Q1w2E3r4_SPS_/Merged_2",
                 "VF_Q1w2E3r4_Mouth/Depth/Merged_SenderLossyScaleX",
                 "VF_Q1w2E3r4_Mouth/Depth/Merged_CollisionTag_SPS/Plug/head",
                 "VF10_Mouth/Others/Contact/Root", "VF10_Mouth/Self/Contact/Tip",
                 "VF_Q1w2E3r4_AutoContact", "VF_Ab12Cd34_BlinkTriggerSynced",
                 "VF_Q1w2E3r4_Compressor_Code", "VF_Q1w2E3r4_Compressor_Value"],
    pf.POSITIONS: ["GPSAdvanced/Pos", "GPSAdvanced/PosFwd_SenderLocalPositionZ",
                   "GPSHead/Pos_SenderLocalPositionX", "GPS/X", "VF12_GPSHead/Pos",
                   "PetPlay/Origin/PosXNeg", "PetPlay/Origin/HeadFwd_SenderLocalPositionY",
                   "PetPlay/Origin/YawMag_Angle", "MyContact_SenderVelocityMagnitude",
                   "MyContact_SenderVelocityX", "MyContact_PointSeparation",
                   "MyContact_CollisionTag_Hand", "MyContact_SenderType"],
    pf.STATS: ["HW_CPU", "HW_GPU_Temp", "HW_GPUFrameTime", "HW_VRAM_Used", "HW_TimeM",
               "local_TimeH", "HW_Tracker4", "HW_LeftController", "hmdBattery",
               "LowestBatterySync", "HRPercent", "isHRBeat", "onesHR"],
    pf.PHYSICS: ["MPB_PB", "MPB_Clipping", "MPB_L_Squish1", "MPB_Breast_Contacts",
                 "VF57_MPB_Clipping"],
    pf.PHYSBONES: ["MPB_L_IsGrabbed", "MPB_R_Angle", "Cheek_L_Squish", "Cheek_R_IsPosed",
                   "BoopPop_Stretch", "VF5_Tail_IsGrabbed", "VF_Ab12Cd34_Tail_IsGrabbed",
                   "CPB_L_Collision_Squish"],
    pf.SHOCKOSC: ["ShockOsc/Collar", "ShockOsc/Tail_Stretch", "ShockOsc/_Any_Cooldown"],
    pf.OGP: ["OGP/ToyConnected", "OGP/Friend/Level"],
    pf.SPS: ["OGB/Orf/Pussy/PenOthersNewRoot", "OGB/Pen/Dick/TouchSelf", "OGB/Enabled",
             "OGB/Socket/Mouth/DepthRadius", "VFH/Beacon", "TPS_Internal/Pen/Dick/RootRoot",
             "OGB_ENABLED", "bOSC_v1_VestFront_12", "VF152_bOSC_v1_VestBack_0"],
    None: [
        # an avatar's own, VRCFury toggles old and new, SPS socket toggles
        "VRCEmote", "Hat", "WH_SFX_On", "Hoodie", "VF39_BrushToggle", "VF201_Hue",
        "VF_RSlgH4vP_BrushToggle", "VF_b2W3zw7F_Settings/UI/UI_Off",
        "VF_BFD87vsg_Socket", "VF_3eJr6QJV_Socket", "VF39_Blowjob",
        "VF_UZpoSFLW_SpsAutoMode",
        # menu settings next to the stats, positions and helpers
        "HW_HeadHUD", "HW_HeadLocalX", "HW_AlwaysVisible", "PetPlay/Leash",
        "Merged", "Outfit/Merged", "Compressor_Code", "MyContact",
        "VF_Ab12Cd34_Merge", "GPSToggle", "NativeFTOn", "HRing",
        # look-alikes that aren't
        "Goggles", "GoGo", "FT", "v2", "JawOpenness", "MyAngle", "Tail_Angled",
        "VF", "VFX_On", "VF_Toggle", "OGPlus", "OGBX/Thing", "MPB", "ShockOscX",
        "Latched", "SyncIndex0",
    ],
}

LIVE = [
    ("AFK", "Bool", False), ("GestureLeft", "Int", 0), ("VelocityX", "Float", 0.0),
    ("Go/Locomotion", "Bool", True), ("Go/Height", "Float", 0.5),
    ("v2/JawOpen", "Float", 0.0), ("EyeTrackingActive", "Bool", False),
    ("Tail_Angle", "Float", 0.0), ("Tail_IsGrabbed", "Bool", False),
    ("OGB/Socket/Mouth/DepthRadius", "Float", 0.1),
    ("GPSHead/Pos_SenderLocalPositionX", "Float", 0.1), ("HW_TimeM", "Int", 5),
    ("VF_UZpoSFLW_SyncIndex0", "Int", 0), ("VF_Q1w2E3r4_Hoodie/Latched", "Bool", False),
    ("VF_Ab12Cd34_Socket", "Bool", False), ("VF_Ef56Gh78_Hoodie", "Bool", False),
    ("Hat", "Bool", False), ("WH_SFX_On", "Bool", True),
]
PLAIN = ["Hat", "VF_Ab12Cd34_Socket", "VF_Ef56Gh78_Hoodie", "WH_SFX_On"]


class Clock:
    def __init__(self) -> None:
        self.t = 5000.0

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


def groups() -> None:
    for group, names in REAL.items():
        wrong = [(n, pf.group_of(n)) for n in names if pf.group_of(n) != group]
        check(f"{group or 'no group'}: {len(names)} names land where they belong",
              not wrong, str(wrong))
    check("every built-in is VRChat's own", all(pf.group_of(n) == pf.VRCHAT for n in pf.BUILTINS))
    check("no group hides VRCFury toggles wholesale (a board is made of them)",
          "vf_toggles" not in pf.GROUP_KEYS)
    labels = [g.label for g in pf.GROUPS]
    check("labels are unique and every tip is a sentence",
          len(set(labels)) == len(labels) and all(g.tip.rstrip().endswith(".") for g in pf.GROUPS))


def sps() -> None:
    names = ["OGB/Orf/Mouth/PenOthers", "OGB/Socket/Left_Hand/DepthRadius",
             "OGB/Pen/Toy/TouchSelf", "OGB/Enabled", "Hat"]
    sockets = pf.socket_names(names)
    check("the sockets of an avatar, from its haptics contacts",
          sockets == {"Mouth", "Left_Hand"}, str(sockets))
    for name in ("VF_Ab12Cd34_Socket", "VF_Ab12Cd34_Socket_2", "VF_Ab12Cd34_SpsAutoMode",
                 "VF_Ab12Cd34_SpsLegacy", "VF_Ab12Cd34_NSFW/SPS/Plugs/Toy", "Base/SPS/Ring",
                 "VF39_Mouth", "Left_Hand", "SPS_Select"):
        check(f"an SPS toggle: {name}", pf.is_sps_toggle(name, sockets))
    for name in ("VF_Ab12Cd34_Hoodie", "VF39_Hoodie", "Socket", "Hat", "Sparkles", "Mouth_Open",
                 "OGB/Orf/Mouth/PenOthers", "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched",
                 "VF_Q1w2E3r4_SPS_/Merged"):
        check(f"not one: {name}", not pf.is_sps_toggle(name, sockets))


def setting() -> None:
    check("every known group is hidden by default", pf.default_hidden() == frozenset(pf.GROUP_KEYS))
    for saved in (None, {}, [], "x", {"physbones": "yes"}):
        check(f"a missing or broken setting means the defaults ({saved!r})",
              pf.hidden_from_setting(saved) == pf.default_hidden())
    got = pf.hidden_from_setting({pf.GOGO: False})
    check("the setting overrides each group it names", got == pf.default_hidden() - {pf.GOGO})
    saved = pf.setting_from_hidden({pf.VRCHAT})
    check("the setting names every group and comes back",
          set(saved) == set(pf.GROUP_KEYS) and pf.hidden_from_setting(saved) == {pf.VRCHAT})
    check("the store knows the settings", DEFAULT_SETTINGS[pf.SETTING_KEY] == {}
          and DEFAULT_SETTINGS[pf.SETTING_ON] is True)
    check("the switch: on unless it was turned off",
          pf.ParamFilter().on and pf.ParamFilter({pf.SETTING_ON: None}).on
          and not pf.ParamFilter({pf.SETTING_ON: False}).on)


def visible(window: MainWindow) -> list[str]:
    rows = [window.tree.topLevelItem(i) for i in range(window.tree.topLevelItemCount())]
    return [r.text(0) for r in rows if not r.isHidden()]


def row(window: MainWindow, name: str):
    return window.param_items[name]


def dock(window: MainWindow, core: AppCore, store: Store, clock: Clock,
         shots: Path | None) -> None:
    check("only the avatar's own parameters and VRCFury toggles are listed",
          visible(window) == PLAIN, str(visible(window)))
    hidden = len(LIVE) - len(PLAIN)
    check("a line says how many are hidden, and the button is lit",
          window.filter_note.text() == f"Hiding {hidden} known parameters"
          and window.filter_btn.isChecked(), window.filter_note.text())
    check("the panel starts folded away", window.filter_panel.isHidden())

    core.add_control("Go/Locomotion", "toggle")
    pump(100)
    check("a parameter on the board is never hidden", "Go/Locomotion" in visible(window))
    check("…and no longer counted", window.filter_note.text()
          == f"Hiding {hidden - 1} known parameters", window.filter_note.text())

    window.search.setText("tail")
    pump(50)
    check("a filter search still finds hidden parameters",
          visible(window) == ["Tail_Angle", "Tail_IsGrabbed"], str(visible(window)))
    item = row(window, "Tail_Angle")
    check("…drawn dimmed, saying which filter left it out",
          item.foreground(0).color().name() == "#5f6f64"
          and "“PhysBone states” filter" in item.toolTip(0), item.toolTip(0))
    window.search.setText("")
    pump(50)
    check("clearing the search hides them again",
          visible(window) == sorted(PLAIN + ["Go/Locomotion"]), str(visible(window)))
    check("…and the row's colour is back to normal",
          row(window, "Hat").data(0, Qt.ForegroundRole) is None)

    window.filter_btn.click()
    pump(50)
    chips = {k: c for k, c in window.filter_chips.items() if not c.isHidden()}
    check("the button opens the panel and stays lit", not window.filter_panel.isHidden()
          and window.filter_btn.isChecked())
    check("one chip per group this avatar has, with its count",
          {k: c.text() for k, c in chips.items()} == {
              pf.VRCHAT: "VRChat's own · 3", pf.GOGO: "GoGo Loco · 2",
              pf.FACE: "Face tracking · 2", pf.VRCFURY: "VRCFury internals · 2",
              pf.PHYSBONES: "PhysBone states · 2", pf.SPS: "Haptics · 1",
              pf.POSITIONS: "Positions (GPS) · 1", pf.STATS: "PC and headset stats · 1"},
          str({k: c.text() for k, c in chips.items()}))
    check("all lit (hidden) by default", all(c.isChecked() for c in chips.values()))
    if shots:
        pump(800)  # let the board finish moving its boxes for the new card
        window.grab().save(str(shots / "filter_chips.png"))

    chips[pf.PHYSBONES].click()
    pump(50)
    check("turning a chip off lists its group",
          {"Tail_Angle", "Tail_IsGrabbed"} <= set(visible(window)))
    check("…and remembers it", store.settings[pf.SETTING_KEY][pf.PHYSBONES] is False
          and store.settings[pf.SETTING_KEY][pf.VRCHAT] is True)
    window.filter_switch.click()
    pump(50)
    check("the switch turns the whole filter off",
          len(visible(window)) == len(LIVE) and not window.filter_btn.isChecked()
          and window.filter_note.text() == "The filter is off: every parameter is listed.",
          window.filter_note.text())
    check("…keeping the choice below, greyed out",
          chips[pf.VRCHAT].isChecked() and not chips[pf.PHYSBONES].isChecked()
          and not any(c.isEnabled() for c in chips.values()))
    later = pf.ParamFilter(Store().settings)
    check("a later start remembers both", not later.on
          and later.hidden == set(pf.GROUP_KEYS) - {pf.PHYSBONES})
    window.filter_switch.click()
    chips[pf.PHYSBONES].click()
    pump(50)
    check("back on, everything is as it was",
          visible(window) == sorted(PLAIN + ["Go/Locomotion"]), str(visible(window)))

    # Show only
    only = window.only_chips
    check("Show only: SPS and VRCFury toggles, with their counts",
          [c.text() for c in only.values()] == ["SPS · 1", "VRCFury toggles · 2"],
          str([c.text() for c in only.values()]))
    check("an SPS toggle says so in the type column",
          row(window, "VF_Ab12Cd34_Socket").text(1) == "SPS"
          and row(window, "VF_Ef56Gh78_Hoodie").text(1) == "Bool")
    only[pf.ONLY_VRCFURY].click()
    pump(50)
    check("Show only VRCFury toggles", visible(window)
          == ["VF_Ab12Cd34_Socket", "VF_Ef56Gh78_Hoodie"], str(visible(window)))
    only[pf.ONLY_SPS].click()
    pump(50)
    check("the other one takes over", visible(window) == ["VF_Ab12Cd34_Socket"]
          and not only[pf.ONLY_VRCFURY].isChecked(), str(visible(window)))
    check("the button and the line say so", window.filter_btn.text() == "Filter: SPS"
          and window.filter_note.text() == f"Showing only SPS: 1 of {len(LIVE)} parameters",
          window.filter_note.text())
    if shots:
        window.grab().save(str(shots / "filter_only_sps.png"))
    window.search.setText("hoodie")
    pump(50)
    check("a search stays inside it", visible(window) == [], str(visible(window)))
    window.search.setText("")
    check("it isn't remembered", pf.ParamFilter(Store().settings).only is None)
    only[pf.ONLY_SPS].click()
    pump(50)
    check("clicking it again ends it",
          visible(window) == sorted(PLAIN + ["Go/Locomotion"]), str(visible(window)))

    # a row lights up when its value changes
    check("nothing is lit at rest", window.blink.level("Hat") == 0)
    core._on_osc_param("Hat", "Bool", True)
    core._on_osc_param("VelocityX", "Float", 2.5)
    pump(60)
    check("a change lights its row up", window.blink.level("Hat") > 0.5)
    rect = window.tree.visualItemRect(row(window, "Hat"))
    spot = rect.center()
    lit = window.tree.viewport().grab().toImage().pixelColor(spot)
    check("…a hidden one isn't", window.blink.level("VelocityX") == 0)
    pump(1400)
    dark = window.tree.viewport().grab().toImage().pixelColor(spot)
    check("…and fades again", window.blink.level("Hat") == 0
          and lit.green() > dark.green() + 40, f"{lit.name()} {dark.name()}")
    core._on_osc_param("Hat", "Bool", False)

    # Find: what the filter hides stays out, but a flipped GoGo switch is named
    core.remove_control(next(c["id"] for c in core.board["controls"]
                             if c["param"] == "Go/Locomotion"))
    pump(50)
    check("Go/Locomotion is hidden again once it's off the board",
          "Go/Locomotion" not in visible(window))
    window.find_btn.click()
    pump(50)
    clock.t += LISTEN_SECONDS + 0.1
    for value in (False, True, False):
        clock.t += 0.5
        core._on_osc_param("Go/Locomotion", "Bool", value)
    pump(300)
    check("Find leaves out what the filter hides, and says what was flipped",
          visible(window) == [] and window.filter_note.text()
          == "Go/Locomotion changed too, but the “GoGo Loco” filter hides it.",
          f"{visible(window)} {window.filter_note.text()}")
    chips[pf.GOGO].click()
    pump(50)
    check("turning that chip off lists it at once",
          visible(window) == ["Go/Locomotion"], str(visible(window)))
    chips[pf.GOGO].click()
    window.find_btn.click()
    pump(100)
    check("after Find the chips apply again", "Go/Locomotion" not in visible(window))


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    groups()
    sps()
    setting()

    store = Store()
    core = AppCore(store, StubLink())
    clock = Clock()
    core.finder._clock = clock
    core._on_avatar_change(AVATAR)
    core._on_full_sync(AVATAR, LIVE)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss("neon"))
    window = MainWindow(core, Tunnel(store), GuestServer(core, 0))
    window.resize(1150, 700)
    window.show()
    pump(400)
    dock(window, core, store, clock, shots)
    print("ALL OK")


if __name__ == "__main__":
    main()
