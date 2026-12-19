#!/usr/bin/env python3
"""Fast DHCP racer (Npcap/scapy, L2 unicast OFFER, template patching).

Beats the router by preparing one frame template (UDP checksum 0 = optional in
IPv4, IP checksum constant) and patching only xid/chaddr/yiaddr/msgtype before
an immediate L2 socket send. No admin, no forwarding.
"""
import argparse
import socket
import struct
import time

from scapy.all import Ether, IP, UDP, Raw, sniff, conf, sendp

MAGIC = b"\x63\x82\x53\x63"
ETH_LEN, IP_LEN, UDP_LEN = 14, 20, 8
BOOTP_OFF = ETH_LEN + IP_LEN + UDP_LEN
XID_OFF = BOOTP_OFF + 4
YIADDR_OFF = BOOTP_OFF + 16
CHADDR_OFF = BOOTP_OFF + 28
OPT_OFF = BOOTP_OFF + 240  # 53,1,<type>


def parse_hosts(spec, sw_mac="", offer_ip=""):
    """解析 --hosts "MAC=IP,MAC=IP" 或旧单主机 --switch-mac/--offer-ip → [(mac, ip)]。"""
    out = []
    for part in (spec or "").replace(";", ",").split(","):
        if "=" in part:
            m, ip = part.split("=", 1)
            m = m.strip().replace("-", ":").lower()
            ip = ip.strip()
            if m and ip:
                out.append((m, ip))
    if not out and sw_mac:
        out = [(sw_mac.replace("-", ":").lower(), offer_ip)]
    return out


def request_decision(sid, req, ci, pc_ip, hip):
    """判断 DHCP REQUEST 该怎么回：返回 (action, reason, want)。

    action: 'ack' | 'nak' | 'ignore'。
    - SELECTING：带 server-id（54）；选了别家就 ignore（不抢），选了我们才校验 requested IP。
    - INIT-REBOOT：没有 server-id、ciaddr=0、带 requested IP（option 50）；旧 IP 不是锁定 IP
      必须回 NAK，客户端才会重新 DISCOVER 来拿我们锁定的 IP（手机上旧租约 .102 就卡在这）。
    - RENEW / REBIND：没有 server-id、ciaddr 非 0；旧 IP 不是锁定 IP 也 NAK。
    """
    sid = "" if (not sid or sid == "0.0.0.0") else str(sid)
    req = "" if (not req or req == "0.0.0.0") else str(req)
    ci = "" if (not ci or ci == "0.0.0.0") else str(ci)
    if sid:
        if sid != pc_ip:
            return ("ignore", "other-server", "")
        want = req or ci or hip
        return ("ack" if want == hip else "nak", "selecting", want)
    want = req or ci
    if not want:
        return ("ignore", "no-request", "")
    why = "renew" if ci else "init-reboot"
    return ("ack" if want == hip else "nak", why, want)


def nak_bootp(xid, chaddr, server_ip):
    """最小 DHCPNAK BOOTP：op=2, ciaddr/yiaddr/siaddr/giaddr 全 0, msg_type=6, server-id=ours
    （RFC 2131：DHCPNAK 的 ciaddr/yiaddr/siaddr/giaddr 都为 0；只带 message type 与 server identifier）。"""
    p = struct.pack("!BBBBIHH", 2, 1, 6, 0, xid, 0, 0)
    p += b"\x00" * 16
    p += chaddr[:6] + b"\x00" * 10 + b"\x00" * 64 + b"\x00" * 128 + MAGIC
    p += bytes([53, 1, 6]) + bytes([54, 4]) + socket.inet_aton(server_ip) + b"\xff"
    return p


def ip_checksum(hdr):
    s = 0
    for i in range(0, len(hdr), 2):
        s += (hdr[i] << 8) + (hdr[i + 1] if i + 1 < len(hdr) else 0)
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


def patch_ip_dst(frame, dst_ip):
    """改 IPv4 目的地址并重算 IP 头校验和（NAK 单播到旧 IP 时用）。"""
    b = bytearray(frame)
    b[ETH_LEN + 16:ETH_LEN + 20] = socket.inet_aton(dst_ip)
    b[ETH_LEN + 10:ETH_LEN + 12] = b"\x00\x00"
    b[ETH_LEN + 10:ETH_LEN + 12] = struct.pack("!H", ip_checksum(b[ETH_LEN:ETH_LEN + 20]))
    return b


def build_nak_frame(src_mac, dst_mac, src_ip, dst_ip, server_ip):
    """预构建 NAK 模板（xid/chaddr 留 0；发送时 patch）；UDP 校验和置 0。"""
    frame = Ether(src=src_mac, dst=dst_mac) / IP(src=src_ip, dst=dst_ip) / UDP(sport=67, dport=68) / Raw(load=nak_bootp(0, b"\x00" * 6, server_ip))
    b = bytearray(bytes(frame))
    b[ETH_LEN + IP_LEN + 6: ETH_LEN + IP_LEN + 8] = b"\x00\x00"
    return b


def parse(data):
    if len(data) < 240 or data[236:240] != MAGIC:
        return None
    hlen = data[2]
    xid = struct.unpack("!I", data[4:8])[0]
    flags = struct.unpack("!H", data[10:12])[0]
    chaddr = data[28:28 + hlen]
    ciaddr = data[12:16]
    opts = {}
    i = 240
    while i < len(data):
        c = data[i]
        if c == 255:
            break
        if c == 0:
            i += 1
            continue
        if i + 1 >= len(data):
            break
        ln = data[i + 1]
        opts[c] = opts.get(c, b"") + data[i + 2:i + 2 + ln]
        i += 2 + ln
    return dict(hlen=hlen, xid=xid, flags=flags, ciaddr=ciaddr, chaddr=chaddr, opts=opts)


def bootp_template(server_ip, router, dns, mask, lease, xid=0, chaddr=b"\x00" * 6):
    p = struct.pack("!BBBBIHH", 2, 1, 6, 0, xid, 0, 0)
    p += b"\x00" * 4 + b"\x00" * 4 + socket.inet_aton(server_ip) + b"\x00" * 4
    p += chaddr + b"\x00" * 10 + b"\x00" * 64 + b"\x00" * 128 + MAGIC
    def o(c, v):
        return bytes([c, len(v)]) + v
    p += o(53, b"\x02") + o(54, socket.inet_aton(server_ip))
    p += o(51, struct.pack("!I", lease)) + o(1, socket.inet_aton(mask))
    p += o(3, socket.inet_aton(router)) + o(6, socket.inet_aton(dns)) + b"\xff"
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="以太网")
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--pc-mac", default="", help="源 MAC（留空则从网卡读取）")
    ap.add_argument("--switch-mac", required=True)
    ap.add_argument("--offer-ip", default="192.168.0.240")
    ap.add_argument("--hosts", default="", help="多主机 MAC=IP,...（单主机可不传）")
    ap.add_argument("--gateway", required=True)
    ap.add_argument("--dns", required=True)
    ap.add_argument("--mask", default="255.255.255.0")
    ap.add_argument("--lease", type=int, default=300)
    ap.add_argument("--duration", type=int, default=3600)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8")

    def log(s):
        # 只写日志文件：父进程已把 stdout 重定向到同一文件，print 会造成重复行/编码混杂
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), s)
        logf.write(line + "\n")
        logf.flush()

    # 源 MAC 由 supervisor 传入；不再调 PowerShell（不弹窗、不写死网卡名）
    pc_mac = (args.pc_mac or "").strip().replace("-", ":").lower()
    if not pc_mac:
        try:
            from scapy.all import get_if_hwaddr
            pc_mac = get_if_hwaddr(args.iface).lower()
        except Exception:
            pc_mac = "00:00:00:00:00:00"
    hosts = parse_hosts(args.hosts, args.switch_mac, args.offer_ip)
    bootp = bootp_template(args.pc_ip, args.gateway, args.dns, args.mask, args.lease)
    # 每台主机一份模板：Ether dst / IP dst / yiaddr / chaddr 不同，其余（网关/DNS/租约/服务器 ID）相同
    entries = {}
    for mac, ip in hosts:
        frame = Ether(src=pc_mac, dst=mac) / IP(src=args.pc_ip, dst=ip) / UDP(sport=67, dport=68) / Raw(load=bootp)
        tpl = bytearray(bytes(frame))
        # UDP 校验和留 0（IPv4 可选），省掉重算
        tpl[ETH_LEN + IP_LEN + 6: ETH_LEN + IP_LEN + 8] = b"\x00\x00"
        entries[bytes.fromhex(mac.replace(":", ""))] = {"tpl": tpl, "mac": mac, "ip": ip}
    sw_mac = hosts[0][0] if hosts else args.switch_mac.replace("-", ":").lower()
    # NAK 模板：广播一份；每台主机一份单播（Ether=dst 主机 MAC，IP 目的发送时 patch 成旧 IP）
    nak_bcast = build_nak_frame(pc_mac, "ff:ff:ff:ff:ff:ff", args.pc_ip, "255.255.255.255", args.pc_ip)
    nak_ucast = {bytes.fromhex(mac.replace(":", "")): build_nak_frame(pc_mac, mac, args.pc_ip, ip, args.pc_ip)
                 for mac, ip in hosts}
    sock = conf.L2socket(iface=args.iface)
    log("FAST_START iface=%s pc=%s hosts=%s gw=%s dns=%s" % (
        args.iface, args.pc_ip, ", ".join("%s=%s" % (m, i) for m, i in hosts), args.gateway, args.dns))

    def send_reply(xid, chaddr, yiaddr, msg_type, tpl):
        b = bytearray(tpl)
        b[XID_OFF:XID_OFF + 4] = struct.pack("!I", xid)
        b[YIADDR_OFF:YIADDR_OFF + 4] = socket.inet_aton(yiaddr)
        b[CHADDR_OFF:CHADDR_OFF + 6] = chaddr[:6]
        b[OPT_OFF + 2] = msg_type
        sock.send(bytes(b))

    def send_nak_fast(tpl, xid, chaddr, dst_ip=None):
        # 预构建模板 + 只 patch xid/chaddr（必要时 IP dst + 校验和），争取在路由器 ACK 前送到手机
        b = bytearray(tpl)
        if dst_ip:
            b = patch_ip_dst(b, dst_ip)
        b[XID_OFF:XID_OFF + 4] = struct.pack("!I", xid)
        b[CHADDR_OFF:CHADDR_OFF + 6] = chaddr[:6]
        sock.send(bytes(b))

    def handler(pkt):
        try:
            if UDP not in pkt:
                return
            data = bytes(pkt[UDP].payload)
            d = parse(data)
            if not d:
                return
            entry = entries.get(d["chaddr"][:6])
            if not entry:
                return
            tpl, hip = entry["tpl"], entry["ip"]
            mt = d["opts"].get(53, b"\x00")[0]
            ci = socket.inet_ntoa(d["ciaddr"])
            t0 = time.perf_counter()
            if mt == 1:
                send_reply(d["xid"], d["chaddr"], hip, 2, tpl)
                log("OFFER %s %s (%0.2fms)" % (entry["mac"], hip, (time.perf_counter() - t0) * 1000))
            elif mt == 3:
                sid = socket.inet_ntoa(d["opts"].get(54, b"\x00\x00\x00\x00")) if 54 in d["opts"] else None
                req = socket.inet_ntoa(d["opts"].get(50, b"\x00\x00\x00\x00")) if 50 in d["opts"] else None
                action, why, want = request_decision(sid, req, ci, args.pc_ip, hip)
                if action == "ack":
                    send_reply(d["xid"], d["chaddr"], hip, 5, tpl)
                    log("ACK %s %s (%0.2fms)" % (entry["mac"], hip, (time.perf_counter() - t0) * 1000))
                elif action == "nak":
                    # 旧 IP 不是锁定 IP：NAK 让客户端重新 DISCOVER。
                    # INIT-REBOOT：手机可能还配置着旧 IP（也可能没有），广播 + 单播到旧 IP 各发一份，
                    #   提高被 Android DHCP 客户端接收的概率（只发广播时实测它仍反复 INIT-REBOOT）。
                    # RENEW：单播到旧 IP；SELECTING（选了但我们给不了）：广播。
                    old_ip = ci if (ci and ci != "0.0.0.0") else ""
                    key = d["chaddr"][:6]
                    utpl = nak_ucast.get(key, nak_bcast)
                    targets = []
                    if why == "init-reboot":
                        send_nak_fast(nak_bcast, d["xid"], d["chaddr"])
                        targets.append("bcast")
                        if want and want != "0.0.0.0":
                            send_nak_fast(utpl, d["xid"], d["chaddr"], want)
                            targets.append("ucast:" + want)
                    elif old_ip:
                        send_nak_fast(utpl, d["xid"], d["chaddr"], old_ip)
                        targets.append("ucast:" + old_ip)
                    else:
                        send_nak_fast(nak_bcast, d["xid"], d["chaddr"])
                        targets.append("bcast")
                    log("NAK %s want=%s assigned=%s (%s, dst=%s, %.2fms)" % (
                        entry["mac"], want, hip, why, "+".join(targets), (time.perf_counter() - t0) * 1000))
                else:
                    log("lost: REQUEST sid=%s req=%s ci=%s (%s)" % (sid, req, ci, why))
        except Exception as e:
            log("PKT_ERR %r" % (e,))

    sniff(iface=args.iface, filter="udp and dst port 67", prn=handler, store=False, timeout=args.duration)
    log("FAST_EXIT")


if __name__ == "__main__":
    main()
