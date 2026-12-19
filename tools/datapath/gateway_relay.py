#!/usr/bin/env python3
"""Gateway relay: transparent TCP + DNS(UDP) for one console IP.

- Intercepts (WinDivert) packets from --client only.
- TCP: fake SYN-ACK, connect DIRECT to the original destination, relay bytes.
- UDP/53: forward DNS to --dns-upstream and inject the reply.
- Everything else on the machine is untouched.

Requires Administrator (WinDivert).
"""
import argparse
import random
import socket
import struct
import threading
import time

try:
    import pydivert
    from pydivert.consts import Direction
except Exception as e:
    print("NEED_PYDIVERT %r" % (e,), flush=True)
    raise SystemExit(2)

FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10


def csum(data):
    if len(data) % 2:
        data += b"\x00"
    s = 0
    for i in range(0, len(data), 2):
        s += (data[i] << 8) + data[i + 1]
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


def ip_tcp(src, dst, sport, dport, seq, ack, flags, payload=b"", window=65535, ttl=64):
    tcp_len = 20 + len(payload)
    hdr = struct.pack("!HHIIHHHH", sport, dport, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF,
                      (5 << 12) | flags, window, 0, 0)
    pseudo = socket.inet_aton(src) + socket.inet_aton(dst) + struct.pack("!BBH", 0, 6, tcp_len)
    tc = csum(pseudo + hdr + payload)
    hdr = struct.pack("!HHIIHHHH", sport, dport, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF,
                      (5 << 12) | flags, window, tc, 0)
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + tcp_len, random.randint(1, 0xFFFF), 0x4000,
                     ttl, 6, 0, socket.inet_aton(src), socket.inet_aton(dst))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    return ip + hdr + payload


def ip_udp(src, dst, sport, dport, payload=b"", ttl=64):
    ulen = 8 + len(payload)
    hdr = struct.pack("!HHHH", sport, dport, ulen, 0)
    pseudo = socket.inet_aton(src) + socket.inet_aton(dst) + struct.pack("!BBH", 0, 17, ulen)
    uc = csum(pseudo + hdr + payload) or 0xFFFF
    hdr = struct.pack("!HHHH", sport, dport, ulen, uc)
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + ulen, random.randint(1, 0xFFFF), 0x4000,
                     ttl, 17, 0, socket.inet_aton(src), socket.inet_aton(dst))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    return ip + hdr + payload


class Conn:
    def __init__(self, client, server, isn, cisn):
        self.client = client
        self.server = server
        self.sseq = isn
        self.cseq = cisn + 1
        self.sock = None
        self.lock = threading.Lock()
        self.closed = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True, help="console IP to serve")
    ap.add_argument("--server-ip", required=True, help="this PC LAN IP")
    ap.add_argument("--ifindex", type=int, required=True)
    ap.add_argument("--dns-upstream", default="223.5.5.5")
    ap.add_argument("--duration", type=int, default=900)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8")

    def log(s):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), s)
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    flt = "ip.SrcAddr == %s and (tcp or (udp and udp.DstPort == 53))" % args.client
    w = pydivert.WinDivert(flt)
    w.open()
    log("GW_RELAY_START client=%s server=%s if=%d dns=%s filter=%r" % (args.client, args.server_ip, args.ifindex, args.dns_upstream, flt))

    def inject(raw):
        try:
            w.send(pydivert.Packet(raw, interface=args.ifindex, direction=Direction.OUTBOUND))
        except Exception as e:
            log("INJECT_ERR %r" % (e,))

    dns_sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dns_sender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    dns_bound = True
    try:
        dns_sender.bind((args.server_ip, 53))
    except Exception as e:
        dns_bound = False
        log("DNS_SOCKET_BIND_FAIL %r (fallback to injection)" % (e,))
    conns = {}

    def reader(c):
        try:
            while not c.closed:
                data = c.sock.recv(16384)
                if not data:
                    break
                with c.lock:
                    seq = c.sseq
                    c.sseq = (c.sseq + len(data)) & 0xFFFFFFFF
                    ack = c.cseq
                inject(ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, PSH | ACK, data))
        except Exception as e:
            log("READER_ERR %r" % (e,))
        finally:
            c.closed = True
            try:
                c.sock.close()
            except Exception:
                pass
            with c.lock:
                inject(ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], c.sseq, c.cseq, FIN | ACK))

    def dns_query(src_ip, src_port, dst_ip, payload):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            s.sendto(payload, (args.dns_upstream, 53))
            resp, _ = s.recvfrom(4096)
            s.close()
            if dns_bound:
                dns_sender.sendto(resp, (src_ip, src_port))
            else:
                inject(ip_udp(dst_ip, src_ip, 53, src_port, resp))
            log("DNS %s:%d -> %s (%d bytes)" % (src_ip, src_port, args.dns_upstream, len(resp)))
        except Exception as e:
            log("DNS_ERR %r" % (e,))

    deadline = time.time() + args.duration
    while time.time() < deadline:
        try:
            pkt = w.recv()
        except Exception as e:
            log("RECV_ERR %r" % (e,))
            break
        try:
            ip = pkt.ipv4
            if not ip:
                continue
            log("PKT src=" + ip.src_addr + " dst=" + ip.dst_addr + " proto=" + ("tcp" if pkt.tcp else ("udp" if pkt.udp else "other")) + " sport=" + str((pkt.tcp or pkt.udp).src_port if (pkt.tcp or pkt.udp) else -1) + " dport=" + str((pkt.tcp or pkt.udp).dst_port if (pkt.tcp or pkt.udp) else -1))
            if pkt.udp is not None:
                udp = pkt.udp
                if udp.dst_port == 53:
                    threading.Thread(target=dns_query, args=(ip.src_addr, udp.src_port, ip.dst_addr, bytes(pkt.payload)), daemon=True).start()
                continue
            tcp = pkt.tcp
            if not tcp:
                continue
            payload = bytes(pkt.payload) if pkt.payload else b""
            key = (ip.src_addr, tcp.src_port, ip.dst_addr, tcp.dst_port)
            flags = tcp.control_bits
            if flags & SYN and not flags & ACK:
                isn = random.randint(1, 0x7FFFFFFF)
                c = Conn((ip.src_addr, tcp.src_port), (ip.dst_addr, tcp.dst_port), isn, tcp.seq_num)
                conns[key] = c
                try:
                    c.sock = socket.create_connection((ip.dst_addr, tcp.dst_port), timeout=6)
                    c.sock.settimeout(None)
                except Exception as e:
                    log("CONNECT_FAIL %s:%d %r" % (ip.dst_addr, tcp.dst_port, e))
                    inject(ip_tcp(ip.dst_addr, ip.src_addr, tcp.dst_port, tcp.src_port, 0, tcp.seq_num + 1, RST | ACK))
                    continue
                inject(ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], c.sseq, c.cseq, SYN | ACK))
                c.sseq = (c.sseq + 1) & 0xFFFFFFFF
                log("OPEN %s:%d -> %s:%d" % (ip.src_addr, tcp.src_port, ip.dst_addr, tcp.dst_port))
                threading.Thread(target=reader, args=(c,), daemon=True).start()
                continue
            c = conns.get(key)
            if not c:
                continue
            if payload:
                if tcp.seq_num == c.cseq:
                    try:
                        c.sock.sendall(payload)
                    except Exception as e:
                        log("SEND_ERR %r" % (e,))
                    with c.lock:
                        c.cseq = (c.cseq + len(payload)) & 0xFFFFFFFF
                        ack = c.cseq
                        seq = c.sseq
                    inject(ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, ACK))
                else:
                    with c.lock:
                        ack = c.cseq
                        seq = c.sseq
                    inject(ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, ACK))
            if flags & FIN:
                c.closed = True
                try:
                    c.sock.close()
                except Exception:
                    pass
                conns.pop(key, None)
                log("CLOSE %s:%d" % (ip.src_addr, tcp.src_port))
        except Exception as e:
            log("HANDLE_ERR %r" % (e,))
    log("GW_RELAY_EXIT conns_open=%d" % len(conns))
    try:
        w.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()



