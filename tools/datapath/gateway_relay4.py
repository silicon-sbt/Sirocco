#!/usr/bin/env python3
"""Gateway relay v4: Npcap L2 relay for TCP + generic UDP (DNS included).

Console side: DHCP option 3/6 point at this PC, so every frame the console sends
is addressed to this PC's MAC. Npcap captures those frames at L2 and we relay
them in user space; replies are injected back with Ether(src=PC MAC, dst=console
MAC). No IP forwarding, no route/DNS/firewall changes, no admin.

UDP design note: ONE unconnected socket per console (ip, port). Every remote
destination the console talks to on that port leaves through the SAME local port,
so the console's NAT-type probe sees endpoint-independent mapping instead of
symmetric NAT -- which is exactly what "NAT type F" means. An unconnected socket
also accepts replies from any address, so cone-type probing works too.

Runs unprivileged with Npcap installed.
"""
import argparse
import random
import select
import socket
import threading
import time

from scapy.all import Ether, IP, TCP, UDP, Raw, fragment, sendp, sniff

FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10

MSS = 1380          # injected TCP payload per frame; 2856-byte frames are not valid Ethernet
UDP_IDLE = 90.0     # drop an idle UDP flow after this many seconds
MAX_IP_PAYLOAD = 1472  # bigger UDP replies get IP-fragmented before injection


class Conn:
    def __init__(self, client_ip, client_port, server_ip, server_port, isn, cisn):
        self.client = (client_ip, client_port)
        self.server = (server_ip, server_port)
        self.sseq = isn
        self.cseq = cisn + 1
        self.sock = None
        self.lock = threading.Lock()
        self.closed = False


class UdpFlow:
    def __init__(self, client):
        self.client = client
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.setblocking(False)
        self.alias = {}      # upstream addr -> addr the console expects as source
        self.last = time.time()
        self.closed = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="以太网")
    ap.add_argument("--pc-mac", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--switch-mac", required=True)
    ap.add_argument("--switch-ip", required=True)
    ap.add_argument("--dns-upstream", default="192.168.0.1")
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
    flt = "ether src %s and (tcp or udp)" % sw_mac
    log("GW4_START iface=%s pc=%s/%s switch=%s/%s filter=%r" % (args.iface, args.pc_ip, pc_mac, args.switch_ip, sw_mac, flt))

    conns = {}
    flows = {}
    flows_lock = threading.Lock()

    def send_pkt(l3, payload=b"", note=""):
        frame = Ether(src=pc_mac, dst=sw_mac) / l3
        if payload:
            frame = frame / Raw(load=payload)
        try:
            sendp(frame, iface=args.iface, verbose=False)
            if note:
                log(note)
        except Exception as e:
            log("SENDP_ERR %r" % (e,))

    def send_udp(src_ip, sport, dst_ip, dport, data, note):
        pkt = IP(src=src_ip, dst=dst_ip) / UDP(sport=sport, dport=dport) / Raw(load=data)
        try:
            frags = fragment(pkt) if len(bytes(pkt)) > MAX_IP_PAYLOAD else [pkt]
            for f in frags:
                sendp(Ether(src=pc_mac, dst=sw_mac) / f, iface=args.iface, verbose=False)
            if note:
                log(note)
        except Exception as e:
            log("SENDUDP_ERR %r" % (e,))

    # ---------------- TCP ----------------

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
        log("TCP f=%02x len=%d seq=%d ack=%d cseq=%d sseq=%d sport=%d dport=%d" % (
            flags, len(payload), tcp.seq, tcp.ack, (_c.cseq if _c else -1), (_c.sseq if _c else -1),
            tcp.sport, tcp.dport))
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
            if not (flags & SYN):
                # no state for this flow (relay restarted / connection lost):
                # RST it so the console fails fast instead of hanging 30+ s
                send_pkt(IP(src=ip.dst, dst=ip.src) / TCP(sport=tcp.dport, dport=tcp.sport,
                         seq=tcp.ack, ack=(tcp.seq + len(payload)) & 0xFFFFFFFF, flags=RST | ACK),
                         note="RST_UNKNOWN %s:%d" % (ip.src, tcp.sport))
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

    # ---------------- UDP ----------------

    def udp_reader(flow):
        try:
            while not flow.closed:
                try:
                    r, _, _ = select.select([flow.sock], [], [], 1.0)
                except Exception:
                    break
                if not r:
                    if time.time() - flow.last > UDP_IDLE:
                        log("UDP_IDLE %s:%d" % flow.client)
                        break
                    continue
                try:
                    data, addr = flow.sock.recvfrom(65535)
                except BlockingIOError:
                    continue
                except OSError as e:
                    log("UDP_RECV_ERR %r" % (e,))
                    break
                flow.last = time.time()
                src = flow.alias.get(addr, addr)
                send_udp(src[0], src[1], flow.client[0], flow.client[1], data,
                         "INJECT_UDP %d bytes %s:%d -> %s:%d" % (len(data), src[0], src[1], flow.client[0], flow.client[1]))
        except Exception as e:
            log("UDP_READER_ERR %r" % (e,))
        finally:
            flow.closed = True
            try:
                flow.sock.close()
            except Exception:
                pass

    def handle_udp(pkt):
        ip, udp = pkt[IP], pkt[UDP]
        try:
            real_len = max(0, int(ip.len) - int(ip.ihl) * 4 - 8)
        except Exception:
            real_len = len(bytes(udp.payload))
        data = bytes(udp.payload)[:real_len]
        if udp.dport in (67, 68) or udp.sport == 67:
            return  # DHCP belongs to the racer
        if udp.dport == 53:
            if ip.dst == args.pc_ip:
                upstream, expect = (args.dns_upstream, 53), (args.pc_ip, 53)
            else:
                upstream, expect = (ip.dst, 53), (ip.dst, 53)
        else:
            if ip.dst == args.pc_ip:
                return  # addressed to this PC itself; nothing to relay
            upstream, expect = (ip.dst, udp.dport), (ip.dst, udp.dport)
        key = (ip.src, udp.sport)
        with flows_lock:
            flow = flows.get(key)
            if not flow or flow.closed:
                flow = UdpFlow(key)
                flows[key] = flow
                threading.Thread(target=udp_reader, args=(flow,), daemon=True).start()
                log("UDP_NEW %s:%d local_port=%d" % (ip.src, udp.sport, flow.sock.getsockname()[1]))
        flow.alias[upstream] = expect
        flow.last = time.time()
        try:
            flow.sock.sendto(data, upstream)
            log("UDP_FWD %d bytes %s:%d -> %s:%d" % (len(data), ip.src, udp.sport, upstream[0], upstream[1]))
        except Exception as e:
            log("UDP_SEND_ERR %r" % (e,))

    # ---------------- dispatch ----------------

    def on_packet(pkt):
        try:
            if IP not in pkt:
                return
            if UDP in pkt:
                handle_udp(pkt)
            elif TCP in pkt:
                handle_tcp(pkt)
        except Exception as e:
            log("PKT_ERR %r" % (e,))

    log("GW4_READY")
    sniff(iface=args.iface, filter=flt, prn=on_packet, store=False, timeout=args.duration)
    log("GW4_EXIT")


if __name__ == "__main__":
    main()
