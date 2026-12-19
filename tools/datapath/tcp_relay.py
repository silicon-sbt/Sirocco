#!/usr/bin/env python3
"""Minimal transparent TCP relay prototype (WinDivert).

Purpose: intercept TCP connections that arrive at this PC (from the console) and
relay them through a SOCKS5 proxy (or a fixed local target for testing), by
building spoofed TCP/IP packets ourselves.

SAFETY: the WinDivert filter selects ONLY the traffic we intend to touch.
Nothing else on the machine is intercepted or dropped.

Test mode (loopback, no console needed):
  python tcp_relay.py --filter "tcp and tcp.DstPort == 18080" \
      --direct 127.0.0.1:9000 --reply-direction in --duration 30
  then: python -c "s=socket.create_connection(('10.255.255.1',18080)); s.sendall(b'hi'); print(s.recv(100))"
  with a local echo server on 127.0.0.1:9000.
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
    tcp_sum = csum(pseudo + hdr + payload)
    hdr = struct.pack("!HHIIHHHH", sport, dport, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF,
                      (5 << 12) | flags, window, tcp_sum, 0)
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + tcp_len, random.randint(1, 0xFFFF), 0x4000,
                     ttl, 6, 0, socket.inet_aton(src), socket.inet_aton(dst))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    return ip + hdr + payload


def socks5_connect(proxy_host, proxy_port, dst_host, dst_port, timeout=8):
    s = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    s.sendall(b"\x05\x01\x00")
    if s.recv(2) != b"\x05\x00":
        raise OSError("socks5 greeting failed")
    host = dst_host.encode()
    req = b"\x05\x01\x00\x03" + bytes([len(host)]) + host + struct.pack("!H", dst_port)
    s.sendall(req)
    rep = s.recv(4)
    if len(rep) < 4 or rep[1] != 0:
        raise OSError("socks5 connect failed: %r" % (rep,))
    atyp = rep[3]
    if atyp == 1:
        s.recv(4)
    elif atyp == 3:
        n = s.recv(1)[0]
        s.recv(n)
    elif atyp == 4:
        s.recv(16)
    s.recv(2)
    s.settimeout(None)
    return s


class Conn:
    def __init__(self, client, server, isn, cisn):
        self.client = client          # (ip, port)
        self.server = server          # (ip, port)
        self.sseq = isn               # our seq next
        self.cseq = cisn + 1          # expected client seq
        self.sock = None
        self.lock = threading.Lock()
        self.closed = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filter", default="")
    ap.add_argument("--dst-port", type=int, default=0)
    ap.add_argument("--socks", default="", help="host:port of SOCKS5 proxy")
    ap.add_argument("--direct", default="", help="host:port fixed target (test mode)")
    ap.add_argument("--reply-direction", choices=["in", "out"], default="out")
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--ifindex", type=int, default=0)
    ap.add_argument("--log", default="")
    args = ap.parse_args()
    if not args.filter:
        args.filter = "tcp and tcp.DstPort == %d" % args.dst_port if args.dst_port else "tcp"

    logf = open(args.log, "a", encoding="utf-8") if args.log else None

    def log(s):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), s)
        print(line, flush=True)
        if logf:
            logf.write(line + "\n")
            logf.flush()

    direction = Direction.INBOUND if args.reply_direction == "in" else Direction.OUTBOUND
    conns = {}
    w = pydivert.WinDivert(args.filter)
    w.open()
    log("RELAY_START filter=%r socks=%r direct=%r reply=%s" % (args.filter, args.socks, args.direct, args.reply_direction))

    def inject(raw):
        try:
            w.send(pydivert.Packet(raw, interface=args.ifindex, direction=direction))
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

    deadline = time.time() + args.duration
    while time.time() < deadline:
        try:
            pkt = w.recv()
        except Exception as e:
            log("RECV_ERR %r" % (e,))
            break
        try:
            ip = pkt.ipv4
            tcp = pkt.tcp
            if not ip or not tcp:
                continue
            payload = bytes(pkt.payload) if pkt.payload else b""
            key = (ip.src_addr, tcp.src_port, ip.dst_addr, tcp.dst_port)
            flags = tcp.control_bits
            if flags & SYN and not flags & ACK:
                isn = random.randint(1, 0x7FFFFFFF)
                c = Conn((ip.src_addr, tcp.src_port), (ip.dst_addr, tcp.dst_port), isn, tcp.seq_num)
                conns[key] = c
                try:
                    if args.direct:
                        h, p = args.direct.rsplit(":", 1)
                        c.sock = socket.create_connection((h, int(p)), timeout=8)
                        c.sock.settimeout(None)
                    else:
                        h, p = args.socks.rsplit(":", 1)
                        c.sock = socks5_connect(h, int(p), ip.dst_addr, tcp.dst_port)
                except Exception as e:
                    log("CONNECT_FAIL dst=%s:%d %r" % (ip.dst_addr, tcp.dst_port, e))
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
    log("RELAY_EXIT conns_open=%d" % len(conns))
    try:
        w.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()

