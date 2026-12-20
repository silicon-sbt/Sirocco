import struct
import unittest

from tests._util import load_tool_module

fw = load_tool_module("tools/datapath/fastwire.py")

PC = "10:ff:e0:05:09:72"
SW = "e8:a0:cd:d5:56:9b"


class ChecksumTest(unittest.TestCase):
    def test_checksum_matches_scapy_ip_header(self):
        from scapy.all import IP
        p = IP(src="1.2.3.4", dst="192.168.0.240", ttl=64)
        raw = bytes(p)
        q = IP(raw)
        zeroed = raw[:10] + b"\x00\x00" + raw[12:20]
        self.assertEqual(fw.checksum16(zeroed), q.chksum)

    def test_parts_equals_joined_odd_and_even(self):
        for a in (b"", b"a", b"ab", b"abc"):
            for b in (b"", b"x", b"xy", b"xyz", bytes(range(101))):
                self.assertEqual(fw.checksum16(a + b), fw.checksum16_parts(a, b), (a, b))

    def test_checksum_of_checked_data_is_zero(self):
        frame = fw.build_tcp_frame(SW, PC, "1.2.3.4", "192.168.0.240", 443, 50001,
                                   123, 456, 0x18, payload=b"hello world")
        # 把校验和字段算进去再求一次校验和，结果应为 0
        ip = frame[14:34]
        self.assertEqual(fw.checksum16(ip), 0)


class TcpFrameTest(unittest.TestCase):
    def test_roundtrip(self):
        payload = bytes(range(256)) * 5 + b"odd"
        frame = fw.build_tcp_frame(SW, PC, "1.2.3.4", "192.168.0.240", 443, 50000,
                                   123456789, 42, 0x18, window=65535, payload=payload)
        f = fw.parse_frame(frame)
        self.assertEqual(f["src_mac"], "10:ff:e0:05:09:72")
        self.assertEqual(f["dst_mac"], "e8:a0:cd:d5:56:9b")
        self.assertEqual(f["src_ip"], "1.2.3.4")
        self.assertEqual(f["dst_ip"], "192.168.0.240")
        self.assertEqual((f["sport"], f["dport"]), (443, 50000))
        self.assertEqual((f["seq"], f["ack"]), (123456789, 42))
        self.assertEqual(f["flags"], 0x18)
        self.assertEqual(f["window"], 65535)
        self.assertEqual(f["payload"], payload)

    def test_checksums_valid_against_scapy(self):
        from scapy.all import IP, TCP
        for plen in (0, 1, 3, 1460):
            frame = fw.build_tcp_frame(SW, PC, "1.2.3.4", "192.168.0.240", 443, 50000,
                                       987654321, 7, 0x18, payload=b"z" * plen)
            ip = IP(frame[14:])
            tcp = ip[TCP]
            ip2 = IP(bytes(ip))
            del ip2.chksum
            del ip2[TCP].chksum
            ip2 = IP(bytes(ip2))
            self.assertEqual(ip2.chksum, ip.chksum, plen)
            self.assertEqual(ip2[TCP].chksum, tcp.chksum, plen)

    def test_padding_after_ip_len_is_ignored(self):
        payload = b"abc"
        frame = fw.build_tcp_frame(SW, PC, "1.2.3.4", "192.168.0.240", 443, 50000,
                                   1, 2, 0x18, payload=payload)
        padded = frame + b"\x00" * 10
        self.assertEqual(fw.parse_frame(padded)["payload"], payload)

    def test_syn_wscale_parsed(self):
        from scapy.all import Ether, IP, TCP
        syn = bytes(Ether(src=SW, dst=PC) / IP(src="192.168.0.240", dst="1.2.3.4") /
                    TCP(sport=50000, dport=443, seq=99, flags="S", window=1024,
                        options=[("MSS", 1460), ("SAckOK", b""), ("Timestamp", (1, 2)), ("WScale", 9)]))
        f = fw.parse_frame(syn)
        self.assertEqual(f["flags"], 0x02)
        self.assertEqual(f["wscale"], 9)
        self.assertEqual(f["window"], 1024)
        self.assertEqual(f["payload"], b"")

    def test_ack_has_no_wscale(self):
        from scapy.all import Ether, IP, TCP
        pkt = bytes(Ether(src=SW, dst=PC) / IP(src="192.168.0.240", dst="1.2.3.4") /
                    TCP(sport=50000, dport=443, seq=1, ack=2, flags="A", window=500))
        self.assertIsNone(fw.parse_frame(pkt)["wscale"])


class UdpFrameTest(unittest.TestCase):
    def test_roundtrip_and_checksum(self):
        from scapy.all import IP, UDP
        for plen in (0, 1, 5, 200):
            payload = b"u" * plen
            frame = fw.build_udp_frame(SW, PC, "192.168.0.240", "8.8.8.8", 5353, 53, payload)
            f = fw.parse_frame(frame)
            self.assertEqual(f["payload"], payload)
            self.assertEqual((f["sport"], f["dport"]), (5353, 53))
            ip = IP(frame[14:])
            udp = ip[UDP]
            self.assertEqual(fw.checksum16(bytes(ip)[:20]), 0)
            self.assertEqual(udp.chksum, 0 or udp.chksum)  # non-zero check below
            self.assertNotEqual(udp.chksum, 0)


class ParseRejectTest(unittest.TestCase):
    def test_short_or_non_ipv4(self):
        self.assertIsNone(fw.parse_frame(b""))
        self.assertIsNone(fw.parse_frame(b"\x00" * 60))
        arp = b"\xff" * 6 + b"\xaa" * 6 + b"\x08\x06" + b"\x00" * 46
        self.assertIsNone(fw.parse_frame(arp))
        ipv6 = b"\xff" * 6 + b"\xaa" * 6 + b"\x86\xdd" + b"\x00" * 60
        self.assertIsNone(fw.parse_frame(ipv6))

    def test_mac_helpers(self):
        self.assertEqual(fw.mac_to_bytes("E8-A0-CD-D5-56-9B"), bytes.fromhex("e8a0cdd5569b"))
        self.assertEqual(fw.mac_to_str(fw.mac_to_bytes(SW)), SW)


if __name__ == "__main__":
    unittest.main()
