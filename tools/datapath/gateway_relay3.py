#!/usr/bin/env python3
"""Gateway relay v3: Npcap L2 capture + injection (no IP forwarding, no network settings).

Why: WinDivert at NETWORK layer only sees packets addressed to this PC, and the
forward layer requires IP forwarding (which broke the network). The console sends
its frames to THIS PC's MAC (it is configured as gateway), so Npcap can capture
those transit frames at L2 and inject replies directly - no forwarding needed.

Runs unprivileged with Npcap installed (tested).
"""
import argparse
import random
import socket
import struct
import threading
import time

from scapy.all import Ether, IP, TCP, UDP, Raw, sniff, sendp

FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10


class Conn:
    def __init__(self, client_ip, client_port, server_ip, server_port, isn, cisn):
        self.client = (client_ip, client_port)
        self.server = (server_ip, server_port)
        self.sseq = isn
        self.cseq = cisn + 1
        self.sock = None
        self.lock = threading.Lock()
        self.closed = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="以太网")
    ap.add_argument("--pc-mac", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--switch-mac", required=True)
    ap.add_argument("--switch-ip", required=True)
    ap.add_argument("--dns-upstream", default="223.5.5.5")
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
    flt = "ether src %s and (tcp or (udp and dst port 53))" % sw_mac
    log("GW3_START iface=%s pc=%s/%s switch=%s/%s filter=%r" % (args.iface, args.pc_ip, pc_mac, args.switch_ip, sw_mac, flt))

    conns = {}

    def send_pkt(l3, payload=b"", note=""):
        frame = Ether(src=pc_mac, dst=sw_mac) / l3
        if payload:
            frame = frame / Raw(load=payload)
        try:
            sendp(frame, iface=args.iface, verbose=False)
            log(note + (" payload=%d" % len(payload) if payload else ""))
        except Exception as e:
            log("SENDP_ERR %r" % (e,))

    MSS = 1380  # a 2856-byte L2 frame is not a valid Ethernet frame; the console NIC drops it

    def reader(c):
        try:
            while not c.closed:
                data = c.sock.recv(16384)
                if not data:
                    log("UPSTREAM_CLOSE %s:%d" % (c.server[0], c.server[1]))
                    with c.lock:
                        seq = c.sseq
                        c.sseq = (c.sseq + 1) & 0xFFFFFFFF
                        ack = c.cseq
                    send_pkt(IP(src=c.server[0], dst=c.client[0]) / TCP(sport=c.server[1], dport=c.client[1],
                             seq=seq, ack=ack, flags=FIN | ACK), note="INJECT_FIN seq=%d" % seq)
                    break
                log("UPSTREAM_DATA %d bytes from %s:%d head=%r" % (len(data), c.server[0], c.server[1], data[:60]))
                off = 0
                while off < len(data):
                    chunk = data[off:off + MSS]
                    off += len(chunk)
                    with c.lock:
                        seq = c.sseq
                        c.sseq = (c.sseq + len(chunk)) & 0xFFFFFFFF
                        ack = c.cseq
                    send_pkt(IP(src=c.server[0], dst=c.client[0]) / TCP(sport=c.server[1], dport=c.client[1],
                             seq=seq, ack=ack, flags=PSH | ACK), payload=chunk,
                             note="INJECT %d bytes seq=%d ack=%d" % (len(chunk), seq, ack))
        except Exception as e:
            log("READER_ERR %r" % (e,))
        finally:
            c.closed = True
            try:
                c.sock.close()
            except Exception:
                pass

    def handle_dns(pkt):
        udp = pkt[UDP]
        payload = bytes(udp.payload)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            s.sendto(payload, (args.dns_upstream, 53))
            resp, _ = s.recvfrom(4096)
            s.close()
            reply = IP(src=pkt[IP].dst, dst=args.switch_ip) / UDP(sport=53, dport=udp.sport) / Raw(load=resp)
            send_pkt(reply, note="DNS %s:%d (%d bytes)" % (args.switch_ip, udp.sport, len(resp)))
        except Exception as e:
            log("DNS_ERR %r" % (e,))

    def handle_tcp(pkt):
        ip, tcp = pkt[IP], pkt[TCP]
        try:
            hdr_len = int(ip.ihl) * 4 + int(tcp.dataofs) * 4
            real_len = max(0, int(ip.len) - hdr_len)
        except Exception:
            real_len = len(bytes(tcp.payload))
        payload = bytes(tcp.payload)[:real_len]
        key = (ip.src, tcp.sport, ip.dst, tcp.dport)
        flags = int(tcp.flags)
        _c = conns.get(key)
        log("TCP f=%02x len=%d seq=%d ack=%d cseq=%d sseq=%d sport=%d dport=%d" % (flags, len(payload), tcp.seq, tcp.ack, (_c.cseq if _c else -1), (_c.sseq if _c else -1), tcp.sport, tcp.dport))
        if flags & SYN and not flags & ACK:
            isn = random.randint(1, 0x7FFFFFFF)
            c = Conn(ip.src, tcp.sport, ip.dst, tcp.dport, isn, tcp.seq)
            conns[key] = c
            try:
                c.sock = socket.create_connection((ip.dst, tcp.dport), timeout=6)
                c.sock.settimeout(None)
            except Exception as e:
                log("CONNECT_FAIL %s:%d %r" % (ip.dst, tcp.dport, e))
                send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                         seq=0, ack=tcp.seq + 1, flags=RST | ACK), note="RST sent")
                return
            send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                     seq=c.sseq, ack=c.cseq, flags=SYN | ACK), note="OPEN %s:%d -> %s:%d" % (ip.src, tcp.sport, ip.dst, tcp.dport))
            c.sseq = (c.sseq + 1) & 0xFFFFFFFF
            threading.Thread(target=reader, args=(c,), daemon=True).start()
            return
        c = conns.get(key)
        if not c or c.closed:
            return
        if payload:
            log("CLIENT_DATA %d bytes seq=%d head=%r" % (len(payload), tcp.seq, payload[:90]))
            if tcp.seq == c.cseq:
                try:
                    if c.sock and not c.closed:
                        c.sock.sendall(payload)
                        log("UPSTREAM_SEND %d bytes -> %s:%d" % (len(payload), c.server[0], c.server[1]))
                except Exception as e:
                    log("SEND_ERR %r" % (e,))
                    c.closed = True
                    return
                with c.lock:
                    c.cseq = (c.cseq + len(payload)) & 0xFFFFFFFF
                    ack = c.cseq
                    seq = c.sseq
                send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                         seq=seq, ack=ack, flags=ACK))
            else:
                with c.lock:
                    ack = c.cseq
                    seq = c.sseq
                send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                         seq=seq, ack=ack, flags=ACK))
        if flags & FIN:
            with c.lock:
                seq = c.sseq
                ack = (tcp.seq + len(payload) + 1) & 0xFFFFFFFF
                c.sseq = (c.sseq + 1) & 0xFFFFFFFF
            send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                     seq=seq, ack=ack, flags=FIN | ACK), note="OUT_FIN seq=%d ack=%d" % (seq, ack))
            c.closed = True
            try:
                c.sock.close()
            except Exception:
                pass
            conns.pop(key, None)
            log("CLOSE %s:%d" % (ip.src, tcp.sport))

    def on_packet(pkt):
        try:
            if IP not in pkt:
                return
            if UDP in pkt and pkt[UDP].dport == 53:
                handle_dns(pkt)
            elif TCP in pkt:
                handle_tcp(pkt)
        except Exception as e:
            log("PKT_ERR %r" % (e,))

    log("GW3_READY")
    sniff(iface=args.iface, filter=flt, prn=on_packet, store=False, timeout=args.duration)
    log("GW3_EXIT")


if __name__ == "__main__":
    main()