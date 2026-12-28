"""What the relay announces on mDNS, seen from VRChat's side.

VRChat's library (vrc-oscquery-lib, MeaModDiscovery.cs) takes the first
address of an announcement and tries no other, and ignores a service name it
already knows until that one says goodbye. The order of the addresses on the
wire is random, so this checks what has to hold whatever comes first:

  * every announced address answers HOST_INFO, and OSC sent where HOST_INFO
    says arrives — same PC, and with "VRChat on another device" on
  * same PC: only 127.0.0.1; other devices: only the LAN address
  * every start (a restart after changed settings too) has a name of its own
  * a clean stop says goodbye
  * other OSC programs on 127.0.0.1 are found next to it, each on its port
  * a flip in VRChat then comes out of Find

mDNS stays on the loopback interface under throwaway service types: safe to
run while VRChat or other OSC programs are open. Exits 0 on success.
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = tempfile.mkdtemp(prefix="vrcpr-announce-")

from pythonosc.dispatcher import Dispatcher  # noqa: E402
from pythonosc.osc_server import ThreadingOSCUDPServer  # noqa: E402
from pythonosc.udp_client import SimpleUDPClient  # noqa: E402
from zeroconf import ServiceBrowser, ServiceInfo, Zeroconf  # noqa: E402

from vrc_parameter_relay import osc_link  # noqa: E402
from vrc_parameter_relay.core import AppCore  # noqa: E402
from vrc_parameter_relay.finder import LISTEN_SECONDS  # noqa: E402
from vrc_parameter_relay.store import Store  # noqa: E402

RUN = secrets.token_hex(3)
JSON_TYPE = f"_rly{RUN}._tcp.local."
UDP_TYPE = f"_rly{RUN}._udp.local."
SOCKET = "VF_AbCdEf12_Socket"
PREFIX = "/avatar/parameters/"


def loopback_zeroconf() -> Zeroconf:
    return Zeroconf(interfaces=["127.0.0.1"])


osc_link.OSCJSON_TYPE = JSON_TYPE
osc_link.OSCUDP_TYPE = UDP_TYPE
osc_link.Zeroconf = loopback_zeroconf


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f"  [{detail}]" if detail else ""), flush=True)
        os._exit(1)  # servers and mDNS threads are still running
    print(f"OK   {desc}", flush=True)


def wait_for(cond, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return bool(cond())


class Seen:
    """Everything announced under our throwaway type: name -> (addresses, port)."""

    def __init__(self) -> None:
        self.services: dict[str, tuple[list[str], int]] = {}
        self.zc = loopback_zeroconf()
        self.browser = ServiceBrowser(self.zc, JSON_TYPE, self)

    def add_service(self, zc: Zeroconf, svc_type: str, name: str) -> None:
        info = zc.get_service_info(svc_type, name, timeout=3000)
        if info and info.port:
            self.services[name.removesuffix("." + svc_type)] = (
                info.parsed_addresses(), info.port)

    update_service = add_service

    def remove_service(self, zc: Zeroconf, svc_type: str, name: str) -> None:
        self.services.pop(name.removesuffix("." + svc_type), None)

    def relays(self) -> list[str]:
        return [n for n in self.services if n.startswith(osc_link.APP_NAME)]


def host_info(address: str, port: int) -> dict:
    try:
        with urllib.request.urlopen(f"http://{address}:{port}/?HOST_INFO", timeout=3) as r:
            return json.load(r)
    except OSError as exc:
        return {"error": str(exc)}


def every_address_works(what: str, seen: Seen, name: str, link: osc_link.VrcLink) -> None:
    addresses, port = seen.services[name]
    got: list = []
    before, link.on_param = link.on_param, lambda n, t, v: got.append(n)
    for i, address in enumerate(addresses):
        info = host_info(address, port)
        check(f"{what}: announced address {i + 1} of {len(addresses)} answers HOST_INFO",
              "OSC_PORT" in info, info.get("error", ""))
        SimpleUDPClient(info["OSC_IP"], info["OSC_PORT"]).send_message(f"{PREFIX}P{i}", True)
        check(f"{what}: OSC sent where it says arrives", wait_for(lambda: f"P{i}" in got, 3))
        check(f"{what}: HOST_INFO carries the announced name", info["NAME"] == name, info["NAME"])
    link.on_param = before


class OtherApp:
    """Another OSC program on this PC (OscGoesPurrr, face tracking, ...)."""

    def __init__(self, name: str) -> None:
        self.got: list = []
        dispatcher = Dispatcher()
        dispatcher.set_default_handler(lambda address, *args: self.got.append(args[0]))
        self.osc = ThreadingOSCUDPServer(("127.0.0.1", 0), dispatcher)
        body = json.dumps({"NAME": name, "OSC_IP": "127.0.0.1",
                           "OSC_PORT": self.osc.server_address[1]}).encode()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        for server in (self.osc, self.http):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        self.zc = loopback_zeroconf()
        self.zc.register_service(ServiceInfo(
            JSON_TYPE, f"{name}.{JSON_TYPE}", addresses=[socket.inet_aton("127.0.0.1")],
            port=self.http.server_address[1], server=f"{name.lower()}-{RUN}.local."))


def main() -> None:
    lan = osc_link._local_ip()
    seen = Seen()
    store = Store()
    link = osc_link.VrcLink(store)
    core = AppCore(store, link)

    # -- same PC (default) --------------------------------------------------
    link.start()
    check("the relay is announced", wait_for(lambda: seen.relays()))
    first = seen.relays()[0]
    check("same PC: only 127.0.0.1 is announced, the one address it listens on",
          seen.services[first][0] == ["127.0.0.1"], str(seen.services[first][0]))
    every_address_works("same PC", seen, first, link)

    # -- next to other OSC programs, then Find --------------------------------
    others = [OtherApp("AppA"), OtherApp("AppB")]
    check("other OSC programs are found next to it",
          wait_for(lambda: {"AppA", "AppB", first} <= set(seen.services)))
    check("each on a port of its own",
          len({port for _a, port in seen.services.values()}) == 3)
    streams = []
    for addresses, port in seen.services.values():
        info = host_info(addresses[0], port)
        streams.append(SimpleUDPClient(info["OSC_IP"], info["OSC_PORT"]))

    def vrchat_sends(value: bool) -> None:
        for stream in streams:
            stream.send_message(PREFIX + SOCKET, value)
        time.sleep(0.15)

    vrchat_sends(False)
    core.finder.start()
    time.sleep(LISTEN_SECONDS + 0.2)
    for value in (True, False, True):
        vrchat_sends(value)
    found = [(c["name"], c["changes"]) for c in core.finder.candidates()]
    check("a socket flipped in VRChat comes out of Find", found == [(SOCKET, 3)], str(found))
    check("the other programs got every value too",
          all(app.got == [False, True, False, True] for app in others),
          str([app.got for app in others]))
    core.finder.stop()

    # -- a name of its own per start, goodbye on stop -----------------------
    store.set("osc_remote", True)
    link.restart()
    check("a restart says goodbye under the old name", wait_for(lambda: first not in seen.services))
    check("...and comes back under a new one", wait_for(lambda: seen.relays()))
    second = seen.relays()[0]
    check("the names differ", second != first, second)

    # -- VRChat on another device -------------------------------------------
    if lan:
        check("other devices: only the LAN address is announced",
              seen.services[second][0] == [lan], str(len(seen.services[second][0])))
    every_address_works("other devices", seen, second, link)
    real_local_ip, osc_link._local_ip = osc_link._local_ip, lambda: None
    check("other devices, no network: falls back to 127.0.0.1",
          link._announce_address() == "127.0.0.1")
    osc_link._local_ip = real_local_ip

    link.stop()
    check("stopping says goodbye", wait_for(lambda: not seen.relays()))
    check("...and the other programs stay", {"AppA", "AppB"} <= set(seen.services))
    print("ALL OK", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
