# 架构

Sirocco 让 **Switch / PS5 / Xbox** 通过 PC 上的代理上网，主机侧零配置。本文面向想评估、二次开发或排查问题的读者；依赖版本见 [DEPENDENCIES.md](DEPENDENCIES.md)，许可信息见 [THIRD_PARTY.md](../THIRD_PARTY.md)。

## 1. 设计目标与约束

- **主机零配置**：不改主机 IP / 网关 / DNS、不装证书、不开热点；主机连上同一局域网 WiFi 即可
- **不改系统网络**：不改 PC 的 IP / 路由 / DNS、不开 IP 转发、不装驱动、不接管系统代理；**不需要管理员权限**
- **单网卡可用**：PC 只有一块有线网卡也能工作
- **多主机**：每台主机固定分配一个 IP；支持「手动 IP」模式
- **内核可替换**：首发 mihomo（订阅 / YAML / 规则 / 策略组兼容 Clash 生态）
- **不做 ARP 欺骗**：避免污染整条二层、避免与商业方案专利冲突；采用 **DHCP 抢答 + Npcap 用户态二层中继**

### 关键取舍

| 备选方案 | 结论 | 原因 |
| --- | --- | --- |
| ARP 欺骗 + 内核驱动 | 不采用 | 污染整条二层；有专利风险；需要驱动 / 管理员权限 |
| WinDivert 重定向 | 不采用 | 仍依赖驱动；系统网络重置后驱动可能被清；单网卡转发需开 IP 转发，易形成回环 |
| IP 转发 / 改路由 / 改 DNS | 不采用 | 影响 PC 自身网络；单网卡回环；需要管理员 |
| **DHCP 抢答 + Npcap 二层中继** | **采用** | 全用户态、单网卡、不改系统网络；主机侧零配置 |
| fork Clash Verge 等 GUI | 不采用 | 目的不同；GPL 传染与上游维护成本高 |
| mihomo 作为 Sidecar 进程 | 采用 | 只经 socks5 / 控制口 / 配置文件交互，内核可替换（sing-box / Xray 预留适配层） |
| 自动选择 / url-test 节点 | 不采用（默认） | 主机 NAT 类型由出口节点协议决定，节点必须固定；否则 NAT 随节点跳变 |

## 2. 拓扑

```mermaid
flowchart LR
    subgraph LAN[局域网]
        HOST["Switch / PS5 / Xbox<br/>零配置：DHCP 或手填静态 IP"]
        ROUTER["家用路由器<br/>自带 DHCP"]
        PC["Windows PC<br/>Sirocco"]
    end

    subgraph SIROCCO["PC 用户态 · Sirocco"]
        DHCP["DHCP 抢答器<br/>UDP 67/68"]
        RELAY["Npcap 二层中继<br/>抓帧 / 注入"]
        MIHOMO["mihomo 边车<br/>socks5 :17890 / 控制口 :19090"]
        UI["本地控制台 :18765<br/>+ Tauri 2 桌面壳"]
    end

    HOST <-->|"WiFi / 以太网（二层）"| ROUTER
    HOST <-->|"DISCOVER / REQUEST → OFFER / ACK"| DHCP
    ROUTER <-.->|"同时应答；Sirocco 抢答更快"| DHCP
    HOST <-->|"TCP / UDP / DNS 帧（Npcap）"| RELAY
    RELAY -->|"SOCKS5"| MIHOMO
    MIHOMO -->|"代理节点 / 规则"| NET(("Internet / 订阅节点"))
    UI --> DHCP
    UI --> RELAY
    UI --> MIHOMO
```

纯文字版：

```
主机 ──DHCP 抢答──▶ 拿到 PC 的 IP/网关/DNS（.200–.250）
主机 ──Npcap 二层帧──▶ 中继（TCP/UDP → SOCKS5；DNS → 节点侧干净解析）
                          └──▶ mihomo 边车 ──▶ 代理节点 ──▶ Internet
PC 自身流量不经过 Sirocco；控制台 / Tauri 壳只负责编排、订阅、节点与状态展示
```

### 端口

| 端口 | 协议 | 用途 |
| --- | --- | --- |
| 67 / 68 | UDP | DHCP 抢答（主机 ↔ Sirocco） |
| 53 | UDP/TCP（中继拦截） | 主机 DNS 查询（发往 PC 的 53），由中继经节点侧解析 |
| 17890 | TCP / SOCKS5 | mihomo 入站；中继的上游 SOCKS5 |
| 19090 | HTTP | mihomo 控制口（固定节点、热重载、切换订阅） |
| 18765 | HTTP | Sirocco 本地控制台 / REST API（仅 127.0.0.1） |

## 3. 组件与职责

| 组件 | 位置 | 职责 |
| --- | --- | --- |
| Tauri 2 桌面壳 | `shell/src-tauri/` | 原生窗口；拉起后端；单实例激活；关窗时 POST `/api/shutdown` 停组件并等后端退出，兜底 `sirocco.py stop` |
| 本地控制台 UI | `ui/` | 原生 HTML/CSS/JS（无构建链）：仪表盘 / 连接方式 / 订阅 / 流量 / 日志 / 设置；浅深主题、实时主机状态、NAT、冲突横幅 |
| 编排后端 | `sirocco/serve.py` 等 | 本地 HTTP API；配置、订阅、主机、节点、NAT、冲突检测；异步启停 + 互斥 + 孤儿进程清理 |
| DHCP 抢答器 | `tools/dhcp-race/dhcp_racer_fast.py` | 监听 DISCOVER / REQUEST；按 chaddr 下发固定 IP、网关、DNS；旧租约 INIT-REBOOT / RENEW 回 NAK 促使重新 DISCOVER |
| Npcap 二层中继 | `tools/datapath/gateway_relay5.py` | 抓取主机 TCP/UDP/DNS 帧；TCP/UDP 经 SOCKS5；DNS 干净解析；分段、限速、ARP 应答、多主机 MAC 学习 |
| mihomo 边车 | `core/mihomo.exe` | 订阅 / 规则 / 策略组 / 节点；固定出口；socks5 入站 + 控制口；热重载 |
| 内核与 geodata 获取 | `sirocco/corefetch.py` | `core --install` / 首次设置下载 mihomo + geodata，校验 SHA-256，带镜像回退 |
| 订阅 | `sirocco/subscription.py` | 导入 URL / 文件 / 粘贴 / Clash Verge；`data/subs.json` + `data/subs/*.yaml`；用量、分享二维码、右键菜单编辑 / 更新 |
| 网络信息 / 拓扑 | `sirocco/netinfo.py`、`topology.py` | 网卡 / IP / MAC / 路由 / DNS 探测；ARP 扫描与主机发现；冲突检测；实时在线状态（定向 ARP 探测） |
| NAT 检测 | `sirocco/natcheck.py` | 经 mihomo SOCKS5 UDP 向多个 STUN 服务器发 Binding，比较映射判断全锥 / 对称 |
| 进程管理 | `sirocco/supervisor.py`、`proc.py` | 起停 / 同步组件；按命令行识别并清理孤儿进程；所有子进程无控制台窗口（CREATE_NO_WINDOW） |

## 4. 数据面

### 4.1 DHCP 抢答（自动模式，默认）

1. 主机（Switch / 手机等）连上 WiFi 后发 **DHCP DISCOVER**（广播）。
2. Sirocco 抢在路由器前回 **OFFER**：分配 `.200–.250` 中该主机固定的 IP，网关 = PC IP，DNS = PC IP。
3. 主机发 **REQUEST**；Sirocco 回 **ACK**，租约生效。
4. 主机之后所有流量（TCP / UDP / DNS）都发往 PC；由中继接管（见 4.2）。

**旧租约**：新加入的主机往往还拿着路由器之前分配的旧 IP。设备重连时可能先发 INIT-REBOOT（请求旧 IP）或 RENEW；Sirocco 对「旧 IP ≠ 分配 IP」回 **NAK**，促使设备重新 DISCOVER。实际中路由器 ACK 常常比 NAK 先到，因此推荐在主机 WiFi 设置里 **「忘记此网络」再重连**，直接触发 DISCOVER → Sirocco 的 OFFER 抢答更快。

**多主机**：`config.network.hosts = [{mac, ip}]`；每台主机按 chaddr 对应自己的模板；第一台镜像到 `console_mac / console_ip`。运行中增删主机只重启中继与 DHCP 抢答，不动 mihomo。

### 4.2 Npcap 二层中继

- 用户态通过 Npcap 抓取主机发往 PC 的以太网帧并注入回包；**不改 IP 转发、不建虚拟网卡、不装驱动**。
- 仅处理已添加主机的流量；按真实源 IP 学习 MAC（多主机时回包发回真正发包的主机）；对主机的 ARP 请求代为应答（网关 / DNS 是 PC）。
- 以太网 padding 按 `ip.len` 截断；注入帧按 MSS = 1460 分段，避免超过主机网卡 MTU 被静默丢弃。
- **热路径是纯字节解析 / 构帧**（`tools/datapath/fastwire.py`，stdlib `struct`）：每包解析 ~5 µs、构帧 ~10 µs；旧版用 scapy 的 Packet 对象是 ~0.11 ms / ~0.42 ms，在 ~1,400 包/秒时单核就打满（16 Mbps 时 relay CPU 96% → 实测天花板 13.8 Mbps）。scapy 只剩 L2 socket（Npcap）与少见的 IP 分片在用。
- TCP / UDP 流经本机 SOCKS5（mihomo）转发；注入方向用令牌桶平滑（突发 ≤ 16 KB），适配主机 WiFi 省电模式的小缓冲，避免拥塞窗口被腰斩。令牌桶速率 = `relay.inject_mbps`（默认 24 Mbps）；它是**固定上限**——2.4GHz 的 Switch 24–26 干净、28 丢包；5GHz 的手机 60 干净、65 丢包。
- **拥塞控制**：初始 ssthresh 从 186 KB 提到 300 KB（≈60Mbps×40ms 的 BDP）——旧值会在 40ms 延迟 ACK 下把慢启动提前掐断，之后 Reno 每 RTT 才 +1 MSS，60 档只爬到 48.7；改后 51.9 Mbps、零重传。再大（ssthresh 512K / INIT_CWND 300–512K）都会瞬间丢包 RTO，已实测。
- **通告接收窗口 65535**（原 scapy 默认 8192）——主机上传方向不再被 8 KB 窗口卡死：上传 4.5 → 11–18 Mbps。`MIN_RTO` 按 RFC 6298 取 1.0 s（0.3 s 会被 WiFi 延迟 ACK 误判成丢包、引发假重传风暴）。
- **DNS**：中继拦截主机发往 PC:53 的查询，经 mihomo SOCKS 到节点侧做 TCP DNS（如 `1.1.1.1:53`，失败回退 `8.8.8.8`），按 TTL 缓存；AAAA 回 NODATA 强制 IPv4；避免国内 DNS 污染导致「出口 IP 对但部分站点打不开」。
- DHCP（UDP 67/68）不进入中继的 SOCKS 流。

### 4.3 mihomo 边车

- 独立进程 `core/mihomo.exe -d run/mihomo`；`socks / mixed 127.0.0.1:17890`、控制口 `127.0.0.1:19090`。
- 使用订阅 YAML 的规则 / 策略组；**固定出口节点**（启动时经控制口强制选择；切换节点 / 激活订阅时热重载并重新固定）。
- sniffer `override-destination: false`、关闭内置 DNS：避免嗅探改写目标与 fake-ip 干扰中继链路。
- 订阅激活 / 刷新优先 `PUT /configs?force=true` 热重载（mihomo / relay PID 不变），失败回退整组重启。

### 4.4 手动 IP 模式

切到 `manual` 后不跑 DHCP 抢答，只起 mihomo + relay 两个组件。连接方式页给出主机要填的 4 行（IP / 子网掩码 / 网关 / DNS；第一台默认 `.240`，其余 .200–.250 自动挑空闲）；主机侧选静态 IP 照抄。数据面与 DNS 中继不变；发现主机只做 ARP 扫描。

### 4.5 节点协议与主机 NAT

主机看到的 NAT 类型由 **出口节点协议** 决定，而不是路由器：

- **Hysteria2**（UDP over QUIC，全锥转发）→ 主机 NAT **A / B**，适合联机
- **VMess / 其它 UDP 走 TCP 隧道的中转协议** → 主机 NAT **F**

因此节点固定、不交给 url-test；仪表盘提供「测 NAT」（PC 侧近似，经 SOCKS5 UDP 向 4 个 STUN 服务器探测），主机实际 NAT 以主机网络测试为准。

### 4.6 冲突检测与兼容边界

- **其他代理软件的 TUN 模式与 Sirocco 互斥**：TUN 会抢走默认路由、把 DNS 变成 fake-ip，中继拿不到真实解析，主机可能报 Switch 2110-3131 等连接错误；也会吞掉 Sirocco mihomo 的出站。
- **系统代理不影响 Sirocco**：系统代理只改 WinINET；Sirocco 中继 / mihomo 走原始套接字。Clash Verge 可以继续开着、保留系统代理，**只需关闭 TUN**。
- Sirocco 每 2 秒检测：默认路由是否落在 TUN 网段、DNS 是否返回 fake-ip（28.0.0.0/8、198.18.0.0/15）、系统代理状态；发现硬冲突时显示红色横幅，关闭 TUN 后自动消失；系统代理只记录、不报警。

## 5. 控制面与桌面壳

- 后端：`runtime\python\pythonw.exe sirocco.py serve --port 18765`（安装版 / 便携版）；仅监听 127.0.0.1。
- 主要 API：`/api/status`、`/api/action`（异步启停 + 互斥）、`/api/setup`、`/api/conflicts`、`/api/host-status`（2s 轮询）、`/api/hosts`、`/api/node`、`/api/nat`、`/api/subs*`、`/api/shutdown` 等。
- 启停是异步的：`/api/action` 立即返回，后台线程执行，重复请求返回 busy；状态带 `action / action_error`；所有子进程无控制台窗口，避免抢前台。
- 桌面壳：启动时确保后端就绪（优先内置运行时，回退系统 Python）；关闭窗口 → `/api/shutdown` → 后端停组件退出；壳等待后端退出，超时则 `sirocco.py stop` 兜底并清理子进程。

## 6. 实测结果（展示）

> 测试环境：Windows 10 22H2 x64、单有线网卡、家用路由器、Switch Lite / 手机；结果随宽带、路由器、节点、订阅规则变化，仅作参考。

| 项目 | 结果 |
| --- | --- |
| 主机侧配置 | 零配置（自动 DHCP）；手动 IP 模式也可用 |
| Switch Lite 加速 | 公网出口变为节点所在地；NAT 类型 **A**；下载 / 上传 **24.5 / 18.0 Mbps**（注入限速 26；24 档 23.3 / 11.3） |
| 中继热路径（假主机基准） | 旧 scapy 版 **13.8 Mbps @ 1.02 核**（限速 24/120/不限都一样）→ fastwire 版 **23.7 Mbps @ 0.12 核**（24 档限速打满）、**83.6 Mbps @ 0.87 核**（120 档，100 Mbps 网卡） |
| WiFi 链路实测 | **Switch Lite 2.4GHz**（信道 11）：注入 24 / 26 → 23.3 / 24.5 Mbps（rexmit=0），28 丢包（17.8）；**手机 5GHz 866Mbps**：注入 60 → **51.9 Mbps**（31.46 MB/4.83 s，rexmit=0），65 / 70 丢包；手机→PC 直连 **85.1 Mbps**；PC 经节点 **68–79 Mbps**；Switch Lite 支持 2.4/5GHz+ac（BCM4356），25 不是硬件上限；路由 5G 在 149 信道，Switch 区域限制可能看不到 → 落在 2.4G |
| 慢启动阈值 | ssthresh 186→300 KB：手机 5GHz 60 档 48.7 → **51.9 Mbps**（0 重传）；INIT_CWND / ssthresh 再调大都会丢包（24.9–50 Mbps、165–437 重传） |
| DHCP 抢答 | 用户态应答约 **0.08 ms**；路由器 DHCP 应答约 18–334 ms；DISCOVER 时 Sirocco OFFER 约 0.6 ms、路由器约 1.8 ms |
| 旧租约迁移 | 路由器 ACK 常快于 NAK；推荐「忘记此网络」触发 DISCOVER（实测 OFFER → ACK 成功拿到 .200） |
| 多主机 | Switch + 手机同时在线；增删主机只重启中继 / DHCP，mihomo PID 不变 |
| 手动 IP | 主机手填 4 行即可；只起 mihomo + relay |
| 单元测试 | **321** 个（Windows / Python 3.12；GitHub Actions） |
| 安装包 | 完整 36.4 MB / lite 14.1 MB / 便携 zip 51.6 MB；内置 Python 运行时，无需系统 Python |

## 7. 目录结构

```
sirocco/                编排后端（API、配置、订阅、节点、NAT、冲突检测、进程管理）
tools/datapath/       二层中继（运行时使用 gateway_relay5.py）
tools/dhcp-race/      DHCP 抢答器（运行时使用 dhcp_racer_fast.py）
ui/                   本地控制台（原生 HTML/CSS/JS；vendor/ 内嵌 MIT 库）
shell/                Tauri 2 桌面壳（src-tauri/ 为 Rust 工程）
core/                 mihomo.exe + geodata（不随仓库；core --install 下载）
scripts/              发布构建（build_release.py）
installer/            Inno Setup 安装脚本（Sirocco.iss）
docs/                 架构、依赖文档
tests/                单元测试（unittest）
```

## 8. 边界与后续

- 目前仅 Windows 10/11 x64；Android 版本在规划中。
- 需要 Npcap（用户自行安装）；其它 TUN 客户端与 Sirocco 互斥。
- 内核适配层（sing-box / Xray）、托盘 / 开机自启、热点拓扑、自动更新尚未实现。
- 不提供节点 / 订阅；Sirocco 只是本机转发与编排工具，节点与订阅由用户自备。
