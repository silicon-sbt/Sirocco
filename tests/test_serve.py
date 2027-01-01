import copy
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from contextlib import ExitStack
from unittest import mock

from tests._util import make_profile_yaml
from sirocco import config as config_mod
from sirocco import serve


class AppTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.cfg_path = os.path.join(self.tmp, "config.yaml")
        self.core_exe = os.path.join(self.tmp, "mihomo.exe")
        self.profile = os.path.join(self.tmp, "p.yaml")
        open(self.core_exe, "wb").close()
        with open(self.profile, "w", encoding="utf-8") as f:
            f.write(make_profile_yaml())
        cfg = copy.deepcopy(config_mod.DEFAULTS)
        cfg["network"].update({"interface": "eth0", "console_mac": "E8-A0-CD-D5-56-9B",
                               "console_ip": "192.168.0.240"})
        cfg["mihomo"]["binary"] = self.core_exe
        cfg["mihomo"]["profile"] = self.profile
        cfg["paths"] = {"logs": os.path.join(self.tmp, "logs"),
                        "run": os.path.join(self.tmp, "run"),
                        "sidecar": os.path.join(self.tmp, "run", "mihomo")}
        config_mod.save(self.cfg_path, cfg)
        self.npcap = os.path.join(self.tmp, "wpcap.dll")
        open(self.npcap, "wb").close()
        self._npcap_patch = mock.patch.object(serve, "NPCAP_DLL", self.npcap)
        self._npcap_patch.start()
        self.app = serve.App(cfg_path=self.cfg_path)

    def tearDown(self):
        self._npcap_patch.stop()
        self._tmp.cleanup()

    def _resolved(self, **net_over):
        net = {"interface": "eth0", "pc_ip": "192.168.0.106", "pc_mac": "10-FF-E0-05-09-72",
               "console_mac": "E8-A0-CD-D5-56-9B", "console_ip": "192.168.0.240",
               "gateway": "192.168.0.106", "dns": "192.168.0.106", "router": "192.168.0.1",
               "dns_upstream": "223.5.5.5", "prefix": 24, "mode": "dhcp",
               "subnet_mask": "255.255.255.0", "lease_seconds": 300}
        net.update(net_over)
        return {"network": net,
                "paths": {"logs": os.path.join(self.tmp, "logs"), "run": os.path.join(self.tmp, "run"),
                          "sidecar": os.path.join(self.tmp, "run", "mihomo")},
                "mihomo": {"controller": "127.0.0.1:19090", "mixed_port": 17890,
                           "group": "节点选择", "node": "香港HK-HY2",
                           "profile": self.profile},
                "relay": {"inject_mbps": 24, "socks": "127.0.0.1:17890", "mss": 1460},
                "_mihomo_binary": self.core_exe}

    def _stack(self, resolved=None, adapters=None, profile=None, sub=None, core=None):
        st = ExitStack()
        if resolved is None:
            resolved = self._resolved()
        if adapters is None:
            adapters = [{"name": "eth0", "description": "Realtek", "ip": "192.168.0.106",
                         "mac": "10-FF-E0-05-09-72", "gateway": "192.168.0.1", "link_speed": "100 Mbps"}]
        if profile is None:
            profile = {"mode": "subscription", "path": self.profile, "exists": True,
                       "source": "example.com · 远程订阅", "cached": True}
        if sub is None:
            sub = {"exists": True, "path": self.profile, "source_kind": "url",
                   "source_label": "example.com · 远程订阅", "updated_at": "2026-12-15 19:00:00",
                   "proxies": 34, "groups": 17, "rules": 3877, "bytes": 123}
        if core is None:
            core = {"found": True, "path": self.core_exe, "version": "v1.19.35", "bundled": True,
                    "core_dir": self.tmp, "geodata_ok": True, "geodata_missing": []}
        if isinstance(resolved, Exception):
            st.enter_context(mock.patch.object(self.app, "resolved", side_effect=resolved))
        else:
            if not core.get("found") and resolved.get("_mihomo_binary"):
                resolved = dict(resolved, _mihomo_binary=None)
            st.enter_context(mock.patch.object(self.app, "resolved", return_value=(resolved, [])))
        st.enter_context(mock.patch.object(self.app, "adapters", return_value=adapters))
        st.enter_context(mock.patch.object(serve.config_mod, "find_mihomo_binary", return_value=self.core_exe))
        st.enter_context(mock.patch.object(serve.config_mod, "profile_info", return_value=profile))
        st.enter_context(mock.patch.object(serve.subscription_mod, "info", return_value=sub))
        st.enter_context(mock.patch.object(serve.corefetch, "info", return_value=core))
        st.enter_context(mock.patch.object(serve.config_mod, "detect_verge_subscription", return_value=None))
        st.enter_context(mock.patch.object(serve.netinfo, "detect_conflicts", return_value={
            "dns_hijack": False, "fake_answers": [], "sample": "", "system_proxy": "",
            "tun_adapters": [], "warnings": []}))
        return st


class SetupApiTest(AppTestBase):
    def test_ready_setup(self):
        with self._stack():
            s = self.app.setup()
        self.assertTrue(s["ready"])
        self.assertEqual(s["missing"], [])
        self.assertEqual(s["adapter"]["name"], "eth0")
        self.assertEqual(s["system"]["mihomo"], "v1.19.35")
        self.assertTrue(s["system"]["mihomo_bundled"])
        self.assertEqual(s["console"]["mac"], "E8-A0-CD-D5-56-9B")
        self.assertEqual(s["profile"]["mode"], "subscription")
        self.assertEqual(s["subscription"]["proxies"], 34)

    def test_missing_console_mac(self):
        with self._stack(resolved=self._resolved(console_mac="auto")):
            s = self.app.setup()
        self.assertFalse(s["ready"])
        self.assertIn("console", s["missing"])

    def test_missing_profile(self):
        prof = {"mode": "none", "path": "", "exists": False, "source": "", "cached": False}
        with self._stack(profile=prof):
            s = self.app.setup()
        self.assertFalse(s["ready"])
        self.assertIn("subscription", s["missing"])

    def test_missing_core(self):
        core = {"found": False, "path": "", "version": "", "bundled": False,
                "core_dir": self.tmp, "geodata_ok": False, "geodata_missing": ["Country.mmdb"]}
        with self._stack(core=core):
            s = self.app.setup()
        self.assertFalse(s["ready"])
        self.assertIn("core", s["missing"])

    def test_missing_npcap(self):
        with self._stack(), mock.patch.object(serve, "NPCAP_DLL", os.path.join(self.tmp, "nope.dll")):
            s = self.app.setup()
        self.assertFalse(s["ready"])
        self.assertIn("npcap", s["missing"])

    def test_resolve_error_reported(self):
        with self._stack(resolved=RuntimeError("没有找到可用网卡")):
            s = self.app.setup()
        self.assertIn("没有找到可用网卡", s["resolve_error"])
        self.assertIn("adapter", s["missing"])
        self.assertFalse(s["ready"])

    def test_subscription_source_url_not_returned(self):
        # setup 必须只带脱敏后的订阅标签；即使 info() 里有 source 也不能透出
        sub = {"exists": True, "source": "https://example.com/sub?token=TOPSECRET",
               "source_label": "example.com · 远程订阅", "proxies": 1, "groups": 1, "rules": 1,
               "updated_at": "2026-12-15 19:00:00", "bytes": 1, "source_kind": "url", "path": self.profile}
        with self._stack(sub=sub):
            s = self.app.setup()
        self.assertNotIn("TOPSECRET", json.dumps(s, ensure_ascii=False))
        self.assertNotIn("source", s["subscription"])

    def test_http_setup_endpoint(self):
        server = serve._ExclusiveHTTPServer(("127.0.0.1", 0), serve.make_handler(self.app))
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with self._stack():
                with urllib.request.urlopen("http://127.0.0.1:%d/api/setup" % port, timeout=5) as r:
                    data = json.loads(r.read().decode("utf-8"))
            self.assertTrue(data["ready"])
            self.assertEqual(data["adapter"]["name"], "eth0")
        finally:
            server.shutdown()
            server.server_close()


class UpdateSetupTest(AppTestBase):
    def test_update_console_mac_normalized(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={"stub": True}):
            res = self.app.update_setup({"console_mac": "e8:a0:cd:d5:56:9c", "restart": False})
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertEqual(res["setup"], {"stub": True})
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["console_mac"], "E8-A0-CD-D5-56-9C")

    def test_invalid_mac_rejected(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}):
            with self.assertRaises(RuntimeError):
                self.app.update_setup({"console_mac": "not-a-mac", "restart": False})
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["console_mac"], "E8-A0-CD-D5-56-9B")

    def test_unknown_interface_rejected(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}):
            with self.assertRaises(RuntimeError):
                self.app.update_setup({"interface": "eth9", "restart": False})

    def test_interface_saved(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}, {"name": "eth1"}]), \
             mock.patch.object(self.app, "setup", return_value={}):
            res = self.app.update_setup({"interface": "eth1", "restart": False})
        self.assertTrue(res["changed"])
        self.assertEqual(config_mod.load(self.cfg_path)["network"]["interface"], "eth1")

    def test_import_pasted_subscription(self):
        bundled = os.path.join(self.tmp, "data", "profile.yaml")
        with mock.patch.object(config_mod, "BUNDLED_PROFILE", bundled), \
             mock.patch.object(self.app, "setup", return_value={}):
            res = self.app.update_setup({"subscription_content": make_profile_yaml(), "restart": False})
        self.assertTrue(res["imported"])
        self.assertTrue(os.path.exists(bundled))
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["mihomo"]["subscription"], "")
        self.assertEqual(cfg["mihomo"]["profile"], "auto")

    def test_restart_when_running(self):
        fake_sup = mock.MagicMock()
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup), \
             mock.patch.object(serve.time, "sleep"):
            res = self.app.update_setup({"console_mac": "E8-A0-CD-D5-56-9C"})
        self.assertTrue(res["restarted"])
        fake_sup.stop.assert_called_once()
        fake_sup.start.assert_called_once()

    def test_restart_failure_reported_but_saved(self):
        fake_sup = mock.MagicMock()
        fake_sup.start.side_effect = RuntimeError("mihomo 没起来")
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup), \
             mock.patch.object(serve.time, "sleep"):
            res = self.app.update_setup({"console_mac": "E8-A0-CD-D5-56-9C"})
        self.assertTrue(res["ok"])
        self.assertFalse(res["restarted"])
        self.assertIn("mihomo 没起来", res["restart_error"])
        self.assertEqual(config_mod.load(self.cfg_path)["network"]["console_mac"], "E8-A0-CD-D5-56-9C")


class WorkerTest(AppTestBase):
    def test_discover_worker_success(self):
        found = [{"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo", "source": "arp"}]
        self.app._discover = {"running": True, "done": False, "found": [], "error": "",
                              "stage": "arp", "seconds": 5, "started": 0.0}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.netinfo, "discover_console", return_value=found):
            self.app._discover_worker(5)
        st = self.app.discover_state()
        self.assertFalse(st["running"])
        self.assertTrue(st["done"])
        self.assertEqual(st["stage"], "done")
        self.assertTrue(st["found"][0]["current"])

    def test_discover_worker_all_devices_saved_and_kept(self):
        found = [
            {"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240", "vendor": "Nintendo",
             "source": "arp", "console": True, "online": True},
            {"mac": "bc:54:fc:47:94:6f", "ip": "192.168.0.1", "vendor": "",
             "source": "arp", "console": False, "online": True},
        ]
        self.app._discover = {"running": True, "done": False, "found": [], "error": "",
                              "stage": "arp", "seconds": 5, "started": 0.0, "scanned_at": 0.0}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.netinfo, "discover_console", return_value=[dict(x) for x in found]) as dc:
            self.app._discover_worker(5)
            self.assertTrue(dc.call_args.kwargs["all_devices"])
        st = self.app.discover_state()
        self.assertEqual([x["mac"] for x in st["found"]], ["e8:a0:cd:d5:56:9b", "bc:54:fc:47:94:6f"])
        self.assertTrue(st["found"][0]["current"])
        self.assertFalse(st["found"][1]["current"])
        self.assertGreater(st["scanned_at"], 0)
        self.assertTrue(os.path.exists(self.app.devices_path))
        # 新 App 启动时从 data/devices.json 恢复列表
        with open(self.app.devices_path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(len(saved["found"]), 2)
        self.assertNotIn("current", saved["found"][0])
        app2 = serve.App(cfg_path=self.cfg_path)
        st2 = app2.discover_state()
        self.assertTrue(st2["done"])
        self.assertEqual(len(st2["found"]), 2)
        # 只改主机 MAC：保留设备列表，仅更新 current 标记
        with self._stack(adapters=[{"name": "eth0", "description": "Realtek", "ip": "192.168.0.106",
                                    "mac": "10-FF-E0-05-09-72", "gateway": "192.168.0.1", "link_speed": "100 Mbps"}]):
            self.app.update_setup({"console_mac": "BC-54-FC-47-94-6F", "restart": False})
        st3 = self.app.discover_state()
        self.assertEqual(len(st3["found"]), 2)
        self.assertTrue(st3["found"][1]["current"])
        self.assertFalse(st3["found"][0]["current"])

    def test_interface_change_clears_devices(self):
        self.app._discover["found"] = [{"mac": "e8:a0:cd:d5:56:9b", "ip": "192.168.0.240"}]
        adapters = [
            {"name": "eth0", "description": "Realtek", "ip": "192.168.0.106",
             "mac": "10-FF-E0-05-09-72", "gateway": "192.168.0.1", "link_speed": "100 Mbps"},
            {"name": "eth1", "description": "USB", "ip": "192.168.1.106",
             "mac": "10-FF-E0-05-09-73", "gateway": "192.168.1.1", "link_speed": "100 Mbps"},
        ]
        with self._stack(adapters=adapters):
            self.app.update_setup({"interface": "eth1", "restart": False})
        self.assertEqual(self.app.discover_state()["found"], [])
        self.assertEqual(self.app.discover_state()["scanned_at"], 0.0)

    def test_discover_worker_error(self):
        self.app._discover = {"running": True, "done": False, "found": [], "error": "",
                              "stage": "arp", "seconds": 5, "started": 0.0}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.netinfo, "discover_console", side_effect=RuntimeError("Npcap 打不开")):
            self.app._discover_worker(5)
        st = self.app.discover_state()
        self.assertFalse(st["running"])
        self.assertTrue(st["done"])
        self.assertIn("Npcap 打不开", st["error"])

    def test_core_worker_success(self):
        self.app._core_job = {"running": True, "done": False, "error": "", "message": "",
                              "started": 0.0, "result": None}
        with mock.patch.object(serve.corefetch, "install_core", return_value={"ok": True}):
            self.app._core_worker(False)
        st = self.app.core_state()
        self.assertFalse(st["running"])
        self.assertTrue(st["done"])
        self.assertEqual(st["error"], "")
        self.assertEqual(st["result"], {"ok": True})

    def test_core_worker_error(self):
        self.app._core_job = {"running": True, "done": False, "error": "", "message": "",
                              "started": 0.0, "result": None}
        with mock.patch.object(serve.corefetch, "install_core", side_effect=RuntimeError("网络超时")):
            self.app._core_worker(False)
        st = self.app.core_state()
        self.assertFalse(st["running"])
        self.assertIn("网络超时", st["error"])

    def test_shutdown_stops_components_and_server(self):
        fake_httpd = mock.MagicMock()
        self.app.httpd = fake_httpd
        with mock.patch.object(self.app, "stop_all", return_value={"mihomo": 1}) as stop:
            self.app.shutdown()
        stop.assert_called_once()
        fake_httpd.shutdown.assert_called_once()


class NodeOfflineTest(AppTestBase):
    def test_nodes_offline_falls_back_to_profile(self):
        resolved = self._resolved()
        resolved["mihomo"]["node"] = "HK-HY2"
        with mock.patch.object(self.app, "resolved", return_value=(resolved, [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True), \
             mock.patch.object(serve.mihomo_mod, "proxies", side_effect=OSError("Connection refused")):
            data = self.app.nodes()
        self.assertTrue(data["offline"])
        self.assertEqual(data["error"], "")
        self.assertEqual(data["now"], "HK-HY2")
        self.assertIn("未启动", data["message"])
        self.assertEqual(len(data["nodes"]), 1)
        n = data["nodes"][0]
        self.assertEqual(n["name"], "HK-HY2")
        self.assertEqual(n["protocol"], "Hysteria2")
        self.assertTrue(n["udp_friendly"])
        self.assertTrue(n["selected"])
        self.assertIsNone(n["delay"])

    def test_nodes_offline_without_cache(self):
        resolved = self._resolved()
        resolved["mihomo"]["profile"] = "https://example.com/sub?token=x"
        missing = os.path.join(self.tmp, "no-such-profile.yaml")
        with mock.patch.object(self.app, "resolved", return_value=(resolved, [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True), \
             mock.patch.object(serve.mihomo_mod, "proxies", side_effect=OSError("refused")), \
             mock.patch.object(serve.subscription_mod, "profile_path", return_value=missing):
            data = self.app.nodes()
        self.assertTrue(data["offline"])
        self.assertEqual(data["nodes"], [])
        self.assertIn("订阅缓存", data["message"])

    def test_nodes_offline_skips_controller_probe(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=False), \
             mock.patch.object(serve.mihomo_mod, "proxies", side_effect=AssertionError("不该连控制口")):
            data = self.app.nodes()
        self.assertTrue(data["offline"])
        self.assertEqual(data["error"], "")
        self.assertEqual(len(data["nodes"]), 1)

    def test_nodes_online_uses_controller(self):
        fake = {
            "节点选择": {"name": "节点选择", "type": "Selector", "now": "HK-HY2",
                         "all": ["HK-HY2", "SG-VM"]},
            "HK-HY2": {"name": "HK-HY2", "type": "Hysteria2", "history": [{"delay": 88}]},
            "SG-VM": {"name": "SG-VM", "type": "Vmess", "history": [{"delay": 120}]},
        }
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True), \
             mock.patch.object(serve.mihomo_mod, "proxies", return_value=fake):
            data = self.app.nodes()
        self.assertFalse(data["offline"])
        self.assertEqual(data["now"], "HK-HY2")
        self.assertEqual(data["error"], "")
        by = {n["name"]: n for n in data["nodes"]}
        self.assertEqual(by["HK-HY2"]["delay"], 88)
        self.assertTrue(by["HK-HY2"]["udp_friendly"])
        self.assertTrue(by["HK-HY2"]["selected"])
        self.assertFalse(by["SG-VM"]["udp_friendly"])

    def test_set_node_offline_saves_config(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "select_node", side_effect=OSError("refused")), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=False):
            res = self.app.set_node("HK-HY2")
        self.assertTrue(res["ok"])
        self.assertTrue(res["offline"])
        self.assertEqual(config_mod.load(self.cfg_path)["mihomo"]["node"], "HK-HY2")

    def test_set_node_online_hot_switches(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "select_node", return_value=True) as sel, \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True):
            res = self.app.set_node("HK-HY2")
        self.assertTrue(res["ok"])
        self.assertFalse(res["offline"])
        sel.assert_called_once()
        self.assertEqual(config_mod.load(self.cfg_path)["mihomo"]["node"], "HK-HY2")

    def test_set_node_error_while_running_raises(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "select_node", side_effect=RuntimeError("组里没有节点")), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True):
            with self.assertRaises(RuntimeError):
                self.app.set_node("不存在")
        self.assertEqual(config_mod.load(self.cfg_path)["mihomo"]["node"], "")

    def test_set_node_empty_raises(self):
        with self.assertRaises(RuntimeError):
            self.app.set_node("   ")


class NatTest(AppTestBase):
    def test_nat_offline_raises(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=False):
            with self.assertRaises(RuntimeError):
                self.app.nat_test()

    def test_nat_runs_and_attaches_node(self):
        fake = {"ok": True, "verdict": "cone", "label": "全锥 / 端点无关映射",
                "detail": "4 个服务器返回同一映射", "elapsed_ms": 120,
                "servers_tried": 4, "servers_ok": 4, "note": "近似结果"}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True), \
             mock.patch.object(serve.mihomo_mod, "group_now", return_value="HK-HY2"), \
             mock.patch.object(serve.natcheck, "run", return_value=dict(fake)) as run:
            res = self.app.nat_test()
        run.assert_called_once_with(proxy="127.0.0.1:17890")
        self.assertEqual(res["node"], "HK-HY2")
        self.assertEqual(res["group"], "节点选择")
        self.assertTrue(res["time"])
        self.assertEqual(res["ts"], int(res["ts"]))
        self.assertFalse(hasattr(self.app, "_nat"))  # 不缓存，每次由界面重新测

    def test_nat_without_socks_raises(self):
        resolved = self._resolved()
        resolved["relay"]["socks"] = ""
        with mock.patch.object(self.app, "resolved", return_value=(resolved, [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True):
            with self.assertRaises(RuntimeError):
                self.app.nat_test()

    def test_live_nodes_skip_groups_and_info_nodes(self):
        fake = {"节点选择": {"now": "HK-HY2", "all": ["自动选择", "HK-HY2", "SG-VM", "剩余流量：100 GB"]},
                "自动选择": {"type": "URLTest", "history": []},
                "HK-HY2": {"type": "Hysteria2", "history": [{"delay": 88}]},
                "SG-VM": {"type": "Vmess", "history": []},
                "剩余流量：100 GB": {"type": "Hysteria2", "history": []}}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True), \
             mock.patch.object(serve.mihomo_mod, "proxies", return_value=fake):
            data = self.app.nodes()
        self.assertEqual([n["name"] for n in data["nodes"]], ["HK-HY2", "SG-VM"])
        self.assertNotIn("nat", data)

    def test_set_node_no_nat_cache(self):
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "select_node", return_value=True), \
             mock.patch.object(self.app, "_mihomo_alive", return_value=True):
            res = self.app.set_node("SG-VM")
        self.assertTrue(res["ok"])
        self.assertFalse(hasattr(self.app, "_nat"))


class ManualModeTest(AppTestBase):
    def test_default_setup_reports_dhcp_network(self):
        with self._stack():
            s = self.app.setup()
        self.assertEqual(s["mode"], "dhcp")
        self.assertEqual(s["network"]["mode"], "dhcp")
        self.assertEqual(s["network"]["gateway"], "192.168.0.106")
        self.assertEqual(s["network"]["dns"], "192.168.0.106")
        self.assertEqual(s["network"]["subnet_mask"], "255.255.255.0")
        self.assertEqual(s["network"]["console_ip"], "192.168.0.240")
        self.assertEqual(s["network"]["dns_upstream"], "223.5.5.5")

    def test_manual_setup(self):
        with self._stack(resolved=self._resolved(mode="manual")):
            s = self.app.setup()
        self.assertEqual(s["mode"], "manual")
        self.assertEqual(s["network"]["mode"], "manual")
        self.assertEqual(s["network"]["gateway"], "192.168.0.106")
        self.assertEqual(s["network"]["dns"], "192.168.0.106")
        self.assertTrue(s["ready"])

    def test_update_mode_offline(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=False):
            res = self.app.update_setup({"mode": "manual", "restart": True})
        self.assertTrue(res["changed"])
        self.assertFalse(res["restarted"])
        self.assertEqual(config_mod.load(self.cfg_path)["network"]["mode"], "manual")

    def test_update_mode_invalid(self):
        with self.assertRaises(RuntimeError):
            self.app.update_setup({"mode": "weird", "restart": False})

    def test_update_subnet_mask_and_dns_upstream(self):
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=False):
            res = self.app.update_setup({"subnet_mask": "255.255.0.0", "dns_upstream": "1.1.1.1",
                                         "restart": False})
        self.assertTrue(res["changed"])
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["subnet_mask"], "255.255.0.0")
        self.assertEqual(cfg["network"]["dns_upstream"], "1.1.1.1")

    def test_update_invalid_subnet_mask(self):
        with mock.patch.object(self.app, "_any_running", return_value=False):
            with self.assertRaises(RuntimeError):
                self.app.update_setup({"subnet_mask": "255.0.255.0", "restart": False})

    def test_update_invalid_dns_upstream(self):
        with mock.patch.object(self.app, "_any_running", return_value=False):
            with self.assertRaises(RuntimeError):
                self.app.update_setup({"dns_upstream": "not-an-ip", "restart": False})

    def test_manual_mode_persists_console_ip(self):
        cfg = config_mod.load(self.cfg_path)
        cfg["network"]["console_ip"] = "auto"
        config_mod.save(self.cfg_path, cfg)
        resolved = self._resolved(console_ip="192.168.0.240", mode="manual")
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=False), \
             mock.patch.object(self.app, "resolved", return_value=(resolved, [])):
            res = self.app.update_setup({"mode": "manual", "restart": False})
        self.assertTrue(res["changed"])
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["mode"], "manual")
        self.assertEqual(cfg["network"]["console_ip"], "192.168.0.240")

    def test_mode_switch_uses_fast_dhcp_sync(self):
        fake_sup = mock.MagicMock()
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup):
            res = self.app.update_setup({"mode": "manual"})
        self.assertFalse(res["restarted"])
        self.assertTrue(res["mode_synced"])
        fake_sup.sync_dhcp.assert_called_once_with(force=False)
        fake_sup.stop.assert_not_called()
        fake_sup.start.assert_not_called()

    def test_console_mac_change_still_full_restart(self):
        fake_sup = mock.MagicMock()
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup), \
             mock.patch.object(serve.time, "sleep"):
            res = self.app.update_setup({"console_mac": "E8-A0-CD-D5-56-9C"})
        self.assertTrue(res["restarted"])
        fake_sup.stop.assert_called_once()
        fake_sup.start.assert_called_once()
        fake_sup.sync_dhcp.assert_not_called()

    def test_dhcp_mask_change_restarts_only_racer(self):
        fake_sup = mock.MagicMock()
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup):
            res = self.app.update_setup({"subnet_mask": "255.255.0.0"})
        self.assertFalse(res["restarted"])
        self.assertTrue(res["mode_synced"])
        fake_sup.sync_dhcp.assert_called_once_with(force=True)

    def test_manual_mode_mask_change_does_not_touch_components(self):
        fake_sup = mock.MagicMock()
        cfg = config_mod.load(self.cfg_path)
        cfg["network"]["mode"] = "manual"
        config_mod.save(self.cfg_path, cfg)
        with mock.patch.object(self.app, "adapters", return_value=[{"name": "eth0"}]), \
             mock.patch.object(self.app, "setup", return_value={}), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(mode="manual"), [])), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup):
            res = self.app.update_setup({"subnet_mask": "255.255.0.0"})
        self.assertFalse(res["restarted"])
        self.assertFalse(res["mode_synced"])
        fake_sup.sync_dhcp.assert_not_called()
        fake_sup.stop.assert_not_called()

    def test_discover_worker_manual_skips_dhcp_listen(self):
        self.app._discover = {"running": True, "done": False, "found": [], "error": "",
                              "stage": "arp", "seconds": 5, "started": 0.0}
        with mock.patch.object(self.app, "resolved", return_value=(self._resolved(mode="manual"), [])), \
             mock.patch.object(serve.netinfo, "discover_console", return_value=[]) as dc:
            self.app._discover_worker(5)
        self.assertFalse(dc.call_args.kwargs["listen_dhcp"])


class ConflictApiTest(AppTestBase):
    def test_setup_reports_proxy_conflict(self):
        info = {"dns_hijack": True, "fake_answers": ["28.0.0.230"],
                "sample": "www.baidu.com → 28.0.0.230（经 223.5.5.5）", "system_proxy": "127.0.0.1:7897",
                "tun_adapters": ["28.0.0.2"],
                "warnings": ["检测到 Clash Verge TUN 劫持：请关闭 TUN 模式"]}
        with self._stack(), mock.patch.object(serve.netinfo, "detect_conflicts", return_value=info):
            self.app._conflict_cache = None
            s = self.app.setup()
        self.assertTrue(s["conflicts"]["dns_hijack"])
        self.assertEqual(s["conflicts"]["tun_adapters"], ["28.0.0.2"])
        self.assertTrue(any("TUN" in w for w in s["warnings"]))
        self.assertEqual([h["label"] for h in s["hosts"]], ["主机1"])

    def test_conflict_info_cached_and_reset_by_invalidate(self):
        with self._stack():
            self.app._conflict_cache = None
            with mock.patch.object(serve.netinfo, "detect_conflicts", return_value={"warnings": []}) as dc:
                self.app.conflict_info("223.5.5.5")
                self.app.conflict_info("223.5.5.5")
                self.assertEqual(dc.call_count, 1)
                self.app.invalidate()
                self.app.conflict_info("223.5.5.5")
                self.assertEqual(dc.call_count, 2)

    def test_conflicts_endpoint_is_live_and_clears(self):
        bad = {"dns_hijack": True, "fake_answers": ["28.0.0.8"], "sample": "www.baidu.com → 28.0.0.8",
               "system_proxy": "127.0.0.1:7897", "tun_adapters": ["28.0.0.2"],
               "warnings": ["TUN / DNS 冲突"]}
        good = {"dns_hijack": False, "fake_answers": [], "sample": "", "system_proxy": "127.0.0.1:7897",
                "tun_adapters": [], "warnings": []}
        with self._stack(), mock.patch.object(serve.netinfo, "detect_conflicts", side_effect=[bad, good]) as dc:
            self.app._conflict_cache = None
            first = self.app.conflicts()
            second = self.app.conflicts()
        self.assertTrue(first["ok"])
        self.assertEqual(len(first["conflicts"]["warnings"]), 1)
        self.assertEqual(dc.call_count, 2)  # 实时端点每次都现测，不走 1 秒缓存
        self.assertEqual(second["conflicts"]["warnings"], [])
        self.assertEqual(second["conflicts"]["tun_adapters"], [])
        self.assertIn("checked_at", second)


class ActionApiTest(AppTestBase):
    def _wait_action(self, timeout=4.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if not self.app._action:
                return True
            time.sleep(0.02)
        return False

    def test_start_runs_in_background_and_rejects_overlap(self):
        class FakeSup:
            def __init__(self):
                self.starts = 0

            def start(self, progress=None):
                self.starts += 1
                if progress:
                    progress("刷新订阅")
                time.sleep(0.25)
                return {"pids": {}}

            def stop(self):
                return {}

        fake = FakeSup()
        with self._stack(), mock.patch.object(self.app, "supervisor", return_value=fake):
            # 后台进度消息（刷新订阅 / 启动内核 …）会在 status 里暴露，UI 状态胶囊显示
            self.app._set_action_msg("刷新订阅")
            self.assertEqual(self.app.status()["action_message"], "刷新订阅")
            r1 = self.app.action("start")
            r2 = self.app.action("start")
            self.assertTrue(r1["starting"])
            self.assertEqual(r1["action"], "starting")
            self.assertTrue(r2["busy"])
            self.assertIn("正在启动", r2["error"])
            self.assertTrue(self._wait_action())
            st = self.app.status()
        self.assertEqual(fake.starts, 1)
        self.assertEqual(st["action"], "")
        self.assertEqual(st["action_error"], "")
        self.assertEqual(st["action_message"], "")   # 动作结束后清空
        self.assertFalse(st["running"])

    def test_action_error_exposed_in_status(self):
        class BadSup:
            def start(self, progress=None):
                raise RuntimeError("订阅刷新失败")

        with self._stack(), mock.patch.object(self.app, "supervisor", return_value=BadSup()):
            r = self.app.action("start")
            self.assertTrue(r["starting"])
            self.assertTrue(self._wait_action())
            st = self.app.status()
        self.assertEqual(st["action"], "")
        self.assertEqual(st["action_error"], "订阅刷新失败")

    def test_action_steps_exposed_in_status(self):
        with self._stack():
            self.app._set_action_msg({"steps": ["启动内核", "启动中继"], "step": None})
            st0 = self.app.status()
            self.assertEqual(st0["action_steps"], ["启动内核", "启动中继"])
            self.assertEqual(st0["action_step"], -1)
            self.app._set_action_msg({"steps": ["启动内核", "启动中继"], "step": "启动中继"})
            st1 = self.app.status()
        self.assertEqual(st1["action_message"], "启动中继")
        self.assertEqual(st1["action_step"], 1)

    def test_stop_reports_single_step(self):
        class SlowStop:
            def stop(self):
                time.sleep(0.8)
                return {}

        with self._stack(), mock.patch.object(self.app, "supervisor", return_value=SlowStop()):
            r = self.app.action("stop")
            self.assertEqual(r["action"], "stopping")
            st = self.app.status()
            self.assertEqual(st["action_steps"], ["停止组件"])
            self.assertEqual(st["action_step"], 0)
            self.assertEqual(st["action_message"], "停止组件")
            self.assertTrue(self._wait_action())

    def test_unknown_action(self):
        with self._stack():
            self.assertEqual(self.app.action("nope"), {"error": "unknown action"})


class HostStatusApiTest(AppTestBase):
    def _set_hosts(self, hosts, console=("auto", "auto")):
        cfg = config_mod.load(self.cfg_path)
        cfg["network"]["hosts"] = hosts
        cfg["network"]["console_mac"] = console[0]
        cfg["network"]["console_ip"] = console[1]
        config_mod.save(self.cfg_path, cfg)
        self.app.invalidate()

    def test_live_status_counts_online_cached(self):
        self._set_hosts([
            {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
            {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"},
        ])
        probe = {
            "e8:a0:cd:d5:56:9b": {"state": "cached", "ip_now": "192.168.0.240"},
            "8e:4d:2f:b0:ef:ea": {"state": "online", "ip_now": "192.168.0.200"},
        }
        with self._stack(), mock.patch.object(serve.netinfo, "probe_hosts", return_value=probe) as ph:
            res = self.app.host_status()
        self.assertTrue(res["ok"])
        self.assertEqual(res["online"], 1)
        self.assertEqual(res["total"], 2)
        by = {h["mac"]: h for h in res["hosts"]}
        self.assertEqual(by["8e:4d:2f:b0:ef:ea"]["state"], "online")
        self.assertTrue(by["8e:4d:2f:b0:ef:ea"]["online"])
        self.assertEqual(by["e8:a0:cd:d5:56:9b"]["state"], "cached")
        self.assertTrue(by["e8:a0:cd:d5:56:9b"]["cached"])
        self.assertEqual(by["e8:a0:cd:d5:56:9b"]["label"], "主机1")
        self.assertEqual(ph.call_args[0][0], "eth0")

    def test_status_cached_one_second_and_force_refresh(self):
        self._set_hosts([{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"}])
        probe = {"8e:4d:2f:b0:ef:ea": {"state": "online", "ip_now": "192.168.0.200"}}
        with self._stack(), mock.patch.object(serve.netinfo, "probe_hosts", return_value=probe) as ph:
            r1 = self.app.host_status()
            r2 = self.app.host_status()
            self.assertIs(r1, r2)
            ph.assert_called_once()
            r3 = self.app.host_status(force=True)
            self.assertEqual(ph.call_count, 2)
            self.assertEqual(r3["online"], 1)

    @staticmethod
    def _probe(state):
        return {"8e:4d:2f:b0:ef:ea": {"state": state, "ip_now": "192.168.0.200"}}

    def test_state_change_needs_second_probe_to_confirm(self):
        self._set_hosts([{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"}])
        with self._stack(), mock.patch.object(serve.netinfo, "probe_hosts") as ph:
            ph.side_effect = [self._probe("online")]
            r0 = self.app.host_status()
            self.assertEqual(r0["online"], 1)
            # 一次漏应答（cached）但复测仍 online → 保持 online，不抖
            ph.side_effect = [self._probe("cached"), self._probe("online")]
            r1 = self.app.host_status(force=True)
            self.assertEqual(ph.call_count, 3)
            self.assertEqual(r1["hosts"][0]["state"], "online")
            self.assertEqual(r1["online"], 1)
            # 两次都 cached → 确认离线，才切换
            ph.side_effect = [self._probe("cached"), self._probe("cached")]
            r2 = self.app.host_status(force=True)
            self.assertEqual(ph.call_count, 5)
            self.assertEqual(r2["hosts"][0]["state"], "cached")
            self.assertEqual(r2["online"], 0)

    def test_probe_error_is_reported_not_raised(self):
        self._set_hosts([{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.200"}])
        with self._stack(), mock.patch.object(serve.netinfo, "probe_hosts", side_effect=RuntimeError("npcap down")):
            res = self.app.host_status()
        self.assertFalse(res["ok"])
        self.assertIn("npcap down", res["error"])
        self.assertEqual(res["hosts"], [])

    def test_no_hosts_does_not_probe(self):
        self._set_hosts([])
        with self._stack(), mock.patch.object(serve.netinfo, "probe_hosts") as ph:
            res = self.app.host_status()
        self.assertTrue(res["ok"])
        self.assertEqual(res["total"], 0)
        ph.assert_not_called()


class HostApiTest(AppTestBase):
    def _seed_hosts(self, hosts):
        cfg = config_mod.load(self.cfg_path)
        cfg["network"]["hosts"] = hosts
        if hosts:
            cfg["network"]["console_mac"] = hosts[0]["mac"]
            cfg["network"]["console_ip"] = hosts[0]["ip"]
        else:
            cfg["network"]["console_mac"] = "auto"
            cfg["network"]["console_ip"] = "auto"
        config_mod.save(self.cfg_path, cfg)

    def test_setup_lists_hosts_with_labels(self):
        res = self._resolved()
        res["network"]["hosts"] = [{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                                   {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"}]
        with self._stack(resolved=res):
            s = self.app.setup()
        self.assertEqual([h["label"] for h in s["hosts"]], ["主机1", "主机2"])
        self.assertEqual([h["ip"] for h in s["hosts"]], ["192.168.0.240", "192.168.0.241"])
        self.assertEqual([h["ip"] for h in s["network"]["hosts"]], ["192.168.0.240", "192.168.0.241"])
        self.assertEqual(s["console"]["mac"], "E8-A0-CD-D5-56-9B")

    def test_add_existing_host_is_noop(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        with self._stack():
            res = self.app.host_action({"action": "add", "mac": "e8:a0:cd:d5:56:9b"})
        self.assertTrue(res.get("already"))
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(len(cfg["network"]["hosts"]), 1)

    def test_add_host_allocates_free_ip_and_syncs(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        fake_sup = mock.MagicMock()
        fake_sup.sync_hosts.return_value = {"stopped": False, "pids": {"mihomo": 1, "relay": 2, "dhcp": 3}}
        with self._stack(), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup), \
             mock.patch.object(serve.netinfo, "arp_table", return_value=[]), \
             mock.patch.object(serve.netinfo, "pick_free_ip", return_value="192.168.0.241") as free:
            res = self.app.host_action({"action": "add", "mac": "8e:4d:2f:b0:ef:ea", "ip": "192.168.0.102"})
        self.assertEqual(res["added"], {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"})
        self.assertIn("192.168.0.240", free.call_args.kwargs["exclude"])
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual([h["ip"] for h in cfg["network"]["hosts"]], ["192.168.0.240", "192.168.0.241"])
        self.assertEqual(cfg["network"]["console_mac"], "E8-A0-CD-D5-56-9B")
        fake_sup.sync_hosts.assert_called_once()

    def test_add_host_uses_scanned_reserved_ip(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        with self._stack(), \
             mock.patch.object(self.app, "_any_running", return_value=False), \
             mock.patch.object(serve.netinfo, "arp_table", return_value=[]), \
             mock.patch.object(serve.netinfo, "pick_free_ip", side_effect=AssertionError("应沿用扫描到的保留段 IP")):
            res = self.app.host_action({"action": "add", "mac": "8e:4d:2f:b0:ef:ea", "ip": "192.168.0.245"})
        self.assertEqual(res["added"]["ip"], "192.168.0.245")

    def test_add_host_rejects_pc_and_router(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        with self._stack():
            with self.assertRaises(RuntimeError):
                self.app.host_action({"action": "add", "mac": "10-FF-E0-05-09-72"})
            with mock.patch.object(serve.netinfo, "arp_table", return_value=[
                    {"ip": "192.168.0.1", "mac": "BC-54-FC-47-94-6F", "type": "dynamic"}]):
                with self.assertRaises(RuntimeError):
                    self.app.host_action({"action": "add", "mac": "BC-54-FC-47-94-6F"})

    def test_remove_host_keeps_rest_and_syncs(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                           {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"}])
        fake_sup = mock.MagicMock()
        fake_sup.sync_hosts.return_value = {"stopped": False, "pids": {"mihomo": 1, "relay": 2, "dhcp": 3}}
        with self._stack(), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup):
            res = self.app.host_action({"action": "remove", "mac": "E8-A0-CD-D5-56-9B"})
        self.assertTrue(res["ok"])
        fake_sup.sync_hosts.assert_called_once()
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["hosts"], [{"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"}])
        self.assertEqual(cfg["network"]["console_mac"], "8E-4D-2F-B0-EF-EA")
        self.assertEqual(cfg["network"]["console_ip"], "192.168.0.241")

    def test_remove_last_host_stops_all(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        fake_sup = mock.MagicMock()
        fake_sup.stop.return_value = {"mihomo": 1, "relay": 2, "dhcp": 3}
        with self._stack(), \
             mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup):
            res = self.app.host_action({"action": "remove", "mac": "E8-A0-CD-D5-56-9B"})
        self.assertTrue(res["applied"]["stopped"])
        fake_sup.stop.assert_called_once()
        fake_sup.sync_hosts.assert_not_called()
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["hosts"], [])
        self.assertEqual(cfg["network"]["console_mac"], "auto")
        self.assertEqual(cfg["network"]["console_ip"], "auto")

    def test_remove_missing_host_raises(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
        with self._stack():
            with self.assertRaises(RuntimeError):
                self.app.host_action({"action": "remove", "mac": "8E-4D-2F-B0-EF-EA"})

    def test_update_setup_console_ip_syncs_first_host(self):
        self._seed_hosts([{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                           {"mac": "8E-4D-2F-B0-EF-EA", "ip": "192.168.0.241"}])
        with self._stack():
            self.app.update_setup({"console_ip": "192.168.0.248", "restart": False})
        cfg = config_mod.load(self.cfg_path)
        self.assertEqual(cfg["network"]["console_ip"], "192.168.0.248")
        self.assertEqual([h["ip"] for h in cfg["network"]["hosts"]], ["192.168.0.248", "192.168.0.241"])


class SubscriptionApiTest(AppTestBase):
    def test_sub_action_import_url(self):
        fake = {"active": "x", "items": [{"id": "x", "name": "A", "active": True}]}
        with mock.patch.object(serve.subscription_mod, "import_source", return_value={"ok": True}) as imp, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}) as ap, \
             mock.patch.object(self.app, "invalidate"):
            res = self.app.sub_action({"action": "import_url", "url": "https://example.com/sub?token=x"})
        imp.assert_called_once_with("https://example.com/sub?token=x", cfg_path=self.cfg_path, name=None)
        ap.assert_called_once()
        self.assertTrue(res["ok"])
        self.assertEqual(res["active"], "x")
        self.assertTrue(res["applied"]["reloaded"])

    def test_sub_action_add_variants(self):
        fake = {"active": "x", "items": []}
        for key, val in (("url", "https://example.com/a"), ("file", "C:/a.yaml"), ("content", "proxies: []")):
            with mock.patch.object(serve.subscription_mod, "import_source", return_value={"ok": True}) as imp, \
                 mock.patch.object(serve.subscription_mod, "import_text", return_value={"ok": True}) as imp_t, \
                 mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
                 mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": False, "restarted": False}), \
                 mock.patch.object(self.app, "invalidate"):
                self.app.sub_action({"action": "add", "name": "N", key: val})
            if key == "content":
                imp_t.assert_called_once()
            else:
                imp.assert_called_once()

    def test_sub_action_add_empty_raises(self):
        with self.assertRaises(RuntimeError):
            self.app.sub_action({"action": "add"})

    def test_sub_action_activate(self):
        fake = {"active": "b", "items": []}
        with mock.patch.object(serve.subscription_mod, "activate", return_value={"ok": True}) as act, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}) as ap, \
             mock.patch.object(self.app, "invalidate"):
            res = self.app.sub_action({"action": "activate", "id": "b"})
        act.assert_called_once_with("b", cfg_path=self.cfg_path)
        ap.assert_called_once()
        self.assertEqual(res["active"], "b")

    def test_sub_action_refresh_non_active_no_apply(self):
        fake = {"active": "a", "items": []}
        with mock.patch.object(serve.subscription_mod, "refresh_item", return_value={"ok": True, "active": False}) as ref, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription") as ap, \
             mock.patch.object(self.app, "invalidate"):
            self.app.sub_action({"action": "refresh", "id": "b"})
        ref.assert_called_once_with("b", cfg_path=self.cfg_path, proxy="")
        ap.assert_not_called()

    def test_sub_action_refresh_active_applies(self):
        fake = {"active": "a", "items": []}
        with mock.patch.object(serve.subscription_mod, "refresh_item", return_value={"ok": True, "active": True}), \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}) as ap, \
             mock.patch.object(self.app, "invalidate"):
            self.app.sub_action({"action": "refresh", "id": "a"})
        ap.assert_called_once()

    def test_sub_action_delete(self):
        fake = {"active": "a", "items": [{"id": "a"}]}
        with mock.patch.object(serve.subscription_mod, "delete_item", return_value={"ok": True, "was_active": True}) as dele, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}) as ap, \
             mock.patch.object(self.app, "invalidate"):
            res = self.app.sub_action({"action": "delete", "id": "a"})
        dele.assert_called_once_with("a", cfg_path=self.cfg_path)
        ap.assert_called_once()
        self.assertTrue(res["was_active"])

    def test_sub_action_unknown_raises(self):
        with self.assertRaises(RuntimeError):
            self.app.sub_action({"action": "nope"})

    def test_sub_action_read_file_and_share(self):
        item = {"id": "a", "name": "A", "home_url": "https://a.example/"}
        with mock.patch.object(serve.subscription_mod, "get_item", return_value=item), \
             mock.patch.object(serve.subscription_mod, "read_item_file", return_value="proxies: []\n") as rd:
            res = self.app.sub_action({"action": "read_file", "id": "a"})
        rd.assert_called_once_with("a")
        self.assertEqual(res["text"], "proxies: []\n")
        self.assertEqual(res["name"], "A")
        with mock.patch.object(serve.subscription_mod, "share_item", return_value={"ok": True, "url": "https://x/sub"}):
            res2 = self.app.sub_action({"action": "share", "id": "a"})
        self.assertEqual(res2["url"], "https://x/sub")

    def test_sub_action_open_home_and_file(self):
        item = {"id": "a", "name": "A", "home_url": "https://a.example/"}
        with mock.patch.object(serve.subscription_mod, "get_item", return_value=item), \
             mock.patch.object(serve.webbrowser, "open", return_value=True) as wb:
            res = self.app.sub_action({"action": "open", "id": "a", "what": "home"})
        wb.assert_called_once_with("https://a.example/")
        self.assertEqual(res["opened"], "https://a.example/")
        with mock.patch.object(serve.subscription_mod, "get_item", return_value={"id": "a"}), \
             mock.patch.object(serve.subscription_mod, "item_file_path", return_value=self.cfg_path), \
             mock.patch.object(serve.os, "startfile", create=True) as sf:
            res2 = self.app.sub_action({"action": "open", "id": "a", "what": "file"})
        sf.assert_called_once_with(self.cfg_path)
        self.assertEqual(res2["opened"], self.cfg_path)
        with mock.patch.object(serve.subscription_mod, "get_item", return_value={"id": "a", "home_url": ""}):
            with self.assertRaises(RuntimeError):
                self.app.sub_action({"action": "open", "id": "a", "what": "home"})

    def test_sub_action_edit_info(self):
        fake = {"active": "a", "items": [{"id": "a", "name": "新名字", "active": True}]}
        with mock.patch.object(serve.subscription_mod, "update_item_info", return_value={"ok": True, "item": fake["items"][0]}) as upd, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription") as ap:
            res = self.app.sub_action({"action": "edit_info", "id": "a", "name": "新名字", "home_url": "https://h/"})
        upd.assert_called_once_with("a", name="新名字", home_url="https://h/")
        ap.assert_not_called()
        self.assertEqual(res["item"]["name"], "新名字")

    def test_sub_action_save_file_active_apply(self):
        fake = {"active": "a", "items": [{"id": "a", "active": True}]}
        with mock.patch.object(serve.subscription_mod, "save_item_file", return_value={"ok": True, "active": True}) as sv, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}) as ap, \
             mock.patch.object(self.app, "refresh_resolved_profile"):
            res = self.app.sub_action({"action": "save_file", "id": "a", "text": "proxies: []"})
        sv.assert_called_once_with("a", "proxies: []", cfg_path=self.cfg_path)
        ap.assert_called_once()
        self.assertTrue(res["edited"])

    def test_sub_action_save_file_inactive_no_apply(self):
        fake = {"active": "a", "items": []}
        with mock.patch.object(serve.subscription_mod, "save_item_file", return_value={"ok": True, "active": False}), \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "apply_subscription") as ap, \
             mock.patch.object(self.app, "refresh_resolved_profile"):
            self.app.sub_action({"action": "save_file", "id": "b", "text": "proxies: []"})
        ap.assert_not_called()

    def test_sub_action_refresh_proxy_passes_socks(self):
        fake = {"active": "a", "items": []}
        with mock.patch.object(serve.subscription_mod, "refresh_item", return_value={"ok": True, "active": True}) as ref, \
             mock.patch.object(serve.subscription_mod, "list_all", return_value=fake), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(self.app, "apply_subscription", return_value={"reloaded": True, "restarted": False}), \
             mock.patch.object(self.app, "refresh_resolved_profile"):
            res = self.app.sub_action({"action": "refresh", "id": "a", "proxy": True})
        self.assertTrue(ref.call_args.kwargs["proxy"])
        self.assertTrue(res["proxied"])

    def test_apply_subscription_hot_reload(self):
        with mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "prepare", return_value=("/tmp/sidecar.yaml", {})), \
             mock.patch.object(serve.mihomo_mod, "api", return_value="") as api, \
             mock.patch.object(serve.mihomo_mod, "select_node", return_value=True) as sel:
            res = self.app.apply_subscription()
        self.assertTrue(res["reloaded"])
        self.assertFalse(res["restarted"])
        api.assert_called_once()
        self.assertIn("/configs?force=true", api.call_args[0][1])
        sel.assert_called_once()

    def test_apply_subscription_falls_back_to_restart(self):
        fake_sup = mock.MagicMock()
        with mock.patch.object(self.app, "_any_running", return_value=True), \
             mock.patch.object(self.app, "resolved", return_value=(self._resolved(), [])), \
             mock.patch.object(serve.mihomo_mod, "prepare", return_value=("/tmp/sidecar.yaml", {})), \
             mock.patch.object(serve.mihomo_mod, "api", side_effect=OSError("refused")), \
             mock.patch.object(serve.sup_mod, "Supervisor", return_value=fake_sup), \
             mock.patch.object(serve.time, "sleep"):
            res = self.app.apply_subscription()
        self.assertFalse(res["reloaded"])
        self.assertTrue(res["restarted"])
        fake_sup.stop.assert_called_once()
        fake_sup.start.assert_called_once()

    def test_apply_subscription_skips_when_stopped(self):
        with mock.patch.object(self.app, "_any_running", return_value=False):
            res = self.app.apply_subscription()
        self.assertEqual(res, {"reloaded": False, "restarted": False})


if __name__ == "__main__":
    unittest.main()


class ResolvedCacheTest(AppTestBase):
    """长时间空闲后缓存过期：不能把请求卡在 PowerShell 上（“接口未响应”回归测试）。"""

    def test_stale_cache_returns_old_value_and_refreshes_in_background(self):
        old = self._resolved(console_mac="E8-A0-CD-D5-56-9B")
        new = self._resolved(console_mac="AA-BB-CC-DD-EE-FF")
        calls = []
        started = threading.Event()
        release = threading.Event()

        def fake(cfg, allow_missing_console=False):
            calls.append(1)
            started.set()
            release.wait(2)
            return new, []

        self.app._cache = (old, [])
        self.app._cache_ts = 0.0  # 过期
        with mock.patch.object(serve.config_mod, "resolve", side_effect=fake), \
             mock.patch.object(serve.config_mod, "find_mihomo_binary", return_value=self.core_exe):
            t0 = time.time()
            got, _ = self.app.resolved()
            self.assertLess(time.time() - t0, 0.3)              # 立即返回旧值
            self.assertEqual(got["network"]["console_mac"], "E8-A0-CD-D5-56-9B")
            self.assertTrue(started.wait(2))                     # 后台刷新已开始
            release.set()
            for _ in range(200):
                if self.app._cache[0]["network"]["console_mac"] == "AA-BB-CC-DD-EE-FF":
                    break
                time.sleep(0.01)
            self.assertEqual(self.app._cache[0]["network"]["console_mac"], "AA-BB-CC-DD-EE-FF")
            self.assertEqual(len(calls), 1)                      # 只刷新一次

    def test_cold_concurrent_resolve_is_single_flight(self):
        calls = []
        gate = threading.Event()

        def fake(cfg, allow_missing_console=False):
            calls.append(1)
            gate.wait(3)
            return self._resolved(), []

        self.app._cache = None
        self.app._cache_ts = 0.0
        out = []
        with mock.patch.object(serve.config_mod, "resolve", side_effect=fake), \
             mock.patch.object(serve.config_mod, "find_mihomo_binary", return_value=self.core_exe):
            def worker():
                out.append(self.app.resolved()[0]["network"]["console_mac"])
            ths = [threading.Thread(target=worker) for _ in range(5)]
            for t in ths:
                t.start()
            time.sleep(0.15)
            gate.set()
            for t in ths:
                t.join(4)
        self.assertEqual(len(calls), 1)                          # 5 个并发只跑一次 resolve
        self.assertEqual(len(out), 5)

    def test_fresh_resolve_waits_for_new_value(self):
        new = self._resolved(console_mac="AA-BB-CC-DD-EE-FF")
        self.app._cache = (self._resolved(console_mac="E8-A0-CD-D5-56-9B"), [])
        self.app._cache_ts = 0.0
        with mock.patch.object(serve.config_mod, "resolve", return_value=(new, [])), \
             mock.patch.object(serve.config_mod, "find_mihomo_binary", return_value=self.core_exe):
            got, _ = self.app.resolved(fresh=True)
        self.assertEqual(got["network"]["console_mac"], "AA-BB-CC-DD-EE-FF")


class StatusFastPathTest(AppTestBase):
    def test_status_skips_controller_when_mihomo_not_running(self):
        with self._stack():
            resolved, _ = self.app.resolved()
            sup = serve.sup_mod.Supervisor(resolved)
            with mock.patch.object(serve.sup_mod.mihomo_mod, "group_now",
                                   side_effect=AssertionError("group_now must be skipped when mihomo is down")):
                st = sup.status()
        self.assertEqual(st["node"]["now"], "")
        self.assertFalse(st["components"][0]["alive"])

    def test_npcap_install_endpoint_reports_already_when_present(self):
        with self._stack():
            res = self.app.start_npcap_install()
        self.assertTrue(res.get("already"))


class OpenTargetTest(AppTestBase):
    def test_open_url_whitelist_only(self):
        with self._stack(), mock.patch.object(serve.webbrowser, "open") as mopen:
            r = self.app.open_target("release")
            self.assertTrue(r["ok"])
            self.assertIn("github.com/silicon-sbt/Sirocco/releases", r["opened"])
            mopen.assert_called_once()
            with self.assertRaises(RuntimeError):
                self.app.open_target("calc.exe")
            with self.assertRaises(RuntimeError):
                self.app.open_target("https://evil.example/")

    def test_open_folder_uses_startfile(self):
        with self._stack(), mock.patch.object(serve.os, "startfile", create=True) as mstart:
            r = self.app.open_target("logs")
        self.assertTrue(r["ok"])
        self.assertEqual(r["opened"], os.path.join(self.tmp, "logs"))
        mstart.assert_called_once()

    def test_setup_exposes_version(self):
        with self._stack():
            s = self.app.setup()
        self.assertEqual(s["version"], serve.APP_VERSION)
