"""网络信息探测：全部只读。

设计原则：本模块不修改任何系统网络设置。所有"探测空闲 IP / 发现主机 MAC"
都用 Npcap 抓包或 ARP 探测完成，不写注册表、不改网卡配置。
"""
import ipaddress
import json
import re
import socket
import subprocess


PS = "powershell.exe"


from . import proc

CREATE_NO_WINDOW = 0x08000000


def _ps(script, timeout=20):
    """Run a PowerShell one-liner and return stdout text.

    必须显式要求 UTF-8：pythonw.exe 没有控制台时，PowerShell 默认用 GBK 输出，
    中文网卡名会让 JSON 解析失败（表现为「找不到可用网卡」）。
    """
    prefix = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
              "$OutputEncoding = [Text.Encoding]::UTF8; "
              "$ProgressPreference = 'SilentlyContinue'; ")
    try:
        out = proc.run([PS, "-NoProfile", "-NonInteractive", "-Command", prefix + script],
                       timeout=timeout)
    except Exception:
        return ""
    text = (out.stdout or b"").decode("utf-8", "replace")
    if not text.strip():
        text = (out.stderr or b"").decode("utf-8", "replace")
    return text


def list_adapters():
    """物理网卡（排除虚拟/回环/隧道/Remote NDIS）。"""
    script = (
        "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | "
        "Select-Object Name,InterfaceDescription,MacAddress,ifIndex,LinkSpeed | ConvertTo-Json -Compress"
    )
    raw = _ps(script).strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    bad = re.compile(r"virtual|loopback|tap|tun|wintun|ndis|bluetooth|wi-?fi direct|vpn", re.I)
    good = []
    for a in data:
        desc = a.get("InterfaceDescription") or ""
        if bad.search(desc) or bad.search(a.get("Name") or ""):
            continue
        if "Remote NDIS" in desc:
            continue
        good.append(a)
    return good


def adapter_ipv4(name):
    """Return dict(ip, prefix, gateway) for one adapter (IPv4)."""
    script = (
        "$a = Get-NetIPAddress -InterfaceAlias '%s' -AddressFamily IPv4 -ErrorAction SilentlyContinue "
        "| Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1; "
        "$r = Get-NetRoute -InterfaceAlias '%s' -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue "
        "| Select-Object -First 1; "
        "if ($a) { @{ ip = $a.IPAddress; prefix = $a.PrefixLength; gateway = $r.NextHop } | ConvertTo-Json -Compress }"
    ) % (name, name)
    raw = _ps(script).strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def adapter_info(preferred=None):
    """一次 PowerShell 调用拿到所有物理网卡 + IPv4 + 默认网关（冷启动从 6 秒降到 ~1 秒）。"""
    script = (
        "$out = @(); "
        "Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { "
        "$a = $_; "
        "$ip = Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue "
        "| Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1; "
        "$r = Get-NetRoute -InterfaceIndex $a.ifIndex -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue "
        "| Select-Object -First 1; "
        "$out += [pscustomobject]@{ Name=$a.Name; Description=$a.InterfaceDescription; "
        "Mac=$a.MacAddress; IfIndex=$a.ifIndex; Ip=$ip.IPAddress; Prefix=$ip.PrefixLength; Gateway=$r.NextHop; LinkSpeed=$a.LinkSpeed } }; "
        "$out | ConvertTo-Json -Compress"
    )
    raw = _ps(script).strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    bad = re.compile(r"virtual|loopback|tap|tun|wintun|ndis|bluetooth|wi-?fi direct|vpn", re.I)
    good = []
    for a in data:
        desc = a.get("Description") or a.get("InterfaceDescription") or ""
        name = a.get("Name") or ""
        if bad.search(desc) or bad.search(name):
            continue
        if "Remote NDIS" in desc:
            continue
        if not a.get("Ip") or not a.get("Gateway"):
            continue
        a["InterfaceDescription"] = a.get("InterfaceDescription") or desc
        a["MacAddress"] = a.get("MacAddress") or a.get("Mac")
        a["LinkSpeed"] = a.get("LinkSpeed") or ""
        a["ipv4"] = {"ip": a.get("Ip"), "prefix": a.get("Prefix"), "gateway": a.get("Gateway")}
        good.append(a)
    return good


def pick_interface(preferred=None):
    """选网卡：优先指定的，否则第一个有 IPv4 与默认路由的物理网卡。"""
    adapters = adapter_info(preferred)
    if preferred and preferred != "auto":
        for a in adapters:
            if a.get("Name") == preferred or a.get("MacAddress") == preferred:
                return a
        return None
    return adapters[0] if adapters else None


def mac_dash(mac):
    return (mac or "").replace(":", "-").upper()


def ip_in_use(ip, iface, timeout=0.6):
    """ARP 探测：该 IP 是否已有设备应答（只读，不占用）。"""
    from scapy.all import ARP, Ether, srp
    pkt = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=ip)
    answered, _ = srp(pkt, iface=iface, timeout=timeout, verbose=False)
    return len(answered) > 0


def pick_free_ip(iface, gateway, pc_ip, prefix=24, start=200, end=250, exclude=()):
    """在 DHCP 池之外挑一个空闲 IP（避开网关、本机、已应答设备；exclude=已分给其他主机的 IP）。"""
    net = ipaddress.ip_network("%s/%d" % (pc_ip, prefix), strict=False)
    hosts = [str(h) for h in net.hosts()]
    candidates = []
    for octet in range(start, end + 1):
        ip = None
        parts = pc_ip.rsplit(".", 1)
        cand = "%s.%d" % (parts[0], octet)
        if cand in hosts:
            candidates.append(cand)
    used = set(str(x).strip() for x in (exclude or ()))
    for cand in candidates:
        if cand in (gateway, pc_ip) or cand in used:
            continue
        if not ip_in_use(cand, iface):
            return cand
    return None


def dhcp_discover_macs(iface, seconds=30, exclude=()):
    """只读抓 DHCP DISCOVER/REQUEST，返回 {(mac, hostname)} —— 用于自动识别主机。"""
    from scapy.all import BOOTP, DHCP, IP, UDP, Ether, sniff
    seen = {}

    def on_pkt(pkt):
        try:
            if IP in pkt and UDP in pkt and pkt[UDP].dport == 67 and BOOTP in pkt:
                mac = (pkt[Ether].src or "").lower()
                if mac in exclude:
                    return
                msg = ""
                if DHCP in pkt:
                    for opt in pkt[DHCP].options:
                        if isinstance(opt, tuple) and opt[0] == "message-type":
                            msg = opt[1]
                host = ""
                try:
                    host = (pkt[BOOTP].options or [])[0] if False else ""
                except Exception:
                    pass
                seen.setdefault((mac, msg), True)
        except Exception:
            pass

    sniff(iface=iface, filter="udp and (port 67 or port 68)", prn=on_pkt,
          store=False, timeout=seconds)
    return [{"mac": mac, "dhcp_type": msg} for (mac, msg) in seen]

# ---------------- 主机发现（只读：ARP 扫描 + 被动听 DHCP） ----------------

# 已用 macvendors.com 逐个核验过的游戏主机 OUI（见 docs/… 或提交记录）
CONSOLE_OUIS = {
    "Nintendo": {
        "E8:A0:CD", "00:1B:EA", "00:22:AA", "00:24:44", "00:1F:32", "00:21:BD",
        "00:26:59", "40:D2:8A", "98:B6:E9", "78:A2:A0", "8C:56:C5", "00:22:D7",
        "00:23:CC", "00:24:1E", "00:25:A0", "00:27:09", "34:AF:2C", "58:BD:A3",
        "A4:C0:E1", "CC:9E:00", "E0:0C:7F", "00:1E:35", "00:16:56", "00:19:1D",
        "00:1A:E9", "00:1C:BE",
    },
    "Sony": {"00:04:1F"},
    "Microsoft": {"00:0D:3A"},
}


def mac_norm(mac):
    """任意分隔符 → 小写冒号形式；非法返回空串。"""
    s = (mac or "").strip().lower().replace("-", ":")
    parts = s.split(":")
    if len(parts) == 6 and all(re.fullmatch(r"[0-9a-f]{2}", p) for p in parts):
        return ":".join(parts)
    return ""


def mac_dash_norm(mac):
    n = mac_norm(mac)
    return n.replace(":", "-").upper() if n else ""


def vendor_for_mac(mac):
    n = mac_norm(mac)
    if not n:
        return ""
    oui = n[:8].upper()
    for vendor, prefixes in CONSOLE_OUIS.items():
        if oui in prefixes:
            return vendor
    return ""


def lan_cidr(pc_ip, prefix=24):
    return str(ipaddress.ip_network("%s/%d" % (pc_ip, int(prefix or 24)), strict=False))


def dns_a_query(server, name="www.baidu.com", timeout=2.5):
    """只读：向指定 DNS 服务器发一个 A 查询，返回 IPv4 列表；失败返回 []。"""
    import random
    import struct
    tid = random.randint(0, 65535)
    q = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for part in name.split("."):
        q += bytes([len(part)]) + part.encode("ascii", "ignore")
    q += b"\x00" + struct.pack("!HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(q, (server, 53))
        data, _ = s.recvfrom(2048)
    except Exception:
        return []
    finally:
        try:
            s.close()
        except Exception:
            pass
    out = []
    try:
        qd = struct.unpack("!H", data[4:6])[0]
        i = 12
        for _ in range(qd):
            while data[i]:
                i += 1 + data[i]
            i += 5
        an = struct.unpack("!H", data[6:8])[0]
        for _ in range(an):
            if data[i] & 0xC0 == 0xC0:
                i += 2
            else:
                while data[i]:
                    i += 1 + data[i]
                i += 1
            typ, cls, ttl, rdlen = struct.unpack("!HHIH", data[i:i + 10])
            i += 10
            rd = data[i:i + rdlen]
            i += rdlen
            if typ == 1 and rdlen == 4:
                out.append(socket.inet_ntoa(rd))
    except Exception:
        return []
    return out


def is_fake_ip(ip):
    """Clash fake-ip 常见段：28.0.0.0/8（Verge 等）与 198.18.0.0/15（RFC 2544）。"""
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except Exception:
        return False
    for cidr in ("28.0.0.0/8", "198.18.0.0/15"):
        try:
            if addr in ipaddress.ip_network(cidr):
                return True
        except Exception:
            pass
    return False


def _system_proxy():
    """只读：Windows 当前用户系统代理（ProxyEnable/ProxyServer）。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            try:
                enabled = int(winreg.QueryValueEx(k, "ProxyEnable")[0])
            except Exception:
                enabled = 0
            try:
                server = str(winreg.QueryValueEx(k, "ProxyServer")[0])
            except Exception:
                server = ""
        return server if enabled else ""
    except Exception:
        return ""


def _tun_routes():
    """只读：用 `route print -4` 找默认路由里网关/接口落在 fake-ip / TUN 段（28/8、198.18/15）的条目。
    实测 85ms（PowerShell Get-NetAdapter 要 1.2s，扛不住 2 秒实时轮询）；返回 TUN 网关列表。"""
    try:
        out = subprocess.run(["route", "print", "-4"], capture_output=True, timeout=4,
                             **proc.quiet_kwargs()).stdout.decode("utf-8", "ignore")
    except Exception:
        return []
    hits = []
    for line in (out or "").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
            gw, iface = parts[2], parts[3]
            if (is_fake_ip(gw) or is_fake_ip(iface)) and gw not in hits:
                hits.append(gw)
    return hits


def detect_conflicts(dns_upstream="223.5.5.5"):
    """只读：实时检测会劫持 Sirocco 的冲突（TUN/fake-ip DNS；系统代理只记录不报警）。
    整个检测约 0.1s（DNS 查询 + route print + 注册表），可每 2 秒轮询。"""
    info = {"dns_hijack": False, "fake_answers": [], "sample": "", "system_proxy": "",
            "tun_adapters": [], "warnings": []}
    try:
        info["system_proxy"] = _system_proxy()
    except Exception:
        pass
    try:
        info["tun_adapters"] = _tun_routes()
    except Exception:
        pass
    # 探测顺序：223.5.5.5 在 fake-ip 劫持下也立即返回假 IP；TUN 关掉后立即返回真实 IP。
    # 不再探测 1.1.1.1（国内直连超时 2.5s，会把实时检测拖慢）；一个探测有结果就停止。
    probes = ["223.5.5.5", "119.29.29.29"]
    up = str(dns_upstream or "").strip()
    if up and up not in probes and not up.startswith("127.") and up != "192.168.0.1":
        probes.insert(0, up)
    fake = []
    sample = ""
    for srv in probes:
        try:
            ans = dns_a_query(srv, "www.baidu.com", timeout=1.2)
        except Exception:
            ans = []
        f = [a for a in ans if is_fake_ip(a)]
        if f:
            fake.extend(f)
            sample = "www.baidu.com → %s（经 %s）" % (f[0], srv)
            break
        if ans:
            break  # 拿到真实 IP → DNS 正常，无需再试备用服务器
    if fake:
        info["dns_hijack"] = True
        info["fake_answers"] = sorted(set(fake))
        info["sample"] = sample
    w = []
    # 只有 TUN / fake-ip DNS 才是硬冲突：它会抢走默认路由并把 DNS 变成假 IP。
    # 单纯「系统代理」（WinINET 127.0.0.1:7897）不影响 Sirocco 的原始套接字 / mihomo / relay，
    # 完全可以和 Clash Verge 共存（PC 应用走 Verge，主机走 Sirocco），所以不再报警要求关闭。
    if info["dns_hijack"] or info["tun_adapters"]:
        extra = ""
        if info["tun_adapters"]:
            extra = "；TUN 默认路由：" + "、".join(info["tun_adapters"][:2])
        sample_txt = ("（" + info["sample"] + "）") if info["sample"] else ""
        proxy_note = ""
        if info["system_proxy"]:
            proxy_note = "注意：当前系统代理（%s）与 TUN 同时开着——两者是两个独立开关，切到系统代理不会自动关 TUN。" % info["system_proxy"]
        w.append("检测到 TUN / fake-ip DNS 冲突%s%s。%s这会让 Sirocco 的中继 DNS 拿到假 IP，主机无法联网（Switch 2110-3131）。只需要关闭 Clash Verge 的「TUN 模式」——Verge 可以继续开着，系统代理可保留（PC 应用走 Verge、主机走 Sirocco，互不影响），不必退出 Verge；关 TUN 后把 DNS 上游改回 223.5.5.5 并切回 Hysteria2 即可。若必须保留 TUN，临时绕过：DNS 上游填路由器 192.168.0.1 + VMess 节点（NAT 会变 F）。" % (sample_txt, extra, proxy_note))
    info["warnings"] = w
    return info


def scan_lan(iface, cidr, timeout=2.0, exclude_macs=()):
    """ARP 广播扫一遍网段（只读），返回在线主机列表。"""
    from scapy.all import ARP, Ether, srp
    exclude = set()
    for m in exclude_macs or ():
        n = mac_norm(m)
        if n:
            exclude.add(n)
    ans, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=cidr), iface=iface,
                 timeout=timeout, verbose=False)
    seen = {}
    for _, rcv in ans:
        try:
            mac = mac_norm(rcv[Ether].src)
            ip = rcv[ARP].psrc
        except Exception:
            continue
        if not mac or mac in exclude or mac in seen:
            continue
        seen[mac] = {"mac": mac, "ip": ip, "vendor": vendor_for_mac(mac), "source": "arp"}
    return sorted(seen.values(), key=lambda x: (not bool(x["vendor"]), x["ip"]))


def arp_table():
    """只读：读取系统 ARP 缓存（arp -a），用于补充没回应 ARP 广播但在缓存里的设备。"""
    try:
        # 必须走 quiet_kwargs：pythonw 无控制台时直接 subprocess.run 会新开一个 arp.exe 控制台窗口，
        # 2 秒一次的 host-status 轮询会让黑框反复抢前台——就是「应用一直在跳」的根因（2026-12-19 实测）。
        p = subprocess.run(["arp", "-a"], capture_output=True, timeout=4, **proc.quiet_kwargs())
        raw = p.stdout or b""
        try:
            text = raw.decode("mbcs", "ignore")
        except Exception:
            text = raw.decode("utf-8", "ignore")
    except Exception:
        return []
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})\s+(\w+)", line)
        if not m:
            continue
        mac = mac_norm(m.group(2))
        if mac:
            out.append({"ip": m.group(1), "mac": mac, "type": m.group(3).lower()})
    return out


def arp_table_hosts(pc_ip, prefix=24, exclude_macs=()):
    """只读：系统 ARP 缓存里的动态条目（同网段）；缓存设备可能已休眠 → online=False, cached=True。"""
    try:
        net = ipaddress.ip_network("%s/%d" % (pc_ip, int(prefix or 24)), strict=False)
    except Exception:
        return []
    exclude = set()
    for m in exclude_macs or ():
        n = mac_norm(m)
        if n:
            exclude.add(n)
    out = {}
    for row in arp_table():
        # 注意：arp -a 的 Type 列会随系统语言变成「动态/静态」或 dynamic/static，不能按英文过滤；
        # 同网段内、排除广播/网络地址/本机 MAC 的条目都作为「ARP 缓存候选」（online=False）。
        mac = row.get("mac")
        ip = row.get("ip")
        if not mac or mac in exclude:
            continue
        try:
            if ipaddress.ip_address(ip) not in net:
                continue
        except Exception:
            continue
        if ip in (str(net.network_address), str(net.broadcast_address)):
            continue
        vendor = vendor_for_mac(mac)
        out[mac] = {"mac": mac, "ip": ip, "vendor": vendor, "source": "arp-table",
                    "console": bool(vendor), "online": False, "cached": True}
    return list(out.values())


def probe_hosts(iface, hosts, timeout=0.8):
    """定向 ARP 探测已添加主机的实时状态（只读）。

    hosts: [{"mac": "...", "ip": "..."}]；返回按 mac_norm 索引的 dict，
    每项 {"mac","ip","ip_now","state","online","cached"}：
      online  = 主动 ARP 请求收到应答（按分配 IP 或 MAC 匹配，兼容主机还拿着旧 IP）
      cached  = 没应答，但主机 MAC/IP 仍在系统 ARP 缓存里（多半休眠/离线过）
      offline = 两者都没有
    只探测已添加主机，不扫全网段；timeout 控制等待，约 0.8s。
    """
    entries = []
    for h in hosts or []:
        mac = mac_norm((h or {}).get("mac") or "")
        ip = str((h or {}).get("ip") or "").strip()
        if mac and ip:
            entries.append((mac, ip))
    out = {}
    for mac, ip in entries:
        out[mac] = {"mac": mac, "ip": ip, "ip_now": "", "state": "offline",
                    "online": False, "cached": False}
    if not entries:
        return out
    by_ip = {ip: mac for mac, ip in entries}
    by_mac = set(mac for mac, _ in entries)
    ans = []
    try:
        from scapy.all import ARP, Ether, srp
        ans, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=[ip for _, ip in entries]),
                     iface=iface, timeout=timeout, verbose=False)
    except Exception:
        ans = []
    for _, rcv in ans or []:
        try:
            rmac = mac_norm(rcv[Ether].src)
            rip = str(rcv[ARP].psrc or "").strip()
        except Exception:
            continue
        target = by_ip.get(rip)
        if not target and rmac in by_mac:
            target = rmac
        if not target or target not in out:
            continue
        rec = out[target]
        rec["online"] = True
        rec["cached"] = False
        rec["state"] = "online"
        rec["ip_now"] = rip or rec["ip"]
    try:
        cache = arp_table()
    except Exception:
        cache = []
    for row in cache or []:
        rmac = mac_norm(row.get("mac") or "")
        rip = str(row.get("ip") or "").strip()
        target = rmac if rmac in by_mac else by_ip.get(rip)
        if not target or target not in out:
            continue
        rec = out[target]
        if rec["online"]:
            continue
        rec["cached"] = True
        rec["state"] = "cached"
        if not rec["ip_now"]:
            rec["ip_now"] = rip or ""
    return out


def _device_sort_key(x):
    try:
        ipk = tuple(int(p) for p in (x.get("ip") or "").split("."))
    except Exception:
        ipk = ()
    if len(ipk) != 4:
        ipk = (999, 999, 999, 999)
    return (not bool(x.get("console")), not bool(x.get("online", True)), not bool(x.get("ip")), ipk, x.get("mac") or "")


def _sort_devices(values):
    return sorted(list(values), key=_device_sort_key)


def discover_console(iface, pc_mac, pc_ip, prefix=24, seconds=12, on_progress=None, listen_dhcp=True,
                     all_devices=False):
    """发现主机：ARP 扫网段 + 被动听 DHCP 请求（只读，不发 DHCP、不改任何设置）。

    - 默认（all_devices=False）：只保留游戏主机 OUI（Nintendo/Sony/Microsoft）与 DHCP 请求里出现的设备。
    - all_devices=True：列出网段内**所有**在线设备（含路由器/手机/PC 以外的设备），供「扫描主机」弹窗
      由用户自己点「选择」锁定主机；游戏主机 OUI 会标记 console=True。
    ARP 2s 内先出结果；DHCP 模式再被动监听 seconds-2 秒，期间新连入的设备也会补进来。
    manual 模式（主机手填静态 IP）下 listen_dhcp=False，只做 ARP 扫描。
    """
    exclude = set()
    for m in (pc_mac, (pc_mac or "").replace("-", ":"), (pc_mac or "").replace(":", "-")):
        n = mac_norm(m)
        if n:
            exclude.add(n)
    found = {}
    try:
        hosts = scan_lan(iface, lan_cidr(pc_ip, prefix), timeout=2.0, exclude_macs=exclude)
    except Exception:
        hosts = []
    for h in hosts:
        if all_devices:
            found[h["mac"]] = dict(h, console=bool(h.get("vendor")), online=True)
        elif h.get("vendor"):
            found[h["mac"]] = dict(h, console=True)
    if all_devices:
        try:
            for h in arp_table_hosts(pc_ip, prefix, exclude_macs=exclude):
                if h["mac"] not in found:
                    found[h["mac"]] = h
        except Exception:
            pass
    if on_progress:
        try:
            vals = _sort_devices(found.values()) if all_devices else list(found.values())
            on_progress({"stage": "dhcp", "found": vals})
        except Exception:
            pass
    listen = max(0, int(seconds) - 2) if listen_dhcp else 0
    if listen:
        for item in dhcp_discover_macs(iface, listen, exclude=tuple(exclude)):
            mac = mac_norm(item.get("mac"))
            if not mac or mac in exclude:
                continue
            entry = found.get(mac)
            if entry:
                source = "arp+dhcp" if (entry.get("source") or "").startswith("arp") else "dhcp"
            else:
                vendor = vendor_for_mac(mac)
                entry = {"mac": mac, "ip": "", "vendor": vendor, "source": "dhcp"}
                if all_devices:
                    entry["console"] = bool(vendor)
                source = "dhcp"
            entry["source"] = source
            entry["dhcp_type"] = item.get("dhcp_type")
            if all_devices:
                entry["online"] = True
                entry["cached"] = False
            else:
                entry["console"] = True
            found[mac] = entry
    out = list(found.values())
    if all_devices:
        return _sort_devices(out)
    out.sort(key=lambda x: (not bool(x.get("vendor")),
                            0 if "dhcp" in (x.get("source") or "") else 1,
                            x.get("ip") or "zzz"))
    return out
