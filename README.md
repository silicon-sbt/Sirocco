# Sirocco · 主机加速器

<p align="center">
  <img src="shell/src-tauri/icons/128x128@2x.png" width="96" alt="Sirocco logo" />
</p>

<h3 align="center">让 Switch / PS5 / Xbox 通过 PC 上的代理上网 —— 主机侧零配置</h3>

<p align="center">
  不用改主机网络设置、不用装证书、不用开热点；主机连上同一个 WiFi，流量自动经过 PC 上的 mihomo。
</p>

<p align="center">
  简体中文 · <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml"><img src="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/github/v/release/silicon-sbt/Sirocco?label=release&color=2ea043" alt="Release" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/github/release-date/silicon-sbt/Sirocco?label=released&color=2ea043" alt="Released" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/github/downloads/silicon-sbt/Sirocco/total?label=downloads&color=2ea043" alt="Downloads" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases/latest"><img src="https://img.shields.io/github/downloads/silicon-sbt/Sirocco/latest/total?label=latest%20downloads&color=2ea043" alt="Latest downloads" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue.svg" alt="License: GPL-3.0" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/releases"><img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d6?logo=windows&logoColor=white" alt="Platform" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/search?l=python"><img src="https://img.shields.io/github/languages/top/silicon-sbt/Sirocco?label=top%20language" alt="Top language" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/commits/main"><img src="https://img.shields.io/github/last-commit/silicon-sbt/Sirocco?label=last%20commit" alt="Last commit" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/graphs/commit-activity"><img src="https://img.shields.io/github/commit-activity/m/silicon-sbt/Sirocco?label=commits%2Fmonth" alt="Commits per month" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/stargazers"><img src="https://img.shields.io/github/stars/silicon-sbt/Sirocco?style=flat&logo=github" alt="Stars" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/issues"><img src="https://img.shields.io/github/issues/silicon-sbt/Sirocco" alt="Issues" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/pulls"><img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome" /></a>
</p>

<p align="center">
  <a href="https://tauri.app"><img src="https://img.shields.io/badge/Tauri-2-24c8db?logo=tauri&logoColor=white" alt="Tauri 2" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white" alt="Python 3.12" /></a>
  <a href="https://github.com/MetaCubeX/mihomo"><img src="https://img.shields.io/badge/core-mihomo-6d4aff" alt="mihomo" /></a>
  <a href="https://npcap.com/"><img src="https://img.shields.io/badge/Npcap-1.90%2B-1f6feb" alt="Npcap" /></a>
  <a href="https://developer.microsoft.com/microsoft-edge/webview2/"><img src="https://img.shields.io/badge/WebView2-required%20%C2%B7%20auto--install-0078d6?logo=microsoftedge&logoColor=white" alt="WebView2" /></a>
  <a href="https://scapy.net/"><img src="https://img.shields.io/badge/scapy-2.8-2ea043" alt="scapy" /></a>
  <a href="https://jrsoftware.org/isinfo.php"><img src="https://img.shields.io/badge/installer-Inno%20Setup%206-2ea043" alt="Inno Setup 6" /></a>
  <a href="#快速开始"><img src="https://img.shields.io/badge/install-PowerShell%20one--liner-5391fe?logo=powershell&logoColor=white" alt="PowerShell one-liner" /></a>
  <a href="https://github.com/silicon-sbt/Sirocco/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/tests-338%20passed-2ea043" alt="338 tests passed" /></a>
</p>

<p align="center">
  <a href="#特性"><img src="https://img.shields.io/badge/%E4%B8%BB%E6%9C%BA-%E9%9B%B6%E9%85%8D%E7%BD%AE-2ea043" alt="主机零配置" /></a>
  <a href="#特性"><img src="https://img.shields.io/badge/Switch%20%2F%20PS5%20%2F%20Xbox-%E6%94%AF%E6%8C%81-e60012" alt="Switch / PS5 / Xbox" /></a>
  <a href="#特性"><img src="https://img.shields.io/badge/%E5%A4%9A%E4%B8%BB%E6%9C%BA-%E6%94%AF%E6%8C%81-2ea043" alt="多主机" /></a>
  <a href="#特性"><img src="https://img.shields.io/badge/%E5%85%A8%E7%94%A8%E6%88%B7%E6%80%81-%E4%B8%8D%E6%94%B9%E7%B3%BB%E7%BB%9F%E7%BD%91%E7%BB%9C-2ea043" alt="全用户态 · 不改系统网络" /></a>
  <a href="#特性"><img src="https://img.shields.io/badge/NAT-%E7%B1%BB%E5%9E%8B%E6%A3%80%E6%B5%8B-3b82f6" alt="NAT 类型检测" /></a>
  <a href="#特性"><img src="https://img.shields.io/badge/%E4%B8%BB%E9%A2%98-%E6%B5%85%E8%89%B2%2F%E6%B7%B1%E8%89%B2-8b5cf6" alt="浅色/深色主题" /></a>
</p>

<p align="center">
  <a href="https://github.com/deepseek-ai/deepseek-harness"><img src="https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white" alt="powered by dsh" /></a>
</p>

<p align="center">
  <a href="https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe"><img src="https://img.shields.io/badge/%E2%AC%87%20%E4%B8%80%E9%94%AE%E4%B8%8B%E8%BD%BD-Sirocco--Setup.exe-2ea043?style=for-the-badge" alt="一键下载" /></a>
  <a href="https://silicon-sbt.github.io/Sirocco/"><img src="https://img.shields.io/badge/%E4%B8%8B%E8%BD%BD%E9%A1%B5-silicon--sbt.github.io%2FSirocco-3b82f6?style=for-the-badge" alt="下载页" /></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#界面预览">界面预览</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="docs/ARCHITECTURE.md">架构文档</a> ·
  <a href="https://github.com/silicon-sbt/Sirocco/releases">更新日志</a> ·
  <a href="https://github.com/silicon-sbt/Sirocco/issues">问题反馈</a>
</p>

## 目录

- ✨ [特性](#特性)
- 📸 [界面预览](#界面预览)
- 🚀 [快速开始](#快速开始)
- 🧭 [工作原理](#工作原理)
- 📊 [实测数据](#实测数据)
- ❓ [常见问题](#常见问题)
- 🧱 [从源码运行 / 构建](#从源码运行--构建)
- 📁 [项目结构](#项目结构)
- ⚠️ [已知限制](#已知限制)
- 🤝 [贡献与反馈](#贡献与反馈)
- 📄 [许可证与致谢](#许可证与致谢)

## 特性

- **主机零配置** —— Switch / PS5 / Xbox 连上同一个 WiFi 就行：PC 在局域网里抢先应答 DHCP，把网关与 DNS 都指向自己；主机流量经 Npcap 二层中继交给 PC 上的 mihomo。**不改主机网络设置、不装证书、不开热点**。
- **多主机** —— 每台主机固定分到 `.200–.250` 的一个 IP，逐台添加、在线状态实时可见；也支持「**手动 IP**」模式（主机手填 IP / 掩码 / 网关 / DNS 4 行）。
- **全用户态** —— 只起三个用户态组件（DHCP 抢答 / Npcap 二层中继 / mihomo 边车）：**不改 IP、不改路由、不改 DNS、不开 IP 转发、不装驱动**；只把 TUN / fake-ip DNS 当硬冲突（Clash Verge 可继续开、系统代理可保留，只要关 TUN）。
- **Clash 生态兼容** —— 订阅 URL / 本地 YAML / 粘贴 YAML / 从 Clash Verge 导入；规则、策略组、节点下拉、延迟、固定节点都照用；订阅缓存保存在本地，节点凭据不入库。
- **NAT 类型可测** —— 主机看到的 NAT 由出口节点协议决定：Hysteria2（UDP 全锥）→ A/B，适合联机；VMess / anytls（UDP 走 TCP）通常 F。「测 NAT」经当前出口向多个 STUN 服务器探测映射是否稳定。
- **实时冲突检测** —— 每 2 秒现测 TUN / fake-ip DNS / 系统代理；TUN 抢路由时红色横幅提醒，关掉后自动消失。
- **原生界面** —— 原生 HTML/CSS/JS（无前端构建链），浅色 / 深色主题；启动 / 停止有步骤进度条；**启动约 1.4–1.7s、停止约 1.1s**（网卡信息走原生 iphlpapi，启动不重下订阅缓存）。
- **省心安装** —— 不需要安装 Python（安装包内置运行时）；安装包 / 一键脚本自动补 **WebView2**（缺失静默装）与 **Npcap**（自动下载官方安装包并弹向导）；每用户目录安装，**无需管理员权限**。

## 界面预览

| 仪表盘 · 浅色 | 仪表盘 · 深色 |
| :---: | :---: |
| ![仪表盘 · 浅色](docs/screenshots/dashboard-light.png) | ![仪表盘 · 深色](docs/screenshots/dashboard-dark.png) |

| 订阅 | 出口节点选择 | 连接方式 |
| :---: | :---: | :---: |
| ![订阅](docs/screenshots/subscriptions.png) | ![出口节点选择](docs/screenshots/node-picker.png) | ![连接方式](docs/screenshots/connect.png) |

> 截图来自本机安装版 v0.2.5（MAC / 内网 IP / 订阅信息已替换为示例值）。

## 快速开始

### 一键安装（推荐）

在 PowerShell 里粘贴这一行、回车：

```powershell
irm https://github.com/silicon-sbt/Sirocco/releases/latest/download/install.ps1 | iex
```

自动完成：下载最新版完整安装包 → 校验 SHA-256 → 静默安装 → **自动补前置**（WebView2 缺失静默装；Npcap 缺失时自动下载官方安装包并弹出安装向导）→ 启动 Sirocco。

脚本参数（下载后运行）：`-Lite`（精简版）、`-NoLaunch`（装完不启动）、`-Version 0.2.5`（指定版本）、`-SkipPrereq`（跳过前置安装）、`-Mirror <前缀>`（下载镜像）。

> **GitHub 打不开 / 很慢**：在链接前加镜像前缀，如 `https://gh-proxy.com/https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe`；脚本自带 `gh-proxy.com` / `ghproxy.net` / `gh.llkk.cc` 回退。

### 下载

| 版本 | 大小 | 说明 | 下载 |
| --- | :---: | --- | --- |
| 完整安装包 | 约 38 MB | 内置运行时 + mihomo / geodata + WebView2 引导 | **[⬇ Sirocco-Setup.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup.exe)** |
| 精简安装包 | 约 16 MB | 不含内核 / geodata，首次启动按「首次设置」在线下载 | [Sirocco-Setup-lite.exe](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-Setup-lite.exe) |
| 便携版 | 约 52 MB | 解压即用（不写系统目录；仍需 Npcap + WebView2） | [Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip) |
| 校验和 | — | SHA-256 | [SHA256SUMS.txt](https://github.com/silicon-sbt/Sirocco/releases/latest/download/SHA256SUMS.txt) |

旧版本 / 手动下载：到 [Releases](https://github.com/silicon-sbt/Sirocco/releases) 选具体版本（`Sirocco-Setup-<版本>.exe` / `-lite.exe` / `-portable.zip`）。同一个文件同时提供稳定文件名 `Sirocco-Setup.exe` 等，方便 `latest/download` 永久链接。

### 系统要求

- **系统**：Windows 10 / 11 x64
- **Npcap**（必需，抓帧 / 注入用；不随 Sirocco 分发——免费版许可不允许再分发、也没有静默安装参数）：
  - **不用自己去别处下载**：一键安装 / 安装包会自动从 npcap.com 下载官方安装包并打开安装向导（弹 UAC → 点 Install 即可，装完继续）；
  - 已经装完 Sirocco 才发现缺 Npcap？在「首次设置」页点 **「一键下载并安装 Npcap」**（或到 <https://npcap.com/#download> 手动装），装完点「刷新」。
- **WebView2 Runtime**：Windows 11 通常自带；缺失时安装包内置的微软 Evergreen Bootstrapper 会**静默安装**（需联网）
- **不需要安装 Python**：安装包已内置运行时（Python 3.12 + scapy / PyYAML）
- 安装 Sirocco 本身**不需要管理员权限**（装到当前用户目录 `%LOCALAPPDATA%\Programs\Sirocco`）；只有 Npcap 安装向导会请求 UAC；创建桌面 / 开始菜单快捷方式，可在「设置 → 应用」或开始菜单卸载
- **没有代码签名**：首次运行可能被 SmartScreen 拦一下 → 点「更多信息 → 仍要运行」

### 便携版

下载 [Sirocco-portable.zip](https://github.com/silicon-sbt/Sirocco/releases/latest/download/Sirocco-portable.zip)，解压到任意目录，双击 **Sirocco.exe** 即可（便携版不含前置自动安装：仍需 Npcap + WebView2；缺 Npcap 时可在首次设置页一键装；不写系统目录，配置与日志在程序目录内）。

### 首次使用

1. 打开 Sirocco，按「首次设置」走：**网卡 → 发现主机 → 订阅 → 内核**。
2. **连接方式**：默认「自动 · DHCP 抢答」（主机零配置）；也可以切「手动 IP」（主机手填 4 行：IP / 子网掩码 / 网关 / DNS）。详见 [手动 IP 模式](#手动-ip-模式)。
3. **发现主机**：确保 PC 与主机在同一个局域网、主机已连上 WiFi；点「发现主机」扫描当前网络的所有设备（ARP 扫全域约 2 秒 + ARP 缓存 + 被动听 10 秒 DHCP），在弹窗里点「添加」把主机加入列表（每台主机会分到 .200–.250 的一个 IP）。支持多台主机，逐台添加。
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

## 工作原理

```
主机 ──DHCP 抢答──▶ 拿到 PC 的 IP / 网关 / DNS（.200–.250）
主机 ──Npcap 二层帧──▶ 中继（TCP/UDP → SOCKS5；DNS → 节点侧干净解析）
                          └──▶ mihomo 边车 ──▶ 订阅节点 ──▶ Internet
PC 自身流量不经过 Sirocco；控制台 / Tauri 壳只负责编排、订阅、节点与状态展示
```

- **完整架构**（拓扑图、数据面、端口、组件职责、冲突检测、实测数据、设计取舍）：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **依赖与版本**（内置运行时、mihomo / geodata、Npcap / WebView2、构建工具、许可）：[docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)
- **技术栈**：Python 3.12（内置）+ fastwire（数据面纯字节）/ scapy / PyYAML · mihomo（Go sidecar）· Npcap 用户态二层 · Tauri 2（Rust）· 原生 HTML/CSS/JS（无前端构建链）

> 一句话：**DHCP 抢答 + Npcap 二层中继 + mihomo 边车** 全用户态；不改系统网络、不装驱动、不需要管理员权限；只把 TUN / fake-ip DNS 当作硬冲突（Clash Verge 可继续开、系统代理可保留，只需关 TUN）。

## 实测数据

测试环境：Windows 10 22H2、单有线网卡、水星 D128 百兆路由器；同一节点、同一个 30 MB 测速文件。

| 场景 | 注入限速 | 实测 | 重传 |
| --- | :---: | :---: | :---: |
| Switch Lite · 2.4GHz（信道 11） | 24 / 26 | 23.3 / 24.5 Mbps | 零重传 |
| Switch Lite · 2.4GHz | 28 | 开始丢包 | — |
| 手机 · 5GHz（866 Mbps 协商） | 60 | **51.9 Mbps** | 零重传 |
| 手机 · 5GHz | 65–70 | 开始丢包 | — |
| 手机 → PC 直连（不经节点） | — | 85.1 Mbps | — |
| 手机 → 经当前节点 | — | 68–79 Mbps | — |

- **主机侧最后的天花板是 WiFi 链路，不是 Switch Lite 的硬件规格**：Nintendo 官方规格里 Switch Lite 支持 2.4 / 5 GHz、802.11 b/g/n/ac（和 Switch / OLED 同一颗 Broadcom BCM4356 2×2 802.11ac 芯片）。实测 Switch Lite 落在 2.4GHz 信道 11（路由 5GHz 在 149 信道，Switch 的区域限制可能看不到）；手机连 5GHz 866Mbps 才能跑到 51.9 Mbps。
- **百兆口实际天花板 ~85–90 Mbps**（手机→PC 直连 85.1），经当前节点 68–79 —— 所以「百兆网」过这条链到不了 100。
- 「设置」里的「注入限速」按环境调：**2.4G 主机 24–26，5GHz 主机可试 60**；`0` = 不限。

## 常见问题

### Switch 报 2110-3131 / 主机连不上互联网

最常见的原因是 **PC 上同时开着其他代理软件的 TUN 模式**（如 Clash Verge 的 TUN）：TUN 会抢走默认路由、把 DNS 变成 fake-ip，Sirocco 中继拿不到真实解析，主机就连不上。

- 处理：在 Verge 里**只关掉「TUN 模式」**——Verge 可以继续开着、系统代理可以保留；然后在 Sirocco 里重新启动任务，并切回 Hysteria2 节点。
- Sirocco 内置冲突检测：检测到 TUN / fake-ip DNS 时会显示红色横幅，关掉 TUN 后自动消失。
- 若必须保留 TUN：只能临时把 DNS 上游改成路由器地址、节点切到可用的 VMess（主机 NAT 会是 F），不推荐长期使用。

### 主机连上了但外网 IP 没变 / 国外网站打不开

- 先确认用的是**国外** IP 检测站；国内站点直连，IP 不会变。
- 确认节点可用：仪表盘「测 NAT」有响应；换一个 Hysteria2 节点试试。
- 本工具的 DNS 会经节点侧解析，不需要手动改 DNS；如果刚切换过节点，稍等几秒或重开目标 App 再试。

### 打开 Sirocco 提示缺少 Npcap / 无法发现主机

安装 [Npcap](https://npcap.com/#download)（不需要勾 WinPcap 兼容模式）；安装后重新打开 Sirocco。发现主机时请确认 PC 与主机在同一网段、主机亮屏并已连接 WiFi。

### 主机一直显示「离线 / 缓存」？

「缓存」= 设备休眠或暂未回应 ARP；亮屏后 1–2 秒内会变「在线」。「离线」= 当前 ARP / DHCP 都没看到它：确认主机已连上同一个 WiFi（不是访客网络 / 开了 AP 隔离），必要时在主机上「忘记此网络」重连一次。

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

测试：`python -m unittest discover -s tests`（Windows，**338 个单元测试**；CI 在 windows-latest / Python 3.12 上跑）。

### 命令行

```powershell
python sirocco.py serve | start | stop | status | node | sub | core | discover | plan | doctor | topology | init
```

| 命令 | 作用 |
| --- | --- |
| `serve` | 起后端 + 界面（默认 <http://127.0.0.1:18765>） |
| `start` / `stop` / `status` | 启动 / 停止 / 查看全部组件（mihomo + 中继 + DHCP 抢答） |
| `node` | 查看 / 固定出口节点 |
| `sub` | 导入 / 查看订阅（URL 或本地 YAML） |
| `core` | 下载 / 查看 mihomo 内核与 geodata |
| `discover` | 抓包 + DHCP 发现主机 |
| `doctor` / `plan` / `topology` / `init` | 环境体检 / 打印解析后的配置 / 拓扑 / 初始化 `config.yaml` |

### 内核与依赖

- mihomo 内核与 geodata 不随仓库分发；运行 `python sirocco.py core --install`（或界面首次设置）下载到 `core/`。
- Npcap 不随包分发，需用户自行安装。
- 前端无构建链（原生 HTML/CSS/JS），只有两个内嵌 MIT 库（qrcode-generator、hyperellipse），见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 项目结构

```
sirocco/        Python 后端：配置解析、订阅、mihomo 编排、serve.py（本机 API + 静态 UI）
tools/          数据面：datapath/gateway_relay5.py（Npcap 二层中继）、fastwire.py、dhcp-race/dhcp_racer_fast.py（DHCP 抢答）
ui/             原生 HTML/CSS/JS 界面（无构建链）
shell/          Tauri 2 桌面壳（Rust）
scripts/        build_release.py（组装便携包 + Inno Setup 安装包）
installer/      Sirocco.iss（Inno Setup 脚本）
install.ps1     一键安装脚本（下载 / 校验 / 安装 / 补前置）
tests/          单元测试（338 个）
docs/           架构、依赖、下载页、界面截图
```

## 已知限制

- 仅 Windows 10/11 x64；Android 版本在规划中。
- 需要 Npcap；安装器会提示但不捆绑（许可原因）。
- 其他代理软件的 **TUN** 与 Sirocco 互斥（只能关 TUN，或换独立设备）；系统代理可共存。
- 主机 NAT 类型由出口节点协议决定（Hysteria2 全锥 / VMess 多为对称），不是路由器决定。
- 主机侧速度天花板是 WiFi 链路（见 [实测数据](#实测数据)）：2.4G 主机 24–26 Mbps 档，5GHz 可试 60。
- `scapy` 为 GPL-2.0-only，与本项目 GPL-3.0 的组合作品兼容性存在争议；后续计划把抓包 / 发包边界隔离或替换实现，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- 托盘 / 开机自启、sing-box / Xray 适配层、热点拓扑、自动更新尚未实现。

## 贡献与反馈

- Bug / 功能建议：[Issues](https://github.com/silicon-sbt/Sirocco/issues/new/choose)（已配 Bug / 功能模板）
- 参与贡献：[CONTRIBUTING.md](CONTRIBUTING.md)（开发环境 / 测试 / PR 约定）；安全问题请按 [SECURITY.md](SECURITY.md) **私下报告**，不要发公开 issue
- PR 欢迎；改动前建议先开 issue 对齐，提交前跑 `python -m unittest discover -s tests`，架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 界面改动请在浅色 / 深色 + WebView2 环境都看一眼（圆角兜底、弹窗、菜单有专门的踩坑说明在 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)）
- 仓库：<https://github.com/silicon-sbt/Sirocco> · 发布包：[Releases](https://github.com/silicon-sbt/Sirocco/releases) · 下载页：<https://silicon-sbt.github.io/Sirocco/>

## 许可证与致谢

本项目以 **GPL-3.0** 发布，全文见 [LICENSE](LICENSE)；第三方组件与许可见 [THIRD_PARTY.md](THIRD_PARTY.md)；依赖版本见 [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)。

Sirocco（原 Aegis）站在这些项目肩膀上：

- [mihomo](https://github.com/MetaCubeX/mihomo) —— 代理内核与 geodata
- [Tauri](https://tauri.app) 2 —— 桌面壳（Rust）
- [scapy](https://scapy.net) / [PyYAML](https://pyyaml.org) —— 抓包发包 / 配置解析（内置 Python 3.12 运行时）
- [Npcap](https://npcap.com) —— Windows 用户态抓包（用户自行安装，不随包分发）
- [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) —— 系统 WebView 运行时
- [Inno Setup](https://jrsoftware.org/isinfo.php) —— 安装包
- [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator)、[hyperellipse](https://github.com/mikhailmogilnikov/hyperellipse) —— 界面内嵌 MIT 库
- [Clash Verge](https://github.com/clash-verge-rev/clash-verge-rev) —— 订阅导入兼容与体验参考（无代码依赖）

<p align="center">
  <sub>Sirocco（原 Aegis）· GPL-3.0 · 仅供学习与合法用途</sub>
</p>
