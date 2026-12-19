import socket
import struct
import unittest

from tests._util import load_tool_module

racer = load_tool_module("tools/dhcp-race/dhcp_racer_fast.py")


class DhcpPacketTest(unittest.TestCase):
    def setUp(self):
        self.mac = bytes.fromhex("e8a0cdd5569b")
        self.bootp = racer.bootp_template("192.168.0.106", "192.168.0.106", "192.168.0.106",
                                          "255.255.255.0", 300, xid=0x12345678, chaddr=self.mac)

    def test_parse_roundtrip(self):
        d = racer.parse(self.bootp)
        self.assertIsNotNone(d)
        self.assertEqual(d["xid"], 0x12345678)
        self.assertEqual(d["chaddr"], self.mac)
        self.assertEqual(d["hlen"], 6)
        self.assertEqual(d["ciaddr"], b"\x00\x00\x00\x00")
        self.assertEqual(d["opts"][53], b"\x02")  # OFFER
        self.assertEqual(d["opts"][54], bytes([192, 168, 0, 106]))
        self.assertEqual(d["opts"][3], bytes([192, 168, 0, 106]))
        self.assertEqual(d["opts"][6], bytes([192, 168, 0, 106]))
        self.assertEqual(struct.unpack("!I", d["opts"][51])[0], 300)
        self.assertEqual(d["opts"][1], bytes([255, 255, 255, 0]))

    def test_template_offsets(self):
        # bootp_template 只返回 BOOTP 负载；XID_OFF 等是整帧偏移（前面有 42 字节 Eth/IP/UDP）
        self.assertEqual(racer.BOOTP_OFF, 42)
        self.assertEqual(struct.unpack("!I", self.bootp[4:8])[0], 0x12345678)
        self.assertEqual(self.bootp[28:34], self.mac)
        self.assertEqual(self.bootp[16:20], b"\x00\x00\x00\x00")
        self.assertEqual(self.bootp[242], 2)

    def test_parse_hosts_multi_and_legacy(self):
        hosts = racer.parse_hosts("E8-A0-CD-D5-56-9B=192.168.0.240, 8e-4d-2f-b0-ef-ea=192.168.0.241", "", "")
        self.assertEqual(hosts, [("e8:a0:cd:d5:56:9b", "192.168.0.240"), ("8e:4d:2f:b0:ef:ea", "192.168.0.241")])
        self.assertEqual(racer.parse_hosts("", "E8-A0-CD-D5-56-9B", "192.168.0.240"), [("e8:a0:cd:d5:56:9b", "192.168.0.240")])

    def test_parse_request_type(self):
        b = bytearray(self.bootp)
        b[242] = 3
        d = racer.parse(bytes(b))
        self.assertEqual(d["opts"][53], b"\x03")

    def test_parse_rejects_short(self):
        self.assertIsNone(racer.parse(b"x" * 200))
        self.assertIsNone(racer.parse(b""))

    def test_parse_rejects_bad_magic(self):
        b = bytearray(self.bootp)
        b[236:240] = b"ABCD"
        self.assertIsNone(racer.parse(bytes(b)))

    def test_parse_ignores_unknown_options_and_end(self):
        b = bytearray(self.bootp)
        # 把末尾 0xff 换成 0x00 填充 + 255 结束
        b[-1:] = b"\x00\xff"
        d = racer.parse(bytes(b))
        self.assertIsNotNone(d)
        self.assertEqual(d["xid"], 0x12345678)


class RequestDecisionTest(unittest.TestCase):
    PC = "192.168.0.106"
    HIP = "192.168.0.200"

    def dec(self, sid=None, req=None, ci="0.0.0.0"):
        return racer.request_decision(sid, req, ci, self.PC, self.HIP)

    def test_selecting_ours_ack(self):
        self.assertEqual(self.dec(sid=self.PC, req=self.HIP)[0], "ack")

    def test_selecting_ours_wrong_ip_nak(self):
        self.assertEqual(self.dec(sid=self.PC, req="192.168.0.102")[:2], ("nak", "selecting"))

    def test_selecting_other_server_ignored(self):
        self.assertEqual(self.dec(sid="192.168.0.1", req=self.HIP)[0], "ignore")

    def test_init_reboot_old_ip_nak(self):
        action, why, want = self.dec(sid=None, req="192.168.0.102", ci="0.0.0.0")
        self.assertEqual((action, why, want), ("nak", "init-reboot", "192.168.0.102"))

    def test_renew_old_ip_nak(self):
        action, why, want = self.dec(sid=None, req=None, ci="192.168.0.102")
        self.assertEqual((action, why, want), ("nak", "renew", "192.168.0.102"))

    def test_renew_assigned_ack(self):
        self.assertEqual(self.dec(sid=None, req=None, ci=self.HIP)[0], "ack")

    def test_init_reboot_assigned_ack(self):
        self.assertEqual(self.dec(sid=None, req=self.HIP)[0], "ack")

    def test_no_request_ignored(self):
        self.assertEqual(self.dec(sid=None, req=None, ci="0.0.0.0")[0], "ignore")


class NakFrameTest(unittest.TestCase):
    def test_build_and_patch_ip_dst(self):
        f = racer.build_nak_frame("10:ff:e0:05:09:72", "ff:ff:ff:ff:ff:ff", "192.168.0.106", "255.255.255.255", "192.168.0.106")
        self.assertEqual(f[0:6], b"\xff" * 6)
        self.assertEqual(f[6:12], bytes.fromhex("10ffe0050972"))
        self.assertEqual(f[30:34], socket.inet_aton("255.255.255.255"))
        self.assertEqual(f[14 + 20 + 8 + 242], 6)  # BOOTP msg type（帧偏移 42+242）
        p = racer.patch_ip_dst(f, "192.168.0.102")
        self.assertEqual(p[30:34], socket.inet_aton("192.168.0.102"))
        self.assertEqual(racer.ip_checksum(p[14:34]), 0)  # IP 头含校验和应为 0
        self.assertEqual(p[0:6], f[0:6])


class NakPacketTest(unittest.TestCase):
    def test_nak_bootp_minimal(self):
        mac = bytes.fromhex("8e4d2fb0efea")
        p = racer.nak_bootp(0x11223344, mac, "192.168.0.106")
        self.assertEqual(p[242], 6)  # DHCP message type = NAK
        self.assertEqual(p[28:34], mac)
        self.assertEqual(p[12:28], b"\x00" * 16)  # ciaddr / yiaddr / siaddr / giaddr 全 0（RFC 2131 NAK）
        self.assertEqual(p[4:8], struct.pack("!I", 0x11223344))
        self.assertEqual(p[240:243], b"\x35\x01\x06")
        d = racer.parse(p)
        self.assertEqual(d["opts"][53], b"\x06")
        self.assertEqual(d["opts"][54], b"\xc0\xa8\x00\x6a")  # server id 192.168.0.106


if __name__ == "__main__":
    unittest.main()
