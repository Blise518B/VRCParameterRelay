"""Hermetic test: the parameter panel's "Hide:" filters — known parameters
nobody puts on a board (param_filters.py, OGP's groups).

No mDNS, no OSC sockets — safe to run while VRChat is open. Exits 0 on success.
Optional: pass a folder to save a screenshot of the open chips.

Covers:
  * the groups on real names (OGP's list) and on VRCFury 1.1490+ names
    (VF_<hash>_ tags, .../Latched copies, version stamps); socket toggles
    and ordinary VRCFury toggles are in no group
  * the setting: defaults, overrides, round trip, the store's default
  * the dock: the known groups hidden by default, the fold line's count, a
    parameter on the board never hidden, a filter search still finding a
    hidden one (dimmed), the chips with their counts, a chip turned off and
    Show everything (both remembered), Find ignoring the chips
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
              "VF_Ab12Cd34_EyeTrackingActive"],
    pf.VRCFURY: ["VF 2022.3.22f1", "VF 1.1426.0", "VF73_TC_current_trackingEyes",
                 "VF56_SyncPointer", "VF57_SyncDataNum0", "VF57_SyncDataBool12",
                 "VF57_SyncIndex1", "VF56_Go/Float/LastSynced", "VF56_Go/VRCEmote/Current",
                 "VF31_WSD - Pussy - Rcv", "VF4_SecurityInput",
                 # VRCFury 1.1490+
                 "VF_UZpoSFLW_SyncIndex0", "VF_UZpoSFLW_SyncDataNum3",
                 "VF_UZpoSFLW_SyncDataBool12", "VF_R9nA5Coy_HW_Tracker4/Latched",
                 "VF_Q1w2E3r4_VF_Ab12Cd34_Socket/Latched", "FT/EyeSync/Latched",
                 "VF_1.1508.0", "VF_2022.3.22f1", "VF_316237948_One"],
    pf.PHYSICS: ["MPB_PB", "MPB_Clipping", "MPB_L_Squish1", "MPB_Breast_Contacts",
                 "VF57_MPB_Clipping"],
    pf.PHYSBONES: ["MPB_L_IsGrabbed", "MPB_R_Angle", "Cheek_L_Squish", "Cheek_R_IsPosed",
                   "BoopPop_Stretch", "VF5_Tail_IsGrabbed", "VF_Ab12Cd34_Tail_IsGrabbed",
                   "CPB_L_Collision_Squish"],
    pf.SHOCKOSC: ["ShockOsc/Collar", "ShockOsc/Tail_Stretch", "ShockOsc/_Any_Cooldown"],
    pf.OGP: ["OGP/ToyConnected", "OGP/Friend/Level"],
    pf.SPS: ["OGB/Orf/Pussy/PenOthersNewRoot", "OGB/Pen/Dick/TouchSelf", "OGB/Enabled",
             "OGB/Socket/Mouth/DepthRadius", "VFH/Beacon", "TPS_Internal/Pen/Dick/RootRoot",
             "OGB_ENABLED"],
    None: [
        # an avatar's own, VRCFury toggles old and new, SPS socket toggles
        "VRCEmote", "Hat", "WH_SFX_On", "Hoodie", "VF39_BrushToggle", "VF201_Hue",
        "VF_RSlgH4vP_BrushToggle", "VF_b2W3zw7F_Settings/UI/UI_Off",
        "VF_BFD87vsg_Socket", "VF_3eJr6QJV_Socket", "VF39_Blowjob",
        "VF_UZpoSFLW_SpsAutoMode", "LowestBatterySync", "HW_TimeM",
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
    check("GoGo Loco and face tracking can be flipped in a menu, the rest can't",
          pf.NEVER_FLIPPED == frozenset(pf.GROUP_KEYS) - {pf.GOGO, pf.FACE})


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
    check("the store knows the setting", DEFAULT_SETTINGS[pf.SETTING_KEY] == {})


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
    check("the fold line says how many it hides",
          window.filter_fold.text() == f"▸ Hiding {hidden} known parameters",
          window.filter_fold.text())
    check("the chips start folded away", window.chip_box.isHidden())

    core.add_control("Go/Locomotion", "toggle")
    pump(100)
    check("a parameter on the board is never hidden", "Go/Locomotion" in visible(window))
    check("…and no longer counted", window.filter_fold.text()
          == f"▸ Hiding {hidden - 1} known parameters", window.filter_fold.text())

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

    window.filter_fold.click()
    pump(50)
    chips = {k: c for k, c in window.filter_chips.items() if not c.isHidden()}
    check("the fold opens the chips", not window.chip_box.isHidden()
          and window.filter_fold.text().startswith("▾"))
    check("one chip per group this avatar has, with its count",
          {k: c.text() for k, c in chips.items()} == {
              pf.VRCHAT: "VRChat's own · 3", pf.GOGO: "GoGo Loco · 2",
              pf.FACE: "Face tracking · 2", pf.VRCFURY: "VRCFury internals · 2",
              pf.PHYSBONES: "PhysBone states · 2", pf.SPS: "SPS haptics · 1"},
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
    window.show_all_btn.click()
    pump(50)
    check("Show everything lists every parameter",
          len(visible(window)) == len(LIVE) and not window.show_all_btn.isEnabled())
    check("…turns every chip off and remembers that",
          not any(c.isChecked() for c in chips.values())
          and not any(store.settings[pf.SETTING_KEY].values()))
    check("the fold line says nothing is hidden",
          window.filter_fold.text() == "▾ Filters: showing everything",
          window.filter_fold.text())
    check("a later start reads the chips back",
          pf.hidden_from_setting(Store().settings.get(pf.SETTING_KEY)) == frozenset())
    chips[pf.GOGO].click()
    chips[pf.VRCHAT].click()
    pump(50)

    # Find doesn't care about the chips: a hidden GoGo Loco toggle is found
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
    check("Find shows what was flipped even from a hidden group",
          visible(window) == ["Go/Locomotion"], str(visible(window)))
    window.find_btn.click()
    pump(100)
    check("after Find the chips apply again", "Go/Locomotion" not in visible(window))


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    groups()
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
