# 第三方组件与许可

Sirocco 主机加速器整体以 **GNU General Public License v3.0** 发布，完整条款见 [LICENSE](LICENSE)。本文件列出项目使用或交互的第三方组件及其许可；随仓库分发的第三方文件保留原版权与许可声明。依赖版本、打包位置与构建工具见 [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)，系统架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

| 组件 | 用途 | 许可证 | 分发方式 |
| --- | --- | --- | --- |
| **mihomo**（MetaCubeX） | 代理内核；独立边车进程（socks5 入站 + 控制口 API），不链接其代码 | **GPL-3.0** | 不随仓库分发；运行时由 `python sirocco.py core --install` 或界面首次设置从官方发布下载到 `core/` |
| **meta-rules-dat**（geodata） | mihomo 的 GeoIP / GeoSite 规则数据（`Country.mmdb`、`geoip.dat`、`geosite.dat`，可选 `ASN.mmdb`） | **GPL-3.0** | 同上，下载到 `core/`，不进入仓库 |
| **scapy**（`scapy>=2.5`） | 构造 / 解析以太网、IP、TCP/UDP、DHCP、ARP 帧，经 Npcap 抓帧与注入 | **GPL-2.0-only** | 不随仓库分发；`pip install -r requirements.txt` 从 PyPI 安装（安装包内置运行时中包含） |
| **PyYAML**（`pyyaml>=6.0`） | 读写 `config.yaml`、Clash 订阅 YAML 与边车配置 | **MIT** | 不随仓库分发；PyPI 安装（安装包内置运行时中包含） |
| **Tauri 2**（`tauri` 2.13.1、`tauri-build` 2.8.1、`@tauri-apps/cli` 2.13.1） | 桌面壳：原生窗口、拉起本地服务、退出清理 | **Apache-2.0 OR MIT** | 构建时从 crates.io / npm 获取；发布桌面壳时保留其版权与许可声明 |
| **qrcode-generator**（1.4.4，Kazuhiko Arase） | 订阅页「分享二维码」生成二维码 SVG | **MIT** | 已随仓库内嵌为 `ui/qrcode.js`（保留原版权与 MIT 许可头） |
| **hyperellipse**（1.0.5，Mikhail Mogilnikov） | CSS `corner-shape` 的跨浏览器 polyfill（不支持原生 squircle 的 WebView2 / 浏览器用 clip-path / SVG 还原连续曲率圆角） | **MIT** | 已随仓库内嵌为 `ui/vendor/hyperellipse.js`（保留原版权与 MIT 许可头，另见 `ui/vendor/hyperellipse.LICENSE`） |
| **Npcap**（Nmap Software LLC） | Windows 抓包 / 注入驱动与库（用户自行安装） | Npcap 专有许可（免费版有安装台数限制；再分发 / 静默部署 / 超额度需 OEM 许可） | **不随仓库或安装包分发**；用户自行从 <https://npcap.com/> 下载安装（安装 Wireshark 时可勾选）。本项目通过 scapy / libpcap 调用它 |
| **前端静态页**（`ui/`） | 本地控制台（原生 HTML/CSS/JS，无构建链） | GPL-3.0（本项目） | 随仓库分发 |
| **Rust 传递依赖** | 桌面壳构建依赖 | 各自许可见 `shell/src-tauri/Cargo.lock` 与 crates.io | 构建时获取 |

## 说明

- **mihomo 与 Npcap 的分离方式**：mihomo 是独立可执行文件，通过进程边界（命令行、配置文件、HTTP 控制口、socks5）交互，不链接进本项目；Npcap 是用户自行安装的系统组件，本项目只通过 scapy / libpcap 调用它。两者均不随本仓库分发。
- **scapy 许可提示**：scapy 为 **GPL-2.0-only**（仅 GPL v2，不含 "or later"），与本项目 GPL-3.0 是否构成组合作品存在兼容性争议；当前代码在进程内 `import scapy`。后续计划将抓包 / 发包边界隔离或替换为许可兼容的实现；在完成前，本项目如实记录现状，使用者 / 分发者请自行评估合规性。
- **内置运行时**：安装包内嵌 Python 运行时（PSF License）以及从 PyPI 安装的 scapy、PyYAML；随包附带其许可声明（Python 的 `LICENSE.txt`、各包的 `*.dist-info`）。mihomo 与 geodata 随安装包 / 便携版分发时适用其各自的 GPL-3.0 条款。
- **链接**：
  - mihomo：<https://github.com/MetaCubeX/mihomo>
  - meta-rules-dat：<https://github.com/MetaCubeX/meta-rules-dat>
  - scapy：<https://github.com/secdev/scapy>
  - PyYAML：<https://github.com/yaml/pyyaml>
  - qrcode-generator：<https://github.com/kazuhikoarase/qrcode-generator>
  - hyperellipse：<https://github.com/mikhailmogilnikov/hyperellipse>
  - Npcap：<https://npcap.com/>
  - Tauri：<https://tauri.app/>
