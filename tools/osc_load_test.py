"""Hermetic test: a VRChat that streams thousands of values a second.

Avatars with contacts, GPS or face tracking do. Checks what keeps that cheap,
and that nothing gets lost or mixed up over it:

  * the OSC reader: one thread, every value in the order it was sent, and a
    burst that arrives while it's busy waits instead of getting lost
  * the window: a single flip shows at once; under load the values come in
    batches with the newest one each, and an event keeps its place among them
  * the guest server: a batch wakes its loop once, and guests get the newest
    value of each parameter

No VRChat, no mDNS. Exits 0 on success.
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-load-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent))

from PySide6.QtCore import QCoreApplication  # noqa: E402
from pythonosc.osc_message_builder import OscMessageBuilder  # noqa: E402

from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.osc_link import VrcLink  # noqa: E402
from vrc_parameter_relay.store import Store  # noqa: E402
from vrc_parameter_relay.ui.main_window import CoreBridge  # noqa: E402
from vrc_parameter_relay.webserver import GuestServer  # noqa: E402


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f"  [{detail}]" if detail else ""), flush=True)
        os._exit(1)
    print(f"OK   {desc}", flush=True)


def wait_for(cond, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


def param(name: str, value) -> dict:
    return {"t": "param", "name": name, "ptype": "Int", "value": value}


def reader() -> None:
    link = VrcLink(Store())
    got: list[int] = []
    threads: set[int] = set()

    def on_param(_name: str, _ptype: str, value: int) -> None:
        if not got:
            time.sleep(0.4)     # busy with something while the rest arrives
        threads.add(threading.get_ident())
        got.append(value)

    link.on_param = on_param
    link._start_osc_server()    # the receiving half only: nothing is announced
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    total = 2000
    for i in range(total):
        msg = OscMessageBuilder("/avatar/parameters/GPS/Position_SenderLocalPositionX")
        msg.add_arg(i)
        sender.sendto(msg.build().dgram, ("127.0.0.1", link.osc_port))
    wait_for(lambda: len(got) >= total)
    check("a burst while the reader is busy arrives completely", len(got) == total,
          f"{len(got)} of {total}")
    check("...in the order it was sent", got == list(range(total)))
    check("...and one thread read all of it", len(threads) == 1, str(len(threads)))
    link._osc_server.shutdown()
    link._osc_server.server_close()


def window() -> None:
    app = QCoreApplication(sys.argv[:1])
    bridge = CoreBridge()
    seen: list[dict] = []
    bridge.event.connect(seen.append)

    def pump(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            time.sleep(0.002)

    def from_a_thread(fn) -> None:
        worker = threading.Thread(target=fn)
        worker.start()
        while worker.is_alive():
            app.processEvents()
        worker.join()

    bridge.post(param("Hat", 1))
    check("a single flip shows at once",
          seen == [{"t": "params", "values": {"Hat": ("Int", 1)}}], str(seen))
    pump(0.15)
    bridge.post(param("Hat", 0))
    check("...the next one too", len(seen) == 2 and seen[1]["values"] == {"Hat": ("Int", 0)},
          str(seen))
    pump(0.15)

    seen.clear()
    began = time.time()

    def stream() -> None:
        for i in range(4000):
            bridge.post(param(f"P{i % 40}", i))
            if i % 20 == 0:
                time.sleep(0.001)

    from_a_thread(stream)
    pump(0.15)
    most = (time.time() - began) * 1000 / CoreBridge.BATCH_MS + 2
    check("under load the values come in batches", 1 < len(seen) <= most,
          f"{len(seen)} events, at most {most:.0f}")
    shown: dict = {}
    for event in seen:
        shown.update(event["values"])
    check("...and end on the newest of each",
          shown == {f"P{i % 40}": ("Int", i) for i in range(3960, 4000)}, str(shown))

    seen.clear()

    def switch() -> None:
        bridge.post(param("A", 1))
        bridge.post(param("A", 2))
        bridge.post({"t": "params_reset", "params": {}})
        bridge.post(param("A", 3))

    from_a_thread(switch)
    pump(0.15)
    kinds = [e["t"] for e in seen]
    at = kinds.index("params_reset")
    check("what came before another event stays before it, the rest after it",
          kinds.count("params_reset") == 1
          and [e["values"]["A"][1] for e in seen[:at]][-1:] == [2]
          and [e["values"]["A"][1] for e in seen[at + 1:]] == [3], str(seen))


def guests() -> None:
    store = Store()

    class NoLink:
        on_param = on_avatar = on_full_sync = on_status = None

        def send_param(self, *_args) -> bool:
            return True

    web = GuestServer(AppCore(store, NoLink()), 0)

    class Loop:
        """Stands in for the server's asyncio loop; runs nothing by itself."""
        def __init__(self) -> None:
            self.calls: list = []
            self.later: list = []

        def call_soon_threadsafe(self, fn, *args) -> None:
            self.calls.append((fn, args))

        def call_later(self, _delay: float, fn) -> object:
            self.later.append(fn)
            return fn

    web.loop = loop = Loop()
    for i in range(1000):
        web._core_event(param(f"P{i % 10}", i))
    check("a thousand values wake the guest server once", len(loop.calls) == 1,
          str(len(loop.calls)))
    fn, args = loop.calls.pop()
    fn(*args)
    check("...the newest of each wait for the next batch", len(loop.later) == 1
          and web._param_pending == {f"P{i % 10}": (i, "Int") for i in range(990, 1000)},
          str(web._param_pending))
    loop.later.pop()()
    check("...and are gone once it's sent", web._param_pending == {})
    web._core_event(param("P1", 5))
    check("the next value starts a new batch", len(loop.calls) == 1)

    def closing(_fn, *_args) -> None:
        raise RuntimeError("Event loop is closed")

    web._param_pending.clear()
    loop.call_soon_threadsafe = closing
    web._core_event(param("P1", 6))
    check("a server that's closing drops it quietly", web._param_pending == {})


def main() -> None:
    reader()
    window()
    guests()
    print("ALL OK", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
