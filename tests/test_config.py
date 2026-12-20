import copy
import os
import tempfile
import unittest
from unittest import mock

import yaml

from tests._util import ROOT, make_profile_yaml
from sirocco import config as config_mod

ADAPTER = {
    "Name": "eth0",
    "MacAddress": "10-FF-E0-05-09-72",
    "ipv4": {"ip": "192.168.0.106", "prefix": 24, "gateway": "192.168.0.1"},
}


def base_cfg(tmp):
    exe = os.path.join(tmp, "mihomo.exe")
    with open(exe, "wb") as f:
        f.write(b"MZ")
    prof = os.path.join(tmp, "p.yaml")
    with open(prof, "w", encoding="utf-8") as f:
        f.write(make_profile_yaml())
    cfg = copy.deepcopy(config_mod.DEFAULTS)
    cfg["network"]["interface"] = "eth0"
    cfg["network"]["console_mac"] = "E8-A0-CD-D5-56-9B"
    cfg["network"]["console_ip"] = "192.168.0.240"
    cfg["mihomo"]["binary"] = exe
    cfg["mihomo"]["profile"] = prof
    cfg["paths"] = {"logs": os.path.join(tmp, "logs"),
                    "run": os.path.join(tmp, "run"),
                    "sidecar": os.path.join(tmp, "run", "mihomo")}
    return cfg


class ConfigLoadTest(unittest.TestCase):
    def test_load_defaults_and_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "config.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write("network:\n  interface: eth9\nrelay:\n  inject_mbps: 12\n")
            cfg = config_mod.load(p)
            self.assertEqual(cfg["network"]["interface"], "eth9")
            self.assertEqual(cfg["relay"]["inject_mbps"], 12)
            self.assertEqual(cfg["relay"]["mss"], 1460)  # 默认值保留
            self.assertEqual(cfg["mihomo"]["group"], "节点选择")

    def test_load_missing_file_returns_defaults(self):
        cfg = config_mod.load(os.path.join(tempfile.gettempdir(), "no-such-sirocco-config.yaml"))
        self.assertEqual(cfg["network"]["topology"], "same_lan_gateway")

    def test_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sub", "config.yaml")
            cfg = config_mod.load(os.path.join(tmp, "nope.yaml"))
            cfg["mihomo"]["node"] = "香港HK-HY2"
            config_mod.save(p, cfg)
            again = config_mod.load(p)
            self.assertEqual(again["mihomo"]["node"], "香港HK-HY2")


class ResolveTest(unittest.TestCase):
    def test_resolve_sets_pc_as_gateway_and_dns(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, warns = config_mod.resolve(cfg)
            net = out["network"]
            self.assertEqual(net["interface"], "eth0")
            self.assertEqual(net["pc_ip"], "192.168.0.106")
            self.assertEqual(net["pc_mac"], "10-FF-E0-05-09-72")
            self.assertEqual(net["gateway"], "192.168.0.106")
            self.assertEqual(net["dns"], "192.168.0.106")
            self.assertEqual(net["router"], "192.168.0.1")
            self.assertEqual(out["mihomo"]["profile"], cfg["mihomo"]["profile"])
            self.assertEqual(warns, [])

    def test_resolve_uses_explicit_gateway_dns(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["gateway"] = "192.168.0.1"
            cfg["network"]["dns"] = "223.5.5.5"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["gateway"], "192.168.0.1")
            self.assertEqual(out["network"]["dns"], "223.5.5.5")

    def test_resolve_auto_console_ip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["console_ip"] = "auto"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER), \
                 mock.patch.object(config_mod.netinfo, "pick_free_ip", return_value="192.168.0.240") as free:
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["console_ip"], "192.168.0.240")
            free.assert_called_once()
            self.assertTrue(any("192.168.0.240" in w for w in warns))

    def test_resolve_auto_console_ip_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["console_ip"] = "auto"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER), \
                 mock.patch.object(config_mod.netinfo, "pick_free_ip", return_value=None):
                with self.assertRaises(RuntimeError):
                    config_mod.resolve(cfg)

    def test_resolve_missing_console(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["console_mac"] = "auto"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                with self.assertRaises(RuntimeError):
                    config_mod.resolve(cfg)
                out, warns = config_mod.resolve(cfg, allow_missing_console=True)
            self.assertEqual(out["network"]["console_mac"], "auto")
            self.assertTrue(any("console_mac" in w for w in warns))

    def test_resolve_no_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=None):
                with self.assertRaises(RuntimeError):
                    config_mod.resolve(cfg)

    def test_profile_prefers_bundled_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["mihomo"]["profile"] = "auto"
            cfg["mihomo"]["subscription"] = "https://example.com/sub"
            bundled = os.path.join(tmp, "profile.yaml")
            with open(bundled, "w", encoding="utf-8") as f:
                f.write(make_profile_yaml())
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", bundled), \
                 mock.patch.object(config_mod, "find_verge_profile", return_value=None), \
                 mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["mihomo"]["profile"], bundled)
            self.assertFalse(any("订阅" in w for w in warns))

    def test_profile_subscription_uncached_uses_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["mihomo"]["profile"] = "auto"
            cfg["mihomo"]["subscription"] = "https://example.com/sub"
            missing = os.path.join(tmp, "nope.yaml")
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", missing), \
                 mock.patch.object(config_mod, "find_verge_profile", return_value=None), \
                 mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["mihomo"]["profile"], "https://example.com/sub")
            self.assertTrue(any("订阅" in w for w in warns))

    def test_profile_falls_back_to_verge(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["mihomo"]["profile"] = "auto"
            verge = os.path.join(tmp, "verge.yaml")
            with open(verge, "w", encoding="utf-8") as f:
                f.write(make_profile_yaml())
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", os.path.join(tmp, "none.yaml")), \
                 mock.patch.object(config_mod, "find_verge_profile", return_value=verge), \
                 mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["mihomo"]["profile"], verge)

    def test_profile_none_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["mihomo"]["profile"] = "auto"
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", os.path.join(tmp, "none.yaml")), \
                 mock.patch.object(config_mod, "find_verge_profile", return_value=None), \
                 mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["mihomo"]["profile"], "auto")
            self.assertTrue(any("订阅" in w for w in warns))

    def test_paths_become_absolute(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["paths"] = {"logs": "logs", "run": "run", "sidecar": "run/mihomo"}
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual(out["paths"]["logs"], os.path.join(ROOT, "logs"))
            self.assertEqual(out["paths"]["run"], os.path.join(ROOT, "run"))
            self.assertEqual(out["paths"]["sidecar"], os.path.join(ROOT, "run", "mihomo"))

    def test_default_mode_is_dhcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            self.assertEqual(cfg["network"]["mode"], "dhcp")
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["mode"], "dhcp")

    def test_resolve_manual_mode_keeps_gateway_dns_pc(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["mode"] = "manual"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["mode"], "manual")
            self.assertEqual(out["network"]["gateway"], "192.168.0.106")
            self.assertEqual(out["network"]["dns"], "192.168.0.106")
            self.assertEqual(out["network"]["console_ip"], "192.168.0.240")

    def test_resolve_invalid_mode_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["mode"] = "weird"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                with self.assertRaises(RuntimeError):
                    config_mod.resolve(cfg)

    def test_resolve_legacy_console_becomes_single_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["hosts"], [{"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"}])
            self.assertEqual(out["network"]["console_mac"], "E8-A0-CD-D5-56-9B")

    def test_resolve_multiple_hosts_mirror_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["hosts"] = [
                {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                {"mac": "8e-4d-2f-b0-ef-ea", "ip": "192.168.0.241"},
            ]
            cfg["network"]["console_mac"] = "auto"
            cfg["network"]["console_ip"] = "auto"
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                out, _ = config_mod.resolve(cfg)
            self.assertEqual([h["ip"] for h in out["network"]["hosts"]], ["192.168.0.240", "192.168.0.241"])
            self.assertEqual(out["network"]["hosts"][1]["mac"], "8E-4D-2F-B0-EF-EA")
            self.assertEqual(out["network"]["console_mac"], "E8-A0-CD-D5-56-9B")
            self.assertEqual(out["network"]["console_ip"], "192.168.0.240")

    def test_resolve_extra_host_auto_ip_avoids_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["hosts"] = [
                {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                {"mac": "8e-4d-2f-b0-ef-ea", "ip": "auto"},
            ]
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER), \
                 mock.patch.object(config_mod.netinfo, "pick_free_ip", return_value="192.168.0.241") as free:
                out, warns = config_mod.resolve(cfg)
            self.assertEqual(out["network"]["hosts"][1]["ip"], "192.168.0.241")
            self.assertIn("192.168.0.240", free.call_args.kwargs["exclude"])
            self.assertTrue(any("192.168.0.241" in w for w in warns))

    def test_resolve_duplicate_host_ip_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            cfg["network"]["hosts"] = [
                {"mac": "E8-A0-CD-D5-56-9B", "ip": "192.168.0.240"},
                {"mac": "8e-4d-2f-b0-ef-ea", "ip": "192.168.0.240"},
            ]
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER):
                with self.assertRaises(RuntimeError):
                    config_mod.resolve(cfg)

    def test_missing_binary_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = base_cfg(tmp)
            os.remove(cfg["mihomo"]["binary"])
            with mock.patch.object(config_mod.netinfo, "pick_interface", return_value=ADAPTER), \
                 mock.patch.object(config_mod, "mihomo_candidates", return_value=[]), \
                 mock.patch.object(config_mod.shutil, "which", return_value=None):
                out, warns = config_mod.resolve(cfg)
            self.assertTrue(any("mihomo 内核" in w for w in warns))
            self.assertIsNone(config_mod.find_mihomo_binary(out))


class FindBinaryTest(unittest.TestCase):
    def test_explicit_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "mihomo.exe")
            with open(exe, "wb") as f:
                f.write(b"x")
            cfg = {"mihomo": {"binary": exe}}
            self.assertEqual(config_mod.find_mihomo_binary(cfg), os.path.abspath(exe))

    def test_explicit_missing_returns_none(self):
        cfg = {"mihomo": {"binary": os.path.join(tempfile.gettempdir(), "no-such-mihomo-xyz.exe")}}
        self.assertIsNone(config_mod.find_mihomo_binary(cfg))

    def test_auto_uses_first_existing_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "mihomo.exe")
            with open(exe, "wb") as f:
                f.write(b"x")
            cfg = {"mihomo": {"binary": "auto"}}
            with mock.patch.object(config_mod, "mihomo_candidates", return_value=[os.path.join(tmp, "nope.exe"), exe]), \
                 mock.patch.object(config_mod.shutil, "which", return_value=None):
                self.assertEqual(config_mod.find_mihomo_binary(cfg), exe)

    def test_auto_falls_back_to_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "mihomo.exe")
            with open(exe, "wb") as f:
                f.write(b"x")
            cfg = {"mihomo": {"binary": "auto"}}
            with mock.patch.object(config_mod, "mihomo_candidates", return_value=[]), \
                 mock.patch.object(config_mod.shutil, "which", side_effect=lambda n: exe if n == "mihomo.exe" else None):
                self.assertEqual(config_mod.find_mihomo_binary(cfg), exe)


class ProfileInfoTest(unittest.TestCase):
    def test_mask_source_hides_token(self):
        masked = config_mod.mask_source("https://example.com/api/sub?token=supersecret")
        self.assertNotIn("supersecret", masked)
        self.assertIn("example.com", masked)
        self.assertEqual(config_mod.mask_source(r"C:\a\b\profile.yaml"), "profile.yaml")
        self.assertEqual(config_mod.mask_source(""), "")

    def test_profile_info_explicit(self):
        info = config_mod.profile_info({"mihomo": {"profile": r"C:\x\p.yaml", "subscription": ""}})
        self.assertEqual(info["mode"], "explicit")
        self.assertEqual(info["source"], "p.yaml")

    def test_profile_info_subscription_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundled = os.path.join(tmp, "profile.yaml")
            with open(bundled, "w", encoding="utf-8") as f:
                f.write("proxies: []\n")
            cfg = {"mihomo": {"profile": "auto", "subscription": "https://example.com/sub?token=t"}}
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", bundled):
                info = config_mod.profile_info(cfg)
            self.assertEqual(info["mode"], "subscription")
            self.assertTrue(info["cached"])
            self.assertTrue(info["exists"])
            self.assertNotIn("token=t", info["source"])

    def test_profile_info_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(config_mod, "BUNDLED_PROFILE", os.path.join(tmp, "none.yaml")), \
                 mock.patch.object(config_mod, "find_verge_profile", return_value=None):
                info = config_mod.profile_info({"mihomo": {"profile": "auto", "subscription": ""}})
            self.assertEqual(info["mode"], "none")
            self.assertFalse(info["exists"])

    def test_detect_verge_subscription(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "profiles.yaml"), "w", encoding="utf-8") as f:
                yaml.safe_dump({
                    "current": "abc",
                    "items": [
                        {"uid": "abc", "type": "remote", "url": "https://example.com/sub?token=x"},
                        {"uid": "def", "type": "remote", "url": "https://example.com/other"},
                    ],
                }, f)
            with mock.patch.object(config_mod, "VERGE_PROFILE_DIR", tmp):
                self.assertEqual(config_mod.detect_verge_subscription(), "https://example.com/sub?token=x")
            with open(os.path.join(tmp, "profiles.yaml"), "w", encoding="utf-8") as f:
                yaml.safe_dump({"current": "def", "items": [{"uid": "def", "type": "local"}]}, f)
            with mock.patch.object(config_mod, "VERGE_PROFILE_DIR", tmp):
                self.assertIsNone(config_mod.detect_verge_subscription())


if __name__ == "__main__":
    unittest.main()
