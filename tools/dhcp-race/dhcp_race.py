#!/usr/bin/env python3
"""DHCP race tester.

Modes:
  passive  - only listen on UDP/67 and log DHCP messages seen on the LAN.
  race     - answer DHCPDISCOVER from target MACs with a neutral OFFER
             (gateway == real router, so a win does NOT break the console),
             then ACK the REQUEST if the client picked us.

Safety:
  * Only answers MACs whose prefix is in --mac-prefix (Nintendo OUIs by default).
  * Offers a NEUTRAL config: gateway = real router, DNS = public resolver,
    short lease. Winning the race proves we are faster without breaking anything.
  * No system settings are touched; this is a user-space UDP listener.

Usage:
  python dhcp_race.py --mode passive --duration 60
  python dhcp_race.py --mode race --duration 180
"""

import argparse
import json
import os
import socket
import struct
import time

MAGIC = b"\x63\x82\x53\x63"
BROADCAST = "255.255.255.255"

# DHCP message types
DISCOVER, OFFER, REQUEST, DECLINE, ACK, NAK, RELEASE, INFORM = 1, 2, 3, 4, 5, 6, 7, 8


def mac_str(b):
    return ":".join("%02x" % x for x in b)


def ip_str(b):
    return socket.inet_ntoa(b)


def parse_dhcp(data):
    if len(data) < 240 or data[236:240] != MAGIC:
        return None
    op, htype, hlen, hops = data[0], data[1], data[2], data[3]
    xid = struct.unpack("!I", data[4:8])[0]
    flags = struct.unpack("!H", data[10:12])[0]
    ciaddr = data[12:16]
    yiaddr = data[16:20]
    chaddr = data[28:28 + hlen]
    opts = {}
    i = 240
    while i < len(data):
        code = data[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        if i + 1 >= len(data):
            break
        ln = data[i + 1]
        val = data[i + 2:i + 2 + ln]
        opts[code] = opts.get(code, b"") + val
        i += 2 + ln
    return {
        "op": op,
        "htype": htype,
        "hlen": hlen,
        "xid": xid,
        "flags": flags,
        "ciaddr": ip_str(ciaddr),
        "yiaddr": ip_str(yiaddr),
        "chaddr": mac_str(chaddr),
        "opts": opts,
    }


def opt(code, val):
    return bytes([code, len(val)]) + val


def build_reply(dhcp, msg_type, yiaddr, server_ip, router, dns, mask, lease):
    hlen = dhcp["hlen"]
    chaddr = bytes.fromhex(dhcp["chaddr"].replace(":", ""))
    pkt = struct.pack("!BBBBIHH", 2, 1, hlen, 0, dhcp["xid"], 0, dhcp["flags"])
    pkt += b"\x00" * 4                                  # ciaddr
    pkt += socket.inet_aton(yiaddr)                     # yiaddr
    pkt += socket.inet_aton(server_ip)                  # siaddr
    pkt += b"\x00" * 4                                  # giaddr
    pkt += chaddr + b"\x00" * (16 - hlen)               # chaddr
    pkt += b"\x00" * 64 + b"\x00" * 128                 # sname + file
    pkt += MAGIC
    pkt += opt(53, bytes([msg_type]))
    pkt += opt(54, socket.inet_aton(server_ip))
    pkt += opt(51, struct.pack("!I", lease))
    pkt += opt(1, socket.inet_aton(mask))
    pkt += opt(3, socket.inet_aton(router))
    pkt += opt(6, socket.inet_aton(dns))
    pkt += b"\xff"
    return pkt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["passive", "race"], default="passive")
    ap.add_argument("--iface", default="192.168.0.105", help="LAN interface IP to bind/send on")
    ap.add_argument("--server-ip", default="192.168.0.105")
    ap.add_argument("--router", default="192.168.0.1")
    ap.add_argument("--dns", default="223.5.5.5")
    ap.add_argument("--mask", default="255.255.255.0")
    ap.add_argument("--pool-start", type=int, default=240)
    ap.add_argument("--pool-end", type=int, default=245)
    ap.add_argument("--lease", type=int, default=120)
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--mac-prefix", default="98b6e9,0009bf,78a2")
    ap.add_argument("--any-mac", action="store_true")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"))
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = os.path.join(args.out, "dhcp-race-%s.jsonl" % stamp)
    log = open(log_path, "w", encoding="utf-8")

    prefixes = [p.replace(":", "").replace("-", "").lower() for p in args.mac_prefix.split(",") if p]
    pool = ["192.168.0.%d" % i for i in range(args.pool_start, args.pool_end + 1)]
    pool_idx = 0

    def mac_allowed(mac):
        if args.any_mac:
            return True
        flat = mac.replace(":", "").lower()
        return any(flat.startswith(p) for p in prefixes)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind((args.iface, 67))
    sock.settimeout(0.5)

    print("MODE=%s BIND=%s:67 SERVER_IP=%s ROUTER=%s DNS=%s" % (args.mode, args.iface, args.server_ip, args.router, args.dns), flush=True)
    print("LOG=%s" % log_path, flush=True)
    if args.mode == "race":
        print("SAFE OFFER: gateway=%s (real router) dns=%s lease=%ds pool=%s-%s" % (args.router, args.dns, args.lease, pool[0], pool[-1]), flush=True)

    stats = {"discover": 0, "offer_sent": 0, "requests": 0, "won": 0, "lost": 0}
    pending = {}
    seen_xid = {}
    deadline = time.time() + args.duration
    t0 = time.time()

    while time.time() < deadline:
        try:
            data, addr = sock.recvfrom(4096)
        except socket.timeout:
            continue
        now = time.time()
        d = parse_dhcp(data)
        if not d:
            continue
        mtype = d["opts"].get(53, b"\x00")[0] if 53 in d["opts"] else 0
        delta = now - t0
        ev = {
            "t": round(delta, 6),
            "src": "%s:%d" % (addr[0], addr[1]),
            "type": mtype,
            "xid": "%08x" % d["xid"],
            "mac": d["chaddr"],
            "ciaddr": d["ciaddr"],
            "yiaddr": d["yiaddr"],
            "flags": d["flags"],
        }
        if mtype == DISCOVER:
            stats["discover"] += 1
            print("[%8.3fs] DISCOVER mac=%s xid=%08x flags=0x%04x src=%s" % (delta, d["chaddr"], d["xid"], d["flags"], addr[0]), flush=True)
            if args.mode == "race" and not mac_allowed(d["chaddr"]):
                print("           -> skip mac (not in filter)", flush=True)
            if args.mode == "race" and mac_allowed(d["chaddr"]):
                offered = pool[pool_idx % len(pool)]
                pool_idx += 1
                pkt = build_reply(d, OFFER, offered, args.server_ip, args.router, args.dns, args.mask, args.lease)
                sent = time.time()
                sock.sendto(pkt, (BROADCAST, 68))
                stats["offer_sent"] += 1
                pending["%08x" % d["xid"]] = {"offered": offered, "t_discover": now, "mac": d["chaddr"]}
                print("           -> OFFER %s to %s sent in %.3f ms" % (offered, d["chaddr"], (time.time() - now) * 1000), flush=True)
                ev["offer_sent"] = offered
        elif mtype == REQUEST:
            stats["requests"] += 1
            sid = ip_str(d["opts"].get(54, b"\x00\x00\x00\x00")) if 54 in d["opts"] else None
            key = "%08x" % d["xid"]
            p = pending.pop(key, None)
            print("[%8.3fs] REQUEST mac=%s xid=%08x requested=%s server_id=%s src=%s" % (delta, d["chaddr"], d["xid"], ip_str(d["opts"].get(50, b"\x00\x00\x00\x00")) if 50 in d["opts"] else "-", sid, addr[0]), flush=True)
            # DHCPRENEW/REBIND: ciaddr set, addressed to us directly
            if not p and d["ciaddr"] != "0.0.0.0" and mac_allowed(d["chaddr"]):
                pkt = build_reply(d, ACK, d["ciaddr"], args.server_ip, args.router, args.dns, args.mask, args.lease)
                sock.sendto(pkt, (BROADCAST, 68))
                print("           -> RENEW from %s, ACK sent" % d["chaddr"], flush=True)
                ev["result"] = "renew_ack"
            if p:
                dt = (now - p["t_discover"]) * 1000
                if sid == args.server_ip:
                    stats["won"] += 1
                    pkt = build_reply(d, ACK, p["offered"], args.server_ip, args.router, args.dns, args.mask, args.lease)
                    sock.sendto(pkt, (BROADCAST, 68))
                    print("           -> WE WON  (discover->request %.1f ms) ACK sent" % dt, flush=True)
                    ev["result"] = "won"
                else:
                    stats["lost"] += 1
                    print("           -> lost    (client chose %s, discover->request %.1f ms)" % (sid, dt), flush=True)
                    ev["result"] = "lost"
                    ev["client_server_id"] = sid
                ev["discover_to_request_ms"] = round(dt, 3)
        else:
            print("[%8.3fs] type=%d mac=%s src=%s" % (delta, mtype, d["chaddr"], addr[0]), flush=True)
        log.write(json.dumps(ev, ensure_ascii=False) + "\n")
        log.flush()

    print("SUMMARY " + json.dumps(stats), flush=True)
    log.write(json.dumps({"summary": stats}) + "\n")
    log.close()


if __name__ == "__main__":
    main()