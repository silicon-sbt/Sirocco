"""mihomo 边车：由订阅 profile 生成独立配置。

只做三件事：读订阅、覆写运行参数、写配置。绝不修改用户的 Clash Verge 配置。
"""
import os
import re
import shutil
import urllib.parse
import urllib.request

import yaml

from . import config as config_mod

GEODATA = ("Country.mmdb", "ASN.mmdb", "geoip.dat", "geosite.dat")
UA = "clash-verge/v2.0.0"


def _load_profile(src):
    if not src or src == "auto":
        raise RuntimeError("没有可用的订阅 profile：请导入订阅（界面「首次设置」或 python sirocco.py sub <url|文件>）")
    if src.startswith("http://") or src.startswith("https://"):
        req = urllib.request.Request(src, headers={"User-Agent": UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = yaml.safe_load(r.read().decode("utf-8-sig", "ignore")) or {}
    else:
        if not os.path.exists(src):
            raise RuntimeError("订阅 profile 不存在：%s" % src)
        with open(src, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise RuntimeError("订阅 profile 不是有效的 Clash YAML 字典")
    if not (data.get("proxies") or data.get("proxy-providers")):
        raise RuntimeError("订阅 profile 里没有 proxies / proxy-providers")
    return data


def build_config(resolved):
    m = resolved["mihomo"]
    data = _load_profile(m["profile"])
    data["mixed-port"] = int(m["mixed_port"])
    data["allow-lan"] = False
    data["external-controller"] = m["controller"]
    data["secret"] = ""
    data["log-level"] = "info"
    data["mode"] = "rule"
    data.pop("tun", None)
    data["sniffer"] = {"enable": True, "override-destination": False,
                       "sniff": {"TLS": {"ports": [443]}, "HTTP": {"ports": [80]}}}
    data["dns"] = {"enable": False}
    data["profile"] = {"store-selected": True}
    return data


def geodata_candidates():
    dirs = [config_mod.CORE_DIR,
            os.path.join(config_mod.ROOT, "tools", "mihomo")]
    if config_mod.VERGE_PROFILE_DIR:
        dirs.append(config_mod.VERGE_PROFILE_DIR)
    return dirs


def prepare(resolved):
    """生成边车配置与 geodata，返回 (配置路径, 配置数据)。"""
    sidecar = resolved["paths"]["sidecar"]
    os.makedirs(sidecar, exist_ok=True)
    data = build_config(resolved)
    config_path = os.path.join(sidecar, "config.yaml")
    tmp = config_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, width=4096)
    os.replace(tmp, config_path)

    for name in GEODATA:
        dst = os.path.join(sidecar, name)
        if os.path.exists(dst):
            continue
        for src_dir in geodata_candidates():
            src = os.path.join(src_dir, name)
            if os.path.exists(src):
                try:
                    shutil.copy2(src, dst)
                except Exception:
                    pass
                break
    return config_path, data

# ---------------- 控制口 API（节点选择 / 状态查询） ----------------

def api(controller, path, method="GET", payload=None, timeout=4):
    import json
    url = "http://%s%s" % (controller, path)
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "ignore")
    try:
        return json.loads(body)
    except Exception:
        return body


def proxies(controller):
    return (api(controller, "/proxies") or {}).get("proxies") or {}


def select_node(controller, group, node, retries=10):
    """把某个策略组固定到指定节点（例如把 节点选择 从 自动选择 切到香港 HK-HY2）。"""
    last = None
    for _ in range(retries):
        try:
            info = api(controller, "/proxies/%s" % urllib.parse.quote(group))
            names = [p.get("name") if isinstance(p, dict) else p for p in (info.get("all") or [])]
            if info.get("now") == node:
                return True
            for name in names:
                if name == node:
                    api(controller, "/proxies/%s" % urllib.parse.quote(group), "PUT", {"name": node})
                    return True
            last = "组 %s 里没有节点 %s" % (group, node)
            break
        except Exception as e:
            last = str(e)
            import time
            time.sleep(0.5)
    raise RuntimeError("固定节点失败：%s" % last)


def group_now(controller, group, timeout=4):
    try:
        info = api(controller, "/proxies/%s" % urllib.parse.quote(group), timeout=timeout)
        return info.get("now") or ""
    except Exception:
        return ""




# ---------------- 离线节点列表（内核未启动时从本地订阅读） ----------------

PROTOCOL_DISPLAY = {
    "hysteria2": "Hysteria2", "hysteria": "Hysteria", "tuic": "Tuic", "wireguard": "Wireguard",
    "vmess": "Vmess", "vless": "Vless", "trojan": "Trojan", "ss": "Shadowsocks",
    "shadowsocks": "Shadowsocks", "anytls": "AnyTLS", "http": "Http", "socks5": "Socks5",
    "snell": "Snell", "ssh": "Ssh", "mieru": "Mieru", "direct": "Direct",
}
UDP_FRIENDLY_TYPES = ("Hysteria2", "Hysteria", "Tuic", "Wireguard")
GROUP_TYPES = ("Selector", "URLTest", "Fallback", "LoadBalance", "Relay")
# 订阅里常见的“信息节点”（流量/到期提示），不能当出口选
INFO_NODE_RE = re.compile(r"^(剩余流量|套餐到期|距离下次重置|过期时间|过滤掉|官网|订阅地址|流量重置)")


def normalize_protocol(t):
    """把订阅里的 type（hysteria2/vmess/ss…）归一成 mihomo 控制口返回的写法。"""
    t = (t or "").strip()
    if not t:
        return ""
    return PROTOCOL_DISPLAY.get(t.lower(), t[:1].upper() + t[1:])


def is_udp_friendly(t):
    return normalize_protocol(t) in UDP_FRIENDLY_TYPES


def is_info_node(name):
    return bool(INFO_NODE_RE.match((name or "").strip()))


def is_group_type(t):
    return (t or "") in GROUP_TYPES


def profile_nodes(profile_path, group=None):
    """从本地 Clash YAML 读出某个策略组里的真实节点（不含嵌套策略组）。

    内核没启动时给节点页兜底用：无延迟数据，但协议、UDP 友好标记与
    顺序都和启动后一致；找不到策略组就退回全部 proxies。
    """
    data = _load_profile(profile_path)
    proxies = data.get("proxies") or []
    by_name = {}
    order = []
    for p in proxies:
        if not isinstance(p, dict):
            continue
        name = p.get("name")
        if not name or name in by_name or is_info_node(name):
            continue
        proto = normalize_protocol(p.get("type"))
        by_name[name] = {"name": name, "protocol": proto, "udp_friendly": is_udp_friendly(proto)}
        order.append(name)
    members = []
    if group:
        for g in data.get("proxy-groups") or []:
            if isinstance(g, dict) and g.get("name") == group:
                for m in g.get("proxies") or []:
                    if m in by_name and m not in members:
                        members.append(m)
                break
    names = members or order
    return [by_name[n] for n in names]


def node_protocols(controller):
    """返回 {节点名: 协议类型}，用来提示哪些节点更适合主机（UDP 全锥）。"""
    out = {}
    try:
        for name, info in proxies(controller).items():
            if isinstance(info, dict) and info.get("type") in (
                    "Hysteria2", "Hysteria", "Wireguard", "Tuic", "Trojan", "Shadowsocks",
                    "Vmess", "Vless", "AnyTLS", "Http", "Socks5"):
                out[name] = info.get("type")
    except Exception:
        pass
    return out
