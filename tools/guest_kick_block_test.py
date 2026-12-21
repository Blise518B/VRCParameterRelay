"""Hermetic test of Disconnect / Block / Unblock — the guest list's per-guest
buttons (GuestServer + the desktop's GuestPanel + the admin panel).

Real web server on loopback with real websocket guests, fixed-link guests
through a stand-in stream (no iroh), the real main window offscreen. No
mDNS, no OSC, a throwaway data folder: safe while VRChat is open. Exits 0 on
success. Optional: pass a folder to save screenshots (Neon and Midnight).

Covers:
  * the guests event lists every guest with an id and what a block holds
  * Disconnect: the page is told "kicked" and the socket closes; a rejoin
    from the same browser works (it isn't a block)
  * Block: told "blocked"; the same browser stays out (any address), the
    same internet address stays out (any browser) — but never this PC's own
    loopback, where every local guest comes from; others merely on that
    address stay connected; a second tab of the same browser goes too;
    the page, the password door and the websocket all refuse
  * the fixed link: blocked by browser and by iroh endpoint; an older page
    (no browser id) by its endpoint only
  * Unblock one, Unblock all
  * the admin panel: guest_list / blocked in its state, kick/block/unblock ops
  * no guest address in the log (friends send their log in)
  * the desktop: chip → panel under the chip; ✕ Disconnect; ⊘ Block asks in
    place (Cancel / confirm); Unblock; Esc and a click elsewhere close it
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # readable screenshots
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-kick-")
sys.path.insert(0, str(Path(__file__).parent.parent))

import aiohttp  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.store import Store  # noqa: E402
from vrc_parameter_relay.tunnel import Tunnel  # noqa: E402
from vrc_parameter_relay.ui.main_window import MainWindow  # noqa: E402
from vrc_parameter_relay.ui.theme import build_qss  # noqa: E402
from vrc_parameter_relay.ui.widgets import block_question  # noqa: E402
from vrc_parameter_relay.webserver import PASSWORD_HEADER, GuestServer  # noqa: E402

HOME = "203.0.113.7"       # TEST-NET addresses: never anyone real
ELSEWHERE = "198.51.100.9"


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


def bid(n: int) -> str:
    return f"{n:032x}"


class LogTap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list = []

    def emit(self, record) -> None:
        self.lines.append(record.getMessage())


class Guest:
    """One browser tab on the web link (websocket)."""

    def __init__(self, base: str, token: str, name: str, browser: str = "",
                 ip: str = "") -> None:
        self.url = f"{base}/ws?n={name}&k={token}" + (f"&b={browser}" if browser else "")
        self.headers = {"X-Forwarded-For": ip} if ip else {}

    async def join(self) -> dict:
        self.s = aiohttp.ClientSession()
        self.ws = await self.s.ws_connect(self.url, headers=self.headers)
        return await self.recv()

    async def recv(self, timeout: float = 5) -> dict:
        while True:
            msg = await asyncio.wait_for(self.ws.receive(), timeout)
            if msg.type != aiohttp.WSMsgType.TEXT:
                return {"t": "_closed"}
            data = json.loads(msg.data)
            if data.get("t") not in ("param_batch", "param"):
                return data

    async def sent_away(self) -> tuple:
        """(the denied message's why, closed afterwards?)"""
        why = None
        while True:
            data = await self.recv()
            if data["t"] == "denied":
                why = data.get("why")
            elif data["t"] == "_closed":
                return why, True

    async def leave(self) -> None:
        await self.ws.close()
        await self.s.close()


class FakeStream:
    """A fixed-link guest's stream as GuestServer sees it (fixed_link.GuestSocket)."""

    def __init__(self) -> None:
        self.sent: list = []
        self.closed = None
        self._q: asyncio.Queue = asyncio.Queue()

    async def send_json(self, obj) -> None:
        self.sent.append(obj)

    async def close(self, code: int = 0, reason: bytes = b"bye") -> None:
        if self.closed is None:
            self.closed = (code, reason)
        self._q.put_nowait(None)

    def __aiter__(self):
        return self._frames()

    async def _frames(self):
        while True:
            item = await self._q.get()
            if item is None:
                return
            yield item


def main() -> None:
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    tap = LogTap()
    logging.getLogger("vrc_parameter_relay").addHandler(tap)
    logging.getLogger("vrc_parameter_relay").setLevel(logging.DEBUG)

    store = Store()
    core = AppCore(store, StubLink())
    web = GuestServer(core, 0)
    web.start()
    deadline = time.time() + 10
    while not web.port and time.time() < deadline:
        time.sleep(0.05)
    check("web server up", bool(web.port))
    base = f"http://127.0.0.1:{web.port}"
    token = core.guest_token()
    events: list = []
    core.add_listener(lambda e: events.append(e) if e["t"] == "guests" else None)
    loop = asyncio.new_event_loop()
    run = loop.run_until_complete

    def latest() -> dict:
        return events[-1] if events else {"list": [], "blocked": []}

    def names() -> list:
        return [g["name"] for g in latest()["list"]]

    def blocked() -> list:
        return [b["name"] for b in latest()["blocked"]]

    def gid(name: str) -> int:
        return next(g["id"] for g in latest()["list"] if g["name"] == name)

    def entry(name: str) -> dict:
        return next(g for g in latest()["list"] if g["name"] == name)

    def settle(cond, timeout: float = 5) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            run(asyncio.sleep(0.02))
        return cond()

    def guest(name: str, browser: str = "", ip: str = "") -> Guest:
        return Guest(base, token, name, browser, ip)

    # -- the list ----------------------------------------------------------------
    anna, ben = guest("Anna", bid(1)), guest("Ben", bid(2))
    check("two guests join", run(anna.join())["t"] == "hello" and run(ben.join())["t"] == "hello")
    check("the guests event lists both, in order", settle(lambda: names() == ["Anna", "Ben"]),
          str(latest()))
    a = entry("Anna")
    check("an entry: id, via, what a block holds",
          isinstance(a["id"], int) and a["via"] == "web" and a["browser"] is True
          and a["address"] is False and a["same_address"] == [], str(a))
    check("still the old fields", latest()["count"] == 2 and latest()["names"] == names())

    # -- Disconnect ------------------------------------------------------------------
    web.kick_guest(gid("Anna"))
    check("Disconnect: the page hears 'kicked', then the socket closes",
          run(anna.sent_away()) == ("kicked", True))
    check("Disconnect: off the list", settle(lambda: names() == ["Ben"]))
    check("Disconnect isn't a block", blocked() == [])
    anna2 = guest("Anna", bid(1))
    check("Disconnect: the same browser can come straight back", run(anna2.join())["t"] == "hello")
    web.kick_guest(424242)   # long gone: nothing happens
    check("Disconnect of someone who left: nothing", settle(lambda: names() == ["Ben", "Anna"]))

    # -- Block, on this PC's own address (loopback) -----------------------------------
    web.block_guest(gid("Ben"))
    check("Block: the page hears 'blocked', then the socket closes",
          run(ben.sent_away()) == ("blocked", True))
    check("Block: listed as blocked", settle(lambda: blocked() == ["Ben"] and "Ben" not in names()))
    ben2 = guest("Ben", bid(2))
    check("Block: the same browser is refused", run(ben2.join()) == {"t": "denied", "why": "blocked"})
    ben3 = guest("Ben", bid(3))
    check("Block: loopback is never held (every local guest comes from it)",
          run(ben3.join())["t"] == "hello")

    # -- Block, on a forwarded internet address --------------------------------------
    cara, dan = guest("Cara", bid(4), HOME), guest("Dan", bid(5), HOME)
    run(cara.join()), run(dan.join())
    check("same address: each sees the other", settle(
        lambda: "Dan" in names() and entry("Cara")["same_address"] == ["Dan"]
        and entry("Dan")["same_address"] == ["Cara"] and entry("Cara")["address"] is True),
        str(latest()["list"]))
    check("same address, different PCs on loopback aren't 'same address'",
          entry("Anna")["same_address"] == [])
    web.block_guest(gid("Cara"))
    check("Block by address: told 'blocked'", run(cara.sent_away()) == ("blocked", True))
    check("others on that address stay connected",
          settle(lambda: "Cara" not in names()) and "Dan" in names()
          and not dan.ws.closed)
    check("same address, a new browser: refused",
          run(guest("Cara", bid(6), HOME).join()) == {"t": "denied", "why": "blocked"})
    check("same browser, a new address: refused",
          run(guest("Cara", bid(4), ELSEWHERE).join()) == {"t": "denied", "why": "blocked"})
    check("someone else elsewhere: welcome",
          run(guest("Fay", bid(7), ELSEWHERE).join())["t"] == "hello")

    async def page(headers: dict) -> tuple:
        async with aiohttp.ClientSession() as s:
            async with s.get(base + "/", headers=headers) as r:
                return r.status, await r.text()
    status, text = run(page({"X-Forwarded-For": HOME}))
    check("the page itself refuses that address", status == 403 and "blocked you" in text,
          f"{status} {text[:80]}")
    status, _ = run(page({"X-Forwarded-For": ELSEWHERE}))
    check("...and still opens the door for another one", status == 401)
    status, text = run(page({"X-Forwarded-For": HOME, PASSWORD_HEADER: "whatever"}))
    check("the password door says 'blocked'", status == 403 and text == "blocked")
    check("no guest address in the log",
          not any(HOME in line for line in tap.lines), "\n".join(tap.lines[-8:]))
    check("the log names who was blocked and by what",
          any("blocked Cara (ip + browser)" in line for line in tap.lines))

    # -- two tabs of one browser --------------------------------------------------------
    gus1, gus2 = guest("Gus", bid(8)), guest("Gus", bid(8))
    run(gus1.join()), run(gus2.join())
    settle(lambda: names().count("Gus") == 2)
    web.block_guest(gid("Gus"))
    check("Block: that browser's other tab goes too",
          run(gus1.sent_away()) == ("blocked", True) and run(gus2.sent_away()) == ("blocked", True))
    check("...listed once", settle(lambda: blocked() == ["Ben", "Cara", "Gus"]
                                   and "Gus" not in names()))

    # -- Unblock --------------------------------------------------------------------------
    cara_block = next(b["id"] for b in latest()["blocked"] if b["name"] == "Cara")
    web.unblock(cara_block)
    check("Unblock one", settle(lambda: blocked() == ["Ben", "Gus"]))
    check("...they can come back", run(guest("Cara", bid(6), HOME).join())["t"] == "hello")
    web.unblock()
    check("Unblock all", settle(lambda: blocked() == []))
    check("...everyone can come back", run(guest("Ben", bid(2)).join())["t"] == "hello"
          and run(guest("Gus", bid(8)).join())["t"] == "hello")

    # -- the fixed link -------------------------------------------------------------------
    def fixed(name: str, peer: str, browser: str = "") -> tuple:
        """Join over a stand-in stream on the server's own loop."""
        async def make():
            return FakeStream()
        stream = asyncio.run_coroutine_threadsafe(make(), web.loop).result(5)
        join = {"t": "join", "k": token, "n": name, "v": 1}
        if browser:
            join["b"] = browser
        done = asyncio.run_coroutine_threadsafe(
            web.serve_fixed_guest(stream, join, peer), web.loop)
        settle(lambda: stream.sent or done.done())
        return stream, done

    iris, iris_done = fixed("Iris", "a" * 64, bid(9))
    check("fixed link: joins", iris.sent and iris.sent[0]["t"] == "hello")
    check("fixed link: listed via 'fixed', no address, a browser",
          settle(lambda: "Iris" in names()) and entry("Iris")["via"] == "fixed"
          and entry("Iris")["address"] is False and entry("Iris")["browser"] is True)
    web.block_guest(gid("Iris"))
    check("fixed link Block: 'blocked', and the stream's close says so",
          settle(lambda: iris.closed is not None)
          and {"t": "denied", "why": "blocked"} in iris.sent
          and iris.closed == (5, b"denied blocked"), str((iris.sent[-1:], iris.closed)))
    check("fixed link: the session ends", settle(iris_done.done))
    for desc, peer, browser in (("same endpoint, new browser", "a" * 64, bid(10)),
                                ("new endpoint, same browser", "b" * 64, bid(9))):
        stream, _ = fixed("Iris", peer, browser)
        check(f"fixed link Block holds: {desc}",
              stream.sent == [{"t": "denied", "why": "blocked"}]
              and stream.closed == (5, b"denied blocked"), str((stream.sent, stream.closed)))
    jo, jo_done = fixed("Jo", "c" * 64, bid(11))
    check("fixed link: someone else gets in", jo.sent[0]["t"] == "hello")
    web.kick_guest(gid("Jo"))
    check("fixed link Disconnect: 'kicked'", settle(lambda: jo.closed is not None)
          and {"t": "denied", "why": "kicked"} in jo.sent and jo.closed == (5, b"denied kicked"))
    old, _ = fixed("Old", "d" * 64)
    check("an older page (no browser id): nothing but its endpoint to hold",
          settle(lambda: "Old" in names()) and entry("Old")["browser"] is False
          and entry("Old")["address"] is False)
    web.block_guest(gid("Old"))
    settle(lambda: old.closed is not None)
    again, _ = fixed("Old", "d" * 64)
    check("...held by its endpoint", again.sent == [{"t": "denied", "why": "blocked"}])
    fresh, _ = fixed("Old", "e" * 64)
    check("...and a reload (a new endpoint) gets back in", fresh.sent[0]["t"] == "hello")
    web.unblock()
    settle(lambda: blocked() == [])

    # -- the admin panel --------------------------------------------------------------------
    async def admin_session():
        s = aiohttp.ClientSession()
        ws = await s.ws_connect(f"{base}/ws?admin=1&k={core.admin_token()}")
        first = json.loads((await asyncio.wait_for(ws.receive(), 5)).data)

        async def op(name, **kw):
            await ws.send_json({"op": name, **kw})
            error = None
            while True:
                msg = json.loads((await asyncio.wait_for(ws.receive(), 5)).data)
                if msg["t"] == "error":
                    error = msg["msg"]
                elif msg["t"] == "admin_state" and msg.get("for") == name:
                    return msg, error
        return s, ws, first, op

    s, aws, first, op = run(admin_session())
    check("admin state: the guest list and the blocked list",
          [g["name"] for g in first["guest_list"]] == names() and first["blocked"] == []
          and "guest_names" not in first)
    kim = guest("Kim", bid(12), ELSEWHERE)
    run(kim.join())
    settle(lambda: "Kim" in names())
    state, error = run(op("kick_guest", id=gid("Kim")))
    check("admin Disconnect", error is None and run(kim.sent_away()) == ("kicked", True)
          and "Kim" not in [g["name"] for g in state["guest_list"]])
    kim = guest("Kim", bid(12), ELSEWHERE)
    run(kim.join())
    settle(lambda: "Kim" in names())
    state, error = run(op("block_guest", id=gid("Kim")))
    check("admin Block: in the reply's blocked list",
          error is None and [b["name"] for b in state["blocked"]] == ["Kim"])
    check("admin Block: sent away", run(kim.sent_away()) == ("blocked", True))
    state, error = run(op("block_guest", id=424242))
    check("admin Block of someone gone: says so", error == "That guest already left.")
    state, error = run(op("unblock_guest", id=state["blocked"][0]["id"]))
    check("admin Unblock", error is None and state["blocked"] == [])
    run(aws.close()), run(s.close())

    # -- the confirmation's words -------------------------------------------------------------
    title, text, also = block_question({"name": "Cara", "address": True, "browser": True,
                                        "same_address": ["Dan"]})
    check("words: title", title == "Block Cara?")
    check("words: address + browser",
          "from this browser or this internet address" in text and "restart the app" in text)
    check("words: who else is on that address", "Dan" in also and "stay connected" in also)
    check("words: browser only (fixed link)", "rejoin from this browser until" in
          block_question({"name": "Iris", "browser": True})[1])
    check("words: an older page", "reload lets them back in" in
          block_question({"name": "Old"})[1] and block_question({"name": "Old"})[2] == "")

    # -- the desktop window ----------------------------------------------------------------------
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss("neon"))
    window = MainWindow(core, Tunnel(store), web)
    window.resize(1150, 700)
    window.show()
    panel = window.guest_panel

    def pump(ms: int = 150) -> None:
        end = time.time() + ms / 1000
        while time.time() < end:
            app.processEvents()
            run(asyncio.sleep(0.005))

    def buttons(text: str) -> list:
        return [b for b in panel.findChildren(QPushButton) if b.isVisible() and b.text() == text]

    def labels(name: str) -> list:
        return [lb.text() for lb in panel.findChildren(QLabel)
                if lb.isVisible() and lb.objectName() == name]

    def after_list(cond, ms: int = 3000) -> bool:
        end = time.time() + ms / 1000
        while time.time() < end:
            pump(30)
            if cond():
                return True
        return cond()

    core.emit(dict(latest()))   # the window joined after the last change
    pump()
    check("desktop: hidden at the start", not panel.isVisible())
    QTest.mouseClick(window.guest_chip, Qt.LeftButton)
    pump()
    check("desktop: the chip opens the panel", panel.isVisible())
    chip_bottom = window.guest_chip.mapTo(window, window.guest_chip.rect().bottomLeft()).y()
    check("desktop: under the chip, inside the window",
          panel.y() > chip_bottom and window.rect().contains(panel.geometry()),
          f"{panel.geometry()} chip bottom {chip_bottom}")
    def tall_enough() -> bool:
        lay = panel.layout()
        need = (lay.totalHeightForWidth(panel.width()) if lay.hasHeightForWidth()
                else lay.totalSizeHint().height())
        return panel.height() >= need - 1 and panel.height() > 60
    check("desktop: tall enough for its rows", tall_enough(), str(panel.geometry()))
    check("desktop: a row per guest", labels("GuestName") == names()
          and len(buttons("✕ Disconnect")) == len(names()) == len(buttons("⊘ Block")),
          str(labels("GuestName")))
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
        window.grab().save(str(shots / "guests_list_neon.png"))

    leo = guest("Leo", bid(13), ELSEWHERE)
    run(leo.join())
    check("desktop: the open panel follows a join", after_list(lambda: "Leo" in labels("GuestName")))
    row = labels("GuestName").index("Leo")
    buttons("✕ Disconnect")[row].click()
    check("desktop ✕ Disconnect: Leo is told 'kicked'", run(leo.sent_away()) == ("kicked", True))
    check("desktop: ...and leaves the list", after_list(lambda: "Leo" not in labels("GuestName")))

    leo = guest("Leo", bid(13), ELSEWHERE)
    run(leo.join())
    after_list(lambda: "Leo" in labels("GuestName"))
    buttons("⊘ Block")[labels("GuestName").index("Leo")].click()
    pump()
    check("desktop ⊘ Block asks first, in place", panel.isVisible()
          and labels("GuestAsk") == ["Block Leo?"] and not buttons("✕ Disconnect")
          and not leo.ws.closed, str(labels("GuestAsk")))
    check("desktop: the question says what it holds",
          any("this browser or this internet address" in t for t in labels("GuestNote")))
    check("desktop: the question fits its words", tall_enough(), str(panel.geometry()))
    if shots:
        window.grab().save(str(shots / "guests_block_ask_neon.png"))
    buttons("Cancel")[0].click()
    pump()
    check("desktop Cancel: back to the list, nobody blocked",
          "Leo" in labels("GuestName") and blocked() == [])
    buttons("⊘ Block")[labels("GuestName").index("Leo")].click()
    pump()
    buttons("⊘ Block")[0].click()   # the question's own Block
    check("desktop confirm: Leo is told 'blocked'", run(leo.sent_away()) == ("blocked", True))
    check("desktop: Leo moves to the blocked list",
          after_list(lambda: labels("GuestBlockedName") == ["Leo"]
                     and "Leo" not in labels("GuestName")), str(labels("GuestBlockedName")))
    if shots:
        window.grab().save(str(shots / "guests_blocked_neon.png"))
        app.setStyleSheet(build_qss("broker"))
        pump()
        window.grab().save(str(shots / "guests_blocked_midnight.png"))
        app.setStyleSheet(build_qss("neon"))
        pump()

    # the guest Block is asking about leaves meanwhile: back to the list
    mo = guest("Mo", bid(14), "198.51.100.20")   # not Leo's: that one is blocked now
    check("desktop: Mo joins", run(mo.join())["t"] == "hello")
    after_list(lambda: "Mo" in labels("GuestName"))
    buttons("⊘ Block")[labels("GuestName").index("Mo")].click()
    pump()
    run(mo.leave())
    check("desktop: asked about someone who left — back to the list",
          after_list(lambda: not labels("GuestAsk") and "Mo" not in labels("GuestName")))

    buttons("Unblock")[0].click()
    check("desktop Unblock", after_list(lambda: labels("GuestBlockedName") == [])
          and blocked() == [])

    QTest.keyClick(panel, Qt.Key_Escape)
    pump()
    check("desktop: Esc closes it", not panel.isVisible())
    QTest.mouseClick(window.guest_chip, Qt.LeftButton)
    pump()
    QTest.mouseClick(window.guest_chip, Qt.LeftButton)
    pump()
    check("desktop: the chip again closes it", not panel.isVisible())
    QTest.mouseClick(window.guest_chip, Qt.LeftButton)
    pump()
    QTest.mouseClick(window.centralWidget(), Qt.LeftButton)
    pump()
    check("desktop: a click elsewhere closes it", not panel.isVisible())

    print("\nall checks passed", flush=True)
    os._exit(0)   # the web server's thread and open guests: no slow teardown


if __name__ == "__main__":
    main()
