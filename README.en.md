# Sirocco · Console Accelerator

<p align="center">
  <img src="shell/src-tauri/icons/128x128@2x.png" width="96" alt="Sirocco logo" />
</p>

<h3 align="center">Route your Switch / PS5 / Xbox through a proxy on your PC — zero configuration on the console</h3>

<p align="center">
  No console-side network changes, no certificates, no hotspot. The console just joins the same Wi-Fi and its traffic goes through mihomo on the PC.
</p>

<p align="center">
  English · <a href="README.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml"><img src="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/github/v/release/silicon-sbt/Sirocco?label=release&color=2ea043" alt="Release" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/github/downloads/silicon-sbt/Sirocco/total?label=downloads&color=2ea043" alt="Downloads" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue.svg" alt="License: GPL-3.0" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d6?logo=windows&logoColor=white" alt="Platform" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/search?l=python"><img src="https://img.shields.io/github/languages/top/silicon-sbt/Sirocco?label=top%20language" alt="Top language" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/commits/main"><img src="https://img.shields.io/github/last-commit/silicon-sbt/Sirocco?label=last%20commit" alt="Last commit" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/tests-338%20passed-2ea043" alt="338 tests passed" /></a>
</p>

<p align="center">
  <a href="https://tauri.app"><img src="https://img.shields.io/badge/Tauri-2-24c8db?logo=tauri&logoColor=white" alt="Tauri 2" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white" alt="Python 3.12" /></a>
  <a href="https://github.com/MetaCubeX/mihomo"><img src="https://img.shields.io/badge/core-mihomo-6d4aff" alt="mihomo" /></a>
  <a href="https://npcap.com/"><img src="https://img.shields.io/badge/Npcap-1.90%2B-1f6feb" alt="Npcap" /></a>
  <a href="https://developer.microsoft.com/microsoft-edge/webview2/"><img src="https://img.shields.io/badge/WebView2-required%20%C2%B7%20auto--install-0078d6?logo=microsoftedge&logoColor=white" alt="WebView2" /></a>
  <a href="https://scapy.net/"><img src="https://img.shields.io/badge/scapy-2.8-2ea043" alt="scapy" /></a>
  <a href="https://jrsoftware.org/isinfo.php"><img src="https://img.shields.io/badge/installer-Inno%20Setup%206-2ea043" alt="Inno Setup 6" /></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/install-PowerShell%20one--liner-5391fe?logo=powershell&logoColor=white" alt="PowerShell one-liner" /></a>
</p>

<p align="center">
  <a href="https://github.com/deepseek-ai/deepseek-harness"><img src="https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white" alt="powered by dsh" /></a>
</p>

<p align="center">
  <a href="https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe"><img src="https://img.shields.io/badge/%E2%AC%87%20One--click%20download-Sirocco--Setup.exe-2ea043?style=for-the-badge" alt="One-click download" /></a>
  <a href="https://silicon-sbt.github.io/Sirocco/"><img src="https://img.shields.io/badge/Download%20page-silicon--sbt.github.io%2FSirocco-3b82f6?style=for-the-badge" alt="Download page" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#preview">Preview</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="https://github.com/silicon-sbt/Sirocco/releases">Releases</a> ·
  <a href="https://github.com/silicon-sbt/Sirocco/issues">Issues</a>
</p>

## Contents

- ✨ [Features](#features)
- 📸 [Preview](#preview)
- 🚀 [Quick start](#quick-start)
- 🧭 [How it works](#how-it-works)
- 📊 [Measured results](#measured-results)
- ❓ [FAQ](#faq)
- 🧱 [Run / build from source](#run--build-from-source)
- 📁 [Project layout](#project-layout)
- ⚠️ [Known limitations](#known-limitations)
- 🤝 [Contributing](#contributing)
- 📄 [License and credits](#license-and-credits)

## Features

- **Zero configuration on the console** — Switch / PS5 / Xbox just connect to the same Wi-Fi. The PC answers DHCP before the router and points the console at itself for gateway and DNS; console traffic travels through an Npcap L2 relay into mihomo on the PC. No console network settings, no certificates, no hotspot.
- **Multiple consoles** — each console gets a fixed IP in `.200–.250`, added one at a time, with live online state. A **manual IP** mode is also available (IP / mask / gateway / DNS, four lines).
- **User-space only** — three user-space components (DHCP racer / Npcap L2 relay / mihomo sidecar): no IP change, no route change, no DNS change, no IP forwarding, no drivers. Only TUN / fake-ip DNS count as hard conflicts (Clash Verge can stay open and the system proxy can be kept, as long as TUN is off).
- **Clash compatible** — subscription URL / local YAML / paste YAML / import from Clash Verge; rules, proxy groups, node picker, latency and pinning all work. Subscription cache is local; node credentials are not committed.
- **Testable NAT type** — the NAT type the console sees depends on the exit node protocol: Hysteria2 (UDP full cone) gives A/B, good for online play; VMess / anytls (UDP over TCP) is usually F. Test NAT probes mapping stability against several STUN servers through the current exit.
- **Live conflict detection** — re-checks TUN / fake-ip DNS / system proxy every 2 seconds; a red banner appears while TUN is hijacking routes and disappears once it is turned off.
- **Native UI** — plain HTML/CSS/JS (no frontend build chain), light / dark themes, step progress bar for start / stop; **start ~1.4–1.7s, stop ~1.1s** (adapter info via native iphlpapi; the cached subscription is not re-downloaded on start).
- **Friendly install** — no Python needed (the installer bundles the runtime); the installer / one-liner adds **WebView2** (silently if missing) and **Npcap** (downloads the official installer and opens it); per-user install, **no admin rights**.

## Preview

| Dashboard · Light | Dashboard · Dark |
| :---: | :---: |
| ![Dashboard · Light](docs/screenshots/dashboard-light.png) | ![Dashboard · Dark](docs/screenshots/dashboard-dark.png) |

| Subscriptions | Exit node picker | Connection |
| :---: | :---: | :---: |
| ![Subscriptions](docs/screenshots/subscriptions.png) | ![Exit node picker](docs/screenshots/node-picker.png) | ![Connection](docs/screenshots/connect.png) |

> Screenshots from the installed v0.2.5 build (MAC / LAN IP / subscription data replaced with sample values).

## Quick start

### One-click install (recommended)

Paste this into PowerShell and press Enter:

```powershell
irm https://github.com/silicon-sbt/Sirocco/releases/latest/download/install.ps1 | iex
```

It downloads the latest full installer → verifies SHA-256 → installs silently → **adds prerequisites** (WebView2 silently if missing; Npcap downloaded from the official site and its wizard opened) → launches Sirocco.

Script options (when run locally): `-Lite` (lite build), `-NoLaunch` (do not launch after install), `-Version 0.2.5` (pinned version), `-SkipPrereq` (skip prerequisites), `-Mirror <prefix>` (download mirror).

> **GitHub unreachable / slow**: prepend a mirror prefix, e.g. `https://gh-proxy.com/https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe`; the script tries `gh-proxy.com` / `ghproxy.net` / `gh.llkk.cc` as fallbacks.

### Downloads

| Build | Size | Notes | Download |
| --- | :---: | --- | --- |
| Full installer | ~38 MB | Bundled runtime + mihomo / geodata + WebView2 bootstrapper | **[⬇ Sirocco-Setup.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe)** |
| Lite installer | ~16 MB | No core / geodata; the first-run setup downloads them | [Sirocco-Setup-lite.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup-lite.exe) |
| Portable | ~52 MB | Unzip and run (writes no system dirs; still needs Npcap + WebView2) | [Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip) |
| Checksums | — | SHA-256 | [SHA256SUMS.txt](https://github.com/silicon-sbt/Sirocco/releases/latest/download/SHA256SUMS.txt) |

Older versions / manual download: see [Releases](https://github.com/silicon-sbt/Sirocco/releases) and pick a version (`Sirocco-Setup-<version>.exe` / `-lite.exe` / `-portable.zip`). Each file is also published under a stable name such as `Sirocco-Setup.exe`, which keeps the `latest/download` links permanent.

### Requirements

- **OS**: Windows 10 / 11 x64
- **Npcap** (required for capture / injection; not redistributed with Sirocco — the free license does not allow redistribution and there is no silent install flag):
  - you do not need to fetch it yourself: the one-liner / installer downloads the official package from npcap.com and opens its wizard (accept UAC → click Install → continue);
  - installed Sirocco and only then noticed Npcap is missing? Use **"Download and install Npcap"** on the first-run page (or install manually from <https://npcap.com/#download>), then click Refresh.
- **WebView2 Runtime**: usually present on Windows 11; if missing, the bundled Microsoft Evergreen Bootstrapper installs it silently (needs network).
- **No Python needed**: the installer bundles the runtime (Python 3.12 + scapy / PyYAML).
- **No admin rights** for Sirocco itself (installs per-user to `%LOCALAPPDATA%\Programs\Sirocco`); only the Npcap wizard asks for UAC. Desktop / Start Menu shortcuts are created; uninstall from Settings → Apps or the Start Menu.
- **No code signing**: the first launch may hit SmartScreen → "More info → Run anyway".

### Portable build

Download [Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip), unzip anywhere, then run **Sirocco.exe** (the portable build does not add prerequisites: Npcap + WebView2 are still required; if Npcap is missing the first-run page can fetch it; no system dirs are written; config and logs stay next to the app).

### First run

1. Open Sirocco and follow **First-time setup**: adapter → discover consoles → subscription → core.
2. **Connection mode**: "Auto · DHCP race" by default (zero config on the console); "Manual IP" is also available (enter IP / subnet mask / gateway / DNS on the console). See [Manual IP mode](#manual-ip-mode).
3. **Discover consoles**: make sure the PC and the console are on the same LAN and the console is on Wi-Fi; click Discover to scan the network (ARP sweep ~2s + ARP cache + 10s passive DHCP sniff), then add consoles from the dialog (each gets a .200–.250 address). Multiple consoles are supported, added one at a time.
4. **Subscription**: import a Clash subscription (URL / local YAML / paste YAML / from Clash Verge).
5. **Node**: pick the exit node on the dashboard. Prefer **Hysteria2** nodes (UDP full cone → NAT A/B, good for online play); VMess and other UDP-restricted nodes usually give the console NAT F. Click **Test NAT** to verify.
6. **Start task**, then reconnect the console to Wi-Fi once (or "Forget this network" and rejoin) so it picks up the assigned IP, gateway and DNS (all pointing at the PC).
7. Verify: from the console / a phone, an **overseas** IP check (e.g. <https://ip.sb>, <https://api.ipify.org>, <https://ipinfo.io>) should show the node exit IP; domestic sites still show the local ISP IP (the rules direct them), which is expected. On Switch, "Test Internet Connection" also works.

### The console still has the router IP?

Newly added consoles often keep the old IP the router leased. **Toggling Wi-Fi may only renew the old lease**: in the console (or phone) Wi-Fi settings choose **"Forget this network"**, then reconnect and re-enter the password. The device starts a fresh DHCP exchange and Sirocco hands out IP, gateway and DNS together.

### Manual IP mode

After switching to "Manual IP", the connection card shows the four lines to enter (the first console defaults to `.240`; later ones take a free `.200–.250`). Set a static IP on the console with those values; nothing needs changing on the PC. Saving restarts only the DHCP racer, not the other components.

### Verify traffic really goes through the proxy

- An **overseas** IP check (ip.sb / ipify / ipinfo) showing the node exit IP means the proxy path is working.
- Domestic IP checks (ipip.net, ip138, Baidu) showing the local ISP IP is normal: the rules direct domestic traffic.
- The dashboard **Consoles** card shows **N online**; rows on the connection page show online / cached / offline live (cached = device asleep or not answering ARP yet; it turns online within 1–2s after the screen wakes).

## How it works

```
Console ──DHCP race──▶ gets the PC IP / gateway / DNS (.200–.250)
Console ──Npcap L2 frames──▶ relay (TCP/UDP → SOCKS5; DNS → resolved cleanly at the node)
                              └──▶ mihomo sidecar ──▶ subscription node ──▶ Internet
The PC traffic does not go through Sirocco; the console / Tauri shell only orchestrate, store subscriptions, pick nodes and show state
```

- **Full architecture** (topology, data plane, ports, component duties, conflict detection, measurements, design trade-offs): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Dependencies and versions** (bundled runtime, mihomo / geodata, Npcap / WebView2, build tools, licenses): [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)
- **Stack**: Python 3.12 (bundled) + fastwire (pure-byte data plane) / scapy / PyYAML · mihomo (Go sidecar) · Npcap user-space L2 · Tauri 2 (Rust) · plain HTML/CSS/JS (no frontend build chain)

> In one line: **DHCP race + Npcap L2 relay + mihomo sidecar**, all in user space; no system network changes, no drivers, no admin rights; only TUN / fake-ip DNS count as hard conflicts (Clash Verge can stay open and the system proxy can be kept, just turn off TUN).

## Measured results

Test setup: Windows 10 22H2, a single wired NIC, a Mercury D128 100 Mbps router; same node, same 30 MB speed-test file.

| Scenario | Injected limit | Measured | Retransmits |
| --- | :---: | :---: | :---: |
| Switch Lite · 2.4GHz (channel 11) | 24 / 26 | 23.3 / 24.5 Mbps | none |
| Switch Lite · 2.4GHz | 28 | packet loss begins | — |
| Phone · 5GHz (866 Mbps negotiated) | 60 | **51.9 Mbps** | none |
| Phone · 5GHz | 65–70 | packet loss begins | — |
| Phone → PC direct (no node) | — | 85.1 Mbps | — |
| Phone → via current node | — | 68–79 Mbps | — |

- **The last bottleneck on the console side is the Wi-Fi link, not the Switch Lite specs**: Nintendo lists 2.4 / 5 GHz and 802.11 b/g/n/ac for Switch Lite (same Broadcom BCM4356 2×2 802.11ac chip as Switch / OLED). In the test the Switch Lite landed on 2.4GHz channel 11 (the router 5GHz was on channel 149, which the Switch region restriction may hide); the phone on 5GHz at 866 Mbps reached 51.9 Mbps.
- **A 100 Mbps port tops out at ~85–90 Mbps** (phone → PC direct: 85.1), 68–79 through the current node — so a "100 Mbps network" will not reach 100 through this chain.
- Tune the **injected limit** in Settings to the environment: **24–26 for 2.4G consoles, try 60 for 5GHz**; `0` = unlimited.

## FAQ

### Switch error 2110-3131 / console cannot reach the internet

The most common cause is **another proxy app running TUN mode on the PC** (e.g. Clash Verge TUN): TUN steals the default route and turns DNS into fake-ip, so the Sirocco relay cannot get real resolution and the console goes offline.

- Fix: turn off only **TUN mode** in Verge — Verge can stay open and the system proxy can be kept; then restart the task in Sirocco and switch back to a Hysteria2 node.
- Sirocco detects conflicts itself: a red banner appears for TUN / fake-ip DNS and disappears once TUN is off.
- If TUN must stay on: temporarily point the DNS upstream at the router and switch to a working VMess node (console NAT will be F); not recommended long term.

### Console connects but the public IP did not change / overseas sites fail

- Make sure the IP check site is an **overseas** one; domestic sites go direct and the IP will not change.
- Check the node works: **Test NAT** on the dashboard should respond; try another Hysteria2 node.
- Sirocco resolves DNS at the node, so no manual DNS changes are needed; after switching nodes, wait a few seconds or reopen the target app.

### Sirocco says Npcap is missing / cannot discover consoles

Install [Npcap](https://npcap.com/#download) (WinPcap compatibility mode not needed), then reopen Sirocco. When discovering consoles, make sure the PC and console are on the same subnet, the console screen is on, and it is connected to Wi-Fi.

### The console keeps showing offline / cached

"Cached" = the device is asleep or has not answered ARP yet; it turns online within 1–2s after the screen wakes. "Offline" = neither ARP nor DHCP sees it: confirm the console is on the same Wi-Fi (not a guest network / AP isolation) and, if needed, use "Forget this network" and rejoin.

## Run / build from source

Prerequisites: Windows 10/11 x64, Python 3.10+ (`scapy`, `pyyaml`), Npcap; the desktop shell needs Node.js + Rust (Tauri 2).

```powershell
pip install -r requirements.txt
python sirocco.py serve          # backend + console only: http://127.0.0.1:18765
# or double-click 启动.bat (uses the shell when present, otherwise starts the backend with pythonw and opens the browser)
```

Build the shell / release packages:

```powershell
python sirocco.py core --install          # download mihomo + geodata into core/
cd shell; npx tauri build --no-bundle; cd ..   # produces shell/src-tauri/target/release/sirocco-shell.exe
python scripts/build_release.py         # assemble the self-contained portable + Inno Setup installers (see --help)
```

Tests: `python -m unittest discover -s tests` (Windows, **338 unit tests**; CI runs on windows-latest / Python 3.12).

### CLI

```powershell
python sirocco.py serve | start | stop | status | node | sub | core | discover | plan | doctor | topology | init
```

| Command | Purpose |
| --- | --- |
| `serve` | Start the backend + UI (default <http://127.0.0.1:18765>) |
| `start` / `stop` / `status` | Start / stop / inspect all components (mihomo + relay + DHCP racer) |
| `node` | View / pin the exit node |
| `sub` | Import / view subscriptions (URL or local YAML) |
| `core` | Download / inspect the mihomo core and geodata |
| `discover` | Sniff and discover consoles over DHCP |
| `doctor` / `plan` / `topology` / `init` | Environment check / print the resolved config / topology / create `config.yaml` |

### Core and dependencies

- The mihomo core and geodata are not committed; run `python sirocco.py core --install` (or the UI first-run setup) to fetch them into `core/`.
- Npcap is not bundled; install it yourself.
- The frontend has no build chain (plain HTML/CSS/JS); only two embedded MIT libraries (qrcode-generator, hyperellipse), see [THIRD_PARTY.md](THIRD_PARTY.md).

## Project layout

```
sirocco/        Python backend: config, subscriptions, mihomo orchestration, serve.py (local API + static UI)
tools/          data plane: datapath/gateway_relay5.py (Npcap L2 relay), fastwire.py, dhcp-race/dhcp_racer_fast.py (DHCP racer)
ui/             plain HTML/CSS/JS UI (no build chain)
shell/          Tauri 2 desktop shell (Rust)
scripts/        build_release.py (portable + Inno Setup installers)
installer/      Sirocco.iss (Inno Setup script)
install.ps1     one-click installer (download / verify / install / prerequisites)
tests/          unit tests (338)
docs/           architecture, dependencies, download page, screenshots
```

## Known limitations

- Windows 10/11 x64 only; an Android build is planned.
- Npcap is required; the installer prompts for it but does not bundle it (license reasons).
- **TUN** mode of other proxy apps conflicts with Sirocco (turn TUN off, or use a separate device); the system proxy can coexist.
- The console NAT type depends on the exit node protocol (Hysteria2 full cone / VMess usually symmetric), not on the router.
- The console speed ceiling is the Wi-Fi link (see [Measured results](#measured-results)): 24–26 Mbps class for 2.4G consoles, try 60 for 5GHz.
- `scapy` is GPL-2.0-only; the compatibility of combining it with this GPL-3.0 project is disputed; the plan is to isolate or replace the capture / injection boundary, see [THIRD_PARTY.md](THIRD_PARTY.md).
- Tray / auto-start, sing-box / Xray adapters, hotspot topology and auto-update are not implemented yet.

## Contributing

- Bugs / feature requests: [Issues](https://github.com/silicon-sbt/Sirocco/issues/new/choose) (bug / feature templates)
- Contributing guide: [CONTRIBUTING.md](CONTRIBUTING.md) (dev setup / tests / PR conventions); report security issues privately as described in [SECURITY.md](SECURITY.md), not in public issues
- PRs are welcome; open an issue first to align, and run `python -m unittest discover -s tests` before submitting; see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the architecture
- For UI changes, check both light / dark themes and WebView2 (rounded-corner fallback, dialogs and menus have dedicated notes in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md))
- Repo: <https://github.com/silicon-sbt/Sirocco> · Releases: [Releases](https://github.com/silicon-sbt/Sirocco/releases) · Download page: <https://silicon-sbt.github.io/Sirocco/>

## License and credits

Released under **GPL-3.0**, full text in [LICENSE](LICENSE); third-party components and licenses in [THIRD_PARTY.md](THIRD_PARTY.md); dependency versions in [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).

Sirocco (formerly Aegis) stands on the shoulders of:

- [mihomo](https://github.com/MetaCubeX/mihomo) — proxy core and geodata
- [Tauri](https://tauri.app) 2 — desktop shell (Rust)
- [scapy](https://scapy.net) / [PyYAML](https://pyyaml.org) — packet capture / config parsing (bundled Python 3.12 runtime)
- [Npcap](https://npcap.com) — Windows user-space packet capture (installed by the user, not bundled)
- [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) — system WebView runtime
- [Inno Setup](https://jrsoftware.org/isinfo.php) — installer
- [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator), [hyperellipse](https://github.com/mikhailmogilnikov/hyperellipse) — embedded MIT UI libraries
- [Clash Verge](https://github.com/clash-verge-rev/clash-verge-rev) — subscription import compatibility and UX reference (no code dependency)

<p align="center">
  <sub>Sirocco (formerly Aegis) · GPL-3.0 · for learning and lawful use only</sub>
</p>
