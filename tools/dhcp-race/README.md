# DHCP 抢答（运行时：`dhcp_racer_fast.py`）

Sirocco 的 DHCP 抢答器：只对配置里的主机 MAC 应答，PC 抢在路由器前回 OFFER / ACK，把网关与 DNS 都指向 PC。

- **运行时入口**：`sirocco/supervisor.py` 拉起 `tools/dhcp-race/dhcp_racer_fast.py`（共用组包模块在 `tools/datapath/fastwire.py`）。
- 由 `python sirocco.py start` 自动启动（`network.mode=dhcp` 时才启动；`manual` 模式跳过），一般不需要手动运行。
- 参数见 `python tools/dhcp-race/dhcp_racer_fast.py --help`（接口、本机 IP、主机列表、租约秒数等）。
- 早期实验脚本（`dhcp_race.py`、旧 selftest 等）与旧版中继脚本已移到本地归档 `_archive/old-tools/`，不在仓库里。
