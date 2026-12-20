#!/usr/bin/env python3
"""Gateway relay v5: Npcap L2 relay -- TCP (with retransmission) + generic UDP.

Console side: DHCP option 3/6 point at this PC, so every frame the console sends
is addressed to this PC's MAC. Npcap captures those frames at L2 and we relay
them in user space; replies are injected back with Ether(src=PC MAC, dst=console
MAC). No IP forwarding, no route/DNS/firewall changes, no admin.

v5 vs v4:
  * TCP send buffer + retransmission (RTO timer, fast retransmit on 3 duplicate
    ACKs). A single dropped frame used to kill the whole connection.
  * persistent L2 send socket (scapy's sendp() opened/closed a pcap handle per
    frame -- that was the throughput ceiling).
  * per-packet logging moved behind --verbose; state changes only by default.
  * RST for flows we have no state for (relay restart -> console fails fast).

UDP design note: ONE unconnected socket per console (ip, port). Every remote
destination the console talks to on that port leaves through the SAME local port,
so NAT-type probes see endpoint-independent mapping (cone NAT, type B) instead of
symmetric NAT (type F). An unconnected socket also accepts replies from any
address, so cone-type probing works too.
"""
import argparse
import os
import queue
import random
import select
import socket
import struct
import sys
import threading
import time

from scapy.all import Ether, IP, TCP, UDP, Raw, fragment, sendp
from scapy.config import conf

# 同目录的 fastwire：纯字节解析/构帧（stdlib），替代热路径上的 scapy Packet 对象。
# 部署/测试加载方式不同（脚本目录 vs importlib），把本文件目录挂上 sys.path 最稳。
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import fastwire as fw

FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10

MSS = 1460
UDP_IDLE = 90.0
MAX_IP_PAYLOAD = 1472
BASE_RTO = 1.0   # initial RTO; refined from measured RTT (Karn: only on clean segments)
MAX_RTO = 3.0
MIN_RTO = 1.00   # RFC 6298 建议下限 1s；WiFi + 主机省电的延迟 ACK 可到几百 ms，0.3s 会假超时
REXMIT_TICK = 0.05
MIN_WND = 16384
MAX_WND = 512 * 1024
MAX_CWND = 512 * 1024
INIT_CWND = 8 * 1460
# 慢启动闸门：128*1460(186KB) 在 ~40ms RTT 时只够 ~37Mbps，随后 Reno 每 RTT 才 +1 MSS
# （60 档要爬好几秒）。给到 ~300KB（≈60Mbps×40ms 的 BDP）再转拥塞避免。
INIT_SSTHRESH = 300 * 1024
# 本端向主机通告的接收窗口（主机上传方向）。旧值沿用 scapy 默认 8192：
# 在 WiFi 上 RTT ~10ms 时 8KB/10ms ≈ 6 Mbps，正是上传只有 4.5 Mbps 的元凶之一。
# 不协商 WScale 时窗口字段上限 65535，这里直接拉满。
ADV_WINDOW = 65535

class Pacer:
    """Token bucket: injected frames must not be blasted into the console's
    WiFi link faster than it can absorb them. Dropping 27% of frames and
    retransmitting is much worse than pacing to a sustainable rate."""

    def __init__(self, mbps):
        self.mbps = max(0.0, float(mbps))
        self.rate = self.mbps * 1000000.0 / 8.0
        # burst must stay tiny: the console's WiFi is in power-save, so a big
        # burst (a 256 KB token bucket) overflows the AP buffer and frames are
        # dropped silently -> retransmits -> cwnd halves -> 15 Mbps becomes 8.
        self.tokens = 8192.0
        self.burst = 16384.0
        self.last = time.time()
        self.lock = threading.Lock()

    def wait(self, nbytes):
        if self.rate <= 0:
            return
        n = float(nbytes)
        while True:
            with self.lock:
                now = time.time()
                self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= n:
                    self.tokens -= n
                    return
                delay = (n - self.tokens) / self.rate
            time.sleep(min(max(delay, 0.0002), 0.02))

def recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise OSError("socks5: short read (%d/%d)" % (len(buf), n))
        buf += chunk
    return buf


def socks5_connect(proxy, dst_ip, dst_port, timeout=6.0):
    """TCP through a SOCKS5 proxy (no auth, IPv4 destination).

    recv_exact matters: a short recv() here would leave leftover handshake
    bytes in the socket and corrupt the relayed byte stream (TLS dies at once).
    """
    s = socket.create_connection(proxy, timeout=timeout)
    try:
        s.settimeout(timeout)
        s.sendall(b"\x05\x01\x00")
        if recv_exact(s, 2) != b"\x05\x00":
            raise OSError("socks5: method negotiation failed")
        s.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(dst_ip) + struct.pack("!H", dst_port))
        head = recv_exact(s, 4)
        if head[1] != 0:
            raise OSError("socks5: connect rejected %r" % (head,))
        atyp = head[3]
        if atyp == 1:
            recv_exact(s, 6)
        elif atyp == 4:
            recv_exact(s, 18)
        elif atyp == 3:
            n = recv_exact(s, 1)[0]
            recv_exact(s, n + 2)
        s.settimeout(None)
        return s
    except Exception:
        try:
            s.close()
        except Exception:
            pass
        raise


def dns_qname(q):
    """取 DNS 查询的 (qname, qtype, qclass)；只处理单问题、无压缩名的普通查询，失败返回 None。"""
    try:
        if len(q) < 12:
            return None
        qd = struct.unpack("!H", q[4:6])[0]
        if qd != 1:
            return None
        i = 12
        labels = []
        while True:
            n = q[i]
            if n == 0:
                i += 1
                break
            if n & 0xC0 or n > 63 or i + 1 + n > len(q):
                return None
            labels.append(q[i + 1:i + 1 + n].decode("ascii", "ignore"))
            i += 1 + n
            if len(labels) > 20:
                return None
        qtype, qclass = struct.unpack("!HH", q[i:i + 4])
        return (".".join(labels).lower(), qtype, qclass)
    except Exception:
        return None


def dns_min_ttl(resp, default=30):
    """回答/授权区里的最小 TTL（夹在 5–300 秒），用于缓存。"""
    try:
        qd = struct.unpack("!H", resp[4:6])[0]
        i = 12
        for _ in range(qd):
            while resp[i]:
                i += 1 + resp[i]
            i += 5
        an = struct.unpack("!H", resp[6:8])[0]
        ns = struct.unpack("!H", resp[8:10])[0]
        ttls = []
        for _ in range(an + ns):
            if resp[i] & 0xC0 == 0xC0:
                i += 2
            else:
                while resp[i]:
                    i += 1 + resp[i]
                i += 1
            typ, cls, ttl, rdlen = struct.unpack("!HHIH", resp[i:i + 10])
            i += 10
            ttls.append(ttl)
            i += rdlen
        if ttls:
            return max(5, min(int(min(ttls)), 300))
    except Exception:
        pass
    return default


def dns_nodata_response(q):
    """构造 NODATA 响应（保留问题区、无回答）：用于 AAAA——链路只代理 IPv4，强制主机走 A。"""
    try:
        if len(q) < 12:
            return None
        i = 12
        while q[i]:
            i += 1 + q[i]
        i += 5  # 0 + qtype + qclass
        hdr = q[0:2] + struct.pack("!HHHHH", 0x8180, 1, 0, 0, 0)
        return hdr + q[12:i]
    except Exception:
        return None


def dns_query_clean(socks_addr, server, query, timeout=4.0):
    """经 SOCKS5（mihomo → 节点）用 TCP DNS 查询，返回原始响应；失败返回 None。

    为什么不用直连 UDP 上游：国内 DNS（223.5.5.5 / 路由器）对 YouTube、X、Google、
    Facebook 等域名返回污染 IP（2026-12-19 实测：www.youtube.com→185.45.5.35、
    x.com→128.242.240.157），中继按真实 IP 建连后 TLS 必挂；走节点 TCP DNS 才拿到真实 IP。
    """
    s = None
    try:
        s = socks5_connect(socks_addr, server, 53, timeout=timeout)
        s.settimeout(timeout)
        s.sendall(struct.pack("!H", len(query)) + query)
        ln = struct.unpack("!H", recv_exact(s, 2))[0]
        if ln <= 0 or ln > 4096:
            return None
        return recv_exact(s, ln)
    except Exception:
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def socks_udp_associate(proxy, timeout=6.0):
    """UDP ASSOCIATE. Returns (relay_addr, control_socket); keep control open."""
    ctrl = socket.create_connection(proxy, timeout=timeout)
    try:
        ctrl.settimeout(timeout)
        ctrl.sendall(b"\x05\x01\x00")
        if ctrl.recv(2) != b"\x05\x00":
            raise OSError("socks5 udp: method negotiation failed")
        ctrl.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
        head = ctrl.recv(4)
        if len(head) < 4 or head[1] != 0:
            raise OSError("socks5 udp: associate rejected %r" % (head,))
        atyp = head[3]
        if atyp == 1:
            ip = socket.inet_ntoa(ctrl.recv(4))
        elif atyp == 4:
            import ipaddress
            ip = str(ipaddress.IPv6Address(ctrl.recv(16)))
        else:
            n = ctrl.recv(1)[0]
            ip = ctrl.recv(n).decode()
        port = struct.unpack("!H", ctrl.recv(2))[0]
        return (ip, port), ctrl
    except Exception:
        try:
            ctrl.close()
        except Exception:
            pass
        raise


def socks_udp_encode(dst_ip, dst_port, payload):
    return b"\x00\x00\x00\x01" + socket.inet_aton(dst_ip) + struct.pack("!H", dst_port) + payload


def socks_udp_decode(dgram):
    """Return (src_ip, src_port, payload) or None."""
    if len(dgram) < 10 or dgram[2] != 0:
        return None
    atyp = dgram[3]
    if atyp == 1:
        ip = socket.inet_ntoa(dgram[4:8])
        port = struct.unpack("!H", dgram[8:10])[0]
        return ip, port, dgram[10:]
    if atyp == 4:
        import ipaddress
        ip = str(ipaddress.IPv6Address(dgram[4:20]))
        port = struct.unpack("!H", dgram[20:22])[0]
        return ip, port, dgram[22:]
    if atyp == 3:
        n = dgram[4]
        ip = dgram[5:5 + n].decode()
        port = struct.unpack("!H", dgram[5 + n:7 + n])[0]
        return ip, port, dgram[7 + n:]
    return None


def seq_le(a, b):
    """a <= b in 32-bit sequence space."""
    return a == b or ((b - a) & 0xFFFFFFFF) < 0x80000000


class Sender:
    def __init__(self, iface, log):
        self.iface = iface
        self.sock = None
        self.tx_ok = 0
        self.tx_fail = 0
        try:
            self.sock = conf.L2socket(iface=iface)
            log("SEND_MODE persistent")
        except Exception as e:
            log("SEND_MODE fallback sendp (%r)" % (e,))

    def send(self, frame):
        """frame 是完整的以太网帧 bytes（fastwire 直接构好的）。"""
        try:
            if self.sock is not None:
                self.sock.send(frame)          # L2pcapSocket.send -> raw(bytes) -> pcap_sendpacket
            else:
                sendp(Ether(frame), iface=self.iface, verbose=False)
            self.tx_ok += 1
            return True
        except Exception:
            self.tx_fail += 1
            return False


class Conn:
    def __init__(self, client_ip, client_port, server_ip, server_port, isn, cisn, wnd, wshift):
        self.client = (client_ip, client_port)
        self.server = (server_ip, server_port)
        self.sseq = isn
        self.cseq = cisn + 1
        self.sock = None
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.closed = False
        self.unacked = []          # [seq, payload, last_sent, attempts]
        self.inflight = 0
        self.wnd = max(int(wnd or 0), MIN_WND)
        self.wshift = wshift
        self.rto = BASE_RTO
        self.srtt = None
        self.dupacks = 0
        self.last_ack = None
        self.bytes_up = 0
        self.bytes_down = 0
        self.retransmits = 0
        self.to_up = queue.Queue(maxsize=256)
        self.key = None
        self.last_full_log = 0.0
        # congestion window: without it we dump up to 512 KB into the console's
        # WiFi link at once and lose a third of it (measured: 1344 retransmits on
        # a 4 MB transfer). Standard slow start / congestion avoidance instead.
        self.cwnd = float(INIT_CWND)
        self.ssthresh = float(INIT_SSTHRESH)


class UdpFlow:
    def __init__(self, client):
        self.client = client
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.setblocking(False)
        self.alias = {}
        self.last = time.time()
        self.closed = False
        self.mode = "direct"
        self.socks_relay = None
        self.socks_ctrl = None


def is_dhcp_port(sport, dport):
    """UDP 67/68 是 DHCP：由抢答器处理，中继不要把它当普通 UDP 代理（会建 0.0.0.0 的垃圾流）。"""
    try:
        return int(sport) in (67, 68) or int(dport) in (67, 68)
    except Exception:
        return False


def learn_host_mapping(ip_to_mac, host_macs, src_ip, src_mac):
    """学习「实际源 IP → 源 MAC」，返回是否新增/更新。

    主机可能还拿着路由器旧 IP（如手机 .102，而分配给它是 .200）或正在租约切换；
    回包必须发给真正发包的那台主机。只按「分配的固定 IP」查表会在查不到时退回
    第一台主机的 MAC，把发给手机的包错发给 Switch；这里用真实流量兜底。
    """
    try:
        src_ip = str(src_ip or "").strip()
        src_mac = str(src_mac or "").strip().lower()
        # DHCP 请求的源 IP 是 0.0.0.0；中继只学主机的真实单播源 IP，别把 0.0.0.0 写进映射
        if not src_ip or src_ip in ("0.0.0.0", "255.255.255.255") or src_ip.startswith("224.") or src_ip.startswith("239."):
            return False
        if not src_mac or src_mac not in host_macs:
            return False
        if ip_to_mac.get(src_ip) == src_mac:
            return False
        ip_to_mac[src_ip] = src_mac
        return True
    except Exception:
        return False


def parse_hosts(spec, sw_mac="", sw_ip=""):
    """解析 --hosts "MAC=IP,MAC=IP" 或旧单主机参数 → [(mac, ip)]。"""
    out = []
    for part in (spec or "").replace(";", ",").split(","):
        if "=" in part:
            m, ip = part.split("=", 1)
            m = m.strip().replace("-", ":").lower()
            ip = ip.strip()
            if m and ip:
                out.append((m, ip))
    if not out and sw_mac:
        out = [(sw_mac.replace("-", ":").lower(), sw_ip)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="以太网")
    ap.add_argument("--pc-mac", required=True)
    ap.add_argument("--pc-ip", required=True)
    ap.add_argument("--switch-mac", required=True)
    ap.add_argument("--switch-ip", required=True)
    ap.add_argument("--hosts", default="", help="多主机 MAC=IP,...（单主机可不传）")
    ap.add_argument("--dns-upstream", default="192.168.0.1")
    ap.add_argument("--dns-clean", default="1.1.1.1", help="经 SOCKS/节点做 TCP DNS 的干净解析器（空 = 不用，退回直连 UDP）")
    ap.add_argument("--duration", type=int, default=3600)
    ap.add_argument("--log", required=True)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--inject-mbps", type=float, default=24.0, help="0 disables pacing")
    ap.add_argument("--socks", default="", help="SOCKS5 upstream e.g. 127.0.0.1:17890 (empty = direct)")
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8")
    logq = queue.Queue()

    def log_writer():
        pending = []
        last_flush = 0.0
        while True:
            try:
                pending.append(logq.get(timeout=0.2))
            except queue.Empty:
                pass
            now = time.time()
            if pending and now - last_flush >= 0.2:
                try:
                    logf.write("".join(pending))
                    logf.flush()
                except Exception:
                    pass
                pending = []
                last_flush = now

    def log(s):
        # queue only. a flush() inside the capture thread once froze the relay.
        logq.put("[%s] %s\n" % (time.strftime("%H:%M:%S"), s))

    vlog = log if args.verbose else (lambda s: None)

    threading.Thread(target=log_writer, daemon=True).start()
    pc_mac = args.pc_mac.replace("-", ":").lower()
    hosts = parse_hosts(args.hosts, args.switch_mac, args.switch_ip)
    sw_mac = hosts[0][0] if hosts else args.switch_mac.replace("-", ":").lower()
    host_macs = [m for m, _ in hosts]
    ip_to_mac = {ip: m for m, ip in hosts}
    if len(host_macs) > 1:
        flt = "(" + " or ".join("ether src %s" % m for m in host_macs) + ") and (tcp or udp)"
    else:
        flt = "ether src %s and (tcp or udp)" % sw_mac
    log("GW5_START iface=%s pc=%s/%s hosts=%s verbose=%s" % (
        args.iface, args.pc_ip, pc_mac, ", ".join("%s/%s" % (m, ip) for m, ip in hosts), args.verbose))

    socks_addr = None
    if args.socks:
        h, _, p = args.socks.rpartition(":")
        socks_addr = (h or "127.0.0.1", int(p))
        log("UPSTREAM socks5 %s:%d" % socks_addr)
    else:
        log("UPSTREAM direct")

    sender = Sender(args.iface, log)
    pacer = Pacer(args.inject_mbps)
    log("PACING inject_mbps=%.1f mss=%d" % (args.inject_mbps, MSS))
    conns = {}
    flows = {}
    flows_lock = threading.Lock()

    def dst_mac_for(ip):
        """按目标主机 IP 选目的 MAC（多主机）；查不到时退回第一台主机的 MAC。"""
        return ip_to_mac.get(str(ip), sw_mac)

    # 热路径统一走 fastwire 的 bytes 构帧：scapy 的 Packet 构一帧约 0.42ms，
    # 在 1400 包/秒时单核就满了（16 Mbps 时 relay CPU 96%）。
    pc_mac_b = fw.mac_to_bytes(pc_mac)
    sw_mac_b = fw.mac_to_bytes(sw_mac)
    mac_b = {ip: fw.mac_to_bytes(m) for m, ip in hosts}

    def dst_mac_b(ip):
        return mac_b.get(str(ip), sw_mac_b)

    def send_tcp(src_ip, sport, dst_ip, dport, seq, ack, flags, payload=b"", window=ADV_WINDOW, note=""):
        frame = fw.build_tcp_frame(dst_mac_b(dst_ip), pc_mac_b, src_ip, dst_ip,
                                   sport, dport, seq, ack, flags, window, payload)
        if sender.send(frame):
            vlog(note)

    def send_udp(src_ip, sport, dst_ip, dport, data, note):
        try:
            if 28 + len(data) <= 1500:
                frame = fw.build_udp_frame(dst_mac_b(dst_ip), pc_mac_b, src_ip, dst_ip,
                                          sport, dport, data)
                if sender.send(frame):
                    vlog(note)
                return
            # 少见的大 UDP（>1472B）才走 scapy 的 IP 分片
            pkt = IP(src=src_ip, dst=dst_ip) / UDP(sport=sport, dport=dport) / Raw(load=data)
            for f in fragment(pkt):
                sender.send(bytes(Ether(src=pc_mac, dst=dst_mac_for(dst_ip)) / f))
            vlog(note)
        except Exception as e:
            log("SENDUDP_ERR %r" % (e,))

    # ---------------- TCP ----------------

    def close_conn(c, key, why):
        if c.closed:
            return
        c.closed = True
        with c.lock:
            c.cond.notify_all()
        try:
            c.to_up.put_nowait(None)
        except Exception:
            pass
        try:
            c.sock.close()
        except Exception:
            pass
        conns.pop(key, None)
        log("CLOSE %s:%d %s up=%d down=%d rexmit=%d" % (c.client[0], c.client[1], why, c.bytes_up, c.bytes_down, c.retransmits))

    def writer(c):
        """Upstream writes happen here, never in the capture thread: a blocking
        sendall() in the sniffer froze every connection in the relay (the upload
        test stalled at 37 KB with error 2160-8006)."""
        while True:
            item = c.to_up.get()
            if item is None:
                return
            t0 = time.time()
            try:
                c.sock.sendall(item)
            except Exception as e:
                log("UP_SEND_ERR %s:%d %r" % (c.client[0], c.client[1], e))
                close_conn(c, c.key, "up-send-err")
                return
            dt = time.time() - t0
            if dt > 0.2:
                log("SLOW_SENDALL %s:%d %.2fs %d bytes" % (c.client[0], c.client[1], dt, len(item)))
            c.bytes_up += len(item)

    def reader(c, key):
        try:
            while not c.closed:
                data = c.sock.recv(65536)
                if not data:
                    # keep the connection alive until every byte we injected is
                    # acked, otherwise a single lost segment is never retransmitted
                    deadline = time.time() + 10.0
                    with c.lock:
                        while c.inflight > 0 and not c.closed and time.time() < deadline:
                            c.cond.wait(0.2)
                        seq = c.sseq
                        c.sseq = (c.sseq + 1) & 0xFFFFFFFF
                        ack = c.cseq
                    send_tcp(c.server[0], c.server[1], c.client[0], c.client[1],
                             seq, ack, FIN | ACK, note="INJECT_FIN seq=%d" % seq)
                    vlog("UPSTREAM_CLOSE %s:%d" % (c.server[0], c.server[1]))
                    break
                vlog("UPSTREAM_DATA %d bytes from %s:%d" % (len(data), c.server[0], c.server[1]))
                off = 0
                while off < len(data) and not c.closed:
                    with c.lock:
                        limit = min(c.wnd, c.cwnd)
                        blocked_at = time.time() if c.inflight >= limit else 0.0
                        while not c.closed and c.inflight >= min(c.wnd, c.cwnd):
                            c.cond.wait(0.05)
                        if blocked_at and time.time() - blocked_at > 1.0:
                            log("WND_STALL %s:%d inflight=%d wnd=%d cwnd=%d blocked=%.1fs" % (
                                c.client[0], c.client[1], c.inflight, c.wnd, int(c.cwnd), time.time() - blocked_at))
                        if c.closed:
                            return
                        chunk = data[off:off + MSS]
                        off += len(chunk)
                        seq = c.sseq
                        c.sseq = (c.sseq + len(chunk)) & 0xFFFFFFFF
                        c.unacked.append([seq, chunk, time.time(), 1])
                        c.inflight += len(chunk)
                        ack = c.cseq
                    c.bytes_down += len(chunk)
                    stat["down"] += len(chunk)
                    pacer.wait(len(chunk))
                    send_tcp(c.server[0], c.server[1], c.client[0], c.client[1],
                             seq, ack, PSH | ACK, payload=chunk,
                             note="INJECT %d bytes seq=%d ack=%d" % (len(chunk), seq, ack))
        except Exception as e:
            vlog("READER_ERR %r" % (e,))
        finally:
            if not c.closed:
                close_conn(c, key, "upstream-done")

    def on_ack(c, ackno, window=0):
        """Drop acked segments, track the live advertised window, fast retransmit."""
        fast = None
        with c.lock:
            if window:
                adv = int(window) << c.wshift
                if adv >= MIN_WND:
                    c.wnd = min(adv, MAX_WND)
            if c.unacked:
                keep = []
                now = time.time()
                samples = []
                acked = 0
                for seg in c.unacked:
                    end = (seg[0] + len(seg[1])) & 0xFFFFFFFF
                    if seq_le(end, ackno):
                        c.inflight -= len(seg[1])
                        acked += len(seg[1])
                        if seg[3] == 1:   # Karn: never time a retransmitted segment
                            samples.append(now - seg[2])
                    else:
                        keep.append(seg)
                if len(keep) != len(c.unacked):
                    c.dupacks = 0
                c.unacked = keep
                if acked:
                    if c.cwnd < c.ssthresh:
                        c.cwnd = min(MAX_CWND, c.cwnd + acked)          # slow start
                    else:
                        c.cwnd = min(MAX_CWND, c.cwnd + max(1.0, MSS * acked / c.cwnd))  # avoidance
                for s in samples:
                    c.srtt = s if c.srtt is None else (0.875 * c.srtt + 0.125 * s)
                if c.srtt is not None:
                    c.rto = min(MAX_RTO, max(MIN_RTO, 4.0 * c.srtt))
            if c.last_ack is not None and ackno == c.last_ack and c.unacked:
                c.dupacks += 1
                if c.dupacks >= 3:
                    c.dupacks = 0
                    c.ssthresh = max(c.cwnd * 0.5, 2.0 * MSS)
                    c.cwnd = c.ssthresh
                    first = c.unacked[0]
                    first[2] = time.time()
                    first[3] += 1
                    c.retransmits += 1
                    stat["rex"] += 1
                    stat["fast"] += 1
                    fast = (first[0], first[1], c.cseq)
            else:
                c.dupacks = 0
            c.last_ack = ackno
            c.cond.notify_all()
        if fast:
            seq, chunk, ack = fast
            vlog("FAST_REXMIT %d bytes seq=%d" % (len(chunk), seq))
            send_tcp(c.server[0], c.server[1], c.client[0], c.client[1],
                     seq, ack, PSH | ACK, payload=chunk)

    def handle_tcp(f):
        """f = fastwire.parse_frame() 的 dict（纯字节解析，不再构造 scapy 对象）。"""
        src_ip, dst_ip = f["src_ip"], f["dst_ip"]
        sport, dport = f["sport"], f["dport"]
        flags = f["flags"]; tseq = f["seq"]; tack = f["ack"]
        twindow = f["window"]; payload = f["payload"]; plen = len(payload)
        key = (src_ip, sport, dst_ip, dport)
        c = conns.get(key)
        vlog("TCP f=%02x len=%d seq=%d ack=%d cseq=%d sseq=%d sport=%d dport=%d" % (
            flags, plen, tseq, tack, (c.cseq if c else -1), (c.sseq if c else -1), sport, dport))

        if flags & SYN and not flags & ACK:
            isn = random.randint(1, 0x7FFFFFFF)
            # honour the console's advertised window, including its WScale option:
            # using the unscaled 16-bit field would cap in-flight data at ~64 KB,
            # which at ~35 ms RTT is only ~15 Mbps -- i.e. the old throughput ceiling.
            shift = f.get("wscale")
            if shift is None:
                shift = 0
            wnd = int(twindow or 0) << shift
            if wnd <= 0:
                wnd = 65535
            wnd = max(MIN_WND, min(wnd, MAX_WND))
            conn = Conn(src_ip, sport, dst_ip, dport, isn, tseq, wnd, shift)
            conn.key = key
            conns[key] = conn
            try:
                if socks_addr:
                    conn.sock = socks5_connect(socks_addr, dst_ip, dport)
                else:
                    conn.sock = socket.create_connection((dst_ip, dport), timeout=6)
                conn.sock.settimeout(None)
            except Exception as e:
                log("CONNECT_FAIL %s:%d %r" % (dst_ip, dport, e))
                send_tcp(dst_ip, dport, src_ip, sport, 0, (tseq + 1) & 0xFFFFFFFF, RST | ACK)
                conns.pop(key, None)
                return
            send_tcp(dst_ip, dport, src_ip, sport, conn.sseq, conn.cseq, SYN | ACK,
                     note="OPEN %s:%d -> %s:%d wnd=%d" % (src_ip, sport, dst_ip, dport, conn.wnd))
            conn.sseq = (conn.sseq + 1) & 0xFFFFFFFF
            threading.Thread(target=reader, args=(conn, key), daemon=True).start()
            threading.Thread(target=writer, args=(conn,), daemon=True).start()
            return

        if not c or c.closed:
            if not (flags & SYN):
                send_tcp(dst_ip, dport, src_ip, sport, tack,
                         (tseq + plen) & 0xFFFFFFFF, RST | ACK,
                         note="RST_UNKNOWN %s:%d" % (src_ip, sport))
            return

        if flags & RST:
            close_conn(c, key, "rst")
            return

        if flags & ACK:
            on_ack(c, tack, twindow)

        if payload:
            if tseq == c.cseq:
                try:
                    c.to_up.put_nowait(payload)
                except queue.Full:
                    # no ACK and no cseq advance: the console retransmits when
                    # the upstream pipe is full (real backpressure)
                    now = time.time()
                    if now - c.last_full_log > 1.0:
                        c.last_full_log = now
                        log("UP_QUEUE_FULL %s:%d" % (c.client[0], c.client[1]))
                    return
                with c.lock:
                    c.cseq = (c.cseq + plen) & 0xFFFFFFFF
                    ack = c.cseq
                    seq = c.sseq
                send_tcp(dst_ip, dport, src_ip, sport, seq, ack, ACK)
            else:
                with c.lock:
                    ack = c.cseq
                    seq = c.sseq
                send_tcp(dst_ip, dport, src_ip, sport, seq, ack, ACK)

        if flags & FIN:
            with c.lock:
                seq = c.sseq
                ack = (tseq + plen + 1) & 0xFFFFFFFF
                c.sseq = (c.sseq + 1) & 0xFFFFFFFF
            send_tcp(dst_ip, dport, src_ip, sport, seq, ack, FIN | ACK, note="OUT_FIN seq=%d" % seq)
            close_conn(c, key, "fin")

    # ---------------- retransmission timer ----------------

    def rexmit_loop():
        while True:
            time.sleep(REXMIT_TICK)
            now = time.time()
            for key, c in list(conns.items()):
                if c.closed:
                    continue
                batch = []
                with c.lock:
                    if not c.unacked:
                        continue
                    rto = c.rto
                    first_timeout = False
                    for seg in c.unacked:
                        if now - seg[2] >= rto:
                            if seg[3] == 1:
                                first_timeout = True
                            seg[2] = now
                            seg[3] += 1
                            batch.append((seg[0], seg[1]))
                    if first_timeout:
                        log("RTO_TIMEOUT %s:%d cwnd=%d ssthresh=%d inflight=%d rto=%.2f srtt=%s" % (
                            c.client[0], c.client[1], int(c.cwnd), int(c.ssthresh), c.inflight,
                            rto, ("%.3f" % c.srtt) if c.srtt is not None else "?"))
                        c.ssthresh = max(c.cwnd * 0.5, 2.0 * MSS)
                        c.cwnd = 2.0 * MSS
                    if batch:
                        c.rto = min(c.rto * 2, MAX_RTO)
                        c.retransmits += len(batch)
                        stat["rex"] += len(batch)
                        stat["rto"] += len(batch)
                        ack = c.cseq
                for seq, chunk in batch:
                    pacer.wait(len(chunk))
                    vlog("REXMIT %d bytes seq=%d rto=%.2f" % (len(chunk), seq, rto))
                    send_tcp(c.server[0], c.server[1], c.client[0], c.client[1],
                             seq, ack, PSH | ACK, payload=chunk)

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
                        vlog("UDP_IDLE %s:%d" % flow.client)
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
                if flow.mode == "socks":
                    dec = socks_udp_decode(data)
                    if dec is None:
                        continue
                    src_ip, src_port, payload = dec
                    send_udp(src_ip, src_port, flow.client[0], flow.client[1], payload,
                             "INJECT_UDP %d bytes %s:%d -> %s:%d" % (len(payload), src_ip, src_port, flow.client[0], flow.client[1]))
                    continue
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
            if flow.socks_ctrl is not None:
                try:
                    flow.socks_ctrl.close()
                except Exception:
                    pass

    dns_cache = {}
    dns_cache_lock = threading.Lock()

    def handle_dns(src_ip, dst_ip, sport, data):
        """主机 DNS 查询：先走节点侧干净 TCP DNS（结果缓存），失败再退回直连 UDP 上游。
        AAAA 直接回 NODATA，强制主机走 IPv4（中继只代理 IPv4）。"""
        key = dns_qname(data)
        if key and key[1] == 28:
            resp = dns_nodata_response(data)
            if resp:
                send_udp(dst_ip, 53, src_ip, sport, resp, "DNS_AAAA_NODATA %s" % key[0])
            return
        now = time.time()
        resp = None
        # 缓存键带原始问题区（区分大小写/EDNS），避免 0x20 大小写随机化命中旧响应时问题区不一致
        qkey = (key[0], key[1], key[2], data[12:]) if key else None
        if qkey:
            with dns_cache_lock:
                hit = dns_cache.get(qkey)
                if hit and hit[0] > now:
                    resp = hit[1]
            if resp is not None:
                resp = data[0:2] + resp[2:]
        if resp is None:
            used = ""
            if socks_addr and args.dns_clean:
                resp = dns_query_clean(socks_addr, args.dns_clean, data)
                used = args.dns_clean
                if resp is None and args.dns_clean != "8.8.8.8":
                    resp = dns_query_clean(socks_addr, "8.8.8.8", data)
                    used = "8.8.8.8"
            if resp is None:
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    s.settimeout(1.5)
                    s.sendto(data, (args.dns_upstream, 53))
                    resp, _ = s.recvfrom(4096)
                    s.close()
                    used = "direct:" + args.dns_upstream
                except Exception:
                    resp = None
            if resp is not None and qkey:
                ttl = dns_min_ttl(resp)
                with dns_cache_lock:
                    if len(dns_cache) > 512:
                        dns_cache.clear()
                    dns_cache[qkey] = (now + ttl, resp)
                log("DNS_CLEAN %s type=%d ttl=%d via=%s" % (key[0], key[1], ttl, used))
        if resp is not None:
            send_udp(dst_ip, 53, src_ip, sport, resp, "DNS_REPLY %d bytes %s -> %s" % (len(resp), dst_ip, src_ip))
        else:
            log("DNS_FAIL %s" % (key[0] if key else "?"))

    def handle_udp(f):
        src_ip, dst_ip = f["src_ip"], f["dst_ip"]
        sport, dport = f["sport"], f["dport"]
        data = f["payload"]
        if dport in (67, 68) or sport == 67:
            return
        if dport == 53:
            handle_dns(src_ip, dst_ip, sport, data)
            return
        if dst_ip == args.pc_ip:
            return
        upstream, expect = (dst_ip, dport), (dst_ip, dport)
        key = (src_ip, sport)
        with flows_lock:
            flow = flows.get(key)
            if not flow or flow.closed:
                flow = UdpFlow(key)
                if socks_addr and dport != 53:
                    try:
                        flow.socks_relay, flow.socks_ctrl = socks_udp_associate(socks_addr)
                        flow.mode = "socks"
                    except Exception as e:
                        log("SOCKS_UDP_FAIL %r" % (e,))
                flows[key] = flow
                threading.Thread(target=udp_reader, args=(flow,), daemon=True).start()
                vlog("UDP_NEW %s:%d local_port=%d mode=%s" % (src_ip, sport, flow.sock.getsockname()[1], flow.mode))
        flow.alias[upstream] = expect
        flow.last = time.time()
        try:
            if flow.mode == "socks" and dport != 53:
                flow.sock.sendto(socks_udp_encode(upstream[0], upstream[1], data), flow.socks_relay)
            else:
                flow.sock.sendto(data, upstream)
            vlog("UDP_FWD %d bytes %s:%d -> %s:%d mode=%s" % (len(data), src_ip, sport, upstream[0], upstream[1], flow.mode))
        except Exception as e:
            log("UDP_SEND_ERR %r" % (e,))

    # ---------------- dispatch ----------------

    def on_frame(raw):
        """Npcap 原始以太网帧入口（不做 scapy 解析）。"""
        try:
            stat["pkts"] += 1
            f = fw.parse_frame(raw)
            if f is None:
                return
            if f["proto"] == 17 and is_dhcp_port(f["sport"], f["dport"]):
                return  # DHCP 归抢答器；中继不代理 DHCP，也不从 0.0.0.0 学 MAC
            # 按真实源 IP 学 MAC：主机用旧 IP（手机 .102 还没切到 .200）时，回包也不会发错人
            try:
                src_mac = f["src_mac"]
                src_ip = f["src_ip"]
                if learn_host_mapping(ip_to_mac, host_macs, src_ip, src_mac):
                    mac_b[src_ip] = fw.mac_to_bytes(src_mac)
                    log("MAP %s -> %s" % (src_ip, src_mac))
            except Exception:
                pass
            if f["proto"] == 17:
                handle_udp(f)
            elif f["proto"] == 6:
                handle_tcp(f)
        except Exception as e:
            log("PKT_ERR %r" % (e,))

    stat = {"pkts": 0, "rex": 0, "fast": 0, "rto": 0, "down": 0}

    def heartbeat():
        while True:
            time.sleep(5)
            try:
                log("STAT pkts=%d tx_ok=%d tx_fail=%d conns=%d flows=%d cpu=%.1f pace=%.0f rex=%d fast=%d rto=%d" % (
                    stat["pkts"], sender.tx_ok, sender.tx_fail, len(conns), len(flows), time.process_time(),
                    pacer.mbps, stat["rex"], stat["fast"], stat["rto"]))
                for c in list(conns.values()):
                    if c.closed:
                        continue
                    log("CONN %s:%d inflight=%d wnd=%d cwnd=%d rto=%.2f srtt=%s up=%d down=%d rexmit=%d q=%d" % (
                        c.client[0], c.client[1], c.inflight, c.wnd, int(c.cwnd), c.rto,
                        ("%.3f" % c.srtt) if c.srtt is not None else "?",
                        c.bytes_up, c.bytes_down, c.retransmits, c.to_up.qsize()))
            except Exception:
                pass

    threading.Thread(target=rexmit_loop, daemon=True).start()
    threading.Thread(target=heartbeat, daemon=True).start()
    log("GW5_READY")
    listener = None
    try:
        listener = conf.L2listen(iface=args.iface, filter=flt)
    except Exception as e:
        log("LISTEN_FAIL %r" % (e,))
    if listener is not None:
        deadline = time.time() + args.duration
        try:
            while time.time() < deadline:
                try:
                    _cls, rawpkt, _ts = listener.recv_raw()
                except Exception as e:
                    log("RECV_ERR %r" % (e,))
                    break
                if rawpkt:
                    on_frame(rawpkt)
        finally:
            try:
                listener.close()
            except Exception:
                pass
    log("GW5_EXIT")

if __name__ == "__main__":
    main()
