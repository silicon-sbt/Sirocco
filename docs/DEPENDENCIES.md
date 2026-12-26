# 依赖与版本

本文列出 Sirocco 运行、打包与开发用到的组件及版本；许可条款见 [THIRD_PARTY.md](../THIRD_PARTY.md)。版本以仓库内的 `requirements.txt`、`core/VERSION`、`shell/src-tauri/Cargo.lock` 与安装包实际打包为准。

## 1. 运行时（安装包 / 便携版内置）

| 组件 | 版本 | 用途 | 许可 | 打包位置 |
| --- | --- | --- | --- | --- |
| Python（embeddable） | **3.12.10** | 后端与工具脚本运行时 | PSF License | `runtime/python/` |
| scapy | **2.8.0** | 构造 / 解析以太网、IP、TCP / UDP、DHCP、ARP 帧（经 Npcap） | **GPL-2.0-only** | `runtime/python/Lib/site-packages/` |
| PyYAML | **6.0.5** | 读写 `config.yaml`、订阅 YAML、边车配置 | MIT | 同上 |
| mihomo | **v1.19.35** | 代理内核（独立边车进程） | GPL-3.0 | `core/mihomo.exe` |
| meta-rules-dat（geodata） | 随 mihomo v1.19.35 发布包 | `Country.mmdb`、`geoip.dat`、`geosite.dat`、`ASN.mmdb` | GPL-3.0 | `core/` |
| qrcode-generator | **1.4.4** | 订阅分享二维码（本地生成 SVG） | MIT | `ui/qrcode.js`（内嵌，保留许可头） |
| hyperellipse | **1.0.5** | CSS `corner-shape` polyfill（旧 WebView2 / 浏览器连续曲率圆角） | MIT | `ui/vendor/hyperellipse.js`（内嵌，保留许可） |
| Tauri 2 | **2.13.1**（`tauri-build` 2.8.1；CLI `^2.1.0`） | 桌面壳：原生窗口、拉起后端、退出清理 | Apache-2.0 OR MIT | `Sirocco.exe`（编译产物） |
| WebView2 Runtime | 系统 Evergreen | Tauri 界面渲染 | Microsoft 许可 | **外部前置**，不随包分发 |
| Sirocco 后端 / UI / 脚本 | 0.2.1 | 本项目 | GPL-3.0 | 随包 |

> 安装包 / 便携版已内置 Python 运行时与 scapy / PyYAML，**用户无需安装 Python**。内置运行时的 Python 许可文件随 `runtime/python/LICENSE.txt` 分发，各 pip 包的 `*.dist-info` 保留在 `site-packages` 内。

## 2. 外部前置（用户自行安装，不随包分发）

| 组件 | 说明 |
| --- | --- |
| **Npcap** | Windows 抓包 / 注入驱动与库（<https://npcap.com/>）。许可为 Npcap 专有 EULA；免费版有安装台数限制，再分发 / 静默部署 / 超额度需 OEM 许可，因此 **不随 Sirocco 分发**。用户可随 Wireshark 勾选安装或从官网下载；安装包 / 一键脚本在缺失时会**从 npcap.com 下载官方安装包并启动其安装向导**（免费版无静默参数，需 UAC + 点 Install）；应用内「首次设置」也有「一键下载并安装 Npcap」；也可从 Wireshark 勾选或官网手动装。 |
| **WebView2 Runtime** | Windows 11 通常自带；Windows 10 缺失时由安装包内置的微软 **Evergreen Bootstrapper**（<https://developer.microsoft.com/microsoft-edge/webview2/>，微软允许随应用分发）静默安装（需联网）；便携版需手动装。 |
| **代理订阅 / 节点** | 用户自备的 Clash 订阅（URL / YAML）或 Clash Verge 现有配置；Sirocco 不提供节点。 |
| **代理节点出口** | 主机 NAT 类型由节点协议决定（Hysteria2 → A/B；VMess 等 → F），见 [ARCHITECTURE.md](ARCHITECTURE.md) `4.5。 |

## 3. 源码运行 / 开发 / 构建

| 组件 | 版本要求 | 用途 |
| --- | --- | --- |
| Python | **3.10+**（开发机；安装包内置 3.12.10） | 后端与工具；`pip install -r requirements.txt`（`scapy>=2.5`、`pyyaml>=6.0`） |
| Node.js + npm | 任意现代 LTS | 构建桌面壳（Tauri CLI） |
| Rust | **1.77+**（stable，MSVC 工具链） | 编译 Tauri 壳（`shell/src-tauri/Cargo.lock` 锁定依赖） |
| Inno Setup | **6.7.4**（仅构建安装包时使用） | 编译 `installer/Sirocco.iss`；只用于生成 Setup.exe，不随产物分发 |
| Npcap | 与运行时相同 | 开发调试抓帧 / 注入 |

构建入口：

```powershell
python sirocco.py core --install              # 下载 mihomo + geodata（校验 SHA-256；带镜像回退）
pip install -r requirements.txt
cd shell; npx tauri build --no-bundle; cd ..   # 构建桌面壳 → shell/src-tauri/target/release/sirocco-shell.exe
python scripts/build_release.py             # 组装运行时 → 便携 zip + 完整 / lite 安装包
```

发布构建脚本会缓存并复用以下内容（默认在 `C:\SiroccoBuild`）：

- `cache/python-3.12.10-embed-amd64.zip`（python.org 或华为镜像）与 `cache/wheels/*.whl`（`pip download --platform win_amd64 --python-version 312 --abi cp312` 获取 cp312 轮子）
- `runtime/python/`（解压后的内置运行时；`python312._pth` 指向 `Lib\site-packages` 与程序根目录）
- `inno-setup/ISCC.exe`（Inno Setup 6 编译器）与中文语言文件 `ChineseSimplified.isl`
- 产物输出到 `dist/`：`Sirocco-0.2.1-portable.zip`、`Sirocco-Setup-0.2.1.exe`、`Sirocco-Setup-0.2.1-lite.exe`
- 发布上传目录 `dist/release/`：同时放版本名与**稳定名**（`Sirocco-Setup.exe`、`Sirocco-Setup-lite.exe`、`Sirocco-portable.zip`，供 `releases/latest/download/<name>` 永久链接）、`install.ps1`（一键安装脚本）与 `SHA256SUMS.txt`；`python scripts/build_release.py --assemble-only` 可用已有 `dist/` 产物只重建这个目录
- 发版：`gh release create v<ver> dist/release/* --title "Sirocco <ver>" --notes-file <notes>`（或 `gh release upload v<ver> dist/release/* --clobber` 覆盖已有 release）；大文件经代理上传不稳定时，用 `curl --http1.1 -H 'Expect:' --limit-rate 500k` 逐个大文件上传更稳

## 4. 版本与校验来源

- Python 依赖：`requirements.txt`（`scapy>=2.5`、`pyyaml>=6.0`）；安装包实际为 scapy 2.8.0 / PyYAML 6.0.5。
- 内核与 geodata：`core/VERSION` 记录 tag、资源名、下载地址与 SHA-256；`sirocco.py core --install` 校验后写入。
- 前端内嵌库：`ui/qrcode.js`、`ui/vendor/hyperellipse.js` 顶部保留原版权与许可；`ui/vendor/hyperellipse.LICENSE` 为完整 MIT 文本。
- Rust 依赖：`shell/src-tauri/Cargo.lock`；许可证以各 crate 元数据为准。
- 第三方许可与合规提示（含 **scapy GPL-2.0-only 与 GPL-3.0 的兼容性说明**）：[THIRD_PARTY.md](../THIRD_PARTY.md)。

## 5. 许可注意

- 本项目整体 **GPL-3.0**；mihomo / meta-rules-dat 为 **GPL-3.0**；scapy 为 **GPL-2.0-only**（与 GPL-3.0 组合作品的兼容性存在争议，详见 THIRD_PARTY）；PyYAML、qrcode-generator、hyperellipse 为 **MIT**；Tauri 2 为 **Apache-2.0 OR MIT**；Npcap 为专有许可、**不随包分发**。
- 安装包内包含 mihomo 与 geodata 时，适用其 GPL-3.0 条款；lite 安装包不含内核，首次启动时在线下载。
- 安装包**未做代码签名**；发布产物与 SHA-256 见 [Releases](https://github.com/silicon-sbt/Sirocco/releases/tag/v0.2.1)。
