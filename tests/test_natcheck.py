import socket
import struct
import unittest

from sirocco import natcheck


def _xor_attr(ip, port):
    magic = natcheck.MAGIC
    xport = port ^ (magic >> 16)
    xip = bytes(a ^ b for a, b in zip(socket.inet_aton(ip), struct.pack("!I", magic)))
    return struct.pack("!HH", 0x0020, 8) + b"\x00\x01" + struct.pack("!H", xport) + xip


def _resp(attrs, txid=b"abcdefghijkl", typ=0x0101, magic=None):
    magic = natcheck.MAGIC if magic is None else magic
    return struct.pack("!HHI", typ, len(attrs), magic) + txid + attrs


class StunProtocolTest(unittest.TestCase):
    def test_build_request(self):
        txid = b"123456789012"
        pkt = natcheck.build_request(txid)
        self.assertEqual(len(pkt), 20)
        typ, length, magic = struct.unpack("!HHI", pkt[:8])
        self.assertEqual((typ, length, magic), (0x0001, 0, natcheck.MAGIC))
        self.assertEqual(pkt[8:20], txid)

    def test_build_request_random_txid(self):
        a = natcheck.build_request()
        b = natcheck.build_request()
        self.assertEqual(len(a), 20)
        self.assertNotEqual(a[8:20], b[8:20])

    def test_parse_xor_mapped_address(self):
        data = _resp(_xor_attr("43.198.79.25", 53564))
        self.assertEqual(natcheck.parse_response(data), ("43.198.79.25", 53564))

    def test_parse_mapped_address_fallback(self):
        attr = struct.pack("!HH", 0x0001, 8) + b"\x00\x01" + struct.pack("!H", 12345) + socket.inet_aton("1.2.3.4")
        self.assertEqual(natcheck.parse_response(_resp(attr)), ("1.2.3.4", 12345))

    def test_parse_rejects_bad_magic_or_type(self):
        good = _resp(_xor_attr("1.2.3.4", 1000))
        self.assertIsNone(natcheck.parse_response(_resp(_xor_attr("1.2.3.4", 1000), magic=0x12345678)))
        self.assertIsNone(natcheck.parse_response(_resp(_xor_attr("1.2.3.4", 1000), typ=0x0111)))
        self.assertIsNone(natcheck.parse_response(b"short"))
        self.assertIsNone(natcheck.parse_response(b""))

    def test_parse_unknown_attrs_skipped(self):
        attr = struct.pack("!HH", 0x8022, 4) + b"test" + _xor_attr("9.9.9.9", 4444)
        self.assertEqual(natcheck.parse_response(_resp(attr)), ("9.9.9.9", 4444))


class ClassifyTest(unittest.TestCase):
    def _r(self, server, ip, port):
        return {"server": server, "mapped_ip": ip, "mapped_port": port}

    def test_no_response_is_udp_blocked(self):
        r = natcheck.classify([], 5)
        self.assertEqual(r["verdict"], "udp_blocked")
        self.assertIn("NAT F", r["detail"])
        self.assertEqual(r["unique"], [])

    def test_single_response_inconclusive(self):
        r = natcheck.classify([self._r("a", "1.1.1.1", 5000)], 5)
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertEqual(len(r["unique"]), 1)

    def test_same_mapping_is_cone(self):
        rs = [self._r("a", "43.198.79.25", 53564), self._r("b", "43.198.79.25", 53564),
              self._r("c", "43.198.79.25", 53564)]
        r = natcheck.classify(rs, 5)
        self.assertEqual(r["verdict"], "cone")
        self.assertIn("NAT A/B", r["detail"])
        self.assertEqual(r["unique"], [{"ip": "43.198.79.25", "port": 53564}])

    def test_different_mappings_is_symmetric(self):
        rs = [self._r("a", "1.1.1.1", 5000), self._r("b", "1.1.1.1", 5001)]
        r = natcheck.classify(rs, 5)
        self.assertEqual(r["verdict"], "symmetric")
        self.assertIn("NAT F", r["detail"])
        self.assertEqual(len(r["unique"]), 2)

    def test_partial_unique_is_symmetric(self):
        rs = [self._r("a", "1.1.1.1", 5000), self._r("b", "1.1.1.1", 5000),
              self._r("c", "1.1.1.1", 5002)]
        r = natcheck.classify(rs, 5)
        self.assertEqual(r["verdict"], "symmetric")
        self.assertEqual(len(r["unique"]), 2)
        self.assertIn("3 个 STUN", r["detail"])


class SocksCodecTest(unittest.TestCase):
    def test_udp_encode_decode(self):
        d = natcheck.socks_udp_encode("8.8.8.8", 3478, b"hello")
        self.assertEqual(natcheck.socks_udp_decode(d), ("8.8.8.8", 3478, b"hello"))

    def test_decode_rejects_short(self):
        self.assertIsNone(natcheck.socks_udp_decode(b"\x00\x00"))
        self.assertIsNone(natcheck.socks_udp_decode(b"\x00\x00\x01\x01" + b"\x00" * 10))


class RunErrorTest(unittest.TestCase):
    def test_bad_proxy(self):
        with self.assertRaises(RuntimeError):
            natcheck.run(proxy="", servers=[("127.0.0.1", 3478)])

    def test_all_dns_fail(self):
        with self.assertRaises(RuntimeError):
            natcheck.run(proxy="127.0.0.1:17890", servers=[("no-such-host.invalid", 3478)])


if __name__ == "__main__":
    unittest.main()
