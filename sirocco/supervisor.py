"""进程组编排：mihomo 边车 / Npcap 中继 / DHCP 抢答。

一个 start 全起、一个 stop 全停；启动前写快照，停止时清掉历史遗留的
系统改动（静态 ARP 邻居、旧防火墙规则、旧计划任务）。

所有子进程都用同一份解析后的配置，不存在硬编码 IP。
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from . import config as config_mod
from . import mihomo as mihomo_mod
from . import netinfo
from . import proc
from . import subscription as subscription_mod
from . import topology as topology_mod

PY = sys.executable
CREATE_NO_WINDOW = 0x08000000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY = os.path.join(ROOT, "tools", "datapath", "gateway_relay5.py")
RACER = os.path.join(ROOT, "tools", "dhcp-race", "dhcp_racer_fast.py")


# 老版本遗留清理（防火墙规则/计划任务/ARP 项）每个进程只做一次，且放后台
_LEGACY_CLEANED = False


def _kill_tree(pid):
    try:
        proc.run(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=10)
    except Exception:
        pass


def alive(pid):
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    except Exception:
        return False


def orphan_filter(lines, root, sidecar, kinds=("relay", "dhcp", "mihomo")):
    """从 Get-CimInstance 输出的 "pid|name|commandline" 行里挑出本项目的残留进程。

    只认：本项目目录下的 gateway_relay5.py / dhcp_racer_fast.py，以及 -d 指向本项目
    sidecar 目录的 mihomo；Clash Verge 等外部 mihomo 的 -d 不同，不会被误杀。
    pids.json 在并发 start 或崩溃时可能漏记进程，这里按命令行兜底。
    """
    try:
        root_n = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
    except Exception:
        root_n = ""
    try:
        side_n = os.path.normcase(os.path.abspath(sidecar)).rstrip("\\/") if sidecar else ""
    except Exception:
        side_n = ""
    out = []
    for line in lines or []:
        parts = str(line).strip().split("|", 2)
        if len(parts) < 3:
            continue
        pid_s, name, cmd = parts
        try:
            pid = int(pid_s)
        except Exception:
            continue
        cmd_n = os.path.normcase(cmd)
        name_l = name.strip().lower()
        kind = ""
        if "relay" in kinds and root_n and root_n in cmd_n and "gateway_relay5.py" in cmd_n:
            kind = "relay"
        elif "dhcp" in kinds and root_n and root_n in cmd_n and "dhcp_racer_fast.py" in cmd_n:
            kind = "dhcp"
        elif "mihomo" in kinds and name_l.startswith("mihomo") and side_n and side_n in cmd_n:
            kind = "mihomo"
        if kind:
            out.append((pid, kind))
    return out


def _tail_lines(path, n=3, max_bytes=16384):
    """读日志最后 n 行：只读文件尾部（日志可能几十 MB，别每次 status 都全读）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            text = f.read().decode("utf-8", "ignore")
        lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        return lines[-n:]
    except Exception:
        return []


def port_open(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def mac_dash(mac):
    return (mac or "").replace(":", "-").upper()


def _host_list(net):
    """解析 network.hosts（多主机）→ [(mac, ip)]；兼容旧的 console_mac/console_ip 单主机。"""
    net = net or {}
    raw = net.get("hosts")
    out = []
    if isinstance(raw, list):
        for h in raw:
            if not isinstance(h, dict):
                continue
            mac = (h.get("mac") or "").strip()
            ip = str(h.get("ip") or "").strip()
            if mac and mac != "auto" and ip and ip != "auto":
                out.append((mac, ip))
    if not out and net.get("console_mac") and net.get("console_mac") != "auto" and net.get("console_ip"):
        out.append((net["console_mac"], net["console_ip"]))
    return out


def _hosts_arg(hosts):
    return ",".join("%s=%s" % (mac_dash(m), ip) for m, ip in hosts)


def component_names(mode):
    """当前连接方式应有的组件：manual 模式不跑 DHCP 抢答（主机手填 IP）。"""
    return ["mihomo", "relay"] if (mode or "dhcp") == "manual" else ["mihomo", "relay", "dhcp"]


def relay_command(cfg):
    """中继命令行（纯函数，便于单测）。单主机沿用旧参数；多主机加 --hosts "MAC=IP,..."。"""
    net = cfg["network"]
    hosts = _host_list(net)
    first_mac, first_ip = hosts[0] if hosts else (net.get("console_mac") or "", net.get("console_ip") or "")
    argv = [PY, RELAY,
            "--iface", net["interface"],
            "--pc-mac", net["pc_mac"],
            "--pc-ip", net["pc_ip"],
            "--switch-mac", mac_dash(first_mac),
            "--switch-ip", first_ip,
            "--dns-upstream", net["dns_upstream"],
            "--inject-mbps", str(cfg["relay"]["inject_mbps"]),
            "--duration", "86400",
            "--log", os.path.join(cfg["paths"]["logs"], "relay.log")]
    if len(hosts) > 1:
        argv += ["--hosts", _hosts_arg(hosts)]
    if cfg["relay"].get("socks"):
        argv += ["--socks", cfg["relay"]["socks"]]
    return argv


def racer_command(cfg):
    """DHCP 抢答命令行（纯函数，便于单测）。单主机沿用旧参数；多主机加 --hosts "MAC=IP,..."。"""
    net = cfg["network"]
    hosts = _host_list(net)
    first_mac, first_ip = hosts[0] if hosts else (net.get("console_mac") or "", net.get("console_ip") or "")
    argv = [PY, RACER,
            "--iface", net["interface"],
            "--pc-ip", net["pc_ip"],
            "--pc-mac", net["pc_mac"],
            "--switch-mac", mac_dash(first_mac),
            "--offer-ip", first_ip,
            "--gateway", net["gateway"],
            "--dns", net["dns"],
            "--mask", net.get("subnet_mask") or "255.255.255.0",
            "--lease", str(net["lease_seconds"]),
            "--duration", "86400",
            "--log", os.path.join(cfg["paths"]["logs"], "dhcp.log")]
    if len(hosts) > 1:
        argv += ["--hosts", _hosts_arg(hosts)]
    return argv


class Supervisor:
    def __init__(self, cfg):
        self.cfg = cfg
        self.run_dir = cfg["paths"]["run"]
        self.log_dir = cfg["paths"]["logs"]
        self.pidfile = os.path.join(self.run_dir, "pids.json")
        os.makedirs(self.run_dir, exist_ok=True)
        os.makedirs(self.log_dir, exist_ok=True)
        os.makedirs(cfg["paths"]["sidecar"], exist_ok=True)

    # ---------- helpers ----------

    def _spawn(self, name, argv):
        logpath = os.path.join(self.log_dir, name + ".log")
        f = open(logpath, "ab")
        f.write(("\n===== %s start %s =====\n" % (name, time.strftime("%Y-%m-%d %H:%M:%S"))).encode())
        f.flush()
        # proc.popen：CREATE_NO_WINDOW + SW_HIDE，GUI 下不弹控制台
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        p = proc.popen(argv, stdout=f, stderr=subprocess.STDOUT, cwd=ROOT, env=env)
        return p, logpath

    def _wait_log(self, logpath, needle, timeout=25):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                with open(logpath, "rb") as f:
                    if needle.encode() in f.read()[-200000:]:
                        return True
            except Exception:
                pass
            time.sleep(0.15)
        return False

    def _wait_port(self, host, port, timeout=20):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if port_open(host, port):
                return True
            time.sleep(0.3)
        return False

    # ---------- snapshot ----------

    def snapshot(self):
        net = self.cfg["network"]
        # 用已解析的网络信息写快照，不再调 PowerShell 现查（adapter_ipv4 ~2.5s，曾让启动多等一截）
        data = {"taken_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "interface": net["interface"],
                "ipconfig": {"ip": net.get("pc_ip") or "", "prefix": net.get("prefix") or 24,
                             "gateway": net.get("router") or "", "mac": net.get("pc_mac") or ""},
                "note": "本产品只在用户态运行，不修改 IP/路由/DNS/转发；"
                        "回滚即 stop，主机会在租约到期后自动回到路由器配置"}
        path = os.path.join(self.run_dir, "snapshot-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    def cleanup_legacy(self):
        """清掉 spike 阶段手工留下的系统改动（尽力而为，失败不报错）。

        老版本遗留的 ARP 项 / 防火墙规则 / 计划任务；每个进程只清一次，且放后台线程：
        以前每次 start/stop 都同步跑 netsh + PowerShell，光这一步就 2-3 秒。
        """
        global _LEGACY_CLEANED
        if _LEGACY_CLEANED:
            return
        _LEGACY_CLEANED = True
        try:
            threading.Thread(target=self._cleanup_legacy_now, daemon=True).start()
        except Exception:
            pass

    def _cleanup_legacy_now(self):
        net = self.cfg["network"]
        try:
            proc.run(["netsh", "interface", "ipv4", "delete", "neighbors",
                      net["interface"], net["console_ip"]], timeout=10)
        except Exception:
            pass
        try:
            proc.run(["powershell", "-NoProfile", "-Command",
                      "Remove-NetFirewallRule -DisplayName 'Sirocco-DHCP-Test' "
                      "-ErrorAction SilentlyContinue"], timeout=20)
        except Exception:
            pass
        for task in ("SiroccoGateway", "SiroccoDhcpTest"):
            try:
                proc.run(["schtasks", "/end", "/tn", task], timeout=10)
            except Exception:
                pass

    # ---------- lifecycle ----------

    def running_pids(self):
        try:
            with open(self.pidfile, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return {}
        return {k: v for k, v in data.items() if alive(v)}

    def _list_processes(self):
        """列出所有 pythonw / mihomo 进程的命令行（给残留清理用）；失败返回空列表。"""
        try:
            out = proc.run([
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name LIKE 'mihomo%'\" "
                "| ForEach-Object { \"$($_.ProcessId)|$($_.Name)|$($_.CommandLine)\" }",
            ], timeout=15)
            raw = out.stdout if out is not None else b""
            text = raw.decode("utf-8", "ignore") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
            return text.splitlines()
        except Exception:
            return []

    def kill_orphans(self, kinds=("relay", "dhcp", "mihomo")):
        """清掉本项目残留的 relay/dhcp/mihomo（pids.json 漏记的旧进程）。
        返回 [(pid, kind), ...]。"""
        killed = []
        try:
            sidecar = (self.cfg.get("paths") or {}).get("sidecar") or self.run_dir
            for pid, kind in orphan_filter(self._list_processes(), ROOT, sidecar, kinds):
                if pid == os.getpid():
                    continue
                _kill_tree(pid)
                killed.append((pid, kind))
            if killed:
                self._append_log("relay", "ORPHAN_KILL " + ", ".join("%s:%s" % (k, p) for p, k in killed))
        except Exception:
            pass
        return killed

    def _save_pids(self, pids):
        try:
            with open(self.pidfile, "w", encoding="utf-8") as f:
                json.dump(pids, f, indent=2)
        except Exception:
            pass

    def _append_log(self, name, line):
        try:
            with open(os.path.join(self.log_dir, name + ".log"), "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), line))
        except Exception:
            pass

    def start(self, progress=None):
        def _p(msg):
            if progress:
                try:
                    progress(msg)
                except Exception:
                    pass
        topo = topology_mod.get((self.cfg.get("network") or {}).get("topology"))
        ok, notes = topo.preflight(self.cfg, self.cfg)
        for n in notes:
            with open(os.path.join(self.log_dir, "topology.log"), "a", encoding="utf-8") as f:
                f.write("[%s] %s: %s\n" % (time.strftime("%H:%M:%S"), topo.key, n))
        if not ok:
            raise RuntimeError("拓扑体检未通过：\n  " + "\n  ".join(notes))
        if topo.key != "same_lan_gateway":
            raise RuntimeError("拓扑 %s 尚未实现（已按设计预留接入点），见 docs/拓扑-热点方案.md" % topo.key)

        cfg = self.cfg
        net = cfg["network"]
        if not _host_list(net):
            raise RuntimeError("还没有添加主机：先在「连接方式」里点「发现主机」，在弹窗里把主机「添加」进来")

        # 步骤表先算出来并发给 UI（步骤进度条），这样点下「启动任务」立刻看到整条步骤，
        # 不用等 stop/清残留/快照 这几百毫秒；顺序：刷新订阅（仅无缓存时）/ 启动内核 / 启动中继 / 启动 DHCP 抢答
        profile = str((cfg.get("mihomo") or {}).get("profile") or "")
        sub = (cfg.get("mihomo") or {}).get("subscription") or ""
        bundled = config_mod.BUNDLED_PROFILE
        same_as_cache = False
        if profile and not profile.startswith(("http://", "https://")):
            try:
                same_as_cache = os.path.normcase(os.path.abspath(profile)) == os.path.normcase(os.path.abspath(bundled))
            except Exception:
                same_as_cache = False
        want_refresh = bool(sub and (profile in ("", "auto") or profile.startswith(("http://", "https://")) or same_as_cache))
        need_refresh = want_refresh and not os.path.exists(bundled)
        need_dhcp = (net.get("mode") or "dhcp") == "dhcp"
        plan = (["刷新订阅"] if need_refresh else []) + ["启动内核", "启动中继"] + (["启动 DHCP 抢答"] if need_dhcp else [])
        _p({"steps": plan, "step": None})

        self.stop(quiet=True)
        self.cleanup_legacy()
        snap = self.snapshot()

        pids = {}
        try:
            # 0) 订阅刷新：URL/本地文件 → data/profile.yaml
            if want_refresh:
                # 有缓存就直接用：启动不再等订阅站联网（之前订阅慢会把「启动任务」拖到 10 秒+）。
                # 想拿最新节点/配置点「订阅」页卡片上的 ↻ 刷新；只有完全没有缓存时才同步下载。
                if not need_refresh:
                    cfg["mihomo"]["profile"] = bundled
                    self._append_log("mihomo", "SUB_REFRESH skip (use cached profile)")
                else:
                    _p({"steps": plan, "step": "刷新订阅"})
                    res = subscription_mod.refresh(cfg)
                    if res and res.get("ok"):
                        cfg["mihomo"]["profile"] = bundled
                        self._append_log("mihomo", "SUB_REFRESH ok proxies=%s groups=%s rules=%s" % (
                            res.get("proxies"), res.get("groups"), res.get("rules")))
                    elif res and res.get("cached"):
                        cfg["mihomo"]["profile"] = bundled
                        self._append_log("mihomo", "SUB_REFRESH_FAIL %r (using cached)" % (res.get("error"),))
                    else:
                        raise RuntimeError("订阅刷新失败且没有本地缓存")

            # 1) mihomo 边车
            _p({"steps": plan, "step": "启动内核"})
            conf_path, _ = mihomo_mod.prepare(cfg)
            binary = cfg.get("_mihomo_binary")
            if not binary:
                raise RuntimeError("找不到 mihomo 内核：运行 python sirocco.py core --install")
            p, log = self._spawn("mihomo", [binary, "-d", cfg["paths"]["sidecar"]])
            pids["mihomo"] = p.pid
            self._save_pids(pids)
            if not self._wait_port("127.0.0.1", cfg["mihomo"]["mixed_port"], 25):
                raise RuntimeError("mihomo 没起来，看 %s" % log)

            # 固定节点：主机看到的 NAT 类型由节点协议决定（hysteria2=全锥→A，
            # vmess/anytls 的 UDP 中转多为对称→F），不能交给 url-test 每次乱跳
            node = (cfg.get("mihomo") or {}).get("node") or ""
            if node:
                try:
                    mihomo_mod.select_node(cfg["mihomo"]["controller"],
                                           cfg["mihomo"].get("group") or "节点选择", node)
                except Exception as e:
                    self._append_log("mihomo", "PIN_NODE_FAIL %r" % (e,))

            # 2) 数据面中继
            _p({"steps": plan, "step": "启动中继"})
            p, log = self._spawn("relay", relay_command(cfg))
            pids["relay"] = p.pid
            self._save_pids(pids)
            if not self._wait_log(log, "GW5_READY", 30):
                raise RuntimeError("中继没起来，看 %s" % log)

            # 3) DHCP 抢答（仅 dhcp 模式；manual 模式下主机手填 IP/网关/DNS，不需要也不可能抢答）
            if need_dhcp:
                _p({"steps": plan, "step": "启动 DHCP 抢答"})
                p, log = self._spawn("dhcp", racer_command(cfg))
                pids["dhcp"] = p.pid
                self._save_pids(pids)
                if not self._wait_log(log, "FAST_START", 20):
                    raise RuntimeError("DHCP 抢答没起来，看 %s" % log)
            else:
                self._append_log("dhcp", "MANUAL_MODE skip dhcp racer (console_ip=%s gateway=%s dns=%s)" % (
                    net["console_ip"], net["gateway"], net["dns"]))

            self._save_pids(pids)
            _p({"steps": plan, "step": ""})
            try:
                with open(os.path.join(self.run_dir, "started_at"), "w", encoding="utf-8") as f:
                    f.write(str(time.time()))
            except Exception:
                pass
            return {"pids": pids, "snapshot": snap}
        except Exception:
            # 任一组件起不来就把已经起来的全部收掉，不留半截进程
            try:
                self.stop(quiet=True)
            except Exception:
                pass
            raise

    def sync_dhcp(self, force=False):
        """只启停/重启 DHCP 抢答，不碰 mihomo/relay（连接方式切换用，秒级完成）。

        manual 模式：停掉抢答；dhcp 模式：没跑就拉起（force=True 则重启，用于改掩码）。
        返回 {"dhcp": bool}。
        """
        cfg = self.cfg
        mode = (cfg.get("network") or {}).get("mode") or "dhcp"
        pids = self.running_pids()
        alive = bool(pids.get("dhcp"))
        if mode == "manual":
            if alive:
                _kill_tree(pids["dhcp"])
                pids.pop("dhcp", None)
                self._save_pids(pids)
                self._append_log("dhcp", "MODE_SYNC manual: stopped dhcp racer")
            self.kill_orphans(("dhcp",))
            return {"dhcp": False}
        if alive and not force:
            return {"dhcp": True}
        if alive and force:
            _kill_tree(pids["dhcp"])
            pids.pop("dhcp", None)
            self._save_pids(pids)
            time.sleep(0.2)
        self.kill_orphans(("dhcp",))
        p, log = self._spawn("dhcp", racer_command(cfg))
        pids["dhcp"] = p.pid
        self._save_pids(pids)
        if not self._wait_log(log, "FAST_START", 20):
            raise RuntimeError("DHCP 抢答没起来，看 %s" % log)
        self._append_log("dhcp", "MODE_SYNC dhcp: started dhcp racer")
        return {"dhcp": True}

    def sync_hosts(self):
        """主机列表变化后只重启 relay 与 DHCP 抢答（mihomo 保持不动）；没有主机则停掉全部组件。"""
        cfg = self.cfg
        net = cfg.get("network") or {}
        hosts = _host_list(net)
        pids = self.running_pids()
        if not hosts:
            stopped = self.stop()
            return {"stopped": True, "pids": {}, "stopped_pids": stopped}
        if not pids:
            return {"stopped": False, "pids": {}, "note": "not-running"}
        for name in ("relay", "dhcp"):
            pid = pids.get(name)
            if pid:
                _kill_tree(pid)
                pids.pop(name, None)
        self._save_pids(pids)
        self.kill_orphans(("relay", "dhcp"))
        time.sleep(0.25)
        p, rlog = self._spawn("relay", relay_command(cfg))
        pids["relay"] = p.pid
        self._save_pids(pids)
        if not self._wait_log(rlog, "GW5_START", 20):
            self._append_log("relay", "HOST_SYNC relay failed")
            raise RuntimeError("中继没起来，看 %s" % rlog)
        if (net.get("mode") or "dhcp") != "manual":
            p2, dlog = self._spawn("dhcp", racer_command(cfg))
            pids["dhcp"] = p2.pid
            self._save_pids(pids)
            if not self._wait_log(dlog, "FAST_START", 20):
                self._append_log("dhcp", "HOST_SYNC racer failed")
                raise RuntimeError("DHCP 抢答没起来，看 %s" % dlog)
        self._append_log("relay", "HOST_SYNC relay/dhcp restarted for %d host(s)" % len(hosts))
        return {"stopped": False, "pids": pids}

    def stop(self, quiet=False):
        pids = self.running_pids()
        for name in ("dhcp", "relay", "mihomo"):
            pid = pids.get(name)
            if pid:
                _kill_tree(pid)
        # pids.json 可能漏记并发 start / 崩溃留下的孤儿；按命令行兜底清一遍
        self.kill_orphans()
        if os.path.exists(self.pidfile):
            try:
                os.remove(self.pidfile)
            except Exception:
                pass
        self.cleanup_legacy()
        return pids

    def status(self):
        pids = self.running_pids()
        net = self.cfg["network"]
        mode = net.get("mode") or "dhcp"
        rows = []
        for name in component_names(mode):
            rows.append({"component": name, "pid": pids.get(name),
                         "alive": bool(pids.get(name))})
        socks = self.cfg["relay"].get("socks") or ""
        socks_ok = False
        if socks:
            host, _, port = socks.rpartition(":")
            # 端口没开时 Windows 的 connect 要等超时才失败；0.25s 足够（开着时是毫秒级）。
            # 旧值 1.0s + 下面 group_now 的 2s，曾让「停止状态」的 /api/status 也要 3 秒。
            socks_ok = port_open(host or "127.0.0.1", port, timeout=0.25)
        tails = {}
        for name in ("mihomo", "relay", "dhcp"):
            tails[name] = _tail_lines(os.path.join(self.log_dir, name + ".log"), 3)
        node = ""
        group = (self.cfg.get("mihomo") or {}).get("group") or "节点选择"
        if pids.get("mihomo"):
            # 内核没在跑就别去连控制口：Windows 上连关闭的本地端口要等 ~2s，状态接口会被拖慢
            try:
                node = mihomo_mod.group_now(self.cfg["mihomo"]["controller"], group, timeout=0.8)
            except Exception:
                pass
        return {"components": rows, "socks_ready": socks_ok, "mode": mode,
                "topology": (self.cfg.get("network") or {}).get("topology") or "same_lan_gateway",
                "console": {"mac": net.get("console_mac"), "ip": net.get("console_ip"),
                            "gateway": net.get("gateway")},
                "node": {"group": group, "now": node,
                         "pinned": (self.cfg.get("mihomo") or {}).get("node") or ""},
                "tails": tails}
