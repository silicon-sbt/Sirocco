import copy
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import yaml

from tests._util import make_profile_yaml
from sirocco import mihomo


def _resolved(tmp, profile):
    return {
        "mihomo": {"profile": profile, "mixed_port": 17890, "controller": "127.0.0.1:19090",
                   "group": "节点选择", "node": "HK-HY2"},
        "paths": {"sidecar": os.path.join(tmp, "sidecar")},
    }


class BuildConfigTest(unittest.TestCase):
    def test_overrides_and_preserves(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "profile.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write(make_profile_yaml("tun:\n  enable: true\ndns:\n  enable: true\n"))
            data = mihomo.build_config(_resolved(tmp, p))
        self.assertEqual(data["mixed-port"], 17890)
        self.assertFalse(data["allow-lan"])
        self.assertEqual(data["external-controller"], "127.0.0.1:19090")
        self.assertEqual(data["secret"], "")
        self.assertEqual(data["mode"], "rule")
        self.assertNotIn("tun", data)
        self.assertEqual(data["sniffer"]["override-destination"], False)
        self.assertEqual(data["dns"], {"enable": False})
        self.assertEqual(data["profile"], {"store-selected": True})
        self.assertEqual(len(data["proxies"]), 1)
        self.assertEqual(data["proxy-groups"][0]["name"], "节点选择")
        self.assertEqual(len(data["rules"]), 1)

    def test_rejects_profile_without_proxies(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "profile.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write("rules:\n  - MATCH,DIRECT\n")
            with self.assertRaises(RuntimeError):
                mihomo.build_config(_resolved(tmp, p))

    def test_missing_profile_raises(self):
        with self.assertRaises(RuntimeError):
            mihomo.build_config(_resolved(tempfile.gettempdir(), os.path.join(tempfile.gettempdir(), "nope.yaml")))

    def test_auto_profile_raises(self):
        with self.assertRaises(RuntimeError):
            mihomo.build_config(_resolved(tempfile.gettempdir(), "auto"))


class PrepareTest(unittest.TestCase):
    def test_prepare_writes_config_and_copies_geodata(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = os.path.join(tmp, "profile.yaml")
            with open(prof, "w", encoding="utf-8") as f:
                f.write(make_profile_yaml())
            geo = os.path.join(tmp, "geo")
            os.makedirs(geo)
            for name in ("Country.mmdb", "geoip.dat", "geosite.dat", "ASN.mmdb"):
                with open(os.path.join(geo, name), "wb") as f:
                    f.write(b"geo-" + name.encode())
            resolved = _resolved(tmp, prof)
            with mock.patch.object(mihomo, "geodata_candidates", return_value=[geo]):
                cfg_path, data = mihomo.prepare(resolved)
            self.assertEqual(cfg_path, os.path.join(tmp, "sidecar", "config.yaml"))
            self.assertTrue(os.path.exists(cfg_path))
            self.assertFalse(os.path.exists(cfg_path + ".tmp"))
            sidecar = resolved["paths"]["sidecar"]
            for name in ("Country.mmdb", "geoip.dat", "geosite.dat", "ASN.mmdb"):
                with open(os.path.join(sidecar, name), "rb") as f:
                    self.assertEqual(f.read(), b"geo-" + name.encode())
            with open(cfg_path, "r", encoding="utf-8") as f:
                loaded = yaml.safe_load(f)
            self.assertEqual(loaded["mixed-port"], 17890)
            self.assertEqual(len(loaded["proxies"]), 1)

    def test_prepare_keeps_existing_sidecar_geodata(self):
        with tempfile.TemporaryDirectory() as tmp:
            prof = os.path.join(tmp, "profile.yaml")
            with open(prof, "w", encoding="utf-8") as f:
                f.write(make_profile_yaml())
            sidecar = os.path.join(tmp, "sidecar")
            os.makedirs(sidecar)
            with open(os.path.join(sidecar, "Country.mmdb"), "wb") as f:
                f.write(b"local")
            geo = os.path.join(tmp, "geo")
            os.makedirs(geo)
            with open(os.path.join(geo, "Country.mmdb"), "wb") as f:
                f.write(b"src")
            resolved = _resolved(tmp, prof)
            with mock.patch.object(mihomo, "geodata_candidates", return_value=[geo]):
                mihomo.prepare(resolved)
            with open(os.path.join(sidecar, "Country.mmdb"), "rb") as f:
                self.assertEqual(f.read(), b"local")


class _FakeController:
    def __init__(self):
        self.group_now = "自动选择"
        self.puts = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj):
                body = json.dumps(obj, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/proxies":
                    self._send({"proxies": {
                        "香港HK-HY2": {"name": "香港HK-HY2", "type": "Hysteria2"},
                        "新加坡SG": {"name": "新加坡SG", "type": "Vmess"},
                        "节点选择": {"name": "节点选择", "type": "Selector",
                                    "now": outer.group_now, "all": ["自动选择", "香港HK-HY2"]},
                    }})
                elif self.path == "/proxies/%E8%8A%82%E7%82%B9%E9%80%89%E6%8B%A9":
                    self._send({"name": "节点选择", "now": outer.group_now, "all": ["自动选择", "香港HK-HY2"]})
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_PUT(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode() or "{}")
                outer.puts.append(body)
                if body.get("name") in ("自动选择", "香港HK-HY2"):
                    outer.group_now = body["name"]
                self.send_response(204)
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.addr = "127.0.0.1:%d" % self.httpd.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


class ControllerTest(unittest.TestCase):
    def test_select_node_and_group_now(self):
        with _FakeController() as c:
            self.assertEqual(mihomo.group_now(c.addr, "节点选择"), "自动选择")
            self.assertTrue(mihomo.select_node(c.addr, "节点选择", "香港HK-HY2"))
            self.assertEqual(c.puts, [{"name": "香港HK-HY2"}])
            self.assertEqual(mihomo.group_now(c.addr, "节点选择"), "香港HK-HY2")
            # 已经选中时不再发 PUT
            self.assertTrue(mihomo.select_node(c.addr, "节点选择", "香港HK-HY2"))
            self.assertEqual(len(c.puts), 1)

    def test_select_node_missing_raises(self):
        with _FakeController() as c:
            with self.assertRaises(RuntimeError):
                mihomo.select_node(c.addr, "节点选择", "不存在的节点", retries=1)

    def test_node_protocols(self):
        with _FakeController() as c:
            protos = mihomo.node_protocols(c.addr)
        self.assertEqual(protos.get("香港HK-HY2"), "Hysteria2")
        self.assertEqual(protos.get("新加坡SG"), "Vmess")
        self.assertNotIn("节点选择", protos)


class ProfileNodesTest(unittest.TestCase):
    YAML = (
        "proxies:\n"
        "  - name: HK-HY2\n    type: hysteria2\n    server: a\n    port: 443\n    password: p\n"
        "  - name: SG-VM\n    type: vmess\n    server: b\n    port: 443\n    uuid: u\n"
        "  - name: JP-TR\n    type: trojan\n    server: c\n    port: 443\n    password: p\n"
        "  - name: 剩余流量：100 GB\n    type: hysteria2\n    server: d\n    port: 443\n    password: p\n"
        "  - name: 过滤掉10条线路\n    type: hysteria2\n    server: d\n    port: 443\n    password: p\n"
        "proxy-groups:\n"
        "  - name: 自动选择\n    type: url-test\n    proxies: [HK-HY2, SG-VM]\n"
        "  - name: 节点选择\n    type: select\n    proxies: [自动选择, JP-TR, HK-HY2, 剩余流量：100 GB, 过滤掉10条线路]\n"
        "rules:\n  - MATCH,节点选择\n"
    )

    def _write(self, tmp, text=None):
        p = os.path.join(tmp, "profile.yaml")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text if text is not None else self.YAML)
        return p

    def test_group_members_skip_nested_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = mihomo.profile_nodes(self._write(tmp), "节点选择")
        self.assertEqual([n["name"] for n in nodes], ["JP-TR", "HK-HY2"])
        by = {n["name"]: n for n in nodes}
        self.assertEqual(by["HK-HY2"]["protocol"], "Hysteria2")
        self.assertTrue(by["HK-HY2"]["udp_friendly"])
        self.assertEqual(by["JP-TR"]["protocol"], "Trojan")
        self.assertFalse(by["JP-TR"]["udp_friendly"])

    def test_missing_group_returns_all_proxies(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = mihomo.profile_nodes(self._write(tmp), "不存在的组")
        self.assertEqual([n["name"] for n in nodes], ["HK-HY2", "SG-VM", "JP-TR"])
        self.assertEqual(nodes[1]["protocol"], "Vmess")

    def test_info_nodes_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = mihomo.profile_nodes(self._write(tmp), "节点选择")
        self.assertEqual([n["name"] for n in nodes], ["JP-TR", "HK-HY2"])
        self.assertTrue(mihomo.is_info_node("剩余流量：199.86 GB"))
        self.assertTrue(mihomo.is_info_node("套餐到期：长期有效"))
        self.assertTrue(mihomo.is_info_node("过滤掉10条线路"))
        self.assertFalse(mihomo.is_info_node("香港HK-HY2"))

    def test_no_group_returns_all_proxies(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = mihomo.profile_nodes(self._write(tmp))
        self.assertEqual(len(nodes), 3)

    def test_group_type_helper(self):
        self.assertTrue(mihomo.is_group_type("Selector"))
        self.assertTrue(mihomo.is_group_type("URLTest"))
        self.assertFalse(mihomo.is_group_type("Hysteria2"))
        self.assertFalse(mihomo.is_group_type(""))

    def test_empty_proxies_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write(tmp, "proxies: []\nrules:\n  - MATCH,DIRECT\n")
            with self.assertRaises(RuntimeError):
                mihomo.profile_nodes(p)

    def test_protocol_normalization(self):
        self.assertEqual(mihomo.normalize_protocol("hysteria2"), "Hysteria2")
        self.assertEqual(mihomo.normalize_protocol("Hysteria2"), "Hysteria2")
        self.assertEqual(mihomo.normalize_protocol("ss"), "Shadowsocks")
        self.assertEqual(mihomo.normalize_protocol("anytls"), "AnyTLS")
        self.assertEqual(mihomo.normalize_protocol("vmess"), "Vmess")
        self.assertEqual(mihomo.normalize_protocol(""), "")
        self.assertEqual(mihomo.normalize_protocol("weird-proto"), "Weird-proto")

    def test_udp_friendly(self):
        self.assertTrue(mihomo.is_udp_friendly("hysteria2"))
        self.assertTrue(mihomo.is_udp_friendly("Hysteria"))
        self.assertTrue(mihomo.is_udp_friendly("tuic"))
        self.assertTrue(mihomo.is_udp_friendly("wireguard"))
        self.assertFalse(mihomo.is_udp_friendly("vmess"))
        self.assertFalse(mihomo.is_udp_friendly("anytls"))


if __name__ == "__main__":
    unittest.main()
