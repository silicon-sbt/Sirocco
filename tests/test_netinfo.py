import os
import unittest
from unittest import mock

from sirocco import netinfo


class MacTest(unittest.TestCase):
    def test_mac_norm(self):
        self.assertEqual(netinfo.mac_norm("E8-A0-CD-D5-56-9B"), "e8:a0:cd:d5:56:9b")
        self.assertEqual(netinfo.mac_norm("e8:a0:cd:d5:56:9b"), "e8:a0:cd:d5:56:9b")
        self.assertEqual(netinfo.mac_norm(" e8a0cdd5569b "), "")
        self.assertEqual(netinfo.mac_norm("zz:zz:zz:zz:zz:zz"), "")
        self.assertEqual(netinfo.mac_norm(""), "")
        self.assertEqual(netinfo.mac_norm(None), "")

    def test_mac_dash_norm(self):
        self.assertEqual(netinfo.mac_dash_norm("e8:a0:cd:d5:56:9b"), "E8-A0-CD-D5-56-9B")
        self.assertEqual(netinfo.mac_dash_norm("bad"), "")


class VendorTest(unittest.TestCase):
    def test_nintendo_oui(self):
        self.assertEqual(netinfo.vendor_for_mac("E8:A0:CD:D5:56:9B"), "Nintendo")
        self.assertEqual(netinfo.vendor_for_mac("00-1B-EA-00-00-01"), "Nintendo")

    def test_sony_microsoft(self):
        self.assertEqual(netinfo.vendor_for_mac("00:04:1F:00:00:01"), "Sony")
        self.assertEqual(netinfo.vendor_for_mac("00:0D:3A:00:00:01"), "Microsoft")

    def test_unknown(self):
        self.assertEqual(netinfo.vendor_for_mac("bc:54:fc:47:94:6f"), "")

    def test_lan_cidr(self):
        self.assertEqual(netinfo.lan_cidr("192.168.0.106", 24), "192.168.0.0/24")
        self.assertEqual(netinfo.lan_cidr("10.1.2.3", 16), "10.1.0.0/16")
        self.assertEqual(netinfo.lan_cidr("192.168.0.106", None), "192.168.0.0/24")


class ProbeHostsTest(unittest.TestCase):
    @staticmethod
    def _reply(mac, ip):
        from scapy.all import ARP, Ether
        return (None, Ether(src=mac) / ARP(psrc=ip, hwsrc=mac))

    def test_online_cached_offline(self):
        hosts = [
            {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
            {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"},
            {"mac": "AA-BB-CC-DD-EE-FF", "ip": "192.168.0.201"},
        ]
        ans = [self._reply("8e:4d:2f:b0:ef:ea", "192.168.0.200")]
        cache = [{"ip": "192.168.0.240", "mac": "e8:a0:cd:d5:56:9b", "type": "动态"}]
        with mock.patch("scapy.all.srp", return_value=(ans, None)), \
             mock.patch.object(netinfo, "arp_table", return_value=cache):
            out = netinfo.probe_hosts("eth0", hosts, timeout=0.5)
        self.assertEqual(out["8e:4d:2f:b0:ef:ea"]["state"], "online")
        self.assertTrue(out["8e:4d:2f:b0:ef:ea"]["online"])
        self.assertEqual(out["e8:a0:cd:d5:56:9b"]["state"], "cached")
        self.assertTrue(out["e8:a0:cd:d5:56:9b"]["cached"])
        self.assertEqual(out["aa:bb:cc:dd:ee:ff"]["state"], "offline")
        self.assertFalse(out["aa:bb:cc:dd:ee:ff"]["online"])

    def test_online_by_mac_even_with_old_ip(self):
        # 手机还拿着旧 IP .102：按 MAC 认领，仍算在线，并记录 ip_now
        hosts = [{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"}]
        ans = [self._reply("8e:4d:2f:b0:ef:ea", "192.168.0.102")]
        with mock.patch("scapy.all.srp", return_value=(ans, None)), \
             mock.patch.object(netinfo, "arp_table", return_value=[]):
            out = netinfo.probe_hosts("eth0", hosts, timeout=0.5)
        rec = out["8e:4d:2f:b0:ef:ea"]
        self.assertEqual(rec["state"], "online")
        self.assertEqual(rec["ip_now"], "192.168.0.102")

    def test_online_beats_arp_cache(self):
        hosts = [{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"}]
        ans = [self._reply("8e:4d:2f:b0:ef:ea", "192.168.0.200")]
        cache = [{"ip": "192.168.0.200", "mac": "8e:4d:2f:b0:ef:ea", "type": "dynamic"}]
        with mock.patch("scapy.all.srp", return_value=(ans, None)), \
             mock.patch.object(netinfo, "arp_table", return_value=cache):
            out = netinfo.probe_hosts("eth0", hosts, timeout=0.5)
        self.assertEqual(out["8e:4d:2f:b0:ef:ea"]["state"], "online")
        self.assertFalse(out["8e:4d:2f:b0:ef:ea"]["cached"])

    def test_probe_failure_falls_back_to_arp_cache(self):
        hosts = [{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}]
        cache = [{"ip": "192.168.0.240", "mac": "e8:a0:cd:d5:56:9b", "type": "动态"}]
        with mock.patch("scapy.all.srp", side_effect=OSError("npcap down")), \
             mock.patch.object(netinfo, "arp_table", return_value=cache):
            out = netinfo.probe_hosts("eth0", hosts, timeout=0.5)
        self.assertEqual(out["e8:a0:cd:d5:56:9b"]["state"], "cached")

    def test_arp_table_runs_hidden_no_console_window(self):
        # pythonw 下不带 CREATE_NO_WINDOW 会新开 arp.exe 黑框抢前台（2s 轮询 = 应用一直在跳）
        from sirocco import proc
        fake = mock.Mock(stdout=b"")
        with mock.patch.object(netinfo.subprocess, "run", return_value=fake) as run:
            netinfo.arp_table()
        kw = run.call_args.kwargs
        if proc.IS_WINDOWS:
            self.assertEqual(kw.get("creationflags"), proc.CREATE_NO_WINDOW)
            self.assertIn("startupinfo", kw)
        self.assertEqual(run.call_args.args[0], ["arp", "-a"])

    def test_tun_routes_runs_hidden_no_console_window(self):
        from sirocco import proc
        fake = mock.Mock(stdout=b"")
        with mock.patch.object(netinfo.subprocess, "run", return_value=fake) as run:
            netinfo._tun_routes()
        if proc.IS_WINDOWS:
            self.assertEqual(run.call_args.kwargs.get("creationflags"), proc.CREATE_NO_WINDOW)

    def test_empty_hosts_skips_probe(self):
        with mock.patch("scapy.all.srp") as srp:
            out = netinfo.probe_hosts("eth0", [], timeout=0.5)
        self.assertEqual(out, {})
        srp.assert_not_called()


class DiscoverTest(unittest.TestCase):
    def test_merge_arp_and_dhcp_and_exclude_pc(self):
        hosts = [
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"},
        ]
        dhcp = [
            {"mac": "e8:a0:cd:d5:56:9b", "dhcp_type": 1},
            {"mac": "e8:a0:cd:d5:56:9c", "dhcp_type": 3},
            {"mac": "10:ff:e0:05:09:72", "dhcp_type": 1},  # 本机，应排除
        ]
        progress = []
        with mock.patch.object(netinfo, "scan_lan", return_value=hosts) as scan, \
             mock.patch.object(netinfo, "dhcp_discover_macs", return_value=dhcp) as sniff:
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24,
                                             seconds=5, on_progress=progress.append)
        by_mac = {x["mac"]: x for x in found}
        self.assertEqual(len(found), 2)
        self.assertNotIn("10:ff:e0:05:09:72", by_mac)
        self.assertEqual(by_mac["e8:a0:cd:d5:56:9b"]["source"], "arp+dhcp")
        self.assertEqual(by_mac["e8:a0:cd:d5:56:9b"]["vendor"], "Nintendo")
        self.assertEqual(by_mac["e8:a0:cd:d5:56:9c"]["source"], "dhcp")
        self.assertTrue(by_mac["e8:a0:cd:d5:56:9c"]["console"])
        self.assertEqual(found[0]["mac"], "e8:a0:cd:d5:56:9b")  # 有 vendor 的排前面
        self.assertTrue(any(p.get("stage") == "dhcp" for p in progress))
        scan.assert_called_once()
        self.assertEqual(sniff.call_args[0][1], 3)  # seconds - 2

    def test_arp_only_ignores_non_console_vendor(self):
        hosts = [
            {"mac": "bc:54:fc:47:94:6f", "ip": "192.168.0.1", "vendor": "", "source": "arp"},
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"},
        ]
        with mock.patch.object(netinfo, "scan_lan", return_value=hosts), \
             mock.patch.object(netinfo, "dhcp_discover_macs", return_value=[]):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24, seconds=4)
        self.assertEqual([x["mac"] for x in found], ["e8:a0:cd:d5:56:9b"])
        self.assertEqual(found[0]["source"], "arp")

    def test_all_devices_lists_non_console_and_keeps_console_flag(self):
        hosts = [
            {"mac": "bc:54:fc:47:94:6f", "ip": "192.168.0.1", "vendor": "", "source": "arp"},      # 路由器
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"},
        ]
        dhcp = [
            {"mac": "e8:a0:cd:d5:56:9b", "dhcp_type": 1},
            {"mac": "11:22:33:44:55:66", "dhcp_type": 3},   # 手机等普通设备
            {"mac": "10:ff:e0:05:09:72", "dhcp_type": 1},   # 本机，排除
        ]
        progress = []
        with mock.patch.object(netinfo, "scan_lan", return_value=hosts), \
             mock.patch.object(netinfo, "arp_table_hosts", return_value=[]), \
             mock.patch.object(netinfo, "dhcp_discover_macs", return_value=dhcp):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24,
                                             seconds=5, on_progress=progress.append, all_devices=True)
        by_mac = {x["mac"]: x for x in found}
        self.assertEqual(len(found), 3)
        self.assertNotIn("10:ff:e0:05:09:72", by_mac)
        self.assertEqual([x["mac"] for x in found][0], "e8:a0:cd:d5:56:9b")  # 游戏主机排最前
        self.assertTrue(by_mac["e8:a0:cd:d5:56:9b"]["console"])
        self.assertEqual(by_mac["e8:a0:cd:d5:56:9b"]["source"], "arp+dhcp")
        self.assertTrue(by_mac["e8:a0:cd:d5:56:9b"]["online"])
        self.assertFalse(by_mac["bc:54:fc:47:94:6f"]["console"])   # 路由器也在列表里
        self.assertEqual(by_mac["bc:54:fc:47:94:6f"]["ip"], "192.168.0.1")
        self.assertFalse(by_mac["11:22:33:44:55:66"]["console"])
        self.assertEqual(by_mac["11:22:33:44:55:66"]["source"], "dhcp")
        self.assertTrue(by_mac["11:22:33:44:55:66"]["online"])
        # 进度回调里 ARP 阶段的设备也含普通设备
        self.assertTrue(any(any(x["mac"] == "bc:54:fc:47:94:6f" for x in p.get("found", []))
                            for p in progress if p.get("stage") == "dhcp"))

    def test_all_devices_manual_arp_only(self):
        hosts = [
            {"mac": "bc:54:fc:47:94:6f", "ip": "192.168.0.1", "vendor": "", "source": "arp"},
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"},
        ]
        with mock.patch.object(netinfo, "scan_lan", return_value=hosts), \
             mock.patch.object(netinfo, "arp_table_hosts", return_value=[]), \
             mock.patch.object(netinfo, "dhcp_discover_macs", side_effect=AssertionError("手动模式不该听 DHCP")):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24,
                                             seconds=12, listen_dhcp=False, all_devices=True)
        self.assertEqual({x["mac"] for x in found}, {"bc:54:fc:47:94:6f", "e8:a0:cd:d5:56:9b"})
        self.assertTrue(all(x["online"] for x in found))

    def test_all_devices_merges_arp_cache_as_cached(self):
        hosts = [
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"},
        ]
        table = [
            {"mac": "8e:4d:2f:b0:ef:ea", "ip": "192.168.0.102", "vendor": "", "source": "arp-table",
             "console": False, "online": False, "cached": True},
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp-table",
             "console": True, "online": False, "cached": True},
        ]
        with mock.patch.object(netinfo, "scan_lan", return_value=hosts), \
             mock.patch.object(netinfo, "arp_table_hosts", return_value=table), \
             mock.patch.object(netinfo, "dhcp_discover_macs", side_effect=AssertionError("不该听")):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24,
                                             seconds=2, listen_dhcp=False, all_devices=True)
        by_mac = {x["mac"]: x for x in found}
        self.assertEqual(len(found), 2)
        self.assertTrue(by_mac["e8:a0:cd:d5:56:9b"]["online"])       # ARP 有应答，缓存条目不覆盖它
        self.assertFalse(by_mac["e8:a0:cd:d5:56:9b"].get("cached", False))
        self.assertFalse(by_mac["8e:4d:2f:b0:ef:ea"]["online"])     # 缓存里的手机标为缓存
        self.assertTrue(by_mac["8e:4d:2f:b0:ef:ea"]["cached"])

    def test_arp_table_parse_and_filter(self):
        out = ("Interface: 192.168.0.106 --- 0xf\r\n"
               "  Internet Address      Physical Address      Type\r\n"
               "  192.168.0.1           bc-54-fc-47-94-6f     dynamic\r\n"
               "  192.168.0.240         e8-a0-cd-d5-56-9b     static\r\n"
               "  192.168.0.102         8e-4d-2f-b0-ef-ea     dynamic\r\n"
               "  10.0.0.5              11-22-33-44-55-66     dynamic\r\n"
               "  192.168.0.255         ff-ff-ff-ff-ff-ff     static\r\n").encode("utf-8")

        class P:
            stdout = out

        with mock.patch.object(netinfo.subprocess, "run", return_value=P()):
            rows = netinfo.arp_table()
        self.assertEqual(len(rows), 5)
        with mock.patch.object(netinfo, "arp_table", return_value=rows):
            hosts = netinfo.arp_table_hosts("192.168.0.106", 24, exclude_macs=["10-FF-E0-05-09-72"])
        # 同网段缓存（含静态 .240）都保留；外网/广播排除；语言不影响（type 只记录不筛选）
        self.assertEqual(sorted(h["ip"] for h in hosts), ["192.168.0.1", "192.168.0.102", "192.168.0.240"])
        self.assertTrue(all(h["online"] is False and h["cached"] is True for h in hosts))

    def test_scan_failure_falls_back_to_dhcp(self):
        with mock.patch.object(netinfo, "scan_lan", side_effect=OSError("no pcap")), \
             mock.patch.object(netinfo, "dhcp_discover_macs", return_value=[{"mac": "e8:a0:cd:d5:56:9b", "dhcp_type": 1}]):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24, seconds=4)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["source"], "dhcp")

    def test_manual_mode_skips_dhcp_listen(self):
        with mock.patch.object(netinfo, "scan_lan", return_value=[
                {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"}]), \
             mock.patch.object(netinfo, "dhcp_discover_macs", side_effect=AssertionError("手动模式不该听 DHCP")):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24,
                                             seconds=12, listen_dhcp=False)
        self.assertEqual([x["mac"] for x in found], ["e8:a0:cd:d5:56:9b"])

    def test_small_seconds_skips_dhcp(self):
        with mock.patch.object(netinfo, "scan_lan", return_value=[]), \
             mock.patch.object(netinfo, "dhcp_discover_macs", side_effect=AssertionError("不该监听")):
            found = netinfo.discover_console("eth0", "10-FF-E0-05-09-72", "192.168.0.106", 24, seconds=2)
        self.assertEqual(found, [])


    def test_is_fake_ip_ranges(self):
        self.assertTrue(netinfo.is_fake_ip("28.0.0.230"))
        self.assertTrue(netinfo.is_fake_ip("198.18.0.5"))
        self.assertFalse(netinfo.is_fake_ip("111.45.11.5"))
        self.assertFalse(netinfo.is_fake_ip("192.168.0.1"))
        self.assertFalse(netinfo.is_fake_ip("not-an-ip"))


class ConflictDetectTest(unittest.TestCase):
    def test_dns_hijack_and_tun_warns(self):
        with mock.patch.object(netinfo, "dns_a_query", return_value=["28.0.0.230"]), \
             mock.patch.object(netinfo, "_tun_routes", return_value=["28.0.0.2"]), \
             mock.patch.object(netinfo, "_system_proxy", return_value="127.0.0.1:7897"):
            info = netinfo.detect_conflicts("192.168.0.1")
        self.assertTrue(info["dns_hijack"])
        self.assertEqual(info["fake_answers"], ["28.0.0.230"])
        self.assertIn("28.0.0.230", info["sample"])
        self.assertEqual(info["system_proxy"], "127.0.0.1:7897")
        self.assertEqual(info["tun_adapters"], ["28.0.0.2"])
        w = " ".join(info["warnings"])
        self.assertIn("TUN", w)
        self.assertIn("2110-3131", w)
        self.assertIn("两个独立开关", w)
        self.assertIn("切到系统代理不会自动关 TUN", w)

    def test_clean_network_no_warning(self):
        with mock.patch.object(netinfo, "dns_a_query", return_value=["111.45.11.5"]), \
             mock.patch.object(netinfo, "_tun_routes", return_value=[]), \
             mock.patch.object(netinfo, "_system_proxy", return_value=""):
            info = netinfo.detect_conflicts("223.5.5.5")
        self.assertFalse(info["dns_hijack"])
        self.assertEqual(info["tun_adapters"], [])
        self.assertEqual(info["warnings"], [])

    def test_system_proxy_only_is_not_a_conflict(self):
        # 系统代理只影响 WinINET 应用；Sirocco 走原始套接字，可与 Clash Verge 系统代理模式共存 → 不报警
        with mock.patch.object(netinfo, "dns_a_query", return_value=["111.45.11.5"]), \
             mock.patch.object(netinfo, "_tun_routes", return_value=[]), \
             mock.patch.object(netinfo, "_system_proxy", return_value="127.0.0.1:7897"):
            info = netinfo.detect_conflicts("223.5.5.5")
        self.assertFalse(info["dns_hijack"])
        self.assertEqual(info["system_proxy"], "127.0.0.1:7897")
        self.assertEqual(info["warnings"], [])

    def test_tun_warning_says_verge_can_stay_open(self):
        with mock.patch.object(netinfo, "dns_a_query", return_value=["28.0.0.230"]), \
             mock.patch.object(netinfo, "_tun_routes", return_value=["28.0.0.2"]), \
             mock.patch.object(netinfo, "_system_proxy", return_value="127.0.0.1:7897"):
            info = netinfo.detect_conflicts("223.5.5.5")
        w = " ".join(info["warnings"])
        self.assertIn("TUN", w)
        self.assertIn("系统代理可保留", w)
        self.assertIn("不必退出 Verge", w)
        self.assertNotIn("请关闭 Clash Verge 的「TUN 模式」和「系统代理」", w)

    def test_dns_query_failure_is_not_hijack(self):
        with mock.patch.object(netinfo, "dns_a_query", return_value=[]), \
             mock.patch.object(netinfo, "_tun_routes", return_value=[]), \
             mock.patch.object(netinfo, "_system_proxy", return_value=""):
            info = netinfo.detect_conflicts("223.5.5.5")
        self.assertFalse(info["dns_hijack"])
        self.assertEqual(info["warnings"], [])

    def test_tun_route_parser_detects_fake_gateway_only(self):
        fake = ("Active Routes:\n"
                "  0.0.0.0          0.0.0.0      192.168.0.1    192.168.0.106     35\n"
                "  0.0.0.0          0.0.0.0         28.0.0.2         28.0.0.1      0\n")
        clean = ("  0.0.0.0          0.0.0.0      192.168.0.1    192.168.0.106     35\n")
        for out, expected in ((fake, ["28.0.0.2"]), (clean, [])):
            with mock.patch.object(netinfo.subprocess, "run",
                                   return_value=mock.Mock(stdout=out.encode("utf-8"))):
                self.assertEqual(netinfo._tun_routes(), expected)
        with mock.patch.object(netinfo.subprocess, "run", side_effect=OSError("no route")):
            self.assertEqual(netinfo._tun_routes(), [])


if __name__ == "__main__":
    unittest.main()


class SpeedLabelTest(unittest.TestCase):
    def test_speed_label_matches_link_speed_text(self):
        from sirocco import netinfo
        self.assertEqual(netinfo._speed_label(100000000), "100 Mbps")
        self.assertEqual(netinfo._speed_label(1000000000), "1 Gbps")
        self.assertEqual(netinfo._speed_label(2500000000), "2.5 Gbps")
        self.assertEqual(netinfo._speed_label(866700000), "866.7 Mbps")
        self.assertEqual(netinfo._speed_label(0), "")

    def test_native_adapters_returns_none_off_windows(self):
        from sirocco import netinfo
        with mock.patch.object(netinfo.os, "name", "posix"):
            self.assertIsNone(netinfo._native_adapters())

    def test_native_adapters_has_expected_shape_on_windows(self):
        from sirocco import netinfo
        if os.name != "nt":
            self.skipTest("Windows only")
        rows = netinfo._native_adapters()
        if rows is None:
            self.skipTest("iphlpapi unavailable in this environment")
        self.assertTrue(rows)
        for k in ("Name", "Description", "Mac", "IfIndex", "Ip", "Prefix", "Gateway", "LinkSpeed", "Up"):
            self.assertIn(k, rows[0])
