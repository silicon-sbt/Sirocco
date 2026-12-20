import hashlib
import json
import os
import tempfile
import unittest
from unittest import mock

from sirocco import corefetch
from sirocco import config as config_mod


class PickAssetTest(unittest.TestCase):
    def test_prefers_compatible(self):
        rel = {"assets": [
            {"name": "mihomo-windows-amd64-v1.19.35.zip", "browser_download_url": "u1"},
            {"name": "mihomo-windows-amd64-compatible-v1.19.35.zip", "browser_download_url": "u2"},
            {"name": "mihomo-linux-amd64-compatible-v1.19.35.gz", "browser_download_url": "u3"},
        ]}
        self.assertEqual(corefetch.pick_mihomo_asset(rel)["browser_download_url"], "u2")

    def test_falls_back_to_standard(self):
        rel = {"assets": [
            {"name": "mihomo-windows-amd64-v1.19.35.zip", "browser_download_url": "u1"},
            {"name": "mihomo-darwin-amd64-v1.19.35.gz", "browser_download_url": "u2"},
        ]}
        self.assertEqual(corefetch.pick_mihomo_asset(rel)["browser_download_url"], "u1")

    def test_no_asset(self):
        self.assertIsNone(corefetch.pick_mihomo_asset({"assets": [{"name": "x.zip"}]}))

    def test_pick_geodata(self):
        rel = {"assets": [
            {"name": "country.mmdb", "browser_download_url": "u-c"},
            {"name": "country.mmdb.sha256sum", "browser_download_url": "u-cs"},
            {"name": "geoip.dat", "browser_download_url": "u-ip"},
            {"name": "geosite.dat", "browser_download_url": "u-site"},
            {"name": "GeoLite2-ASN.mmdb", "browser_download_url": "u-asn"},
        ]}
        picks = corefetch.pick_geodata_assets(rel)
        self.assertEqual(picks["Country.mmdb"]["asset"]["browser_download_url"], "u-c")
        self.assertEqual(picks["Country.mmdb"]["sha_asset"]["browser_download_url"], "u-cs")
        self.assertEqual(picks["ASN.mmdb"]["asset"]["browser_download_url"], "u-asn")
        self.assertNotIn("geoip-lite.dat", " ".join(picks))


class ShaTest(unittest.TestCase):
    def test_verify_sha_ok_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "f.bin")
            with open(p, "wb") as f:
                f.write(b"hello")
            good = hashlib.sha256(b"hello").hexdigest()
            with mock.patch.object(corefetch, "_http_get", return_value=(good + "  f.bin\n").encode()):
                self.assertEqual(corefetch._verify_sha(p, "http://x/sha"), good)
            with mock.patch.object(corefetch, "_http_get", return_value=(("0" * 64) + "  f.bin\n").encode()):
                with self.assertRaises(RuntimeError):
                    corefetch._verify_sha(p, "http://x/sha")

    def test_verify_sha_missing_source_skips(self):
        self.assertIsNone(corefetch._verify_sha("x", None))


class InfoTest(unittest.TestCase):
    def test_missing_geodata(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(corefetch, "geodata_dirs", return_value=[tmp]):
                missing = corefetch.missing_geodata()
            self.assertEqual(set(missing), {"Country.mmdb", "geoip.dat", "geosite.dat"})

    def test_geodata_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("Country.mmdb", "geoip.dat", "geosite.dat"):
                open(os.path.join(tmp, n), "wb").close()
            with mock.patch.object(corefetch, "geodata_dirs", return_value=[tmp]):
                self.assertEqual(corefetch.missing_geodata(), [])

    def test_info_bundled_core_and_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "mihomo.exe")
            with open(exe, "wb") as f:
                f.write(b"MZ")
            with open(os.path.join(tmp, "VERSION"), "w", encoding="utf-8") as f:
                json.dump({"tag": "v9.9.9"}, f)
            for n in ("Country.mmdb", "geoip.dat", "geosite.dat"):
                open(os.path.join(tmp, n), "wb").close()
            with mock.patch.object(config_mod, "CORE_DIR", tmp), \
                 mock.patch.object(corefetch, "geodata_dirs", return_value=[tmp]):
                info = corefetch.info({}, binary=exe)
            self.assertTrue(info["found"])
            self.assertTrue(info["bundled"])
            self.assertEqual(info["version"], "v9.9.9")
            self.assertTrue(info["geodata_ok"])

    def test_info_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(config_mod, "CORE_DIR", tmp), \
                 mock.patch.object(corefetch, "geodata_dirs", return_value=[tmp]):
                info = corefetch.info({}, binary=None)
            self.assertFalse(info["found"])
            self.assertEqual(info["version"], "")
            self.assertFalse(info["geodata_ok"])


class InstallSkipTest(unittest.TestCase):
    def test_binary_skip_when_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "mihomo.exe")
            open(exe, "wb").close()
            calls = []
            with mock.patch.object(corefetch, "_get_json", side_effect=AssertionError("不应联网")):
                res = corefetch._install_binary(tmp, force=False, log=calls.append)
            self.assertTrue(res["skipped"])

    def test_geodata_skip_when_all_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in corefetch.GEODATA_ASSETS:
                open(os.path.join(tmp, n), "wb").close()
            with mock.patch.object(corefetch, "_get_json", side_effect=AssertionError("不应联网")):
                res = corefetch._install_geodata(tmp, force=False, log=lambda s: None)
            self.assertTrue(res["skipped"])


class MirrorTest(unittest.TestCase):
    def test_candidate_urls_direct_first_then_mirrors(self):
        urls = corefetch._candidate_urls("https://github.com/MetaCubeX/mihomo/releases/download/v1/x.zip")
        self.assertEqual(urls[0], "https://github.com/MetaCubeX/mihomo/releases/download/v1/x.zip")
        self.assertEqual(urls[1], "https://gh-proxy.org/https://github.com/MetaCubeX/mihomo/releases/download/v1/x.zip")
        self.assertIn("https://gh-proxy.com/https://github.com/MetaCubeX/mihomo/releases/download/v1/x.zip", urls)

    def test_github_api_has_mirror_candidates(self):
        urls = corefetch._candidate_urls("https://api.github.com/repos/MetaCubeX/mihomo/releases/latest")
        self.assertEqual(len(urls), 3)
        self.assertTrue(urls[1].startswith("https://gh-proxy.org/https://api.github.com/"))

    def test_non_github_url_is_not_mirrored(self):
        self.assertEqual(corefetch._candidate_urls("https://example.com/a.zip"), ["https://example.com/a.zip"])

    def test_env_override(self):
        with mock.patch.dict(os.environ, {"SIROCCO_GH_PROXY": "https://m1.example/,https://m2.example"}):
            urls = corefetch._candidate_urls("https://github.com/a/b.zip")
        self.assertEqual(urls[1:], [
            "https://m1.example/https://github.com/a/b.zip",
            "https://m2.example/https://github.com/a/b.zip",
        ])

    def test_http_get_falls_back_to_mirror(self):
        calls = []

        def fake_raw(url, timeout, dest=None):
            calls.append((url, timeout))
            if len(calls) == 1:
                raise OSError("empty reply")
            if dest:
                with open(dest, "wb") as f:
                    f.write(b"data")
                return None
            return b"data"

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "x.bin")
            with mock.patch.object(corefetch, "_raw_get", side_effect=fake_raw):
                res = corefetch._http_get("https://github.com/a/b.zip", timeout=180, dest=p, log=lambda s: None)
            self.assertIsNone(res)
            with open(p, "rb") as f:
                self.assertEqual(f.read(), b"data")
        self.assertEqual(calls[0][0], "https://github.com/a/b.zip")
        self.assertEqual(calls[0][1], corefetch.DIRECT_TIMEOUT)
        self.assertTrue(calls[1][0].startswith("https://gh-proxy.org/"))
        self.assertEqual(calls[1][1], 180)

    def test_http_get_all_fail(self):
        with mock.patch.object(corefetch, "_raw_get", side_effect=OSError("down")):
            with self.assertRaises(RuntimeError):
                corefetch._http_get("https://github.com/a/b.zip", timeout=30)

    def test_get_json_via_http_get(self):
        with mock.patch.object(corefetch, "_http_get", return_value=b'{"tag_name": "v1.2.3"}'):
            self.assertEqual(corefetch._get_json("https://api.github.com/x")["tag_name"], "v1.2.3")


if __name__ == "__main__":
    unittest.main()
