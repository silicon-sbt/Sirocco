import os
import unittest

from tests._util import ROOT
from sirocco import supervisor as sup


def _cfg(socks="127.0.0.1:17890"):
    return {
        "network": {
            "interface": "以太网", "pc_ip": "192.168.0.106", "pc_mac": "10-FF-E0-05-09-72",
            "console_mac": "E8-A0-CD-D5-56-9B", "console_ip": "192.168.0.240",
            "gateway": "192.168.0.106", "dns": "192.168.0.106",
            "dns_upstream": "223.5.5.5", "subnet_mask": "255.255.255.0", "lease_seconds": 300,
        },
        "relay": {"socks": socks, "inject_mbps": 24, "mss": 1460},
        "paths": {"logs": os.path.join(ROOT, "logs"), "run": os.path.join(ROOT, "run"),
                  "sidecar": os.path.join(ROOT, "run", "mihomo")},
    }


def _arg(argv, flag):
    return argv[argv.index(flag) + 1]


class OrphanTest(unittest.TestCase):
    def test_orphan_filter_only_matches_our_processes(self):
        # 用实际仓库根路径拼命令行（CI 上仓库不在 E:\code\加速器，写死会挂）
        root = sup.ROOT
        side = os.path.join(root, "run", "mihomo")
        relay = os.path.join(root, "tools", "datapath", "gateway_relay5.py")
        dhcp = os.path.join(root, "tools", "dhcp-race", "dhcp_racer_fast.py")
        mihomo = os.path.join(root, "core", "mihomo.exe")
        sirocco = os.path.join(root, "sirocco.py")
        other = os.path.join(root, "tools", "other.py")
        lines = [
            "111|pythonw.exe|C:\\Python312\\pythonw.exe %s --iface 以太网 --pc-ip 192.168.0.106" % relay,
            "112|pythonw.exe|C:\\Python312\\pythonw.exe %s --iface 以太网" % dhcp,
            "113|mihomo.exe|%s -d %s" % (mihomo, side),
            r"114|verge-mihomo.exe|C:\Program Files\Clash Verge\verge-mihomo.exe -d C:\Users\Test\AppData\Roaming\verge",
            "115|pythonw.exe|C:\\Python312\\pythonw.exe %s serve --port 18765" % sirocco,
            r"116|pythonw.exe|D:\other\gateway_relay5.py --iface x",
            "117|pythonw.exe|C:\\Python312\\pythonw.exe %s" % other,
            "bad|line",
        ]
        self.assertEqual(sup.orphan_filter(lines, root, side),
                         [(111, "relay"), (112, "dhcp"), (113, "mihomo")])
        self.assertEqual(sup.orphan_filter(lines, root, side, ("dhcp",)), [(112, "dhcp")])
        self.assertEqual(sup.orphan_filter(lines, root, side, ("relay",)), [(111, "relay")])
        self.assertEqual(sup.orphan_filter(lines, root, side, ("mihomo",)), [(113, "mihomo")])
        self.assertEqual(sup.orphan_filter([], root, side), [])


class ComponentTest(unittest.TestCase):
    def test_component_names(self):
        self.assertEqual(sup.component_names("dhcp"), ["mihomo", "relay", "dhcp"])
        self.assertEqual(sup.component_names(None), ["mihomo", "relay", "dhcp"])
        self.assertEqual(sup.component_names("manual"), ["mihomo", "relay"])

    def test_status_components_follow_mode(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg()
            cfg["network"]["mode"] = "manual"
            cfg["mihomo"] = {"controller": "127.0.0.1:19090", "group": "节点选择", "node": ""}
            cfg["paths"] = {"logs": os.path.join(tmp, "logs"), "run": os.path.join(tmp, "run"),
                            "sidecar": os.path.join(tmp, "run", "mihomo")}
            s = sup.Supervisor(cfg)
            with mock.patch.object(sup, "port_open", return_value=False), \
                 mock.patch.object(sup.mihomo_mod, "group_now", return_value=""):
                st = s.status()
            self.assertEqual(st["mode"], "manual")
            self.assertEqual([c["component"] for c in st["components"]], ["mihomo", "relay"])
            cfg["network"]["mode"] = "dhcp"
            s2 = sup.Supervisor(cfg)
            with mock.patch.object(sup, "port_open", return_value=False), \
                 mock.patch.object(sup.mihomo_mod, "group_now", return_value=""):
                st2 = s2.status()
            self.assertEqual([c["component"] for c in st2["components"]], ["mihomo", "relay", "dhcp"])


class RelayCommandTest(unittest.TestCase):
    def test_basic_args(self):
        argv = sup.relay_command(_cfg())
        self.assertIn("gateway_relay5.py", argv[1])
        self.assertEqual(_arg(argv, "--iface"), "以太网")
        self.assertEqual(_arg(argv, "--pc-mac"), "10-FF-E0-05-09-72")
        self.assertEqual(_arg(argv, "--pc-ip"), "192.168.0.106")
        self.assertEqual(_arg(argv, "--switch-mac"), "E8-A0-CD-D5-56-9B")
        self.assertEqual(_arg(argv, "--switch-ip"), "192.168.0.240")
        self.assertEqual(_arg(argv, "--dns-upstream"), "223.5.5.5")
        self.assertEqual(_arg(argv, "--inject-mbps"), "24")
        self.assertEqual(_arg(argv, "--socks"), "127.0.0.1:17890")
        self.assertEqual(_arg(argv, "--log"), os.path.join(ROOT, "logs", "relay.log"))

    def test_no_socks_when_empty(self):
        argv = sup.relay_command(_cfg(socks=""))
        self.assertNotIn("--socks", argv)

    def test_does_not_use_powershell(self):
        joined = " ".join(sup.relay_command(_cfg())).lower()
        self.assertNotIn("powershell", joined)
        self.assertNotIn("cmd.exe", joined)


class RacerCommandTest(unittest.TestCase):
    def test_basic_args(self):
        argv = sup.racer_command(_cfg())
        self.assertIn("dhcp_racer_fast.py", argv[1])
        self.assertEqual(_arg(argv, "--iface"), "以太网")
        self.assertEqual(_arg(argv, "--pc-ip"), "192.168.0.106")
        self.assertEqual(_arg(argv, "--pc-mac"), "10-FF-E0-05-09-72")
        self.assertEqual(_arg(argv, "--switch-mac"), "E8-A0-CD-D5-56-9B")
        self.assertEqual(_arg(argv, "--offer-ip"), "192.168.0.240")
        self.assertEqual(_arg(argv, "--gateway"), "192.168.0.106")
        self.assertEqual(_arg(argv, "--dns"), "192.168.0.106")
        self.assertEqual(_arg(argv, "--mask"), "255.255.255.0")
        self.assertEqual(_arg(argv, "--lease"), "300")
        self.assertEqual(_arg(argv, "--log"), os.path.join(ROOT, "logs", "dhcp.log"))

    def test_mac_dash(self):
        self.assertEqual(sup.mac_dash("e8:a0:cd:d5:56:9b"), "E8-A0-CD-D5-56-9B")
        self.assertEqual(sup.mac_dash("E8-A0-CD-D5-56-9B"), "E8-A0-CD-D5-56-9B")


class MultiHostCommandTest(unittest.TestCase):
    def _cfg2(self):
        cfg = _cfg()
        cfg["network"]["hosts"] = [
            {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
            {"mac": "8e-4d-2f-b0-ef-ea", "ip": "192.168.0.241"},
        ]
        return cfg

    def test_relay_multi_hosts_arg(self):
        argv = sup.relay_command(self._cfg2())
        self.assertIn("--hosts", argv)
        h = _arg(argv, "--hosts")
        self.assertEqual(h, "E8-A0-CD-D5-56-9B=192.168.0.240,8E-4D-2F-B0-EF-EA=192.168.0.241")
        self.assertEqual(_arg(argv, "--switch-mac"), "E8-A0-CD-D5-56-9B")
        self.assertEqual(_arg(argv, "--switch-ip"), "192.168.0.240")

    def test_racer_multi_hosts_arg(self):
        argv = sup.racer_command(self._cfg2())
        self.assertIn("--hosts", argv)
        self.assertEqual(_arg(argv, "--hosts"), "E8-A0-CD-D5-56-9B=192.168.0.240,8E-4D-2F-B0-EF-EA=192.168.0.241")
        self.assertEqual(_arg(argv, "--offer-ip"), "192.168.0.240")

    def test_single_host_keeps_legacy_args_only(self):
        self.assertNotIn("--hosts", sup.relay_command(_cfg()))
        self.assertNotIn("--hosts", sup.racer_command(_cfg()))


class KillOrphansTest(unittest.TestCase):
    def test_kill_orphans_kills_only_our_processes(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _cfg()
            cfg["mihomo"] = {"controller": "127.0.0.1:19090", "group": "节点选择", "node": ""}
            cfg["paths"] = {"logs": os.path.join(tmp, "logs"), "run": os.path.join(tmp, "run"),
                            "sidecar": os.path.join(tmp, "run", "mihomo")}
            s = sup.Supervisor(cfg)
            root = sup.ROOT
            relay = os.path.join(root, "tools", "datapath", "gateway_relay5.py")
            dhcp = os.path.join(root, "tools", "dhcp-race", "dhcp_racer_fast.py")
            mihomo = os.path.join(root, "core", "mihomo.exe")
            sirocco = os.path.join(root, "sirocco.py")
            lines = [
                "901|pythonw.exe|C:\\Py\\pythonw.exe %s --iface 以太网" % relay,
                "902|pythonw.exe|C:\\Py\\pythonw.exe %s --iface 以太网" % dhcp,
                "903|mihomo.exe|%s -d %s" % (mihomo, os.path.join(tmp, "run", "mihomo")),
                r"904|verge-mihomo.exe|C:\Program Files\Clash Verge\verge-mihomo.exe -d C:\Users\Test\AppData\Roaming\verge",
                "905|pythonw.exe|C:\\Py\\pythonw.exe %s serve --port 18765" % sirocco,
            ]
            with mock.patch.object(s, "_list_processes", return_value=lines), \
                 mock.patch.object(sup, "_kill_tree") as kill, \
                 mock.patch.object(s, "_append_log"):
                got = s.kill_orphans()
            self.assertEqual(sorted(got), [(901, "relay"), (902, "dhcp"), (903, "mihomo")])
            self.assertEqual(sorted(c.args[0] for c in kill.call_args_list), [901, 902, 903])


class SyncHostsTest(unittest.TestCase):
    def _sup(self, tmp, hosts):
        cfg = _cfg()
        cfg["network"]["hosts"] = hosts
        if not hosts:
            cfg["network"]["console_mac"] = "auto"
            cfg["network"]["console_ip"] = "auto"
        cfg["network"]["mode"] = "dhcp"
        cfg["mihomo"] = {"controller": "127.0.0.1:19090", "group": "节点选择", "node": ""}
        cfg["paths"] = {"logs": os.path.join(tmp, "logs"), "run": os.path.join(tmp, "run"),
                        "sidecar": os.path.join(tmp, "run", "mihomo")}
        s = sup.Supervisor(cfg)
        s._list_processes = lambda: []  # 单测不扫真实进程（否则会看到本机正在跑的 relay/dhcp）
        return s

    def test_restarts_relay_and_dhcp_only(self):
        import tempfile
        from unittest import mock
        hosts = [{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                 {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"}]
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, hosts)
            child1 = mock.MagicMock(pid=801)
            child2 = mock.MagicMock(pid=802)
            with mock.patch.object(s, "running_pids", side_effect=lambda: {"mihomo": 1, "relay": 2, "dhcp": 3}), \
                 mock.patch.object(sup, "_kill_tree") as kill, \
                 mock.patch.object(s, "_spawn", side_effect=[(child1, "relay.log"), (child2, "dhcp.log")]) as spawn, \
                 mock.patch.object(s, "_wait_log", return_value=True), \
                 mock.patch.object(s, "_save_pids") as save, \
                 mock.patch.object(s, "_append_log"), \
                 mock.patch.object(sup.time, "sleep"):
                res = s.sync_hosts()
            self.assertFalse(res["stopped"])
            self.assertEqual(sorted(c.args[0] for c in kill.call_args_list), [2, 3])
            self.assertEqual([c.args[0] for c in spawn.call_args_list], ["relay", "dhcp"])
            save.assert_called_with({"mihomo": 1, "relay": 801, "dhcp": 802})
            self.assertNotIn(1, [c.args[0] for c in kill.call_args_list])  # mihomo 没动

    def test_no_hosts_stops_all(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, [])
            with mock.patch.object(s, "stop", return_value={"mihomo": 1}) as stop:
                res = s.sync_hosts()
            stop.assert_called_once()
            self.assertTrue(res["stopped"])

    def test_not_running_is_noop(self):
        import tempfile
        from unittest import mock
        hosts = [{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}]
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, hosts)
            with mock.patch.object(s, "running_pids", return_value={}), \
                 mock.patch.object(s, "_spawn") as spawn:
                res = s.sync_hosts()
            self.assertEqual(res["note"], "not-running")
            spawn.assert_not_called()


class SyncDhcpTest(unittest.TestCase):
    def _sup(self, tmp, mode):
        cfg = _cfg()
        cfg["network"]["mode"] = mode
        cfg["mihomo"] = {"controller": "127.0.0.1:19090", "group": "节点选择", "node": ""}
        cfg["paths"] = {"logs": os.path.join(tmp, "logs"), "run": os.path.join(tmp, "run"),
                        "sidecar": os.path.join(tmp, "run", "mihomo")}
        s = sup.Supervisor(cfg)
        s._list_processes = lambda: []  # 单测不扫真实进程
        return s

    def test_manual_stops_existing_racer(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, "manual")
            with mock.patch.object(s, "running_pids", return_value={"mihomo": 1, "relay": 2, "dhcp": 3}), \
                 mock.patch.object(sup, "_kill_tree") as kill, \
                 mock.patch.object(s, "_save_pids") as save, \
                 mock.patch.object(s, "_append_log"):
                res = s.sync_dhcp()
            self.assertEqual(res, {"dhcp": False})
            kill.assert_called_once_with(3)
            save.assert_called_once_with({"mihomo": 1, "relay": 2})

    def test_manual_no_racer_is_noop(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, "manual")
            with mock.patch.object(s, "running_pids", return_value={"mihomo": 1, "relay": 2}), \
                 mock.patch.object(sup, "_kill_tree") as kill, \
                 mock.patch.object(s, "_save_pids") as save:
                res = s.sync_dhcp()
            self.assertEqual(res, {"dhcp": False})
            kill.assert_not_called()
            save.assert_not_called()

    def test_dhcp_starts_racer_when_missing(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, "dhcp")
            child = mock.MagicMock(pid=999)
            with mock.patch.object(s, "running_pids", return_value={"mihomo": 1, "relay": 2}), \
                 mock.patch.object(s, "_spawn", return_value=(child, "dhcp.log")) as spawn, \
                 mock.patch.object(s, "_wait_log", return_value=True), \
                 mock.patch.object(s, "_save_pids") as save, \
                 mock.patch.object(s, "_append_log"):
                res = s.sync_dhcp()
            self.assertEqual(res, {"dhcp": True})
            spawn.assert_called_once()
            self.assertEqual(spawn.call_args[0][0], "dhcp")
            save.assert_called_once_with({"mihomo": 1, "relay": 2, "dhcp": 999})

    def test_dhcp_existing_racer_kept(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, "dhcp")
            with mock.patch.object(s, "running_pids", return_value={"mihomo": 1, "relay": 2, "dhcp": 3}), \
                 mock.patch.object(s, "_spawn") as spawn:
                res = s.sync_dhcp()
            self.assertEqual(res, {"dhcp": True})
            spawn.assert_not_called()

    def test_dhcp_force_restarts_racer(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            s = self._sup(tmp, "dhcp")
            child = mock.MagicMock(pid=999)
            with mock.patch.object(s, "running_pids", side_effect=lambda: {"mihomo": 1, "relay": 2, "dhcp": 3}), \
                 mock.patch.object(sup, "_kill_tree") as kill, \
                 mock.patch.object(s, "_spawn", return_value=(child, "dhcp.log")) as spawn, \
                 mock.patch.object(s, "_wait_log", return_value=True), \
                 mock.patch.object(s, "_save_pids") as save, \
                 mock.patch.object(s, "_append_log"), \
                 mock.patch.object(sup.time, "sleep"):
                res = s.sync_dhcp(force=True)
            self.assertEqual(res, {"dhcp": True})
            kill.assert_called_once_with(3)
            spawn.assert_called_once()
            save.assert_called_with({"mihomo": 1, "relay": 2, "dhcp": 999})


if __name__ == "__main__":
    unittest.main()
