"""AppCore — thread-safe application state and event hub.

Everything (OSC threads, the Qt UI, the guest web server, the tunnel)
talks through this object.

State model: an avatar *profile* (one file per avatar) holds the avatar's
name, its last-known parameter list (for offline editing), and one or more
named *presets*; each preset is a board (categories + controls).
`self.board` is always the active preset of the currently *viewed* avatar,
which follows VRChat's live avatar but can be pointed at any saved avatar
for offline editing.

Listeners receive plain-dict events:

  {"t": "param", "name", "ptype", "value"}
  {"t": "params_reset", "params": {name: {"ptype", "value"}}}
  {"t": "avatar", "id", "board", "values"}
  {"t": "board", "board", "values"}        (after edits / preset switch)
  {"t": "vrc_status", ...}
  {"t": "tunnel", ...}
  {"t": "guests", "count", "names", "list", "blocked"}
                                           (list: {"id", "name", "via", "address",
                                           "browser", "same_address"}; blocked:
                                           {"id", "name"} — GuestServer)
  {"t": "token", "token"}
  {"t": "sharing", "enabled"}
  {"t": "yolo", "enabled"}
"""
from __future__ import annotations

import copy
import logging
import re
import threading
import time
from collections import Counter
from typing import Any, Callable, Iterable, Mapping, Optional

from .finder import ParamFinder
from .store import (
    CATEGORY_COLORS, Store, new_control_id, normalize_profile, short_avatar_name,
)
# VRCFury's naming lives in vrcfury_names; re-exported here for the callers
from .vrcfury_names import is_hash_name, strip_vrcfury, vrcfury_tag  # noqa: F401

log = logging.getLogger(__name__)

CONTROL_KINDS = ("toggle", "button", "slider", "int")

# which control kinds make sense for each parameter type. An Int can be a
# toggle / hold button the way VRChat's own menu does it: ON sets the
# parameter to the control's value, OFF (or letting go) sets it back.
KINDS_FOR_PTYPE = {
    "Bool": ("toggle", "button"),
    "Int": ("int", "slider", "toggle", "button"),
    "Float": ("slider",),
}
INT_MIN, INT_MAX = 0, 255  # VRChat's Int parameter range

# shown wherever a card sits on a name VRCFury made up (VF12_ / VF_<hash>_)
VRCFURY_GLOBAL_TIP = ("For a name that never changes: in Unity, tick “Use a global\n"
                      "parameter” on the VRCFury toggle or SPS socket.")
# the one-time notice the first time someone clicks a VRCFury parameter
# (desktop: settings "vrcfury_tip_seen"; admin panel: the browser remembers)
VRCFURY_NOTICE_TITLE = "VRCFury made up this name"
VRCFURY_NOTICE_TEXT = (
    "It can change when the avatar is uploaded again. To keep it the same, tick "
    "“Use a global parameter” on that VRCFury toggle or SPS socket in Unity. Cards "
    "follow the switch when the new name matches the old one or the card's label.")


def _clamp_int(value: Any, default: int) -> int:
    try:
        return max(INT_MIN, min(INT_MAX, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def _tag_groups(names: Iterable[str]) -> dict[str, set[str]]:
    """tag -> the names (without it) that carry it. One tag is one VRCFury
    component, so its group is what recognises it under a new number."""
    groups: dict[str, set[str]] = {}
    for name in names:
        tag = vrcfury_tag(name)
        if tag:
            groups.setdefault(tag, set()).add(name[len(tag):])
    return groups


def rename_candidates(old: str, live: Iterable[str],
                      before: Iterable[str] = ()) -> list[str]:
    """The VRCFury-tagged names in `live` that `old` may have become: the
    same name behind another tag. `before` is the list the relay saw last
    time (the saved one). A VF_<hash>_ name stands for one object, so when
    `old` is one too, a hash name already in `before` is another object of
    the avatar, never what `old` became - a socket switched to a global
    parameter doesn't land on the next VF_<hash>_Socket, now or on a later
    poll. (Old VF<n>_ names still follow to one: the relay may meet the
    VRCFury 1.1490 switch-over only after an update of its own.)"""
    base = strip_vrcfury(old)
    before = set(before) if is_hash_name(old) else set()
    return [n for n in live
            if vrcfury_tag(n) and strip_vrcfury(n) == base
            and not (n in before and is_hash_name(n))]


def follow_vrcfury_rename(old: str, live: Iterable[str],
                          previous: Iterable[str] = (),
                          before: Iterable[str] = ()) -> Optional[str]:
    """The parameter a VRCFury-tagged name became after a rebuild, or None
    (= leave the control where it is).

    Only tagged names move here, and only to tagged names: VF12_Hoodie never
    lands on a plain Hoodie (follow_to_global does that, for a creator who
    switched to a global parameter). One candidate is taken as is. Several
    (VF220_BrushToggle and VF39_BrushToggle) are told apart by their
    component: the new number whose names match what the old number carried
    in `previous` (the list before the rebuild) wins - only if it clearly
    does. Copies that can't be told apart are never guessed. `before`: see
    rename_candidates."""
    tag = vrcfury_tag(old)
    if not tag:
        return None
    live = list(live)
    candidates = rename_candidates(old, live, before)
    if len(candidates) == 1:
        return candidates[0]
    was = _tag_groups(previous).get(tag)
    if not candidates or not was:
        return None
    now = _tag_groups(live)

    def overlap(name: str) -> float:
        group = now.get(vrcfury_tag(name), set())
        return len(was & group) / len(was | group)

    ranked = sorted(((overlap(n), n) for n in candidates), reverse=True)
    best, runner_up = ranked[0][0], ranked[1][0]
    if best >= 0.5 and best - runner_up >= 0.25:
        return ranked[0][1]
    return None


def _norm(name: str) -> str:
    """A name as the switch to a global parameter compares it: case, spaces
    and underscores don't count (a card called "Skirt off" ~ Skirt_Off)."""
    return re.sub(r"[\s_]+", "", name).casefold()


def _name_keys(name: str) -> set[str]:
    """A name and its last menu part: Clothing/Top -> clothing/top, top."""
    keys = {_norm(name), _norm(name.rsplit("/", 1)[-1])}
    keys.discard("")
    return keys


def follow_to_global(old: str, live: Mapping[str, str], before: Mapping[str, str],
                     ptype: Optional[str], labels: Iterable[str] = ()) -> Optional[str]:
    """The name of its own a VRCFury parameter got when the creator ticked
    "Use a global parameter" in Unity (a VRCFury toggle, an SPS socket since
    VRCFury 1.1513, a Full Controller's Global Parameters), or None.

    `old` is a VRCFury-tagged name that is gone, with no tagged name left
    that could be it (rename_candidates). `live` and `before` map name ->
    type now and in the list the relay saw last time; `ptype` is the old
    type, `labels` what the cards on it are called. Taken: the one plain
    name of the same type that is new in this upload and is the old name
    (Clothing/Top), its last part (Top) or a card's label (Hips - a socket's
    VF_<hash>_Socket says nothing about which one it is). Case, spaces and
    underscores don't count. Without a list from before nothing is known to
    be new, so nothing moves."""
    if not vrcfury_tag(old) or not before or not ptype:
        return None
    if rename_candidates(old, live, before):
        return None  # still a VRCFury name to go by: follow_vrcfury_rename's call
    base = strip_vrcfury(old)
    keys = _name_keys(base)
    for label in labels:
        if label and label != old:
            keys |= _name_keys(strip_vrcfury(label))
    candidates = [n for n, t in live.items()
                  if t == ptype and n not in before and not vrcfury_tag(n)
                  and _name_keys(n) & keys]
    exact = [n for n in candidates if _norm(n) == _norm(base)]
    if len(exact) == 1:
        return exact[0]
    return candidates[0] if len(candidates) == 1 else None


def int_switch_values(control: dict) -> tuple[int, int]:
    """(value sent when ON / held, value sent when OFF / released) for an Int
    toggle or hold button. A toggle shows ON while the parameter equals the
    ON value, so several toggles on one Int behave like VRChat's radial menu
    (Outfit = 1, Outfit = 2, ...)."""
    return (_clamp_int(control.get("on"), 1), _clamp_int(control.get("off"), 0))


def retype_control(control: dict, ptype: str) -> None:
    """Adapt a control to a parameter whose type changed (an avatar update
    turned a Bool toggle into an Int, say). Sending the old type does nothing
    in VRChat, so the control follows the avatar."""
    old_ptype = control.get("ptype")
    control["ptype"] = ptype
    kind = control.get("kind")
    if kind not in KINDS_FOR_PTYPE.get(ptype, ()):
        kind = control["kind"] = AppCore.default_kind(ptype)
    if kind in ("slider", "int") and (old_ptype != ptype or "min" not in control):
        control["min"] = 0
        control["max"] = 1 if ptype == "Float" else INT_MAX
    if ptype == "Int" and kind in ("toggle", "button") and "on" not in control:
        # a Bool toggle becoming an Int one keeps its meaning: ON -> 1
        inverted = bool(control.get("invert"))
        control["on"], control["off"] = (0, 1) if inverted else (1, 0)
    if ptype != "Bool":
        control.pop("invert", None)


class AppCore:
    def __init__(self, store: Store, link) -> None:
        self.store = store
        self.link = link
        self._lock = threading.RLock()
        self._listeners: list[Callable[[dict], None]] = []

        self.params: dict[str, dict[str, Any]] = {}  # name -> {"ptype", "value"}
        self.live_avatar_id: Optional[str] = None    # what VRChat reports
        self.avatar_id: Optional[str] = store.settings.get("last_avatar_id")  # viewed
        self.profile: dict[str, Any] = (
            store.load_profile(self.avatar_id) if self.avatar_id
            else normalize_profile({"name": "No avatar yet"}, None)
        )
        self.board: dict[str, Any] = self._active_preset()
        # VRChat's full parameter list arrived for the live avatar: until
        # then no card can be called missing (the list is still filling)
        self._live_synced = False
        # tagged controls already logged as "can't follow" for this list:
        # the fallback poll re-checks every 10 s and must not log them again
        self._unfollowed_logged: set[str] = set()
        # "Find by using it": which parameter the person flips in VRChat
        self.finder = ParamFinder(
            heard_ago=lambda: time.time() - self.link.last_received)
        self._profile_disk_mtime = (store.profile_mtime(self.avatar_id)
                                    if self.avatar_id else 0.0)
        self._seed_params_from_profile()

        self.sharing_enabled = False  # runtime gate; guests are rejected while off
        self.yolo_enabled = bool(store.settings.get("yolo_enabled"))

        link.on_param = self._on_osc_param
        link.on_avatar = self._on_avatar_change
        link.on_full_sync = self._on_full_sync
        link.on_status = lambda st: self.emit({"t": "vrc_status", **st})

    # -- listeners -----------------------------------------------------------

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        with self._lock:
            self._listeners.append(fn)

    def emit(self, event: dict) -> None:
        """Publish an event to all listeners (UI bridge, web hub, ...)."""
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(event)
            except Exception:
                log.exception("listener failed for %s", event.get("t"))

    # -- avatar / profile helpers ----------------------------------------------

    @property
    def avatar_name(self) -> str:
        return self.profile.get("name") or short_avatar_name(self.avatar_id or "?")

    @property
    def is_live(self) -> bool:
        """Is the viewed avatar the one currently worn in VRChat?"""
        return self.live_avatar_id is not None and self.avatar_id == self.live_avatar_id

    def _active_preset(self) -> dict[str, Any]:
        active = self.profile.get("active_preset")
        for preset in self.profile["presets"]:
            if preset["id"] == active:
                return preset
        return self.profile["presets"][0]

    def _save(self) -> None:
        if self.avatar_id:
            self.store.save_profile(self.profile)
            self._profile_disk_mtime = self.store.profile_mtime(self.avatar_id)

    def poll_profile_change(self) -> bool:
        """Reload the viewed profile if some OTHER process changed it on disk.

        Lets a headless instance pick up board edits made in a parallel UI
        instance (or by hand). Own saves update the remembered mtime, so they
        never trigger a reload. Returns True when a reload happened.
        """
        with self._lock:
            avatar_id = self.avatar_id
            if not avatar_id:
                return False
            mtime = self.store.profile_mtime(avatar_id)
            if mtime <= self._profile_disk_mtime:
                return False
            self.profile = self.store.load_profile(avatar_id)
            self.board = self._active_preset()
            self._profile_disk_mtime = mtime
        log.info("profile changed on disk — reloaded %s", avatar_id)
        self.emit({"t": "avatar", "id": avatar_id, "board": self.board,
                   "values": self.board_values()})
        return True

    def _seed_params_from_profile(self) -> None:
        """Offline view: show the saved parameter list (types, no live values)."""
        self.params = {name: {"ptype": ptype, "value": None}
                       for name, ptype in self.profile.get("params", {}).items()}

    def list_avatars(self) -> list[dict[str, Any]]:
        """Saved avatars for the library dropdown (named ones + the current)."""
        out = [p for p in self.store.list_profiles()
               if p["named"] or p["avatar_id"] in (self.avatar_id, self.live_avatar_id)]
        ids = {p["avatar_id"] for p in out}
        with self._lock:
            if self.avatar_id and self.avatar_id not in ids:
                out.append({"avatar_id": self.avatar_id, "name": self.avatar_name,
                            "named": False})
        return out

    def open_avatar(self, avatar_id: str) -> bool:
        """Switch the viewed avatar (offline library or a live change)."""
        with self._lock:
            if not avatar_id or avatar_id == self.avatar_id:
                return False
            self.avatar_id = avatar_id
            self.profile = self.store.load_profile(avatar_id)
            self.board = self._active_preset()
            self._profile_disk_mtime = self.store.profile_mtime(avatar_id)
            self._live_synced = False
            if self.is_live:
                self.params = {}  # the live stream + OSCQuery sync refill it
                self.store.set("last_avatar_id", avatar_id)
            else:
                self._seed_params_from_profile()
            snapshot = {k: dict(v) for k, v in self.params.items()}
        log.info("viewing avatar: %s (%s)", avatar_id,
                 "live" if self.is_live else "offline")
        self.emit({"t": "avatar", "id": avatar_id, "board": self.board,
                   "values": self.board_values()})
        self.emit({"t": "params_reset", "params": snapshot})
        return True

    def rename_avatar(self, name: str) -> None:
        with self._lock:
            new = str(name)[:80] or short_avatar_name(self.avatar_id or "?")
            if new == self.profile.get("name"):
                # the name field fires on every focus-out; a rebuild here
                # destroyed the control the user was clicking on
                return
            self.profile["name"] = new
            self._save()  # naming an avatar is what keeps it in the library
        self._emit_board()

    # -- OSC-side events -------------------------------------------------------

    def _on_osc_param(self, name: str, ptype: str, value: Any) -> None:
        with self._lock:
            prev = self.params.get(name)
            self.params[name] = {"ptype": ptype, "value": value}
        if not prev or prev["value"] != value or prev["ptype"] != ptype:
            if not prev or prev["value"] != value:
                self.finder.note(name, ptype, value)
            self.emit({"t": "param", "name": name, "ptype": ptype, "value": value})

    def _on_avatar_change(self, avatar_id: str) -> None:
        """VRChat reports the worn avatar. Only a *change* moves the view."""
        with self._lock:
            if avatar_id == self.live_avatar_id:
                return  # same live avatar re-confirmed; don't disturb the view
            self.live_avatar_id = avatar_id
            self.store.set("last_avatar_id", avatar_id)
        self.finder.forget()  # a search was about the avatar that's gone now
        log.info("live avatar changed: %s", avatar_id)
        if not self.open_avatar(avatar_id):
            # already viewing it (e.g. opened offline before VRChat caught up)
            self.emit({"t": "avatar", "id": avatar_id, "board": self.board,
                       "values": self.board_values()})

    def _on_full_sync(self, avatar_id: Optional[str], params: list) -> None:
        """Complete parameter list from VRChat's OSCQuery tree.

        Runs on every avatar change AND on the periodic fallback poll, so it
        only broadcasts a rebuild when the parameter set actually changed —
        values alone stream live via 'param' events.
        """
        if avatar_id:
            self._on_avatar_change(avatar_id)
        if not self.is_live:
            return  # viewing another avatar offline; don't mix in live params
        with self._lock:
            before = {(n, p["ptype"]) for n, p in self.params.items()}
            # the list before this build: what VRCFury's numbers meant then
            previous = set(self.params) | set(self.profile.get("params") or {})
            # the list VRChat reported last time (name -> type): what's new in
            # this build. Not self.params - VRChat streams the new avatar's
            # values in before its tree is read.
            last_list = dict(self.profile.get("params") or {})
            reported = {name for name, _, _ in params}
            if reported:
                # VRChat's list is the whole avatar. A re-uploaded avatar keeps
                # its ID, so without this its old names (VF12_Hoodie next to
                # the new VF37_Hoodie) would linger. An empty tree is VRChat
                # mid-load — every avatar has the built-in parameters.
                for gone in set(self.params) - reported:
                    del self.params[gone]
            for name, ptype, value in params:
                cur = self.params.get(name)
                self.params[name] = {
                    "ptype": ptype,
                    "value": value if value is not None else (cur or {}).get("value"),
                }
            after = {(n, p["ptype"]) for n, p in self.params.items()}
            changed = before != after
            snapshot = {k: dict(v) for k, v in self.params.items()} if changed else None
            if changed:
                # keep the parameter list for offline editing
                self.profile["params"] = {n: p["ptype"] for n, p in self.params.items()}
                self._unfollowed_logged.clear()  # a new list: say it once more
            moved = self._follow_vrcfury_renames(previous, last_list) if reported else []
            retyped = self._sync_control_types()
            # the first full list for this avatar: cards may turn "missing"
            first_list = bool(reported) and not self._live_synced
            if reported:
                self._live_synced = True
            if changed or retyped or moved:
                self._save()
        if changed:
            log.info("OSCQuery sync: %d parameters", len(params))
            self.emit({"t": "params_reset", "params": snapshot})
        if changed or retyped or moved or first_list:
            self._emit_board()  # push fresh values to guests too
        if moved:
            self.emit({"t": "vrcfury_followed",
                       "params": len({old for old, _ in moved}), "controls": len(moved)})

    def _follow_vrcfury_renames(self, previous: set[str],
                                before: dict[str, str]) -> list[tuple[str, str]]:
        """Controls whose VRCFury-tagged parameter is gone move to the name
        it got in this build (VF12_Hoodie -> VF37_Hoodie or
        VF_x7Kq2LmA_Hoodie), or to the global parameter the creator gave it
        (VF_x7Kq2LmA_Hoodie -> Hoodie). `previous` is the parameter list
        before it, `before` the one VRChat reported last time (name -> type).
        Returns (old, new) per control that moved. Caller holds the lock."""
        live = list(self.params)
        types = {n: p["ptype"] for n, p in self.params.items()}
        gone: dict[str, list[dict]] = {}  # old name -> the controls on it
        for preset in self.profile["presets"]:
            for control in preset["controls"]:
                if control["param"] not in self.params:
                    gone.setdefault(control["param"], []).append(control)
        plan: dict[str, str] = {}
        to_global: dict[str, str] = {}
        for old, controls in gone.items():
            new = follow_vrcfury_rename(old, live, previous, before)
            if new:
                plan[old] = new
                continue
            ptype = controls[0].get("ptype") or before.get(old)
            new = follow_to_global(old, types, before, ptype,
                                   [c.get("label") or "" for c in controls])
            if new:
                to_global[old] = new
        # a global name that two gone parameters both match is neither's
        claims = Counter(to_global.values())
        plan.update({old: new for old, new in to_global.items() if claims[new] == 1})
        moved: list[tuple[str, str]] = []
        for old, controls in gone.items():
            new = plan.get(old)
            if not new:
                if vrcfury_tag(old) and old not in self._unfollowed_logged:
                    self._unfollowed_logged.add(old)
                    log.info("control %s: parameter gone, no clear new VRCFury "
                             "name for it - left as is", old)
                continue
            for control in controls:
                control["param"] = new
                if control.get("label") == old:  # the default label: the name
                    control["label"] = new
                moved.append((old, new))
            if old in to_global:
                log.info("control %s: VRCFury parameter now has a name of its own "
                         "(global parameter): %s", old, new)
            else:
                log.info("control %s: parameter renamed by VRCFury, now %s", old, new)
        return moved

    def missing_params(self) -> set[str]:
        """Parameters that cards on this board point at but the avatar doesn't
        have (gone in an avatar update, renamed by hand, copies the VRCFury
        follow couldn't tell apart). Empty while the list isn't known yet."""
        with self._lock:
            known = self._live_synced if self.is_live else bool(self.profile.get("params"))
            if not known:
                return set()
            return {c["param"] for c in self.board["controls"]} - set(self.params)

    def repoint_control(self, control_id: str, param: str) -> bool:
        """Point a card at another parameter of the avatar. It keeps its label
        (unless that was just the old name), category, range and Int values;
        its control type follows the new parameter's type."""
        with self._lock:
            control = next((c for c in self.board["controls"] if c["id"] == control_id), None)
            info = self.params.get(param)
            if not control or not info or control["param"] == param:
                return False
            old = control["param"]
            control["param"] = param
            if control.get("label") == old:  # the default label: the name
                control["label"] = param
            ptype = info.get("ptype")
            if ptype in KINDS_FOR_PTYPE and ptype != control.get("ptype"):
                retype_control(control, ptype)
            self._save()
        log.info("control %s: pointed at %s (was %s)", control_id, param, old)
        self._emit_board()
        return True

    def _sync_control_types(self) -> bool:
        """Controls (in every preset) follow the parameter types VRChat
        reports. Returns True if any control changed. Caller holds the lock."""
        retyped = False
        for preset in self.profile["presets"]:
            for control in preset["controls"]:
                live = (self.params.get(control["param"]) or {}).get("ptype")
                if live in KINDS_FOR_PTYPE and live != control.get("ptype"):
                    log.info("control %s: parameter is now %s (was %s)",
                             control["param"], live, control.get("ptype"))
                    retype_control(control, live)
                    retyped = True
        return retyped

    # -- values ---------------------------------------------------------------

    def board_values(self) -> dict[str, Any]:
        """Current values for parameters used on the board (what guests may see)."""
        with self._lock:
            names = {c["param"] for c in self.board["controls"]}
            return {n: self.params[n]["value"] for n in names if n in self.params}

    def param_snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self.params.items()}

    # -- control actions (host UI and guests) -----------------------------------

    def set_control_value(self, control_id: str, value: Any, source: str = "host") -> bool:
        if not self.is_live:
            return False  # offline view: nothing to control in VRChat
        with self._lock:
            control = next((c for c in self.board["controls"] if c["id"] == control_id), None)
            category = None
            if control:
                category = next(
                    (c for c in self.board["categories"] if c["id"] == control.get("cat")), None)
        if not control:
            return False
        if source == "guest" and category and category.get("locked"):
            return False  # locked categories are read-only for guests
        ptype = control["ptype"]
        try:
            if ptype == "Bool":
                value = bool(value)
                if control.get("invert"):
                    value = not value  # control shows/receives the flipped state
            elif ptype == "Int" and control.get("kind") in ("toggle", "button"):
                on, off = int_switch_values(control)
                value = on if bool(value) else off  # value = the switch state
            elif ptype in ("Int", "Float"):
                value = float(value)
                lo, hi = control.get("min"), control.get("max")
                if lo is not None:
                    value = max(float(lo), value)
                if hi is not None:
                    value = min(float(hi), value)
                if ptype == "Int":
                    value = int(round(value))
        except (TypeError, ValueError):
            return False
        ok = self.link.send_param(control["param"], ptype, value)
        if ok:
            self._echo_param(control["param"], ptype, value)
        return ok

    def set_param_direct(self, name: str, ptype: str, value: Any) -> bool:
        """Host-only: set any parameter (from the parameter browser)."""
        if not self.is_live:
            return False
        ok = self.link.send_param(name, ptype, value)
        if ok:
            self._echo_param(name, ptype, value)
        return ok

    def _echo_param(self, name: str, ptype: str, value: Any) -> None:
        """Optimistic echo for values WE sent. Unlike _on_osc_param it always
        emits: a set that lands on the current value still needs its delta —
        it is the only confirmation web clients get for a set_value."""
        self.finder.note_sent(name)
        with self._lock:
            self.params[name] = {"ptype": ptype, "value": value}
        self.emit({"t": "param", "name": name, "ptype": ptype, "value": value})

    # -- board edits (host only) --------------------------------------------------

    @staticmethod
    def default_kind(ptype: str) -> str:
        """The control type used when adding a parameter without asking."""
        return {"Bool": "toggle", "Int": "int", "Float": "slider"}.get(ptype, "slider")

    def param_type(self, name: str) -> Optional[str]:
        """The type VRChat reports for a parameter (None if unknown)."""
        with self._lock:
            return (self.params.get(name) or {}).get("ptype")

    def next_on_value(self, param: str, exclude: Optional[str] = None) -> int:
        """Suggested ON value for a new Int toggle/button on `param`: the
        lowest value no other toggle/button for it uses yet, so adding the
        same Int three times gives Outfit = 1, 2, 3."""
        with self._lock:
            used = {int_switch_values(c)[0] for c in self.board["controls"]
                    if c["param"] == param and c["id"] != exclude
                    and c.get("ptype") == "Int" and c.get("kind") in ("toggle", "button")}
        return next((v for v in range(1, INT_MAX + 1) if v not in used), 1)

    def add_control(self, param: str, kind: str, label: Optional[str] = None,
                    vmin: Optional[float] = None, vmax: Optional[float] = None,
                    category: Optional[str] = None, invert: bool = False,
                    index: Optional[int] = None, on: Optional[int] = None,
                    off: Optional[int] = None) -> Optional[dict]:
        if kind not in CONTROL_KINDS:
            return None
        on_default = self.next_on_value(param)
        with self._lock:
            if not self.avatar_id:
                return None
            info = self.params.get(param, {})
            ptype = {"toggle": "Bool", "button": "Bool", "slider": "Float", "int": "Int"}[kind]
            if info.get("ptype"):
                ptype = info["ptype"]
            if kind not in KINDS_FOR_PTYPE.get(ptype, CONTROL_KINDS):
                kind = self.default_kind(ptype)  # e.g. a stepper for a Bool
            cat_ids = {c["id"] for c in self.board["categories"]}
            cat = category if category in cat_ids else self.board["categories"][0]["id"]
            control = {
                "id": new_control_id(),
                "param": param,
                "ptype": ptype,
                "kind": kind,
                "label": label or param,
                "cat": cat,
            }
            if kind in ("slider", "int"):
                control["min"] = vmin if vmin is not None else 0
                control["max"] = vmax if vmax is not None else (1 if kind == "slider" else 255)
            if ptype == "Bool" and invert:
                control["invert"] = True
            if ptype == "Int" and kind in ("toggle", "button"):
                control["on"] = _clamp_int(on, on_default)
                control["off"] = _clamp_int(off, 0)
            controls = self.board["controls"]
            siblings = [i for i, c in enumerate(controls) if c["cat"] == cat]
            if index is None or index >= len(siblings):
                insert_at = (siblings[-1] + 1) if siblings else len(controls)
            else:
                insert_at = siblings[max(0, index)]
            controls.insert(insert_at, control)
            self._save()
        self._emit_board()
        return control

    def update_control(self, control_id: str, **changes: Any) -> bool:
        with self._lock:
            control = next((c for c in self.board["controls"] if c["id"] == control_id), None)
            if not control:
                return False
            live = (self.params.get(control["param"]) or {}).get("ptype")
            if live in KINDS_FOR_PTYPE and live != control.get("ptype"):
                retype_control(control, live)  # edit against the avatar's real type
            if changes.get("kind") not in KINDS_FOR_PTYPE.get(control["ptype"], CONTROL_KINDS):
                changes.pop("kind", None)
            for key in ("label", "min", "max", "kind", "invert"):
                if key in changes and changes[key] is not None:
                    control[key] = changes[key]
            if control["ptype"] != "Bool":
                control.pop("invert", None)
            if control["ptype"] == "Int" and control["kind"] in ("toggle", "button"):
                on = changes.get("on", control.get("on"))
                off = changes.get("off", control.get("off"))
                control["on"] = _clamp_int(on, self.next_on_value(control["param"], control_id))
                control["off"] = _clamp_int(off, 0)
            self._save()
        self._emit_board()
        return True

    def remove_control(self, control_id: str) -> bool:
        with self._lock:
            before = len(self.board["controls"])
            self.board["controls"] = [c for c in self.board["controls"] if c["id"] != control_id]
            changed = len(self.board["controls"]) != before
            if changed:
                self._save()
        if changed:
            self._emit_board()
        return changed

    def move_control_to_category(self, control_id: str, cat_id: str,
                                 index: Optional[int] = None) -> bool:
        """Drag & drop: place a control into a category at the given position."""
        with self._lock:
            controls = self.board["controls"]
            control = next((c for c in controls if c["id"] == control_id), None)
            if not control or cat_id not in {c["id"] for c in self.board["categories"]}:
                return False
            controls.remove(control)
            control["cat"] = cat_id
            siblings = [i for i, c in enumerate(controls) if c["cat"] == cat_id]
            if index is None or index >= len(siblings):
                insert_at = (siblings[-1] + 1) if siblings else len(controls)
            else:
                insert_at = siblings[max(0, index)]
            controls.insert(insert_at, control)
            self._save()
        self._emit_board()
        return True

    # -- categories (host only) ------------------------------------------------

    def add_category(self, name: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            cats = self.board["categories"]
            used = {c.get("color") for c in cats}
            # prefer a colour not already on the board; cycle once all are used
            color = next((c for c in CATEGORY_COLORS if c not in used),
                         CATEGORY_COLORS[len(cats) % len(CATEGORY_COLORS)])
            cat = {"id": new_control_id(),
                   "name": (name or f"Category {len(cats) + 1}")[:60],
                   "locked": False, "color": color}
            cats.append(cat)
            self._save()
        self._emit_board()
        return cat

    def move_category(self, cat_id: str, target_id: str) -> bool:
        """Drag & drop reorder: move cat_id to the position of target_id."""
        with self._lock:
            cats = self.board["categories"]
            src = next((i for i, c in enumerate(cats) if c["id"] == cat_id), None)
            dst = next((i for i, c in enumerate(cats) if c["id"] == target_id), None)
            if src is None or dst is None or src == dst:
                return False
            cat = cats.pop(src)
            cats.insert(dst, cat)
            self._save()
        self._emit_board()
        return True

    def rename_category(self, cat_id: str, name: str) -> bool:
        with self._lock:
            cat = next((c for c in self.board["categories"] if c["id"] == cat_id), None)
            if cat is None or (str(name)[:60] or cat["name"]) == cat["name"]:
                return False  # focus-out without an edit — no save, no rebuild
        return self._edit_category(cat_id, lambda c: c.update(name=str(name)[:60] or c["name"]))

    def set_category_locked(self, cat_id: str, locked: bool) -> bool:
        return self._edit_category(cat_id, lambda c: c.update(locked=bool(locked)))

    def set_category_color(self, cat_id: str, color: str) -> bool:
        if color not in CATEGORY_COLORS:
            return False
        return self._edit_category(cat_id, lambda c: c.update(color=color))

    def _edit_category(self, cat_id: str, mutate) -> bool:
        with self._lock:
            cat = next((c for c in self.board["categories"] if c["id"] == cat_id), None)
            if not cat:
                return False
            mutate(cat)
            self._save()
        self._emit_board()
        return True

    def remove_category(self, cat_id: str) -> bool:
        """Delete a category; its controls move to the first remaining one."""
        with self._lock:
            cats = self.board["categories"]
            if len(cats) <= 1:
                return False  # always keep at least one
            idx = next((i for i, c in enumerate(cats) if c["id"] == cat_id), None)
            if idx is None:
                return False
            cats.pop(idx)
            fallback = cats[0]["id"]
            for ctrl in self.board["controls"]:
                if ctrl.get("cat") == cat_id:
                    ctrl["cat"] = fallback
            self._save()
        self._emit_board()
        return True

    # -- presets ------------------------------------------------------------------

    def list_presets(self) -> list[dict[str, str]]:
        with self._lock:
            return [{"id": p["id"], "name": p["name"]} for p in self.profile["presets"]]

    def add_preset(self, name: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            presets = self.profile["presets"]
            preset = {"id": new_control_id(),
                      "name": (name or f"Preset {len(presets) + 1}")[:60],
                      "categories": None, "controls": None}
            from .store import normalize_preset
            normalize_preset(preset)
            presets.append(preset)
            self._save()
        self.switch_preset(preset["id"])
        return preset

    def rename_preset(self, preset_id: str, name: str) -> bool:
        with self._lock:
            preset = next((p for p in self.profile["presets"] if p["id"] == preset_id), None)
            if not preset:
                return False
            preset["name"] = str(name)[:60] or preset["name"]
            self._save()
        self._emit_board()
        return True

    def remove_preset(self, preset_id: str) -> bool:
        """Delete a preset (at least one always remains)."""
        with self._lock:
            presets = self.profile["presets"]
            if len(presets) <= 1:
                return False
            idx = next((i for i, p in enumerate(presets) if p["id"] == preset_id), None)
            if idx is None:
                return False
            presets.pop(idx)
            if self.profile.get("active_preset") == preset_id:
                self.profile["active_preset"] = presets[0]["id"]
                self.board = self._active_preset()
            self._save()
        self._emit_board()
        return True

    def switch_preset(self, preset_id: str) -> bool:
        with self._lock:
            if preset_id not in {p["id"] for p in self.profile["presets"]}:
                return False
            if self.profile.get("active_preset") == preset_id:
                return False
            self.profile["active_preset"] = preset_id
            self.board = self._active_preset()
            self._save()
        self._emit_board()
        return True

    def copy_category_to_preset(self, cat_id: str, preset_id: str) -> bool:
        """Copy a category and its controls into another preset (same avatar)."""
        with self._lock:
            source = next((c for c in self.board["categories"] if c["id"] == cat_id), None)
            target = next((p for p in self.profile["presets"] if p["id"] == preset_id), None)
            if not source or not target or target is self.board:
                return False
            new_cat = copy.deepcopy(source)
            new_cat["id"] = new_control_id()
            target["categories"].append(new_cat)
            for ctrl in self.board["controls"]:
                if ctrl.get("cat") != cat_id:
                    continue
                new_ctrl = copy.deepcopy(ctrl)
                new_ctrl["id"] = new_control_id()
                new_ctrl["cat"] = new_cat["id"]
                target["controls"].append(new_ctrl)
            self._save()
        self._emit_board()
        return True

    def _emit_board(self) -> None:
        self.emit({"t": "board", "board": self.board, "values": self.board_values()})

    # -- sharing -------------------------------------------------------------------

    def set_sharing(self, enabled: bool) -> None:
        with self._lock:
            if self.sharing_enabled == bool(enabled):
                return
            self.sharing_enabled = bool(enabled)
        self.emit({"t": "sharing", "enabled": self.sharing_enabled})

    def set_yolo(self, enabled: bool) -> None:
        with self._lock:
            if self.yolo_enabled == bool(enabled):
                return
            self.yolo_enabled = bool(enabled)
        self.store.set("yolo_enabled", self.yolo_enabled)
        log.info("YOLO mode %s", "ENABLED" if enabled else "disabled")
        self.emit({"t": "yolo", "enabled": self.yolo_enabled})

    def set_require_names(self, enabled: bool) -> None:
        """Force guests to introduce themselves before their input counts."""
        if bool(self.store.settings.get("require_guest_names")) == bool(enabled):
            return
        self.store.set("require_guest_names", bool(enabled))
        self.emit({"t": "require_names", "enabled": bool(enabled)})

    def set_param_guest(self, name: str, value: Any) -> bool:
        """YOLO mode: guests may set any known parameter, clamped to VRChat's
        OSC ranges (Float -1..1, Int 0..255). Bypasses category locks by design."""
        if not self.yolo_enabled or not self.is_live:
            return False
        with self._lock:
            info = self.params.get(name)
        if not info:
            return False
        ptype = info["ptype"]
        try:
            if ptype == "Bool":
                value = bool(value)
            elif ptype == "Int":
                value = max(0, min(255, int(round(float(value)))))
            elif ptype == "Float":
                value = max(-1.0, min(1.0, float(value)))
            else:
                return False
        except (TypeError, ValueError):
            return False
        ok = self.link.send_param(name, ptype, value)
        if ok:
            self._on_osc_param(name, ptype, value)
        return ok

    def guest_token(self) -> str:
        return self.store.settings["guest_token"]

    def regenerate_token(self) -> str:
        token = self.store.regenerate_guest_token()
        self.emit({"t": "token", "token": token})
        return token

    def admin_token(self) -> str:
        return self.store.settings["admin_token"]

    def regenerate_admin_token(self) -> str:
        """Invalidates every admin link that has been handed out."""
        token = self.store.regenerate_admin_token()
        self.emit({"t": "admin_token", "token": token})
        return token

    def share_password(self) -> str:
        """The spoken password guests type at the bare public address."""
        return str(self.store.settings.get("share_password") or "")

    def regenerate_share_password(self) -> str:
        """A new password for future sign-ins. Browsers already signed in
        stay signed in — their cookie carries the TOKEN, so regenerate_token
        ("Reset link") is what kicks everyone."""
        return self.store.regenerate_share_password()
