#!/usr/bin/env python3
"""Gateway relay v2: local DNS + forwarded TCP.

Discovery: WinDivert at the NETWORK layer only shows packets addressed to this
PC. Packets for remote destinations that arrive for gateway duty are transit
packets and appear at the NETWORK_FORWARD layer instead (requires IP forwarding
to be enabled on the LAN interface).

So we run two handles:
  * NETWORK         : DNS queries addressed to us (console -> PC:53)
  * NETWORK_FORWARD : transit TCP/UDP from the console (needs forwarding=on)

Replies are injected as OUTBOUND packets on the real NIC.
"""
import argparse
import random
import socket
import struct
import threading
import time

try:
    import pydivert
    from pydivert.consts import Direction, Layer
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
    ap.add_argument("--client", required=True)
    ap.add_argument("--server-ip", required=True)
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

    conns = {}
    h_fwd = pydivert.WinDivert("ip.SrcAddr == %s and (tcp or udp)" % args.client, layer=Layer.NETWORK_FORWARD)
    h_fwd.open()
    h_loc = pydivert.WinDivert("udp.DstPort == 53 and ip.DstAddr == %s" % args.server_ip, layer=Layer.NETWORK)
    h_loc.open()
    log("GW2_START client=%s server=%s if=%d dns=%s" % (args.client, args.server_ip, args.ifindex, args.dns_upstream))

    dns_sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dns_sender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    dns_ok = True
    try:
        dns_sender.bind((args.server_ip, 53))
    except Exception as e:
        dns_ok = False
        log("DNS_BIND_FAIL %r" % (e,))

    def inject(h, raw):
        try:
            h.send(pydivert.Packet(raw, interface=args.ifindex, direction=Direction.OUTBOUND))
        except Exception as e:
            log("INJECT_ERR %r" % (e,))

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
                inject(h_fwd, ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, PSH | ACK, data))
        except Exception as e:
            log("READER_ERR %r" % (e,))
        finally:
            c.closed = True
            try:
                c.sock.close()
            except Exception:
                pass

    def handle_dns(pkt):
        ip, udp = pkt.ipv4, pkt.udp
        payload = bytes(pkt.payload)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            s.sendto(payload, (args.dns_upstream, 53))
            resp, _ = s.recvfrom(4096)
            s.close()
            if dns_ok:
                dns_sender.sendto(resp, (ip.src_addr, udp.src_port))
            log("DNS %s:%d (%d bytes)" % (ip.src_addr, udp.src_port, len(resp)))
        except Exception as e:
            log("DNS_ERR %r" % (e,))

    def handle_tcp(pkt):
        ip, tcp = pkt.ipv4, pkt.tcp
        if not tcp:
            return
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
                inject(h_fwd, ip_tcp(ip.dst_addr, ip.src_addr, tcp.dst_port, tcp.src_port, 0, tcp.seq_num + 1, RST | ACK))
                return
            inject(h_fwd, ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], c.sseq, c.cseq, SYN | ACK))
            c.sseq = (c.sseq + 1) & 0xFFFFFFFF
            log("OPEN %s:%d -> %s:%d" % (ip.src_addr, tcp.src_port, ip.dst_addr, tcp.dst_port))
            threading.Thread(target=reader, args=(c,), daemon=True).start()
            return
        c = conns.get(key)
        if not c:
            return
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
                inject(h_fwd, ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, ACK))
            else:
                with c.lock:
                    ack = c.cseq
                    seq = c.sseq
                inject(h_fwd, ip_tcp(c.server[0], c.client[0], c.server[1], c.client[1], seq, ack, ACK))
        if flags & FIN:
            c.closed = True
            try:
                c.sock.close()
            except Exception:
                pass
            conns.pop(key, None)
            log("CLOSE %s:%d" % (ip.src_addr, tcp.src_port))

    def loop_local():
        while True:
            try:
                pkt = h_loc.recv()
            except Exception:
                return
            try:
                handle_dns(pkt)
            except Exception as e:
                log("LOC_ERR %r" % (e,))

    def loop_fwd():
        while True:
            try:
                pkt = h_fwd.recv()
            except Exception:
                return
            try:
                if pkt.tcp is not None:
                    handle_tcp(pkt)
                else:
                    log("FWD_UDP %s:%d -> %s:%d (%d)" % (pkt.ipv4.src_addr, pkt.udp.src_port, pkt.ipv4.dst_addr, pkt.udp.dst_port, len(bytes(pkt.payload))))
            except Exception as e:
                log("FWD_ERR %r" % (e,))

    threading.Thread(target=loop_local, daemon=True).start()
    threading.Thread(target=loop_fwd, daemon=True).start()
    log("GW2_READY local+forward handles")
    end = time.time() + args.duration
    while time.time() < end:
        time.sleep(1)
    log("GW2_EXIT")
    try:
        h_fwd.close()
        h_loc.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()
