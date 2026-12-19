#!/usr/bin/env python3
"""DHCP race v2: WinDivert holds the DISCOVER, plain UDP sends the OFFER.

Facts learned on this network:
  * The console DISCOVERs with the broadcast flag clear; WiFi buffers broadcast
    frames until the next DTIM beacon, while the router answers with a unicast
    OFFER within a few ms -> a plain broadcast OFFER always loses.
  * WinDivert cannot inject at Ethernet layer, so we cannot send an L2 unicast
    OFFER ourselves. Instead we DELAY the DISCOVER to the real router and let
    our broadcast OFFER arrive first.

Flow:
  1. WinDivert intercepts DISCOVER from the target MAC.
  2. We send a neutral OFFER (gateway = real router) via UDP broadcast at once.
  3. We hold the original DISCOVER for --hold-ms, then re-inject it, so the
     router answers only after our OFFER has had time to arrive.
  4. On REQUEST naming us, ACK. All other DHCP traffic passes through untouched.

Neutral OFFER => winning cannot break the console's internet.
Requires Administrator (WinDivert driver).
"""

import argparse
import random
import socket
import struct
import sys
import time

try:
    import pydivert
    from pydivert.consts import Direction
except Exception as e:
    print("NEED_PYDIVERT: %r" % (e,))
    sys.exit(2)

MAGIC = b"\x63\x82\x53\x63"


def mac_str(b):
    return ":".join("%02x" % x for x in b)


def parse_dhcp(data):
    if len(data) < 240 or data[236:240] != MAGIC:
        return None
    hlen = data[2]
    xid = struct.unpack("!I", data[4:8])[0]
    flags = struct.unpack("!H", data[10:12])[0]
    ciaddr = data[12:16]
    yiaddr = data[16:20]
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
    return dict(op=1, hlen=hlen, xid=xid, flags=flags, ciaddr=ciaddr,
                yiaddr=yiaddr, chaddr=chaddr, opts=opts)


def build_bootp(d, msg_type, yiaddr, server_ip, router, dns, mask, lease):
    hlen = d["hlen"]
    p = struct.pack("!BBBBIHH", 2, 1, hlen, 0, d["xid"], 0, d["flags"])
    p += b"\x00" * 4
    p += socket.inet_aton(yiaddr)
    p += socket.inet_aton(server_ip)
    p += b"\x00" * 4
    p += d["chaddr"] + b"\x00" * (16 - hlen)
    p += b"\x00" * 64 + b"\x00" * 128
    p += MAGIC
    def o(c, v):
        return bytes([c, len(v)]) + v
    p += o(53, bytes([msg_type]))
    p += o(54, socket.inet_aton(server_ip))
    p += o(51, struct.pack("!I", lease))
    p += o(1, socket.inet_aton(mask))
    p += o(3, socket.inet_aton(router))
    p += o(6, socket.inet_aton(dns))
    p += b"\xff"
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-ip", default="192.168.0.103")
    ap.add_argument("--router", default="192.168.0.1")
    ap.add_argument("--dns", default="223.5.5.5")
    ap.add_argument("--mask", default="255.255.255.0")
    ap.add_argument("--pool-start", type=int, default=240)
    ap.add_argument("--pool-end", type=int, default=245)
    ap.add_argument("--lease", type=int, default=120)
    ap.add_argument("--hold-ms", type=int, default=300)
    ap.add_argument("--drop-discover", action="store_true", help="do NOT forward target DISCOVER (router cannot answer)")
    ap.add_argument("--duration", type=int, default=600)
    ap.add_argument("--mac-prefix", default="e8a0cd,78f09b")
    ap.add_argument("--log", default="")
    args = ap.parse_args()

    prefixes = [p.replace(":", "").lower() for p in args.mac_prefix.split(",") if p]
    pool = ["192.168.0.%d" % i for i in range(args.pool_start, args.pool_end + 1)]
    idx = 0
    logf = open(args.log, "a", encoding="utf-8") if args.log else None

    def log(s):
        print(s, flush=True)
        if logf:
            logf.write(s + "\n")
            logf.flush()

    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sender.bind((args.src_ip, 67))

    w = pydivert.WinDivert("udp.SrcPort == 68 and udp.DstPort == 67")
    w.open()
    log("WD_RACE_V2 src=%s router=%s hold=%dms duration=%ds" % (args.src_ip, args.router, args.hold_ms, args.duration))
    log("WINDivert open; broadcasting OFFER via UDP socket")
    wins = losses = 0
    deadline = time.time() + args.duration
    while time.time() < deadline:
        try:
            pkt = w.recv()
        except Exception as e:
            log("RECV_ERR %r" % (e,))
            break
        try:
            if not pkt.ipv4 or not pkt.udp:
                w.send(pkt)
                continue
            d = parse_dhcp(bytes(pkt.payload))
            if not d:
                w.send(pkt)
                continue
            mt = d["opts"].get(53, b"\x00")[0]
            cmac = mac_str(d["chaddr"])
            flat = cmac.replace(":", "").lower()
            allowed = any(flat.startswith(p) for p in prefixes)
            if mt == 1 and allowed:
                offered = pool[idx % len(pool)]
                idx += 1
                bootp = build_bootp(d, 2, offered, args.src_ip, args.router, args.dns, args.mask, args.lease)
                sender.sendto(bootp, ("255.255.255.255", 68))
                log("[%s] OFFER %s -> %s broadcast sent (DISCOVER held %dms)" % (time.strftime("%H:%M:%S"), offered, cmac, args.hold_ms))
                if args.drop_discover:
                    log("        DISCOVER DROPPED (router cannot answer; testing if client accepts our OFFER)")
                else:
                    time.sleep(args.hold_ms / 1000.0)
                    w.send(pkt)
                    log("        DISCOVER forwarded to router")
            elif mt == 3 and allowed:
                sid = socket.inet_ntoa(d["opts"].get(54, b"\x00\x00\x00\x00")) if 54 in d["opts"] else "-"
                req = socket.inet_ntoa(d["opts"].get(50, b"\x00\x00\x00\x00")) if 50 in d["opts"] else "-"
                if sid == args.src_ip:
                    ack = build_bootp(d, 5, req, args.src_ip, args.router, args.dns, args.mask, args.lease)
                    sender.sendto(ack, ("255.255.255.255", 68))
                    wins += 1
                    log("[%s] WE WON: REQUEST %s from %s -> ACK sent" % (time.strftime("%H:%M:%S"), req, cmac))
                else:
                    losses += 1
                    log("[%s] lost: REQUEST %s server_id=%s from %s" % (time.strftime("%H:%M:%S"), req, sid, cmac))
                w.send(pkt)
            else:
                w.send(pkt)
        except Exception as e:
            log("HANDLE_ERR %r" % (e,))
            try:
                w.send(pkt)
            except Exception:
                pass
    log("SUMMARY wins=%d losses=%d" % (wins, losses))
    w.close()


if __name__ == "__main__":
    main()