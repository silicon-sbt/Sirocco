import socket
import struct
import threading
import time
import unittest

from tests._util import load_tool_module

relay = load_tool_module("tools/datapath/gateway_relay5.py")


def _recv_n(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


class HostsParseTest(unittest.TestCase):
    def test_parse_hosts_multi_and_legacy(self):
        hosts = relay.parse_hosts("E8-A0-CD-D5-56-9B=192.168.0.240, 8e-4d-2f-b0-ef-ea=192.168.0.241", "", "")
        self.assertEqual(hosts, [("e8:a0:cd:d5:56:9b", "192.168.0.240"), ("8e:4d:2f:b0:ef:ea", "192.168.0.241")])
        self.assertEqual(relay.parse_hosts("", "E8-A0-CD-D5-56-9B", "192.168.0.240"), [("e8:a0:cd:d5:56:9b", "192.168.0.240")])


class SocksUdpCodecTest(unittest.TestCase):
    def test_encode_ipv4(self):
        d = relay.socks_udp_encode("1.2.3.4", 53, b"dns")
        self.assertEqual(d, b"\x00\x00\x00\x01\x01\x02\x03\x04\x00\x35dns")

    def test_decode_ipv4(self):
        d = relay.socks_udp_encode("8.8.8.8", 443, b"payload")
        ip, port, payload = relay.socks_udp_decode(d)
        self.assertEqual((ip, port, payload), ("8.8.8.8", 443, b"payload"))

    def test_decode_ipv6(self):
        ip6 = socket.inet_pton(socket.AF_INET6, "2001:db8::1")
        d = b"\x00\x00\x00\x04" + ip6 + struct.pack("!H", 8443) + b"pay"
        ip, port, payload = relay.socks_udp_decode(d)
        self.assertEqual(ip, "2001:db8::1")
        self.assertEqual(port, 8443)
        self.assertEqual(payload, b"pay")

    def test_decode_domain(self):
        d = b"\x00\x00\x00\x03" + bytes([11]) + b"example.com" + struct.pack("!H", 443) + b"hi"
        self.assertEqual(relay.socks_udp_decode(d), ("example.com", 443, b"hi"))

    def test_decode_invalid(self):
        self.assertIsNone(relay.socks_udp_decode(b"short"))
        self.assertIsNone(relay.socks_udp_decode(b"\x00\x00\x01\x01" + b"\x00" * 10))
        self.assertIsNone(relay.socks_udp_decode(b"\x00\x00\x00\x09" + b"\x00" * 20))


class SeqTest(unittest.TestCase):
    def test_seq_le_wraparound(self):
        self.assertTrue(relay.seq_le(0xFFFFFFFF, 0))
        self.assertTrue(relay.seq_le(0, 1))
        self.assertTrue(relay.seq_le(5, 5))
        self.assertFalse(relay.seq_le(1, 0))
        self.assertFalse(relay.seq_le(0, 0xFFFFFFFF))


class PacerTest(unittest.TestCase):
    def test_unlimited_returns_immediately(self):
        t0 = time.time()
        relay.Pacer(0).wait(10 * 1024 * 1024)
        self.assertLess(time.time() - t0, 0.2)

    def test_tokens_consumed(self):
        p = relay.Pacer(100)
        p.wait(1000)
        self.assertLess(p.tokens, 8192)
        self.assertEqual(p.burst, 16384.0)

    def test_small_frame_no_wait(self):
        t0 = time.time()
        relay.Pacer(100).wait(1000)
        self.assertLess(time.time() - t0, 0.1)


class ConnInitTest(unittest.TestCase):
    def test_initial_state(self):
        c = relay.Conn("192.168.0.240", 50000, "1.2.3.4", 443, 1000, 2000, 65535, 0)
        self.assertEqual(c.cwnd, relay.INIT_CWND)
        self.assertEqual(c.rto, 1.0)
        self.assertEqual(c.ssthresh, relay.INIT_SSTHRESH)
        self.assertEqual(c.wnd, 65535)
        self.assertEqual(c.unacked, [])
        self.assertFalse(c.closed)
        self.assertEqual(c.retransmits, 0)

    def test_min_window(self):
        c = relay.Conn("1.1.1.1", 1, "2.2.2.2", 2, 1, 1, 100, 0)
        self.assertEqual(c.wnd, relay.MIN_WND)

    def test_udp_flow_defaults(self):
        f = relay.UdpFlow(("192.168.0.240", 50000))
        try:
            self.assertEqual(f.mode, "direct")
            self.assertEqual(f.alias, {})
            self.assertFalse(f.closed)
        finally:
            f.sock.close()


class RecvExactTest(unittest.TestCase):
    def _serve_once(self, chunks):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def worker():
            try:
                conn, _ = srv.accept()
                for ch in chunks:
                    conn.sendall(ch)
                    time.sleep(0.02)
                conn.close()
            except Exception:
                pass
            finally:
                srv.close()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        return port, t

    def test_reads_across_chunks(self):
        port, _ = self._serve_once([b"ab", b"cd"])
        s = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            self.assertEqual(relay.recv_exact(s, 4), b"abcd")
        finally:
            s.close()

    def test_short_read_raises(self):
        port, _ = self._serve_once([b"ab"])
        s = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            with self.assertRaises(OSError):
                relay.recv_exact(s, 4)
        finally:
            s.close()


class SocksConnectTest(unittest.TestCase):
    def test_full_handshake(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        seen = {}

        def worker():
            try:
                conn, _ = srv.accept()
                seen["greeting"] = _recv_n(conn, 3)
                conn.sendall(b"\x05\x00")
                seen["request"] = _recv_n(conn, 10)
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
                conn.sendall(b"hello")
                time.sleep(0.1)
                conn.close()
            except Exception as e:
                seen["error"] = repr(e)
            finally:
                srv.close()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        s = relay.socks5_connect(("127.0.0.1", port), "1.2.3.4", 443, timeout=3)
        try:
            self.assertEqual(s.recv(5), b"hello")
        finally:
            s.close()
        t.join(timeout=2)
        self.assertEqual(seen.get("greeting"), b"\x05\x01\x00")
        self.assertEqual(seen.get("request"), b"\x05\x01\x00\x01\x01\x02\x03\x04\x01\xbb")

    def test_rejected_method(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def worker():
            try:
                conn, _ = srv.accept()
                _recv_n(conn, 3)
                conn.sendall(b"\x05\xff")
                conn.close()
            except Exception:
                pass
            finally:
                srv.close()

        threading.Thread(target=worker, daemon=True).start()
        with self.assertRaises(OSError):
            relay.socks5_connect(("127.0.0.1", port), "1.2.3.4", 443, timeout=3)


class HostMapTest(unittest.TestCase):
    def setUp(self):
        self.map = {"192.168.0.240": "e8:a0:cd:d5:56:9b", "192.168.0.200": "8e:4d:2f:b0:ef:ea"}
        self.macs = ["e8:a0:cd:d5:56:9b", "8e:4d:2f:b0:ef:ea"]

    def test_learns_old_phone_ip(self):
        # 手机还拿着路由器旧 IP .102：按真实源 IP 学 MAC，回包才不会被错发给第一台主机
        self.assertTrue(relay.learn_host_mapping(self.map, self.macs, "192.168.0.102", "8e:4d:2f:b0:ef:ea"))
        self.assertEqual(self.map["192.168.0.102"], "8e:4d:2f:b0:ef:ea")
        self.assertFalse(relay.learn_host_mapping(self.map, self.macs, "192.168.0.102", "8e:4d:2f:b0:ef:ea"))

    def test_ignores_non_host_mac(self):
        self.assertFalse(relay.learn_host_mapping(self.map, self.macs, "192.168.0.102", "aa:bb:cc:dd:ee:ff"))
        self.assertNotIn("192.168.0.102", self.map)

    def test_remaps_ip_to_new_mac(self):
        self.assertTrue(relay.learn_host_mapping(self.map, self.macs, "192.168.0.240", "8e:4d:2f:b0:ef:ea"))
        self.assertEqual(self.map["192.168.0.240"], "8e:4d:2f:b0:ef:ea")

    def test_ignores_dhcp_zero_source(self):
        # 手机 DHCP REQUEST 的源 IP 是 0.0.0.0；不能学进 ip_to_mac，否则会污染映射
        self.assertFalse(relay.learn_host_mapping(self.map, self.macs, "0.0.0.0", "8e:4d:2f:b0:ef:ea"))
        self.assertFalse(relay.learn_host_mapping(self.map, self.macs, "255.255.255.255", "8e:4d:2f:b0:ef:ea"))
        self.assertNotIn("0.0.0.0", self.map)

    def test_dhcp_ports_skipped(self):
        self.assertTrue(relay.is_dhcp_port(68, 67))
        self.assertTrue(relay.is_dhcp_port(67, 68))
        self.assertFalse(relay.is_dhcp_port(53, 53000))
        self.assertFalse(relay.is_dhcp_port(None, 443))


class DnsHelperTest(unittest.TestCase):
    @staticmethod
    def _query(name="www.youtube.com", qtype=1):
        q = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
        for part in name.split("."):
            q += bytes([len(part)]) + part.encode()
        return q + b"\x00" + struct.pack("!HH", qtype, 1)

    def test_qname(self):
        self.assertEqual(relay.dns_qname(self._query()), ("www.youtube.com", 1, 1))
        self.assertEqual(relay.dns_qname(self._query("x.com", 28)), ("x.com", 28, 1))
        self.assertIsNone(relay.dns_qname(b"short"))
        self.assertIsNone(relay.dns_qname(self._query()[:-2]))

    def test_nodata_response_for_aaaa(self):
        q = self._query("www.youtube.com", 28)
        nd = relay.dns_nodata_response(q)
        self.assertEqual(nd[0:2], q[0:2])
        self.assertEqual(struct.unpack("!H", nd[2:4])[0], 0x8180)  # QR+RD+RA, RCODE 0
        self.assertEqual(struct.unpack("!H", nd[6:8])[0], 0)       # ANCOUNT 0
        self.assertEqual(nd[12:], q[12:])                          # 问题区原样
        self.assertEqual(relay.dns_qname(nd), ("www.youtube.com", 28, 1))

    def test_min_ttl(self):
        q = self._query()
        # 一个 A 回答：指针指向问题域名（0xC00C）+ type A + class IN + TTL 120 + rdlen 4 + IP
        resp = q[:2] + struct.pack("!HHHHH", 0x8180, 1, 1, 0, 0) + q[12:] + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 120, 4) + socket.inet_aton("142.251.151.4")
        self.assertEqual(relay.dns_min_ttl(resp), 120)
        self.assertEqual(relay.dns_min_ttl(b"bad"), 30)


if __name__ == "__main__":
    unittest.main()
