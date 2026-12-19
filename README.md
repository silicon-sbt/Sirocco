# Aegis · 主机加速器

[![CI](https://github.com/silicon-sbt/Aegis/actions/workflows/ci.yml/badge.svg)](https://github.com/silicon-sbt/Aegis/actions/workflows/ci.yml)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

让 **Switch / PS5 / Xbox** 通过 PC 上的代理上网，**主机侧零配置**：不用改主机网络设置、不用装证书、不用开热点；主机连上同一个 WiFi，流量就自动经过 PC 上的 mihomo。

- 形态：Windows 上运行三个用户态组件（DHCP 抢答 / Npcap 二层中继 / mihomo 边车），**不改 IP、不改路由、不改 DNS、不开 IP 转发、不装驱动**
- 支持多台主机（每台固定分配一个 IP）；也支持「手动 IP」模式（主机手填 IP / 掩码 / 网关 / DNS）
- 订阅 / YAML / 规则 / 策略组与 Clash 生态兼容；节点下拉、延迟、NAT 类型检测、实时冲突检测、浅色 / 深色主题
- 开源（GPL-3.0），先 Windows，Android 后续

> 仓库：<https://github.com/silicon-sbt/Aegis> · 发布包见 [Releases](https://github.com/silicon-sbt/Aegis/releases)

## 安装

### 安装包（推荐）

下载并运行 **Aegis-Setup-0.1.0.exe**（见 [Releases](https://github.com/silicon-sbt/Aegis/releases/tag/v0.1.0)）。

> 想要更小的安装包：**Aegis-Setup-0.1.0-lite.exe**（约 14 MB，不含 mihomo 内核 / geodata；首次启动按「首次设置」在线下载）。

- 系统：**Windows 10 / 11 x64**
- **Npcap**：需要单独安装（抓帧 / 注入用；安装 Wireshark 时勾选 Npcap，或到 <https://npcap.com/#download> 下载）。Npcap 不随 Aegis 分发；安装器会检测并在缺失时给出提示
- **WebView2 Runtime**：Windows 11 通常自带；若缺失，安装器会提示下载（<https://developer.microsoft.com/microsoft-edge/webview2/>）
- **不需要安装 Python**：安装包已内置运行时（Python + scapy / PyYAML）
- 默认安装到当前用户目录（`%LOCALAPPDATA%\Programs\Aegis`），无需管理员权限；创建桌面 / 开始菜单快捷方式；可在「设置 → 应用」或开始菜单卸载

### 便携版

下载 **Aegis-0.1.0-portable.zip**，解压到任意目录，双击 **Aegis.exe** 即可（同样需要 Npcap + WebView2；不写系统目录，配置与日志在程序目录内）。

## 首次使用

1. 打开 Aegis，按「首次设置」走：**网卡 → 发现主机 → 订阅 → 内核**。
2. **连接方式**：默认「自动 · DHCP 抢答」（主机零配置）；也可以切「手动 IP」（主机手填 4 行：IP / 子网掩码 / 网关 / DNS）。
3. **发现主机**：确保 PC 与主机在同一个局域网、主机已连上 WiFi；点「发现主机」扫描，在弹窗里点「添加」把主机加入列表（每台主机会分到 .200–.250 的一个 IP）。支持多台主机，逐台添加。
4. **订阅**：导入 Clash 订阅（URL / 本地 YAML / 粘贴 YAML / 从 Clash Verge 导入）。
5. **节点**：在仪表盘选择出口节点。建议用 **Hysteria2** 节点（UDP 全锥 → 主机 NAT 类型 A/B，适合联机）；VMess 等 UDP 受限的节点主机 NAT 会是 F。可以点「测 NAT」验证。
6. **启动任务**；让主机重新连接一次 WiFi（或「忘记此网络」再重连），拿到分配的 IP、网关与 DNS（都指向 PC）。
7. 验证：主机 / 手机访问 **国外** IP 检测（如 <https://ip.sb>、<https://api.ipify.org>、<https://ipinfo.io>）应显示节点出口 IP；访问国内网站仍是本地宽带 IP（订阅规则里国内直连，属正常）。Switch 可用「互联网连接测试」确认。

### 主机还拿着路由器旧 IP？

新添加的主机往往还保留着路由器之前分配的旧 IP。**只关开 WiFi 可能只是续旧租约**；请在主机（手机 / 主机）的 WiFi 设置里对这个网络点 **「忘记此网络」**，再重新连接并输入密码。设备会重新发起 DHCP，Aegis 会把分配的 IP、网关、DNS 一起下发。

### 手动 IP 模式

切到「手动 IP」后，连接方式卡片会给出要填的 4 行（第一台默认 `.240`，第二台起自动挑空闲的 .200–.250）；在主机网络设置里选静态 IP 照抄即可，PC 侧默认不用改。保存后只重启 DHCP 抢答，不影响其他组件。

### 验证是否真的走了代理

- 用**国外** IP 检测站（ip.sb / ipify / ipinfo）——显示的是节点出口 IP 才说明走了代理；
- 国内 IP 查询（ipip.net、ip138、百度等）显示本地宽带 IP 是正常的：订阅规则默认国内直连；
- 仪表盘「主机」卡显示**在线 N 台**；连接方式页的主机行实时显示 在线 / 缓存 / 离线（缓存 = 设备休眠或暂未回应 ARP；亮屏后 1–2 秒内会变在线）。

## 常见问题

### Switch 报 2110-3131 / 主机连不上互联网

最常见的原因是 **PC 上同时开着其他代理软件的 TUN 模式**（如 Clash Verge 的 TUN）：TUN 会抢走默认路由、把 DNS 变成 fake-ip，Aegis 中继拿不到真实解析，主机就连不上。

- 处理：在 Verge 里**只关掉「TUN 模式」**——Verge 可以继续开着、系统代理可以保留；然后在 Aegis 里重新启动任务，并切回 Hysteria2 节点。
- Aegis 内置冲突检测：检测到 TUN / fake-ip DNS 时会显示红色横幅，关掉 TUN 后自动消失。
- 若必须保留 TUN：只能临时把 DNS 上游改成路由器、节点切到可用的 VMess（主机 NAT 会是 F），不推荐长期使用。

### 主机连上了但外网 IP 没变 / 国外网站打不开

- 先确认用的是**国外** IP 检测站；国内站点直连，IP 不会变。
- 确认节点可用：仪表盘「测 NAT」有响应；换一个 Hysteria2 节点试试。
- 本工具的 DNS 会经节点侧解析，不需要手动改 DNS；如果刚切换过节点，稍等几秒或重开目标 App 再试。

### 打开 Aegis 提示缺少 Npcap / 无法发现主机

安装 [Npcap](https://npcap.com/#download)（不需要勾 WinPcap 兼容模式）；安装后重新打开 Aegis。发现主机时请确认 PC 与主机在同一网段、主机亮屏并已连接 WiFi。

## 工作原理（简述）

- **DHCP 抢答**：PC 抢在路由器前回 OFFER / ACK，把主机 IP、网关、DNS 全部指向 PC；不改路由器、不改主机。
- **Npcap 二层中继**：PC 在用户态抓取主机的以太网帧并注入回包，TCP/UDP 转成 SOCKS5 给本机 mihomo；全程不依赖系统 IP 转发或驱动，因此不需要管理员权限，也不影响 PC 自己的网络。
- **mihomo 边车**：读取 Clash 订阅与规则；固定出口节点；只做透明转发（关闭内置 DNS、sniffer 不改目标）；DNS 经节点侧解析，避免污染。
- **冲突检测**：只把 TUN / fake-ip DNS 当作硬冲突；系统代理不影响 Aegis，可与 Clash Verge 共存（仅需关闭 TUN）。

## 从源码运行 / 构建

前置：Windows 10/11 x64、Python 3.10+（`scapy`、`pyyaml`）、Npcap；桌面壳需要 Node.js + Rust（Tauri 2）。

```powershell
pip install -r requirements.txt
python aegis.py serve          # 只起后端 + 控制台：http://127.0.0.1:18765
# 或者双击 启动.bat（有桌面壳时拉起壳，没有则用 pythonw 起后端并开浏览器）
```

构建桌面壳 / 发布包：

```powershell
python aegis.py core --install          # 下载 mihomo + geodata 到 core/
cd shell; npx tauri build --no-bundle; cd ..   # 产出 shell/src-tauri/target/release/aegis-shell.exe
python scripts/build_release.py         # 组装自包含运行时的便携包 + Inno Setup 安装包（见脚本 --help）
```

测试：`python -m unittest discover -s tests`（Windows，310 个单元测试；CI 在 windows-latest / Python 3.12 上跑）。

### 内核与依赖

- mihomo 内核与 geodata 不随仓库分发；运行 `python aegis.py core --install`（或界面首次设置）下载到 `core/`。
- Npcap 不随包分发，需用户自行安装。
- 前端无构建链（原生 HTML/CSS/JS），只有两个内嵌 MIT 库（qrcode-generator、hyperellipse），见 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 已知限制

- 仅 Windows 10/11 x64；Android 版本在规划中。
- 需要 Npcap；安装器会提示但不捆绑（许可原因）。
- 其他代理软件的 **TUN** 与 Aegis 互斥（只能关 TUN，或换独立设备）；系统代理可共存。
- 主机 NAT 类型由出口节点协议决定（Hysteria2 全锥 / VMess 多为对称），不是路由器决定。
- `scapy` 为 GPL-2.0-only，与本项目 GPL-3.0 的组合作品兼容性存在争议；后续计划把抓包 / 发包边界隔离或替换实现，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。
- 托盘 / 开机自启、sing-box / Xray 适配层、热点拓扑、自动更新尚未实现。

## 许可证

本项目以 **GPL-3.0** 发布，全文见 [LICENSE](LICENSE)；第三方组件与许可见 [THIRD_PARTY.md](THIRD_PARTY.md)。
