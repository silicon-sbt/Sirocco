#!/usr/bin/env python3
"""DHCP racer over Npcap/scapy - no WinDivert, no admin, no firewall rule, no static ARP.

Captures DHCP at L2 (frames to :67), answers the console with an L2 UNICAST OFFER
(broadcast IP, unicast MAC) so WiFi DTIM never delays it. Unprivileged.
"""
import argparse
import socket
import struct
import time

from scapy.all import Ether, IP, UDP, Raw, sniff, sendp

MAGIC = b"\x63\x82\x53\x63"


def mac(b):
    return ":".join("%02x" % x for x in b)


def parse(data):
    if len(data) < 240 or data[236:240] != MAGIC:
        return None
    hlen = data[2]
    xid = struct.unpack("!I", data[4:8])[0]
    flags = struct.unpack("!H", data[10:12])[0]
    ciaddr = data[12:16]
    chaddr = data[28:28 + hlen]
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


def bootp(d, msg_type, yiaddr, server_ip, router, dns, mask, lease):
    hlen = d["hlen"]
    p = struct.pack("!BBBBIHH", 2, 1, hlen, 0, d["xid"], 0, d["flags"])
    p += b"\x00" * 4 + socket.inet_aton(yiaddr) + socket.inet_aton(server_ip) + b"\x00" * 4
    p += d["chaddr"] + b"\x00" * (16 - hlen) + b"\x00" * 64 + b"\x00" * 128 + MAGIC
    def o(c, v):
        return bytes([c, len(v)]) + v
    p += o(53, bytes([msg_type])) + o(54, socket.inet_aton(server_ip))
    p += o(51, struct.pack("!I", lease)) + o(1, socket.inet_aton(mask))
    p += o(3, socket.inet_aton(router)) + o(6, socket.inet_aton(dns)) + b"\xff"
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="以太网")
    ap.add_argument("--pc-mac", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--switch-mac", required=True)
    ap.add_argument("--offer-ip", default="192.168.0.240")
    ap.add_argument("--gateway", required=True)
    ap.add_argument("--dns", required=True)
    ap.add_argument("--mask", default="255.255.255.0")
    ap.add_argument("--lease", type=int, default=300)
    ap.add_argument("--duration", type=int, default=3600)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8")

    def log(s):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), s)
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    pc_mac = args.pc_mac.replace("-", ":").lower()
    sw_mac = args.switch_mac.replace("-", ":").lower()
    log("DHCP_NP_START iface=%s pc=%s/%s sw=%s offer=%s gw=%s dns=%s" % (args.iface, args.pc_ip, pc_mac, sw_mac, args.offer_ip, args.gateway, args.dns))

    def reply(d, msg_type, yiaddr):
        payload = bootp(d, msg_type, yiaddr, args.pc_ip, args.gateway, args.dns, args.mask, args.lease)
        frame = Ether(src=pc_mac, dst=sw_mac) / IP(src=args.pc_ip, dst=yiaddr) / UDP(sport=67, dport=68) / Raw(load=payload)
        try:
            sendp(frame, iface=args.iface, verbose=False)
            return True
        except Exception as e:
            log("SENDP_ERR %r" % (e,))
            return False

    def handler(pkt):
        try:
            if UDP not in pkt:
                return
            data = bytes(pkt[UDP].payload)
            d = parse(data)
            if not d:
                return
            cmac = mac(d["chaddr"])
            if cmac.lower() != sw_mac:
                return
            mt = d["opts"].get(53, b"\x00")[0]
            ci = socket.inet_ntoa(d["ciaddr"])
            if mt == 1:
                ok = reply(d, 2, args.offer_ip)
                log("OFFER %s -> %s %s" % (args.offer_ip, cmac, "sent" if ok else "FAILED"))
            elif mt == 3:
                sid = socket.inet_ntoa(d["opts"].get(54, b"\x00\x00\x00\x00")) if 54 in d["opts"] else None
                req = socket.inet_ntoa(d["opts"].get(50, b"\x00\x00\x00\x00")) if 50 in d["opts"] else None
                if sid == args.pc_ip or (sid is None and ci != "0.0.0.0"):
                    yi = req if (req and req != "0.0.0.0") else ci
                    reply(d, 5, yi)
                    log("ACK %s -> %s (sid=%s ciaddr=%s)" % (yi, cmac, sid, ci))
                else:
                    log("lost: REQUEST sid=%s req=%s" % (sid, req))
        except Exception as e:
            log("PKT_ERR %r" % (e,))

    sniff(iface=args.iface, filter="udp and dst port 67", prn=handler, store=False, timeout=args.duration)
    log("DHCP_NP_EXIT")


if __name__ == "__main__":
    main()