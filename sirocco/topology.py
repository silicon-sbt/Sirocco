"""拓扑抽象：主机流量怎么进到 PC。

两种拓扑并存，配置 network.topology 选择：

  same_lan_gateway  （当前实现）主机仍连家里的 WiFi，我们用 DHCP 抢答把网关
                    写成 PC，再在二层抓帧注入中继。零硬件、零主机设置。
  hotspot           （预留）PC 用 USB 无线网卡开一个独立的 WiFi（AP 模式），
                    主机连这个 AP。PC 就是真正的路由器，不需要抢答、不需要
                    二层注入外来网关的帧；代价是需要一块支持 AP 模式的无线网卡。

这个模块只做「体检 + 说明 + 选择」，真正的启停仍由 supervisor 按拓扑分支执行。
"""
import subprocess

from . import proc


PS = "powershell.exe"


def _ps(script, timeout=20):
    try:
        out = subprocess.run([PS, "-NoProfile", "-Command", script],
                             capture_output=True, timeout=timeout, **proc.quiet_kwargs())
        return (out.stdout or b"").decode("utf-8", "ignore")
    except Exception:
        return ""


class Topology:
    key = ""
    title = ""
    requires = ""

    def preflight(self, cfg, resolved=None):
        """返回 (ok: bool, notes: list[str])。只读检查。"""
        raise NotImplementedError

    def describe(self):
        return {"key": self.key, "title": self.title, "requires": self.requires}


class SameLanGateway(Topology):
    key = "same_lan_gateway"
    title = "同局域网旁路由（DHCP 抢答 + 二层中继）"
    requires = "仅需一台和主机同局域网的 PC；不需要额外硬件"

    def preflight(self, cfg, resolved=None):
        notes = []
        ok = True
        if not resolved:
            return True, ["（无解析后配置，跳过检查）"]
        net = resolved["network"]
        notes.append("网卡 %s / 本机 %s / 主机 %s -> 租约 %s" % (
            net["interface"], net["pc_ip"], net.get("console_mac"), net.get("console_ip")))
        try:
            # 只做「能不能跑」的可用性检查：别 import scapy（实测 import 0.6-2s，白等）。
            import importlib.util
            from . import prereq
            if importlib.util.find_spec("scapy") is None:
                ok = False
                notes.append("scapy 不可用（缺少依赖）")
            elif not prereq.npcap_installed():
                ok = False
                notes.append("Npcap 未安装（抓包必需）")
            else:
                notes.append("scapy/Npcap 可用")
        except Exception as e:
            ok = False
            notes.append("scapy 不可用：%r" % (e,))
        return ok, notes


class Hotspot(Topology):
    key = "hotspot"
    title = "PC 自建 WiFi 热点（需要支持 AP 模式的无线网卡）"
    requires = "一块支持 AP/Hosted Network 的 USB 无线网卡；主机改为连这个热点"

    def preflight(self, cfg, resolved=None):
        notes = []
        ok = True
        drivers = _ps("netsh wlan show drivers")
        if not drivers.strip():
            return False, ["没有可用的无线网卡（netsh wlan 无输出）"]
        supported = None
        for line in drivers.splitlines():
            low = line.lower()
            if "hosted network" in low or "承载网络" in line:
                supported = ("yes" in low) or ("是" in line)
        if supported is None:
            notes.append("读不到 Hosted Network 支持情况（新版本 Windows 已移除该命令）")
        else:
            notes.append("Hosted Network 支持：%s" % ("是" if supported else "否"))
            ok = ok and bool(supported)
        # 现代 Windows 用移动热点 / Wi-Fi Direct，需要 WinRT 或 wlanapi，属二期实现
        notes.append("实现路径（待做）：WlanHostedNetwork 或 Mobile Hotspot API 建 AP；"
                     "给 AP 接口配静态 IP；DHCP 由我们自己发（不再和路由器抢）；"
                     "数据面直接在该接口上抓帧/中继，或改为 mihomo TUN + 转发")
        notes.append("注意：Windows 移动热点会自带 ICS NAT，必须关掉，否则与 mihomo 出站打架")
        return ok, notes


TOPOLOGIES = {t.key: t for t in (SameLanGateway(), Hotspot())}


def get(key):
    return TOPOLOGIES.get(key) or TOPOLOGIES["same_lan_gateway"]


def all_topologies():
    return [t.describe() for t in TOPOLOGIES.values()]
