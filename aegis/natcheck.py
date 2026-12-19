"""NAT 行为测试（从 PC 侧经当前出口节点做 STUN 探测）。

原理：通过 mihomo 的 socks5 UDP 入口，用一个本地 UDP socket 向多个**不同
IP/端口**的 STUN 服务器发 Binding 请求，比较出口侧映射地址：
  - 全部返回同一个 ip:port  → 端点无关映射（全锥/锥形）→ 预计主机 NAT A/B；
  - 返回多个不同 ip:port    → 对称 NAT → 预计主机 NAT F；
  - 全部无响应             → 该出口 UDP 不通/不支持 → 预计 NAT F 或联机不可用；
  - 只有 1 个响应          → 响应不足，无法判断。

注意：这是从 PC 侧经同一出口节点测得的近似结果（用于给主机选节点），
不等于 Switch 自己连接测试给出的官方 NAT 评级；主机实际评级以主机测试为准。
"""
import os
import socket
import struct
import time

MAGIC = 0x2112A442
NOTE = "从 PC 侧经当前出口节点测得的近似结果；主机实际 NAT 评级以 Switch 连接测试为准。"

# 实测经 Hysteria2 节点可通的 STUN 服务器（不同 IP / 端口）
STUN_SERVERS = [
    ("stun.l.google.com", 19302),
    ("stun.cloudflare.com", 3478),
    ("stun.nextcloud.com", 443),
    ("stun.hot-chilli.net", 3478),
    ("stun1.l.google.com", 19302),
]


# ---------------- STUN 报文 ----------------

def build_request(txid=None):
    txid = txid or os.urandom(12)
    if len(txid) != 12:
        raise ValueError("txid 必须是 12 字节")
    return struct.pack("!HHI", 0x0001, 0, MAGIC) + txid


def parse_response(data):
    """解析 STUN Binding Success Response，返回 (mapped_ip, mapped_port) 或 None。"""
    if not data or len(data) < 20:
        return None
    typ, length, magic = struct.unpack("!HHI", data[:8])
    if typ != 0x0101 or magic != MAGIC:
        return None
    end = min(len(data), 20 + length)
    i = 20
    fallback = None
    while i + 4 <= end:
        at, al = struct.unpack("!HH", data[i:i + 4])
        v = data[i + 4:i + 4 + al]
        if i + 4 + al > end:
            break
        if at == 0x0020 and len(v) >= 8:  # XOR-MAPPED-ADDRESS
            fam = v[1]
            if fam == 0x01:
                port = struct.unpack("!H", v[2:4])[0] ^ (MAGIC >> 16)
                raw = bytes(a ^ b for a, b in zip(v[4:8], struct.pack("!I", MAGIC)))
                return socket.inet_ntoa(raw), port
        elif at == 0x0001 and len(v) >= 8 and fallback is None:  # MAPPED-ADDRESS
            fam = v[1]
            if fam == 0x01:
                fallback = (socket.inet_ntoa(v[4:8]), struct.unpack("!H", v[2:4])[0])
        i += 4 + ((al + 3) // 4) * 4
    return fallback


# ---------------- SOCKS5 UDP ----------------

def _recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise OSError("socks5: short read (%d/%d)" % (len(buf), n))
        buf += chunk
    return buf


def socks_udp_associate(proxy, timeout=6.0):
    """UDP ASSOCIATE，返回 ((relay_ip, relay_port), control_socket)。"""
    ctrl = socket.create_connection(proxy, timeout=timeout)
    try:
        ctrl.settimeout(timeout)
        ctrl.sendall(b"\x05\x01\x00")
        if _recv_exact(ctrl, 2) != b"\x05\x00":
            raise OSError("socks5 udp: method negotiation failed")
        ctrl.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
        head = _recv_exact(ctrl, 4)
        if head[1] != 0:
            raise OSError("socks5 udp: associate rejected %r" % (head,))
        atyp = head[3]
        if atyp == 1:
            ip = socket.inet_ntoa(_recv_exact(ctrl, 4))
        elif atyp == 4:
            ip = socket.inet_ntop(socket.AF_INET6, _recv_exact(ctrl, 16))
        else:
            n = _recv_exact(ctrl, 1)[0]
            ip = _recv_exact(ctrl, n).decode("utf-8", "ignore")
        port = struct.unpack("!H", _recv_exact(ctrl, 2))[0]
        ctrl.settimeout(None)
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
    if len(dgram) < 10 or dgram[2] != 0:
        return None
    atyp = dgram[3]
    if atyp == 1:
        return socket.inet_ntoa(dgram[4:8]), struct.unpack("!H", dgram[8:10])[0], dgram[10:]
    if atyp == 4:
        return None  # 测试只用 IPv4 出口
    if atyp == 3:
        n = dgram[4]
        ip = dgram[5:5 + n].decode("utf-8", "ignore")
        port = struct.unpack("!H", dgram[5 + n:7 + n])[0]
        return ip, port, dgram[7 + n:]
    return None


# ---------------- 分类 ----------------

def classify(responses, servers_tried):
    """根据各 STUN 服务器的映射地址给出结论（纯函数，便于单测）。"""
    n = len(responses or [])
    unique = []
    for r in responses or []:
        key = (r.get("mapped_ip"), r.get("mapped_port"))
        if key not in unique:
            unique.append(key)
    uq = [{"ip": ip, "port": port} for ip, port in unique]
    if n == 0:
        return {
            "verdict": "udp_blocked",
            "label": "UDP 不通 / 无 STUN 响应",
            "detail": "向 %d 个 STUN 服务器发送探测均无响应；该出口很可能不支持 UDP 转发（预计主机 NAT F 或联机不可用）。" % max(1, servers_tried),
            "unique": uq,
        }
    if n == 1:
        return {
            "verdict": "inconclusive",
            "label": "响应不足，无法判断",
            "detail": "只有 1 个 STUN 服务器有响应（%s:%s）；至少需要 2 个不同服务器才能判断是否对称。建议重试或换节点。" % (unique[0][0], unique[0][1]),
            "unique": uq,
        }
    if len(unique) == 1:
        ip, port = unique[0]
        return {
            "verdict": "cone",
            "label": "全锥 / 端点无关映射",
            "detail": "%d 个 STUN 服务器（不同 IP/端口）返回同一个出口映射 %s:%s → 预计主机 NAT A/B，适合联机。" % (n, ip, port),
            "unique": uq,
        }
    parts = "、".join("%s:%s" % (ip, port) for ip, port in unique)
    return {
        "verdict": "symmetric",
        "label": "对称 NAT（映射随目标变化）",
        "detail": "%d 个 STUN 服务器返回 %d 种不同映射（%s）→ 预计主机 NAT F，联机受限。" % (n, len(unique), parts),
        "unique": uq,
    }


def _resolve_targets(servers):
    targets = []
    seen = set()
    errors = []
    for host, port in servers:
        try:
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)
        except Exception as e:
            errors.append("%s: %s" % (host, e))
            continue
        for info in infos:
            ip = info[4][0]
            key = (ip, port)
            if key in seen:
                continue
            seen.add(key)
            targets.append({"server": "%s:%d" % (host, port), "ip": ip, "port": port})
            break
    return targets, errors


def run(proxy="127.0.0.1:17890", servers=None, timeout=4.0):
    """经 socks5 UDP 做一次 NAT 行为测试。返回结果字典（含 verdict/label/detail）。"""
    t0 = time.time()
    servers = list(servers or STUN_SERVERS)
    host, _, port = str(proxy).rpartition(":")
    if not host or not port:
        raise RuntimeError("socks 入口格式不对：%r" % (proxy,))
    targets, resolve_errors = _resolve_targets(servers)
    if not targets:
        raise RuntimeError("STUN 服务器域名全部解析失败：%s" % ("；".join(resolve_errors) or "本机 DNS 异常"))
    relay, ctrl = socks_udp_associate((host, int(port)), timeout=6.0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    responses = []
    try:
        sock.bind(("0.0.0.0", 0))
        sock.settimeout(0.25)
        tx = {}
        for t in targets:
            txid = os.urandom(12)
            tx[txid] = t
            try:
                sock.sendto(socks_udp_encode(t["ip"], t["port"], build_request(txid)), relay)
            except Exception:
                pass
        deadline = time.time() + float(timeout)
        while time.time() < deadline and len(responses) < len(targets):
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except Exception:
                break
            dec = socks_udp_decode(data)
            if not dec:
                continue
            _src_ip, _src_port, payload = dec
            if len(payload) < 20:
                continue
            t = tx.get(payload[8:20])
            if not t:
                continue
            mapped = parse_response(payload)
            if not mapped:
                continue
            responses.append({
                "server": t["server"],
                "server_ip": t["ip"],
                "server_port": t["port"],
                "mapped_ip": mapped[0],
                "mapped_port": mapped[1],
            })
    finally:
        try:
            sock.close()
        except Exception:
            pass
        try:
            ctrl.close()
        except Exception:
            pass
    res = classify(responses, len(targets))
    res.update({
        "ok": True,
        "responses": responses,
        "servers": [{"server": t["server"], "ip": t["ip"], "port": t["port"]} for t in targets],
        "servers_tried": len(targets),
        "servers_ok": len(responses),
        "elapsed_ms": int((time.time() - t0) * 1000),
        "proxy": proxy,
        "note": NOTE,
    })
    return res
