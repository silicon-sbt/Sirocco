"""Fast Ethernet/IPv4/TCP/UDP wire helpers (stdlib only).

纯字节解析/构帧，替代 scapy 在 relay 热路径上的 Packet 对象：
scapy 解析一帧约 0.11ms、构一帧约 0.42ms，在 ~1400 包/秒时把单核打满
（实测 16 Mbps 时 relay CPU 96%）。这里用 struct 直接读写字，量级 ~10x 更快。
"""
import socket
import struct

ETH_TYPE_IPV4 = 0x0800
PROTO_TCP = 6
PROTO_UDP = 17

_FMT_IP = struct.Struct("!BBHHHBBH4s4s")
_FMT_TCP = struct.Struct("!HHIIBBHHH")
_FMT_UDP = struct.Struct("!HHHH")


def mac_to_bytes(mac):
    """'E8-A0-CD-D5-56-9B' / 'e8:a0:...' -> 6 bytes."""
    return bytes.fromhex(mac.replace("-", ":").replace(":", ""))


def mac_to_str(raw):
    return ":".join("%02x" % b for b in raw)


def checksum16(data):
    """RFC 1071 Internet checksum of bytes (len may be odd)."""
    if len(data) & 1:
        data = data + b"\x00"
    s = sum(memoryview(data).cast("H"))
    s = (s & 0xFFFF) + (s >> 16)
    s = (s & 0xFFFF) + (s >> 16)
    v = (~s) & 0xFFFF
    # 内存按本机小端读成 16 位字，结果需交换字节才是网络序的校验和字段值
    return ((v & 0xFF) << 8) | (v >> 8)


def checksum16_parts(*parts):
    """Checksum over the concatenation of parts without joining them."""
    s = 0
    tail = b""
    for p in parts:
        if tail:
            p = tail + p
            tail = b""
        if len(p) & 1:
            tail = p[-1:]
            p = p[:-1]
        s += sum(memoryview(p).cast("H"))
    if tail:
        s += tail[0]  # 末尾孤立字节按本机小端字解释就是它本身（等价于网络序尾部补零）
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    v = (~s) & 0xFFFF
    return ((v & 0xFF) << 8) | (v >> 8)


def parse_frame(raw):
    """Parse an Ethernet frame carrying IPv4 TCP/UDP.

    Returns a dict with the fields the relay needs, or None if the frame is
    not IPv4 TCP/UDP (IPv6/ARP/other are ignored exactly like the old
    IP in pkt / TCP in pkt checks).
    """
    if len(raw) < 34 or raw[12] != 0x08 or raw[13] != 0x00:
        return None
    ihl = (raw[14] & 0x0F) * 4
    if ihl < 20:
        return None
    total = (raw[16] << 8) | raw[17]
    if total < ihl:
        return None
    end = 14 + total
    if end > len(raw):
        end = len(raw)
    proto = raw[23]
    d = {
        "src_mac": mac_to_str(raw[6:12]),
        "dst_mac": mac_to_str(raw[0:6]),
        "src_ip": socket.inet_ntoa(raw[26:30]),
        "dst_ip": socket.inet_ntoa(raw[30:34]),
        "proto": proto,
    }
    l4 = 14 + ihl
    if proto == 6:  # TCP
        if end - l4 < 20:
            return None
        sport, dport, seq, ack, off_flags, flags, window = struct.unpack_from("!HHIIBBH", raw, l4)
        dataofs = (off_flags >> 4) * 4
        if dataofs < 20 or l4 + dataofs > end:
            return None
        d.update({
            "sport": sport, "dport": dport, "seq": seq, "ack": ack,
            "flags": flags, "window": window, "wscale": None,
            "payload": raw[l4 + dataofs:end],
        })
        if flags & 0x02 and not flags & 0x10:  # SYN: parse WScale option
            i = l4 + 20
            while i < l4 + dataofs:
                kind = raw[i]
                if kind == 0:
                    break
                if kind == 1:
                    i += 1
                    continue
                if i + 1 >= l4 + dataofs:
                    break
                ln = raw[i + 1]
                if ln < 2 or i + ln > l4 + dataofs:
                    break
                if kind == 3 and ln == 3:
                    d["wscale"] = raw[i + 2]
                i += ln
        return d
    if proto == 17:  # UDP
        if end - l4 < 8:
            return None
        sport, dport, ulen = struct.unpack_from("!HHH", raw, l4)
        pay_end = end
        if ulen >= 8 and l4 + ulen < pay_end:
            pay_end = l4 + ulen
        d.update({"sport": sport, "dport": dport, "payload": raw[l4 + 8:pay_end]})
        return d
    return None


def build_ipv4(proto, src_ip, dst_ip, payload, ttl=64, ident=0, flags_frag=0):
    """Return IPv4 packet bytes (20-byte header, no options)."""
    total = 20 + len(payload)
    src = socket.inet_aton(src_ip)
    dst = socket.inet_aton(dst_ip)
    hdr = bytearray(20)
    _FMT_IP.pack_into(hdr, 0, 0x45, 0, total, ident, flags_frag, ttl, proto, 0, src, dst)
    csum = checksum16(hdr)
    hdr[10] = csum >> 8
    hdr[11] = csum & 0xFF
    return bytes(hdr) + payload


def build_tcp_frame(dst_mac, src_mac, src_ip, dst_ip, sport, dport, seq, ack,
                    flags, window=8192, payload=b"", ttl=64):
    """Full Ethernet frame for an IPv4/TCP packet (no TCP options)."""
    if isinstance(dst_mac, str):
        dst_mac = mac_to_bytes(dst_mac)
    if isinstance(src_mac, str):
        src_mac = mac_to_bytes(src_mac)
    tcp_len = 20 + len(payload)
    src = socket.inet_aton(src_ip)
    dst = socket.inet_aton(dst_ip)
    tcp = bytearray(20 + len(payload))
    _FMT_TCP.pack_into(tcp, 0, sport, dport, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF,
                       0x50, flags, window, 0, 0)
    tcp[20:] = payload
    pseudo = struct.pack("!4s4sBBH", src, dst, 0, PROTO_TCP, tcp_len)
    csum = checksum16_parts(pseudo, tcp)
    tcp[16] = csum >> 8
    tcp[17] = csum & 0xFF
    ip = build_ipv4(PROTO_TCP, src_ip, dst_ip, bytes(tcp), ttl=ttl)
    eth = dst_mac + src_mac + b"\x08\x00"
    return eth + ip


def build_udp_frame(dst_mac, src_mac, src_ip, dst_ip, sport, dport, payload, ttl=64):
    """Full Ethernet frame for an IPv4/UDP packet (no fragmentation)."""
    if isinstance(dst_mac, str):
        dst_mac = mac_to_bytes(dst_mac)
    if isinstance(src_mac, str):
        src_mac = mac_to_bytes(src_mac)
    udp = bytearray(8 + len(payload))
    _FMT_UDP.pack_into(udp, 0, sport, dport, 8 + len(payload), 0)
    udp[8:] = payload
    src = socket.inet_aton(src_ip)
    dst = socket.inet_aton(dst_ip)
    pseudo = struct.pack("!4s4sBBH", src, dst, 0, PROTO_UDP, len(udp))
    csum = checksum16_parts(pseudo, udp)
    if csum == 0:
        csum = 0xFFFF  # RFC 768: zero checksum is transmitted as all ones
    udp[6] = csum >> 8
    udp[7] = csum & 0xFF
    ip = build_ipv4(PROTO_UDP, src_ip, dst_ip, bytes(udp), ttl=ttl)
    return dst_mac + src_mac + b"\x08\x00" + ip
