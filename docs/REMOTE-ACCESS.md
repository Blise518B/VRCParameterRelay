# Your own address — a permanent share link on your own domain

The Share button's quick tunnel is fine for a one-off: click, get a random
`https://something-random.trycloudflare.com` URL, hand it over. But the URL
changes every run and it dies when the app closes.

If you have a domain, you can share on **your own address instead —
`https://relay.example.com`, the same link forever.**

## In the app: one field

**Share → Your own address** → type `https://relay.example.com` → Enter.

That's all the app needs. From then on:

* no tunnel is started — the link you hand out **is** that address;
* guests see a **password door** the first time (the password is shown right
  under the link) and their browser stays signed in for a month;
* the app's web server opens to your LAN on port **3080**, so whatever routes
  your address to this PC can reach it. Windows may ask whether to let the
  app through the firewall — allow it on **private** networks.

The hint under the field shows exactly where to point your address
(`http://<this PC's LAN IP>:3080`). Empty the field to go back to the tunnel.

Typing just `relay.example.com` means `https://`. A plain `http://` address
works too, but the app warns you: the password then crosses the internet
unencrypted.

The rest of this page is about the part outside the app — **getting your
address to this PC.** Pick one.

---

## A. Cloudflare Tunnel (recommended)

No port forwarding, works behind carrier-grade NAT / DS-Lite, HTTPS for
free, and guests never see your home IP. Needs the domain's DNS on
Cloudflare (the free plan is enough).

1. In the Cloudflare dashboard, open **Zero Trust → Networks → Tunnels** and
   create a tunnel (type *cloudflared*). Menu names move around now and then
   — look for "Tunnels".
2. Install the connector on **this PC** with the command Cloudflare shows
   you. It runs as a Windows service, so it starts with the PC.
3. Add a **public hostname** (newer dashboards may call it a *published
   application route*): subdomain `relay`, your domain, service type
   **HTTP**, URL **`localhost:3080`**.
4. In the app: **Your own address** = `https://relay.example.com`.

The admin panel stays unreachable through the tunnel — the app refuses
anything that arrives through a proxy.

## B. A reverse proxy you already run

You have a box on the LAN (NAS, Pi, …) that already terminates HTTPS for
your other services, and your router forwards port 443 to it.

```
guest's phone
      │  https://avatar.example.de   (no secret in the address)
      ▼
   your router  ── port 443 (the only thing open) ──▶  reverse proxy
                                                            │  http, LAN only
                                                            ▼
                                              this app on the gaming PC :3080
```

**DNS:** one dynamic A record tracks the house (most routers update one),
every service is a CNAME onto it:

| Name | Type | Value | TTL |
|---|---|---|---|
| `home` | A | *(your router's DynDNS updates this)* | 60 |
| `avatar` | CNAME | `home.example.de` | 300 |

**Router:** 443 (and 80 if your proxy issues certificates over HTTP-01) →
the proxy machine. **Give the PC a fixed address** (a DHCP reservation) —
otherwise a lease change silently points the proxy at the wrong machine.
**Do not forward the app's port.** Needs a real public IPv4; behind
carrier-grade NAT / DS-Lite use option A.

**Caddy example:**

```caddyfile
avatar.example.de {
	# Only this app's own GUEST routes exist here. Everything else —
	# scanners probing /wp-login.php, /.env — and, deliberately, /admin —
	# is answered here and never reaches the PC.
	@app path / /ws /health /favicon.ico /static/* /fonts/*
	@notget not method GET

	handle @notget {
		respond 405        # the app has no POST/PUT/DELETE surface
	}

	handle @app {
		request_body {
			max_size 8KB   # no route reads a body; this is a backstop
		}
		reverse_proxy 192.168.1.50:3080 {
			# Overwrite, never append: a client can send its own
			# X-Forwarded-For. {remote_host} is who really connected.
			header_up X-Forwarded-For {remote_host}
		}
	}

	handle {
		respond 404
	}
}
```

Replace the hostname and `192.168.1.50:3080` with your own. Reload Caddy
**after** the DNS record is live, so the certificate can be issued. Caddy
will warn *"Unnecessary header_up X-Forwarded-For"*
— keep the line anyway; it replaces the header instead of appending to it.

Using nginx/Traefik instead? Pass WebSocket upgrades through, don't buffer
the response, and set `X-Forwarded-For` to the real client address.

**Optional — lock the app's port to the proxy** (elevated PowerShell):

```powershell
New-NetFirewallRule -DisplayName "VRC Parameter Relay (from proxy)" -Direction Inbound -Protocol TCP -LocalPort 3080 -RemoteAddress 192.168.1.10 -Action Allow
```

**Optional — a page for when the app is off.** With nothing running on the
PC the proxy has nowhere to forward and guests get its bare error page.
`docs/caddy-offline-block.txt` holds a ready `handle_errors` block — paste
it inside the site block. It says the relay isn't running, checks `/health`
every 5 seconds and loads the board by itself the moment the app comes up.
(Source: `vrc_parameter_relay/web/offline.html`; regenerate the snippet
with `tools/make_offline_block.py`.)

## C. Plain port forward (testing only)

Forward port 3080 on the router to this PC and enter
`http://your-ddns-name:3080`. It works, but there is no HTTPS: the password
travels in the clear and the app's own web server faces the open internet.
Fine to try things out; use A or B for real.

---

## How guests get in

**The address itself carries no secret.** It shows a password door; the
guest types the password once and their browser keeps a cookie for a month.

That is not decoration: **your hostname is public the moment it has a
certificate** — every certificate lands in public Certificate Transparency
logs, and bots probe new names from those logs within minutes. "Nobody knows
the address" was never protection; the password is. Keeping the secret out
of the URL also keeps it out of proxy logs, browser history, screenshares
and every chat the link is forwarded into.

| Button (Share window) | What it does |
|---|---|
| **Copy** (address) | the clean link — what you hand out |
| **Copy** (password) | the password; say it or paste it |
| **New password** | future sign-ins need the new one; people already signed in stay in |
| **Copy one-click link** | carries the token, skips the password. The app plants the cookie and strips it from the address bar on arrival — but it is a live secret while it sits in a chat |
| **Reset link** | new token: ends every session everywhere, one-click links included |

## What protects it

| Layer | What it stops |
|---|---|
| Password door on the bare address | anyone who found the hostname in a transparency log |
| Token / cookie gate | every route except `/health` and static assets |
| Cookie (`HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS) | the secret never enters a URL, a log or a history |
| **8 wrong passwords or tokens → 15 min block, per address** | one visitor guessing (~150 million password combinations) |
| **30 wrong passwords a minute across everyone → new sign-ins pause** | guessing from many addresses at once — it caps the whole world at ~43,000 guesses a day, years for the full space. Signed-in guests never notice: their cookie doesn't ask for the password |
| Admin panel LAN-only | anything arriving through a tunnel, a proxy or a forwarded port is refused `/admin`, even with the admin link |
| 32 guests / 40 messages per second each | one client hogging the board |
| 16 KB WebSocket cap, no `Infinity`/`NaN` | malformed or oversized guest messages |
| **Reset link** | one click revokes every link ever handed out and drops everyone |

The per-address block needs the guest's real address. Behind a tunnel or
proxy every guest arrives from the proxy, so the app believes
`X-Forwarded-For` — but only from this machine or the LAN (where a tunnel or
proxy runs), never from a peer on the internet, and it takes the entry the
proxy added itself. A proxy outside your LAN can be listed in `settings.json`
as `trusted_proxy`. If a setup ever lets someone fake that address (some
routers make every forwarded connection look like it comes from the router
itself), the per-everyone cap above still holds.

**Guests can only do what the board offers** — the controls you placed,
never off-board parameters; locked categories are read-only.

**One trade-off with B and C:** your hostname resolves to your home IP, so
anyone you share the link with can see it. Option A hides it.

---

## Headless: the same settings without the Share window

`--headless` runs the relay with no window (a server, a Docker container, a
Linux box without a desktop). It reads the same `settings.json` the window
writes.

**The easy way: the admin panel.** The log prints the admin link. Its
**⚙ Settings** has everything from the Share window and Link settings: how
friends reach your board (fixed link, Cloudflare, ngrok, your own address),
the password, guest names, Reset link, the web server's port, and the
VRChat connection (another device, fixed OSC ports). Changes apply right
away: no restart, and the log prints the new links.

The admin panel never answers through the public link (unless
`admin_public` is on). By default it's on **this machine only** — on a box
without a screen, open it from another computer by setting
`"web_lan": true` in `settings.json` once (or its switch in ⚙ Settings /
Link settings → *Network & ports*); the log then prints a LAN admin link.
An own address (`public_url`) opens the web server to the LAN anyway.

**Or edit the file:**

1. Start it once with `--headless` (the Windows exe, the AppImage, or
   `python -m vrc_parameter_relay`) and stop it again. The first start writes
   a complete `settings.json`, with a fresh password and tokens.
2. Edit the file **while the relay is stopped**. A running relay rewrites it
   whenever a setting changes, so edits made in the meantime can be lost.
3. Start it again. Sharing starts on its own, and the log prints the address,
   password, one-click link and admin link.

**Where the file is:** `%APPDATA%\VRCParameterRelay\settings.json` on
Windows, `~/.config/VRCParameterRelay/settings.json` on Linux, or the folder
in `VRC_PARAMETER_RELAY_DATA_DIR` if that's set. In Docker, set that variable
and mount the folder as a volume, so boards and settings survive the
container.

| Key | What it does | In the window |
|---|---|---|
| `public_url` | Your own address, e.g. `"https://relay.example.com"`. Set: no tunnel or fixed link, and the web server listens on **all interfaces** (IPv4 and IPv6), so a reverse proxy on another machine can reach it. `""` = share through `share_method` instead | Share → Your own address |
| `web_port` | Port of that web server (default `3080`) — what your proxy points at | Link settings → Network & ports |
| `web_lan` | `true`: the web server (board and admin panel) is reachable from your LAN even without an own address — for managing a headless box from another computer | Link settings → Network & ports |
| `share_password` | The password on the door. Empty it and the next start makes a new one | New password |
| `share_method` | `"fixed"` (the fixed link) or `"tunnel"` (Cloudflare / ngrok). Only used while `public_url` is empty | Link settings |
| `tunnel_provider`, `ngrok_authtoken`, `ngrok_domain` | `"cloudflare"` or `"ngrok"`, plus ngrok's token and static domain | Link settings |
| `trusted_proxy` | A proxy outside this machine and the LAN whose `X-Forwarded-For` is believed (see above) | — |
| `require_guest_names` | `true`: guests pick a name before they can press anything | Share window |
| `guest_token` | The secret behind every link. Empty it and the next start makes a new one: the same as **Reset link** | Reset link |
| `osc_remote` | `true`: VRChat on **another device** (Quest standalone, Android phone) may connect — see below | Link settings → Network & ports |
| `osc_in_port`, `oscquery_port` | Fixed ports for the relay's OSC input (UDP) and OSCQuery server (TCP); `0` = a free port each start. 1024–65535; not 9000/9001 (VRChat's own) | Link settings → Network & ports |
| `admin_enabled`, `admin_public` | Serve the admin panel at all; and whether it may be reached through the public address (off by default — leave it off unless you mean it) | — (file only) |

Everything in this table except `trusted_proxy`, `guest_token` and the
admin switches can also be changed in the admin panel's **⚙ Settings**.

**Desktop VRChat needs the relay on the same PC.** Desktop VRChat only
talks OSC to programs on its own machine. In Docker that means
`--network host`: on Docker's own network, `127.0.0.1` inside the container
isn't the PC that runs VRChat, and VRChat's discovery (mDNS) doesn't reach
the container either. A Quest or phone is different — next section.

## VRChat on a Quest or phone (another device)

VRChat's Android build — Quest standalone, Android phones — announces itself
on your network. Turn on **VRChat on another device** (Link settings →
*Network & ports*, the admin panel's ⚙ Settings, or `osc_remote` in the
file) and the relay can run on any PC or server on the **same network**:

* it listens for OSC and OSCQuery on every interface instead of only this
  machine, and talks to VRChat at the address VRChat announces;
* it talks to **one** VRChat at a time — the first it finds — and stays with
  it while it answers, so a second device (or anything else announcing itself
  as VRChat) can't take over the board; it switches when that one leaves;
* it accepts OSC only from that VRChat's address and this machine. That keeps
  stray traffic out, but it is not a lock: on a network you don't trust,
  someone could still fake it. Use this on your own home network.

Things to know:

* **Same network, mDNS allowed.** Both devices must be on the same Wi-Fi/LAN,
  and the network must pass mDNS (some guest and mesh networks block it).
  In Docker: `--network host`.
* **Firewall.** The relay's ports must be reachable from the Quest. On
  Windows, allow the app on private networks. On Linux with ufw or firewalld,
  which open *ports*, set fixed ports and open them: the OSC port (UDP) and
  the OSCQuery port (TCP).
* **Phones with mobile data on** may announce the wrong address (VRChat
  bug), so the relay can't reach them — turn mobile data off while
  playing.
* Desktop VRChat (PC VR) never uses this; leave it off if that's all you
  play, and the relay stays local-only.

---

## When it doesn't work

| Symptom | Cause |
|---|---|
| Cloudflare error 1033 / "tunnel not connected" | the cloudflared service isn't running on this PC |
| Cloudflare 502 / bad gateway | the app isn't running, or the hostname's service isn't `HTTP` → `localhost:3080` |
| Certificate error / proxy won't start the site | DNS record not live yet, or 80/443 not reaching the proxy |
| 404 from the proxy | hostname isn't in the config, or the path isn't in the allowlist |
| 502 / connection refused from your proxy | app not running, wrong LAN IP, or Windows Firewall blocks port 3080 |
| Page loads, board stays empty | WebSocket blocked — the proxy isn't passing upgrades through |
| Cards control the avatar, but don't follow what you change in VRChat, and *Find* says nothing is coming in | VRChat isn't sending to the relay. Restart the relay; if that doesn't help, leave it open and restart VRChat |
| Quest/phone VRChat never connects | *VRChat on another device* is off, the devices are on different networks, mDNS is blocked, or a firewall blocks the relay's OSC (UDP) / OSCQuery (TCP) ports |
| Log: "port … is in use by another program — using a random port" | another program has that fixed port; pick a different one (the relay still works locally meanwhile) |
| Can't open the admin panel from another computer | the web server is on this machine only: set `"web_lan": true` (or an own address) |
| Works on mobile data, not at home | no NAT hairpinning on your router — use the "on this network" link at home |
| Everyone suddenly gets the door | the token was rotated (Reset link) |
| One guest gets "too many wrong links" | they're blocked for 15 minutes; an old link, or a typo |
| New guests get "too many sign-in attempts right now" | someone is guessing the password; it clears within a minute of the guessing stopping. Hand out the one-click link, or press **New password** |
