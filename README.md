<p align="center">
  <img src="shell/src-tauri/icons/128x128@2x.png" width="96" alt="Sirocco logo" />
</p>

# Sirocco · 主机加速器

[![CI](https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml/badge.svg)](https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/silicon-sbt/Sirocco?label=release&color=2ea043)](https://github.com/silicon-sbt/Sirocco/releases)
[![Downloads](https://img.shields.io/github/downloads/silicon-sbt/Sirocco/total?label=downloads&color=2ea043)](https://github.com/silicon-sbt/Sirocco/releases)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d6?logo=windows&logoColor=white)](https://github.com/silicon-sbt/Sirocco/releases)
[![Tauri 2](https://img.shields.io/badge/Tauri-2-24c8db?logo=tauri&logoColor=white)](https://tauri.app)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![mihomo](https://img.shields.io/badge/core-mihomo-6d4aff)](https://github.com/MetaCubeX/mihomo)
[![Stars](https://img.shields.io/github/stars/silicon-sbt/Sirocco?style=flat&logo=github)](https://github.com/silicon-sbt/Sirocco/stargazers)
[![Issues](https://img.shields.io/github/issues/silicon-sbt/Sirocco)](https://github.com/silicon-sbt/Sirocco/issues)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/silicon-sbt/Sirocco/pulls)

[![一键下载](https://img.shields.io/badge/%E2%AC%87%20%E4%B8%80%E9%94%AE%E4%B8%8B%E8%BD%BD-Sirocco--Setup.exe-2ea043?style=for-the-badge)](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe) [![下载页](https://img.shields.io/badge/%E4%B8%8B%E8%BD%BD%E9%A1%B5-silicon--sbt.github.io%2FSirocco-3b82f6?style=for-the-badge)](https://silicon-sbt.github.io/Sirocco/)

让 **Switch / PS5 / Xbox** 通过 PC 上的代理上网，**主机侧零配置**：不用改主机网络设置、不用装证书、不用开热点；主机连上同一个 WiFi，流量就自动经过 PC 上的 mihomo。

- 形态：Windows 上运行三个用户态组件（DHCP 抢答 / Npcap 二层中继 / mihomo 边车），**不改 IP、不改路由、不改 DNS、不开 IP 转发、不装驱动**
- 支持多台主机（每台固定分配一个 IP）；也支持「手动 IP」模式（主机手填 IP / 掩码 / 网关 / DNS）
- 订阅 / YAML / 规则 / 策略组与 Clash 生态兼容；节点下拉、延迟、NAT 类型检测、实时冲突检测、浅色 / 深色主题
- 开源（GPL-3.0），先 Windows，Android 后续

> 仓库：<https://github.com/silicon-sbt/Sirocco> · 下载页：<https://silicon-sbt.github.io/Sirocco/> · 发布包见 [Releases](https://github.com/silicon-sbt/Sirocco/releases)

## 安装

### 一键安装（推荐）

在 PowerShell 里粘贴这一行，回车：

```powershell
irm https://github.com/silicon-sbt/Sirocco/releases/latest/download/install.ps1 | iex
```

自动完成：下载最新版完整安装包 → 校验 SHA-256 → 静默安装 → **自动补前置**（WebView2 缺失静默装；Npcap 缺失时自动下载官方安装包并弹出安装向导）→ 启动 Sirocco。

不想敲命令就直接点（链接永远指向最新版）：

- **[⬇ 下载 Sirocco-Setup.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe)** · 完整版，约 38 MB
- [Sirocco-Setup-lite.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup-lite.exe) · 精简版，约 16 MB（不含 mihomo 内核 / geodata；首次启动按「首次设置」在线下载）
- [Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip) · 便携版，约 52 MB

> **GitHub 打不开 / 很慢**：在链接前加镜像前缀，如 `https://gh-proxy.com/https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe`；脚本自带 `gh-proxy.com` / `ghproxy.net` / `gh.llkk.cc` 回退，也可 `install.ps1 -Mirror <前缀>`。
> 脚本参数（下载后运行）：`-Lite`（精简版）、`-NoLaunch`（装完不启动）、`-Version 0.2.1`（指定版本）。

### 手动下载 / 旧版本

到 [Releases](https://github.com/silicon-sbt/Sirocco/releases) 选具体版本：`Sirocco-Setup-<版本>.exe` / `-lite.exe` / `-portable.zip`，校验和见 `SHA256SUMS.txt`（同一个文件同时提供稳定文件名 `Sirocco-Setup.exe` 等，方便 `latest/download` 永久链接）。

- 系统：**Windows 10 / 11 x64**
- **Npcap**（必需，抓帧 / 注入用；不随 Sirocco 分发——免费版许可不允许再分发、也没有静默安装参数）：
  - **不用自己去别处下载**：一键安装 / 安装包会自动从 npcap.com 下载官方安装包并打开安装向导（弹 UAC → 点 Install 即可，装完继续）；
  - 已经装完 Sirocco 才发现缺 Npcap？在「首次设置」页点 **「一键下载并安装 Npcap」**（或在 <https://npcap.com/#download> 手动装），装完点「刷新」。
- **WebView2 Runtime**：Windows 11 通常自带；缺失时安装包内置的微软 Evergreen Bootstrapper 会**静默安装**（需联网）
- **不需要安装 Python**：安装包已内置运行时（Python + scapy / PyYAML）
- 安装 Sirocco 本身**不需要管理员权限**（装到当前用户目录 `%LOCALAPPDATA%\Programs\Sirocco`）；只有 Npcap 安装向导会请求 UAC；创建桌面 / 开始菜单快捷方式，可在「设置 → 应用」或开始菜单卸载

### 便携版

下载 **[Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip)**，解压到任意目录，双击 **Sirocco.exe** 即可（便携版不含前置自动安装：仍需 Npcap + WebView2；缺 Npcap 时可在首次设置页一键装；不写系统目录，配置与日志在程序目录内）。

## 首次使用

1. 打开 Sirocco，按「首次设置」走：**网卡 → 发现主机 → 订阅 → 内核**。
2. **连接方式**：默认「自动 · DHCP 抢答」（主机零配置）；也可以切「手动 IP」（主机手填 4 行：IP / 子网掩码 / 网关 / DNS）。
3. **发现主机**：确保 PC 与主机在同一个局域网、主机已连上 WiFi；点「发现主机」扫描，在弹窗里点「添加」把主机加入列表（每台主机会分到 .200–.250 的一个 IP）。支持多台主机，逐台添加。
4. **订阅**：导入 Clash 订阅（URL / 本地 YAML / 粘贴 YAML / 从 Clash Verge 导入）。
5. **节点**：在仪表盘选择出口节点。建议用 **Hysteria2** 节点（UDP 全锥 → 主机 NAT 类型 A/B，适合联机）；VMess 等 UDP 受限的节点主机 NAT 会是 F。可以点「测 NAT」验证。
6. **启动任务**；让主机重新连接一次 WiFi（或「忘记此网络」再重连），拿到分配的 IP、网关与 DNS（都指向 PC）。
7. 验证：主机 / 手机访问 **国外** IP 检测（如 <https://ip.sb>、<https://api.ipify.org>、<https://ipinfo.io>）应显示节点出口 IP；访问国内网站仍是本地宽带 IP（订阅规则里国内直连，属正常）。Switch 可用「互联网连接测试」确认。

### 主机还拿着路由器旧 IP？

新添加的主机往往还保留着路由器之前分配的旧 IP。**只关开 WiFi 可能只是续旧租约**；请在主机（手机 / 主机）的 WiFi 设置里对这个网络点 **「忘记此网络」**，再重新连接并输入密码。设备会重新发起 DHCP，Sirocco 会把分配的 IP、网关、DNS 一起下发。

### 手动 IP 模式

切到「手动 IP」后，连接方式卡片会给出要填的 4 行（第一台默认 `.240`，第二台起自动挑空闲的 .200–.250）；在主机网络设置里选静态 IP 照抄即可，PC 侧默认不用改。保存后只重启 DHCP 抢答，不影响其他组件。

### 验证是否真的走了代理

- 用**国外** IP 检测站（ip.sb / ipify / ipinfo）——显示的是节点出口 IP 才说明走了代理；
- 国内 IP 查询（ipip.net、ip138、百度等）显示本地宽带 IP 是正常的：订阅规则默认国内直连；
- 仪表盘「主机」卡显示**在线 N 台**；连接方式页的主机行实时显示 在线 / 缓存 / 离线（缓存 = 设备休眠或暂未回应 ARP；亮屏后 1–2 秒内会变在线）。

## 常见问题

### Switch 报 2110-3131 / 主机连不上互联网

最常见的原因是 **PC 上同时开着其他代理软件的 TUN 模式**（如 Clash Verge 的 TUN）：TUN 会抢走默认路由、把 DNS 变成 fake-ip，Sirocco 中继拿不到真实解析，主机就连不上。

- 处理：在 Verge 里**只关掉「TUN 模式」**——Verge 可以继续开着、系统代理可以保留；然后在 Sirocco 里重新启动任务，并切回 Hysteria2 节点。
- Sirocco 内置冲突检测：检测到 TUN / fake-ip DNS 时会显示红色横幅，关掉 TUN 后自动消失。
- 若必须保留 TUN：只能临时把 DNS 上游改成路由器、节点切到可用的 VMess（主机 NAT 会是 F），不推荐长期使用。

### 主机连上了但外网 IP 没变 / 国外网站打不开

- 先确认用的是**国外** IP 检测站；国内站点直连，IP 不会变。
- 确认节点可用：仪表盘「测 NAT」有响应；换一个 Hysteria2 节点试试。
- 本工具的 DNS 会经节点侧解析，不需要手动改 DNS；如果刚切换过节点，稍等几秒或重开目标 App 再试。

### 打开 Sirocco 提示缺少 Npcap / 无法发现主机

安装 [Npcap](https://npcap.com/#download)（不需要勾 WinPcap 兼容模式）；安装后重新打开 Sirocco。发现主机时请确认 PC 与主机在同一网段、主机亮屏并已连接 WiFi。

## 架构与依赖

主机零配置的链路：

```
主机 ──DHCP 抢答──▶ 拿到 PC 的 IP / 网关 / DNS（.200–.250）
主机 ──Npcap 二层帧──▶ 中继（TCP/UDP → SOCKS5；DNS → 节点侧干净解析）
                          └──▶ mihomo 边车 ──▶ 订阅节点 ──▶ Internet
PC 自身流量不经过 Sirocco；控制台 / Tauri 壳只负责编排、订阅、节点与状态展示
```

- **完整架构**（拓扑图、数据面、端口、组件职责、冲突检测、实测数据、设计取舍）：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **依赖与版本**（内置运行时、mihomo / geodata、Npcap / WebView2、构建工具、许可）：[docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)
- **技术栈**：Python 3.12（内置）+ fastwire（数据面纯字节） / scapy / PyYAML · mihomo（Go sidecar）· Npcap 用户态二层 · Tauri 2（Rust）· 原生 HTML/CSS/JS（无前端构建链）
- **实测**（Windows 10 22H2、单有线网卡、水星 D128 百兆路由器）：Switch Lite 走 2.4GHz → 24.5 / 18.0 Mbps（注入 26，零重传）；手机 5GHz（866 Mbps）走 Sirocco → **51.9 Mbps**（注入 60，零重传）——同一节点同一测速文件：手机→PC 直连 85 Mbps、经节点 68–79 Mbps；321 个单元测试

> 一句话：**DHCP 抢答 + Npcap 二层中继 + mihomo 边车** 全用户态；不改系统网络、不装驱动、不需要管理员权限；只把 TUN / fake-ip DNS 当作硬冲突（Clash Verge 可继续开、系统代理可保留，只需关 TUN）。

## 从源码运行 / 构建

前置：Windows 10/11 x64、Python 3.10+（`scapy`、`pyyaml`）、Npcap；桌面壳需要 Node.js + Rust（Tauri 2）。

```powershell
pip install -r requirements.txt
python sirocco.py serve          # 只起后端 + 控制台：http://127.0.0.1:18765
# 或者双击 启动.bat（有桌面壳时拉起壳，没有则用 pythonw 起后端并开浏览器）
```

构建桌面壳 / 发布包：

```powershell
python sirocco.py core --install          # 下载 mihomo + geodata 到 core/
cd shell; npx tauri build --no-bundle; cd ..   # 产出 shell/src-tauri/target/release/sirocco-shell.exe
python scripts/build_release.py         # 组装自包含运行时的便携包 + Inno Setup 安装包（见脚本 --help）
```

测试：`python -m unittest discover -s tests`（Windows，321 个单元测试；CI 在 windows-latest / Python 3.12 上跑）。

### 内核与依赖

- mihomo 内核与 geodata 不随仓库分发；运行 `python sirocco.py core --install`（或界面首次设置）下载到 `core/`。
- Npcap 不随包分发，需用户自行安装。
- 前端无构建链（原生 HTML/CSS/JS），只有两个内嵌 MIT 库（qrcode-generator、hyperellipse），见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 已知限制

- 仅 Windows 10/11 x64；Android 版本在规划中。
- 需要 Npcap；安装器会提示但不捆绑（许可原因）。
- 其他代理软件的 **TUN** 与 Sirocco 互斥（只能关 TUN，或换独立设备）；系统代理可共存。
- 主机 NAT 类型由出口节点协议决定（Hysteria2 全锥 / VMess 多为对称），不是路由器决定。
- **主机侧最后的天花板是 WiFi 链路，不是 Switch Lite 的硬件规格**：Nintendo 官方规格里 Switch Lite 支持 2.4 / 5 GHz、802.11 b/g/n/ac（和 Switch / OLED 同一颗 Broadcom BCM4356 2×2 802.11ac 芯片）。实测（同一台 PC、同一节点、同一个 30 MB 测速文件）：Switch Lite 落在 2.4GHz 信道 11（路由 5GHz 在 149 信道，Switch 的区域限制可能看不到）→ 注入 24 / 26 档 23.3 / 24.5 Mbps **零重传**、28 档丢包；手机连 5GHz 866Mbps → 注入 60 档 **51.9 Mbps 零重传**、65–70 丢包。另外百兆口实际天花板 ~85–90（手机→PC 直连 85.1），经当前节点 68–79 —— 所以「百兆网」过这条链到不了 100。设置里「注入限速」按环境调：2.4G 主机 24–26，5GHz 主机可试 60；0 = 不限。
- `scapy` 为 GPL-2.0-only，与本项目 GPL-3.0 的组合作品兼容性存在争议；后续计划把抓包 / 发包边界隔离或替换实现，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- 托盘 / 开机自启、sing-box / Xray 适配层、热点拓扑、自动更新尚未实现。

## 贡献 / 反馈

- Bug / 功能建议：[Issues](https://github.com/silicon-sbt/Sirocco/issues)
- PR 欢迎；改动前建议先开 issue 对齐，提交前跑 §python -m unittest discover -s tests§，架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 仓库：<https://github.com/silicon-sbt/Sirocco> · 发布包：[Releases](https://github.com/silicon-sbt/Sirocco/releases)

## 许可证

本项目以 **GPL-3.0** 发布，全文见 [LICENSE](LICENSE)；第三方组件与许可见 [THIRD_PARTY.md](THIRD_PARTY.md)；依赖版本见 [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)。
