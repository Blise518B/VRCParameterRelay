# VRC Parameter Relay

Control your VRChat avatar parameters from a desktop panel — and let friends
do it too, from any browser on phone or PC, through a share link. No port
forwarding, no accounts, no setup.

<p align="center">
  <a href="https://github.com/Blise518B/VRCParameterRelay/releases/latest/download/VRCParameterRelay-Windows.exe">
    <img src="docs/download-badge.svg" alt="Download for Windows — VRCParameterRelay-Windows.exe, latest release">
  </a><br>
  <sub>🐧 Linux? The AppImage is on the
  <a href="https://github.com/Blise518B/VRCParameterRelay/releases/latest">Releases</a> page.</sub>
</p>

![screenshot](docs/screenshot.png)

## What it does

- Shows every parameter of your current avatar live (via OSCQuery — it never
  touches port 9001, so it runs fine next to VRCFaceTracking & co.)
- Build boards from toggles, hold buttons, sliders and steppers — drag & drop
  into categories, saved per avatar, switches automatically with your avatar
- Lock a category so guests can look but not touch
- Invert a toggle (⇄) when a parameter's logic is backwards
- Controls keep working when an avatar update makes VRCFury rename their
  parameter (`VF12_Hoodie` → `VF37_Hoodie`, or to the newer
  `VF_x7Kq2LmA_Hoodie` style). A control whose parameter is
  gone turns grey — drop a parameter onto it (or ⋯ → *Change parameter…*)
  to point it at another one
- The parameter panel leaves out known parameters nobody puts on a board —
  VRChat's own, GoGo Loco, face tracking, PhysBone states, positions (GPS),
  haptics contacts, PC stats, VRCFury's internals and its parameter
  compressor. *Filter* turns that off, brings single groups back, or shows
  only SPS or VRCFury toggles; a search still finds what is hidden, and a
  parameter on your board is never hidden. A row lights up when its value
  changes
- **Find** a parameter by using it: press *Find* in the parameter panel (or
  in *Change parameter…*), keep still for a moment, then flip the thing in
  VRChat's menu two or three times. What changed last is on top and lights up,
  what you flipped before is right below; things that move by themselves go
  last, and what *Filter* hides stays out. It says so when nothing is coming
  in from VRChat at all.
  Handy for VRCFury's SPS socket toggles, which are all called
  `VF_<code>_Socket` since VRCFury 1.1490
- Number (Int) parameters work as toggles and hold buttons too — each one
  sets its own value (Outfit = 1, 2, 3 …) and they switch each other off,
  just like VRChat's own menu
- **Share**: your own fixed link — the same one every time, even after a
  restart. Anyone with it can use your board from any browser; it connects
  straight to your PC (peer-to-peer over [iroh](https://iroh.computer), end-to-end
  encrypted). Pause blocks guests but keeps the link; Reset link makes a new
  one and kicks everyone on the old one
- Click **guests** to see who's connected: **✕ Disconnect** sends someone away
  (a reload brings them back), **⊘ Block** keeps them out — from their browser,
  and from their internet address where the app can see one — until you
  unblock them or restart the app
- Prefer a tunnel? *Link settings* still has the Cloudflare quick tunnel and
  a free ngrok static domain. Or type your own domain into *Share → Your own
  address* (setup guide: [docs/REMOTE-ACCESS.md](docs/REMOTE-ACCESS.md))
- **⚡ YOLO mode**: guests get all parameters, not just your board

## Quick start

1. Hit the big **Download for Windows** button above — a single file,
   nothing to install
2. In VRChat: *Action Menu → Options → OSC → Enabled*
3. Start the app, open the parameter panel (green tab on the right edge),
   double-click a parameter to make a control
4. **Share → Start sharing** → send the link

First start takes a few seconds. Windows SmartScreen will complain about the
unsigned exe — *More info → Run anyway*.

## Good to know

- Settings and boards live in `%APPDATA%\VRCParameterRelay`
  (`~/.config/VRCParameterRelay` on Linux)
- `--headless` runs it without a window; change its settings in the admin
  panel's ⚙ Settings or in `settings.json`
  ([which ones](docs/REMOTE-ACCESS.md#headless-the-same-settings-without-the-share-window))
- The app has to run on the same PC as desktop VRChat. VRChat on a Quest
  (standalone) or an Android phone can connect from anywhere on your network:
  Link settings → *Network & ports*
  ([details](docs/REMOTE-ACCESS.md#vrchat-on-a-quest-or-phone-another-device))
- The fixed link works while the app is running and sharing; when it's
  closed, the page waits and connects by itself once you're back
- Cloudflare quick-tunnel links (Link settings) change when you restart the
  app; the fixed link doesn't
- On Linux, use the AppImage from Releases
- VRCFury makes no promise that the parameter names it generates stay the
  same between uploads. For anything you put on a board, tick *Use a global
  parameter* on the VRCFury toggle (on SPS sockets too, since VRCFury
  1.1513) and give it a name of your own: that name never changes. The cards
  on it follow by themselves when the new name is the old one without
  VRCFury's `VF_…_` code (`VF_x7Kq2LmA_Clothing/Top` → `Clothing/Top` or
  `Top`) or what you called the card — handy for a socket, whose old name
  says nothing but `Socket`
- Something acting up? *⚙ Settings → Export debug log* saves a file to your
  Downloads folder (parameters, boards, settings — passwords and share links
  left out) that you can send along with a bug report

## From source

    git clone https://github.com/Blise518B/VRCParameterRelay
    cd VRCParameterRelay
    start.bat        # sets up .venv and launches

Python 3.10+. `build.bat` builds the exe. `tools\fake_vrchat.py` +
`tools\integration_test.py` test the whole pipeline without VRChat; the other
`tools\*_test.py` scripts are safe to run while VRChat is open.

## License

[MIT](LICENSE)

<sub>Built with the help of AI.</sub>
