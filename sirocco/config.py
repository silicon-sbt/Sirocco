"""配置：默认值 + 自动探测。

读取 config.yaml，把 auto 值补成真实值，供各组件使用。
"""
import copy
import os
import shutil
import urllib.parse

import yaml

from . import netinfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(ROOT, "core")
DATA_DIR = os.path.join(ROOT, "data")
BUNDLED_PROFILE = os.path.join(DATA_DIR, "profile.yaml")

DEFAULTS = {
    "network": {
        # same_lan_gateway = 同局域网旁路由（默认，已实现）
        # hotspot          = PC 自建 WiFi 热点（预留，需支持 AP 模式的无线网卡）
        "topology": "same_lan_gateway",
        # 连接方式：dhcp = 主机零配置（PC 抢答 DHCP 下发网关/DNS）；
        #           manual = 主机手动填 IP/掩码/网关/DNS（PC 不跑 DHCP 抢答）
        "mode": "dhcp",
        "interface": "auto",
        "pc_ip": "auto",
        "pc_mac": "auto",
        "console_mac": "auto",
        "console_ip": "auto",
        "hosts": [],  # 多主机：[{mac, ip}]；第一台镜像到 console_mac/console_ip
        "subnet_mask": "255.255.255.0",
        "dns_upstream": "223.5.5.5",
        "lease_seconds": 300,
    },
    "relay": {
        "socks": "127.0.0.1:17890",
        "inject_mbps": 24,
        "mss": 1460,
    },
    "mihomo": {
        "binary": "auto",
        # 本地 profile 路径；auto = 按 data/profile.yaml → Clash Verge 当前订阅的顺序找
        "profile": "auto",
        # 订阅来源（URL 或本地文件）。导入后写入这里，实际可用配置缓存在 data/profile.yaml
        "subscription": "",
        "mixed_port": 17890,
        "controller": "127.0.0.1:19090",
        # 固定节点：留空 = 跟随 url-test 自动选择（会随延迟跳动，主机 NAT 类型也跟着跳）
        "group": "节点选择",
        "node": "",
    },
    "paths": {
        "logs": "logs",
        "run": "run",
        "sidecar": "run/mihomo",
    },
}

VERGE_PROFILE_DIR = os.path.join(
    os.environ.get("APPDATA", ""), "io.github.clash-verge-rev.clash-verge-rev")


def mihomo_candidates():
    """mihomo 可执行文件的候选位置（按优先级）。"""
    local = os.environ.get("LOCALAPPDATA", "")
    return [
        os.path.join(CORE_DIR, "mihomo.exe"),
        os.path.join(ROOT, "tools", "mihomo", "bin", "mihomo.exe"),
        r"C:\Program Files\Clash Verge\verge-mihomo.exe",
        r"C:\Program Files\Clash Verge Rev\verge-mihomo.exe",
        os.path.join(local, "Programs", "Clash Verge", "verge-mihomo.exe"),
        os.path.join(VERGE_PROFILE_DIR, "verge-mihomo.exe"),
    ]


def _deep_merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path="config.yaml"):
    cfg = copy.deepcopy(DEFAULTS)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg = _deep_merge(cfg, yaml.safe_load(f) or {})
    return cfg


def save(path, cfg):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def find_mihomo_binary(cfg):
    cand = (cfg.get("mihomo") or {}).get("binary") or "auto"
    if cand != "auto":
        for p in (cand, os.path.join(ROOT, cand)):
            if p and os.path.exists(p):
                return os.path.abspath(p)
        return None
    for c in mihomo_candidates():
        if os.path.exists(c):
            return c
    for name in ("mihomo", "mihomo.exe", "verge-mihomo", "verge-mihomo.exe"):
        try:
            found = shutil.which(name)
        except Exception:
            found = None
        if found and os.path.exists(found):
            return found
    return None


def find_verge_profile():
    try:
        with open(os.path.join(VERGE_PROFILE_DIR, "profiles.yaml"), "r", encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
        uid = meta.get("current")
        if uid:
            p = os.path.join(VERGE_PROFILE_DIR, "profiles", uid + ".yaml")
            if os.path.exists(p):
                return p
    except Exception:
        pass
    return None



def detect_verge_subscriptions():
    """按 profiles.yaml 顺序返回 Clash Verge 的所有远程订阅（name + url），供「从 Verge 导入全部」用。"""
    out = []
    try:
        with open(os.path.join(VERGE_PROFILE_DIR, "profiles.yaml"), "r", encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
        for item in meta.get("items") or []:
            if item.get("type") == "remote" and item.get("url"):
                out.append({"uid": item.get("uid") or "", "name": item.get("name") or "", "url": item.get("url")})
    except Exception:
        pass
    return out


def detect_verge_subscription():
    """读取 Clash Verge「当前订阅」的远程 URL（不读取、不暴露 node 凭据）。"""
    try:
        with open(os.path.join(VERGE_PROFILE_DIR, "profiles.yaml"), "r", encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
        uid = meta.get("current")
        for item in meta.get("items") or []:
            if item.get("uid") == uid and item.get("url") and item.get("type") in ("remote", None):
                return item.get("url")
    except Exception:
        pass
    return None



def mask_source(src):
    """把订阅地址/本地路径变成可显示的短标签（不暴露 URL 里的 token）。"""
    src = (src or "").strip()
    if not src:
        return ""
    if src.startswith("http://") or src.startswith("https://"):
        try:
            u = urllib.parse.urlparse(src)
            return (u.netloc or "订阅链接") + " · 远程订阅"
        except Exception:
            return "远程订阅"
    return os.path.basename(src) or src


def _profile_exists(p):
    if not p:
        return False
    if p.startswith("http://") or p.startswith("https://"):
        return True
    return os.path.exists(p)


def profile_info(cfg):
    """描述当前生效的 profile 来源（供 UI 引导 / doctor 使用）。"""
    m = cfg.get("mihomo") or {}
    sub = (m.get("subscription") or "").strip()
    prof = m.get("profile") or "auto"
    if prof not in ("auto", "", None):
        return {"mode": "explicit", "path": prof, "exists": _profile_exists(prof),
                "source": mask_source(prof), "cached": False}
    if sub:
        cached = os.path.exists(BUNDLED_PROFILE)
        return {"mode": "subscription", "path": BUNDLED_PROFILE if cached else sub,
                "exists": cached or _profile_exists(sub),
                "source": mask_source(sub), "cached": cached}
    if os.path.exists(BUNDLED_PROFILE):
        return {"mode": "bundled", "path": BUNDLED_PROFILE, "exists": True,
                "source": "本地订阅缓存", "cached": True}
    p = find_verge_profile()
    if p:
        return {"mode": "verge", "path": p, "exists": True,
                "source": "Clash Verge 当前订阅", "cached": False}
    return {"mode": "none", "path": "", "exists": False, "source": "", "cached": False}


def resolve(cfg, allow_missing_console=False):
    """把 auto 补成实际值。返回 (resolved_cfg, warnings)。"""
    out = copy.deepcopy(cfg)
    warns = []
    net = out["network"]

    mode = str(net.get("mode") or "dhcp").strip().lower()
    if mode not in ("dhcp", "manual"):
        raise RuntimeError("network.mode 只支持 dhcp（自动）或 manual（手动 IP）：%r" % (net.get("mode"),))
    net["mode"] = mode

    adapter = netinfo.pick_interface(net.get("interface"))
    if not adapter:
        raise RuntimeError("没有找到可用网卡（需要一块已连接、有 IPv4 与默认路由的物理网卡）")
    info = adapter.get("ipv4") or netinfo.adapter_ipv4(adapter["Name"]) or {}
    if not info.get("ip"):
        raise RuntimeError("网卡 %s 没有 IPv4 地址" % adapter["Name"])
    net["interface"] = adapter["Name"]
    net["pc_ip"] = info["ip"]
    net["pc_mac"] = netinfo.mac_dash(adapter.get("MacAddress"))
    # 网关/DNS 都是「PC 自己」——主机要把流量交给我们，而不是交给路由器
    gw = net.get("gateway")
    net["gateway"] = net["pc_ip"] if (not gw or gw == "auto") else gw
    net["prefix"] = info.get("prefix") or 24
    dns = net.get("dns")
    net["dns"] = net["pc_ip"] if (not dns or dns == "auto") else dns
    net["router"] = info.get("gateway")

    # ---- 主机列表（多主机）：network.hosts=[{mac, ip}]；旧字段 console_mac/console_ip 是第一台主机的镜像 ----
    raw_hosts = net.get("hosts")
    if not isinstance(raw_hosts, list):
        raw_hosts = []
    if not raw_hosts and net.get("console_mac") not in (None, "", "auto"):
        raw_hosts = [{"mac": net.get("console_mac"), "ip": net.get("console_ip") or "auto"}]
    if raw_hosts:
        first = raw_hosts[0] if isinstance(raw_hosts[0], dict) else {}
        if first.get("mac"):
            net["console_mac"] = first.get("mac")
        if first.get("ip"):
            net["console_ip"] = first.get("ip")

    if not net.get("console_mac") or net["console_mac"] == "auto":
        if allow_missing_console:
            net["console_mac"] = "auto"
            warns.append("console_mac 未配置：在界面里点「发现主机」，或运行 python sirocco.py discover")
        else:
            raise RuntimeError("还没有添加主机：先在界面「连接方式」里点「发现主机」添加主机")

    hosts = []
    used_ips = set()
    for idx, h in enumerate(raw_hosts):
        if not isinstance(h, dict):
            continue
        mac = netinfo.mac_dash_norm(h.get("mac"))
        if not mac:
            continue
        ip = str(h.get("ip") or "").strip()
        if (not ip or ip == "auto") and idx == 0:
            ip = str(net.get("console_ip") or "").strip()
        if not ip or ip == "auto":
            free = netinfo.pick_free_ip(net["interface"], net.get("gateway"), net["pc_ip"],
                                        int(net["prefix"]), exclude=tuple(used_ips))
            if not free:
                raise RuntimeError("找不到空闲 IP（200-250 段全被占用）")
            ip = free
            warns.append("主机 %s 的 IP 自动选定为 %s（需确认在路由器 DHCP 池之外）" % (mac, ip))
        if ip in used_ips:
            raise RuntimeError("主机 IP 冲突：%s（两台主机不能分到同一个 IP）" % ip)
        hosts.append({"mac": mac, "ip": ip})
        used_ips.add(ip)
    if hosts:
        net["console_mac"] = hosts[0]["mac"]
        net["console_ip"] = hosts[0]["ip"]
    net["hosts"] = hosts

    m = out.setdefault("mihomo", {})
    if m.get("profile") in ("auto", None, ""):
        sub = (m.get("subscription") or "").strip()
        if sub:
            if os.path.exists(BUNDLED_PROFILE):
                m["profile"] = BUNDLED_PROFILE
            else:
                m["profile"] = sub
                warns.append("订阅已配置但尚未缓存到 data/profile.yaml：启动时会自动下载")
        elif os.path.exists(BUNDLED_PROFILE):
            m["profile"] = BUNDLED_PROFILE
        else:
            p = find_verge_profile()
            m["profile"] = p or "auto"
            if not p:
                warns.append("没有订阅：请在界面「首次设置」里导入订阅链接/YAML，或手工填 mihomo.profile")

    if not find_mihomo_binary(out):
        warns.append("没有找到 mihomo 内核：运行 python sirocco.py core --install 自动下载，或把二进制放到 core/mihomo.exe")

    # 运行期路径统一成绝对路径，命令行从任意目录执行都落到项目根
    paths = out.setdefault("paths", {})
    for key in ("logs", "run", "sidecar"):
        val = paths.get(key)
        if val and not os.path.isabs(val):
            paths[key] = os.path.normpath(os.path.join(ROOT, val))

    return out, warns
