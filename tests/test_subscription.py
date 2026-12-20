import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import yaml

from tests._util import make_profile_yaml
from sirocco import config as config_mod
from sirocco import subscription as sub_mod


class _Server:
    def __init__(self, body, status=200, headers=None):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.headers = headers or {}
        self.ua = None
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.ua = self.headers.get("User-Agent")
                self.send_response(outer.status)
                self.send_header("Content-Type", "text/yaml")
                for k, v in outer.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(outer.body)))
                self.end_headers()
                self.wfile.write(outer.body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.url = "http://127.0.0.1:%d/sub?token=secret-token" % self.port

    def __enter__(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


class SubscriptionTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.bundled = os.path.join(self.tmp, "data", "profile.yaml")
        self.patch = mock.patch.object(config_mod, "BUNDLED_PROFILE", self.bundled)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self._tmp.cleanup()

    def _cfg(self):
        return {"mihomo": {"profile": "auto", "subscription": ""}}


class ParseProfileTest(unittest.TestCase):
    def test_parse_yaml(self):
        data, saved = sub_mod.parse_profile(make_profile_yaml())
        self.assertEqual(len(data["proxies"]), 1)
        self.assertIn("HK-HY2", saved)

    def test_parse_base64(self):
        raw = base64.b64encode(make_profile_yaml().encode("utf-8")).decode()
        data, saved = sub_mod.parse_profile(raw)
        self.assertEqual(data["proxies"][0]["name"], "HK-HY2")
        self.assertIn("proxies", saved)

    def test_parse_rejects_non_clash_yaml(self):
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.parse_profile("foo: bar\n")

    def test_parse_rejects_node_links(self):
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.parse_profile("dm1lc3M6Ly9zb2Z0d2FyZQ==")  # base64 的 vmess:// 文本

    def test_parse_rejects_empty(self):
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.parse_profile("   \n")

    def test_parse_proxy_providers_only(self):
        data, _ = sub_mod.parse_profile("proxy-providers:\n  a:\n    type: http\n    url: https://x\n")
        self.assertIn("proxy-providers", data)


class ImportTest(SubscriptionTestBase):
    def test_import_text(self):
        cfg = self._cfg()
        meta = sub_mod.import_text(make_profile_yaml(), cfg=cfg)
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["proxies"], 1)
        self.assertEqual(meta["groups"], 1)
        self.assertEqual(meta["rules"], 1)
        self.assertTrue(os.path.exists(self.bundled))
        self.assertEqual(cfg["mihomo"]["profile"], "auto")
        self.assertEqual(cfg["mihomo"]["subscription"], "")
        info = sub_mod.info()
        self.assertTrue(info["exists"])
        self.assertEqual(info["proxies"], 1)
        self.assertEqual(info["source_kind"], "paste")

    def test_import_file(self):
        src = os.path.join(self.tmp, "my.yaml")
        with open(src, "w", encoding="utf-8") as f:
            f.write(make_profile_yaml())
        cfg = self._cfg()
        meta = sub_mod.import_source(src, cfg=cfg)
        self.assertEqual(meta["source_kind"], "file")
        self.assertEqual(meta["source"], os.path.abspath(src))
        self.assertEqual(cfg["mihomo"]["subscription"], os.path.abspath(src))
        self.assertEqual(cfg["mihomo"]["profile"], "auto")

    def test_import_url(self):
        with _Server(make_profile_yaml()) as srv:
            cfg = self._cfg()
            meta = sub_mod.import_source(srv.url, cfg=cfg)
        self.assertEqual(meta["source_kind"], "url")
        self.assertEqual(meta["proxies"], 1)
        self.assertEqual(cfg["mihomo"]["subscription"], srv.url)
        self.assertIn("clash", (srv.ua or "").lower())
        info = sub_mod.info()
        self.assertNotIn("secret-token", info["source_label"])
        self.assertIn("127.0.0.1", info["source_label"])

    def test_import_missing_file(self):
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.import_source(os.path.join(self.tmp, "nope.yaml"), cfg=self._cfg())

    def test_import_verge(self):
        with _Server(make_profile_yaml()) as srv:
            cfg = self._cfg()
            with mock.patch.object(config_mod, "detect_verge_subscription", return_value=srv.url):
                meta = sub_mod.import_verge(cfg=cfg)
        self.assertEqual(meta["source_kind"], "url")
        self.assertEqual(cfg["mihomo"]["subscription"], srv.url)

    def test_import_verge_unavailable(self):
        with mock.patch.object(config_mod, "detect_verge_subscription", return_value=None):
            with self.assertRaises(sub_mod.SubscriptionError):
                sub_mod.import_verge(cfg=self._cfg())


class RefreshTest(SubscriptionTestBase):
    def test_refresh_local_file(self):
        src = os.path.join(self.tmp, "my.yaml")
        with open(src, "w", encoding="utf-8") as f:
            f.write(make_profile_yaml())
        cfg = self._cfg()
        sub_mod.import_source(src, cfg=cfg)
        two = (
            "proxies:\n"
            "  - name: HK-HY2\n    type: hysteria2\n    server: a\n    port: 443\n    password: p\n"
            "  - name: JP-HY2\n    type: hysteria2\n    server: b\n    port: 443\n    password: p\n"
            "proxy-groups:\n  - name: 节点选择\n    type: select\n    proxies: [HK-HY2, JP-HY2]\n"
            "rules:\n  - MATCH,节点选择\n"
        )
        with open(src, "w", encoding="utf-8") as f:
            f.write(two)
        res = sub_mod.refresh(cfg)
        self.assertTrue(res["ok"])
        self.assertEqual(res["proxies"], 2)

    def test_refresh_url_failure_uses_cache(self):
        with _Server(make_profile_yaml()) as srv:
            cfg = self._cfg()
            sub_mod.import_source(srv.url, cfg=cfg)
            with mock.patch.object(sub_mod, "_http_get_meta", side_effect=sub_mod.SubscriptionError("网络断了")):
                res = sub_mod.refresh(cfg)
        self.assertFalse(res["ok"])
        self.assertTrue(res["cached"])
        self.assertIn("网络断了", res["error"])
        self.assertTrue(os.path.exists(self.bundled))

    def test_refresh_failure_without_cache_raises(self):
        cfg = self._cfg()
        cfg["mihomo"]["subscription"] = "https://example.invalid/sub"
        with mock.patch.object(sub_mod, "_http_get_meta", side_effect=sub_mod.SubscriptionError("网络断了")):
            with self.assertRaises(sub_mod.SubscriptionError):
                sub_mod.refresh(cfg)

    def test_refresh_no_subscription_returns_none(self):
        self.assertIsNone(sub_mod.refresh(self._cfg()))

    def test_refresh_missing_local_file_with_cache(self):
        src = os.path.join(self.tmp, "my.yaml")
        with open(src, "w", encoding="utf-8") as f:
            f.write(make_profile_yaml())
        cfg = self._cfg()
        sub_mod.import_source(src, cfg=cfg)
        os.remove(src)
        res = sub_mod.refresh(cfg)
        self.assertFalse(res["ok"])
        self.assertTrue(res["cached"])

    def test_meta_file_written(self):
        cfg = self._cfg()
        sub_mod.import_text(make_profile_yaml(), cfg=cfg)
        with open(sub_mod.meta_path(), "r", encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["proxies"], 1)
        self.assertEqual(meta["source_kind"], "paste")
        self.assertTrue(meta["sha256"])


class MultiSubTest(SubscriptionTestBase):
    def _url(self, body, headers=None):
        return _Server(body, headers=headers)

    def test_import_creates_card_with_usage_and_name(self):
        hdr = {
            "content-disposition": "attachment;filename*=UTF-8''%E9%AD%94%E6%88%92.net",
            "subscription-userinfo": "upload=100; download=900; total=10000; expire=1900000000",
        }
        with _Server(make_profile_yaml(), headers=hdr) as srv:
            cfg = self._cfg()
            meta = sub_mod.import_source(srv.url, cfg=cfg)
        self.assertEqual(meta["name"], "魔戒.net")
        self.assertEqual(meta["kind"], "url")
        self.assertEqual(cfg["mihomo"]["subscription"], srv.url)
        data = sub_mod.list_all()
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertTrue(item["active"])
        self.assertEqual(item["name"], "魔戒.net")
        self.assertEqual(item["host"], "127.0.0.1:%d" % srv.port)
        self.assertEqual(item["usage"]["total"], 10000)
        self.assertNotIn("token", json.dumps(item, ensure_ascii=False))
        with open(sub_mod.subs_path(), encoding="utf-8") as sf:
            store = json.load(sf)
        self.assertEqual(store["active"], item["id"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "data", "subs", item["id"] + ".yaml")))

    def test_multiple_imports_and_activate(self):
        with _Server(make_profile_yaml()) as s1, _Server(make_profile_yaml()) as s2:
            cfg = self._cfg()
            m1 = sub_mod.import_source(s1.url, cfg=cfg, name="第一个")
            m2 = sub_mod.import_source(s2.url, cfg=cfg, name="第二个")
        self.assertEqual(len(sub_mod.list_all()["items"]), 2)
        self.assertEqual(cfg["mihomo"]["subscription"], s2.url)
        self.assertEqual(sub_mod.info()["name"], "第二个")
        # 切回第一个
        sub_mod.activate(m1["id"], cfg=cfg)
        self.assertEqual(cfg["mihomo"]["subscription"], s1.url)
        data = sub_mod.list_all()
        self.assertEqual(data["active"], m1["id"])
        self.assertEqual([x["active"] for x in data["items"]], [True, False])
        self.assertEqual(sub_mod.info()["name"], "第一个")

    def test_refresh_item_active_and_inactive(self):
        with _Server(make_profile_yaml()) as s1, _Server(make_profile_yaml()) as s2:
            cfg = self._cfg()
            m1 = sub_mod.import_source(s1.url, cfg=cfg, name="A")
            m2 = sub_mod.import_source(s2.url, cfg=cfg, name="B")
            res = sub_mod.refresh_item(m1["id"], cfg=cfg)
            self.assertTrue(res["ok"])
            self.assertFalse(res["active"])
            cfg_before = cfg["mihomo"]["subscription"]
            res2 = sub_mod.refresh_item(m2["id"], cfg=cfg)
            self.assertTrue(res2["active"])
            self.assertEqual(cfg["mihomo"]["subscription"], cfg_before)

    def test_delete_active_switches_and_last_clears(self):
        with _Server(make_profile_yaml()) as s1, _Server(make_profile_yaml()) as s2:
            cfg = self._cfg()
            m1 = sub_mod.import_source(s1.url, cfg=cfg, name="A")
            m2 = sub_mod.import_source(s2.url, cfg=cfg, name="B")
        res = sub_mod.delete_item(m2["id"], cfg=cfg)
        self.assertTrue(res["was_active"])
        self.assertEqual(res["active"], m1["id"])
        self.assertEqual(cfg["mihomo"]["subscription"], s1.url)
        res2 = sub_mod.delete_item(m1["id"], cfg=cfg)
        self.assertEqual(res2["items"], [])
        self.assertEqual(res2["active"], "")
        self.assertEqual(cfg["mihomo"]["subscription"], "")
        self.assertFalse(os.path.exists(self.bundled))
        self.assertEqual(sub_mod.list_all()["items"], [])

    def test_paste_subscription_and_refresh_error(self):
        cfg = self._cfg()
        m = sub_mod.import_text(make_profile_yaml(), cfg=cfg, name="粘贴的")
        self.assertEqual(m["kind"], "paste")
        self.assertEqual(cfg["mihomo"]["subscription"], "")
        self.assertEqual(sub_mod.list_all()["items"][0]["name"], "粘贴的")
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.refresh_item(m["id"], cfg=cfg)

    def test_import_verge_all(self):
        with _Server(make_profile_yaml()) as s1, _Server(make_profile_yaml()) as s2:
            cfg = self._cfg()
            with mock.patch.object(config_mod, "detect_verge_subscriptions",
                                   return_value=[{"uid": "a", "name": "A", "url": s1.url},
                                                 {"uid": "b", "name": "B", "url": s2.url}]):
                res = sub_mod.import_verge_all(cfg=cfg)
        self.assertEqual(len(res["items"]), 2)
        self.assertEqual([x["name"] for x in res["items"]], ["A", "B"])
        self.assertEqual(res["active"], res["items"][0]["id"])
        self.assertEqual(cfg["mihomo"]["subscription"], s1.url)

    def test_list_migrates_legacy_single(self):
        cfg = self._cfg()
        m = sub_mod.import_text(make_profile_yaml(), cfg=cfg, name="旧的")
        os.remove(sub_mod.subs_path())
        # 清掉 subs 目录也不影响：迁移会从 profile.yaml 重建
        data = sub_mod.list_all()
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["name"], "旧的")
        self.assertTrue(data["items"][0]["active"])

    def test_home_url_edit_info_and_share(self):
        hdr = {
            "content-disposition": "attachment;filename*=UTF-8''provider.net",
            "profile-web-page-url": "https://provider.example/home",
            "subscription-userinfo": "upload=1; download=2; total=100; expire=0",
        }
        with _Server(make_profile_yaml(), headers=hdr) as srv:
            cfg = self._cfg()
            m = sub_mod.import_source(srv.url, cfg=cfg, name="A")
        self.assertEqual(m["home_url"], "https://provider.example/home")
        self.assertEqual(sub_mod.list_all()["items"][0]["home_url"], "https://provider.example/home")
        self.assertEqual(sub_mod.info()["home_url"], "https://provider.example/home")
        # 编辑信息：改名 + 改首页；保留其他字段
        res = sub_mod.update_item_info(m["id"], name="新名字", home_url="https://new.example/")
        self.assertEqual(res["item"]["name"], "新名字")
        self.assertEqual(res["item"]["home_url"], "https://new.example/")
        self.assertEqual(sub_mod.info()["name"], "新名字")
        self.assertEqual(sub_mod.info()["home_url"], "https://new.example/")
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.update_item_info(m["id"], name="   ")
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.update_item_info(m["id"], home_url="javascript:alert(1)")
        # 分享链接
        sh = sub_mod.share_item(m["id"])
        self.assertEqual(sh["url"], srv.url)
        # 本地/粘贴无分享链接
        pm = sub_mod.import_text(make_profile_yaml(), cfg=cfg, name="P")
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.share_item(pm["id"])

    def test_read_save_item_file_and_reload_flag(self):
        with _Server(make_profile_yaml()) as srv:
            cfg = self._cfg()
            m = sub_mod.import_source(srv.url, cfg=cfg, name="A")
        text = sub_mod.read_item_file(m["id"])
        self.assertIn("proxies:", text)
        res = sub_mod.save_item_file(m["id"], text, cfg=cfg)
        self.assertTrue(res["active"])
        self.assertEqual(res["item"]["proxies"], 1)
        self.assertEqual(sub_mod.list_all()["items"][0]["proxies"], 1)
        # 非法 YAML / 没有 proxies 都要拒绝
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.save_item_file(m["id"], "proxies: [unclosed", cfg=cfg)
        with self.assertRaises(sub_mod.SubscriptionError):
            sub_mod.save_item_file(m["id"], "rules:\n  - MATCH,DIRECT\n", cfg=cfg)
        # 编辑规则（完整 YAML 里加一条规则）可保存
        data = yaml.safe_load(text)
        data["rules"] = ["DOMAIN,example.com,DIRECT"] + list(data.get("rules") or [])
        res2 = sub_mod.save_item_file(m["id"], yaml.safe_dump(data, allow_unicode=True, sort_keys=False), cfg=cfg)
        self.assertEqual(sub_mod.read_item_file(m["id"]).count("DOMAIN,example.com,DIRECT"), 1)
        self.assertTrue(res2["active"])

    def test_refresh_item_via_proxy_uses_proxy_fetcher(self):
        with _Server(make_profile_yaml()) as srv:
            cfg = self._cfg()
            m = sub_mod.import_source(srv.url, cfg=cfg, name="A")
        raw = make_profile_yaml().encode("utf-8")
        hdr = {"profile-web-page-url": "https://p.example/"}
        with mock.patch.object(sub_mod, "_http_get_meta_proxy", return_value=(raw, hdr)) as px, \
             mock.patch.object(sub_mod, "_http_get_meta", side_effect=AssertionError("不应直连")):
            res = sub_mod.refresh_item(m["id"], cfg=cfg, proxy="127.0.0.1:17890")
        px.assert_called_once()
        self.assertEqual(px.call_args[0][0], srv.url)
        self.assertEqual(px.call_args[0][1], "127.0.0.1:17890")
        self.assertEqual(res["item"]["home_url"], "https://p.example/")

    def test_refresh_preserves_custom_name(self):
        hdr = {"content-disposition": "attachment;filename*=UTF-8''provider-name.net"}
        with _Server(make_profile_yaml(), headers=hdr) as srv:
            cfg = self._cfg()
            m = sub_mod.import_source(srv.url, cfg=cfg, name="我的节点")
            self.assertEqual(m["name"], "我的节点")
            r = sub_mod.refresh(cfg)
            self.assertEqual(r["name"], "我的节点")
            r2 = sub_mod.refresh_item(m["id"], cfg=cfg)
            self.assertEqual(r2["item"]["name"], "我的节点")
            # 去掉自定义名后，刷新会采用 provider 名称
            store = sub_mod._load_store()
            store["items"][0]["name"] = store["items"][0]["host"]
            sub_mod._save_store(store)
            r3 = sub_mod.refresh(cfg)
            self.assertEqual(r3["name"], "provider-name.net")

    def test_parse_userinfo(self):
        u = sub_mod._parse_userinfo({"subscription-userinfo": "upload=1; download=2; total=10; expire=99"})
        self.assertEqual((u["upload"], u["download"], u["total"], u["expire"]), (1, 2, 10, 99))
        self.assertIsNone(sub_mod._parse_userinfo({}))


if __name__ == "__main__":
    unittest.main()
