"""本地控制台 API + 静态页面服务。

给 UI（以及 Tauri 壳）提供：状态、启停、节点、流量、日志、首次引导、发现主机、订阅导入。
只监听 127.0.0.1。
"""
import collections
import ctypes
import ipaddress
import json
import os
import platform
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__ as APP_VERSION
from . import config as config_mod
from . import corefetch
from . import mihomo as mihomo_mod
from . import natcheck
from . import netinfo
from . import prereq
from . import subscription as subscription_mod
from . import supervisor as sup_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_DIR = os.path.join(ROOT, "ui")
CONFIG_PATH = os.path.join(ROOT, "config.yaml")
NPCAP_DLL = r"C:\Windows\System32\Npcap\wpcap.dll"


class TrafficSampler:
    """从 mihomo /traffic（每秒一行 JSON）采样，并统计连接数与内核内存。"""

    def __init__(self, controller, pid_provider):
        self.controller = controller
        self.pid_provider = pid_provider
        self.samples = collections.deque(maxlen=1800)
        self.total_up = 0
        self.total_down = 0
        self.active = 0
        self.mem_mb = 0.0
        self.started = time.time()
        self.lock = threading.Lock()

    def run(self):
        while True:
            try:
                self._stream()
            except Exception:
                time.sleep(1.5)

    def _stream(self):
        url = "http://%s/traffic" % self.controller
        with urllib.request.urlopen(url, timeout=30) as r:
            for raw in r:
                line = raw.decode("utf-8", "ignore").strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                up = int(data.get("up") or 0)
                down = int(data.get("down") or 0)
                with self.lock:
                    self.samples.append({"t": int(time.time()), "up": up, "down": down})
                    self.total_up += up
                    self.total_down += down
                self._refresh_misc()

    def _refresh_misc(self):
        now = time.time()
        if now - getattr(self, "_last_misc", 0) < 2:
            return
        self._last_misc = now
        try:
            conns = mihomo_mod.api(self.controller, "/connections", timeout=3)
            conns = (conns or {}).get("connections") or []
            active = len(conns)
        except Exception:
            active = 0
        pid = self.pid_provider("mihomo")
        mem = 0.0
        if pid:
            try:
                h = ctypes.windll.kernel32.OpenProcess(0x1000 | 0x0400, False, int(pid))
                if h:
                    class PMC(ctypes.Structure):
                        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                                    ("PeakWorkingSetSize", ctypes.c_size_t),
                                    ("WorkingSetSize", ctypes.c_size_t),
                                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                                    ("PagefileUsage", ctypes.c_size_t),
                                    ("PeakPagefileUsage", ctypes.c_size_t)]
                    pmc = PMC()
                    pmc.cb = ctypes.sizeof(PMC)
                    ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
                    ctypes.windll.kernel32.CloseHandle(h)
                    mem = round(pmc.WorkingSetSize / 1048576.0, 1)
            except Exception:
                mem = 0.0
        with self.lock:
            self.active = active
            self.mem_mb = mem

    def snapshot(self):
        with self.lock:
            samples = list(self.samples)
            up = self.total_up
            down = self.total_down
            active = self.active
            mem = self.mem_mb
        return {"samples": samples[-900:], "total_up": up, "total_down": down,
                "active": active, "mem_mb": mem}


class App:
    def __init__(self, cfg_path=CONFIG_PATH):
        self.cfg_path = cfg_path
        self.sampler = None
        self.sampler_controller = None
        self._cache = None
        self._cache_ts = 0.0
        self._cache_lock = threading.Lock()
        self._refresh_running = False
        self._resolve_mutex = threading.Lock()
        self._adapters_cache = None
        self._adapters_ts = 0.0
        self._adapters_lock = threading.Lock()
        self._adapters_refreshing = False
        self._adapters_mutex = threading.Lock()
        # 扫描到的设备列表持久化到 data/devices.json（与 cfg 同目录），刷新页面后仍能看到 主机1/2/3…
        self.devices_path = os.path.join(os.path.dirname(os.path.abspath(cfg_path)), "data", "devices.json")
        self._conflict_cache = None
        self._conflict_ts = 0.0
        self._conflict_lock = threading.Lock()
        self._discover_lock = threading.Lock()
        self._discover = self._load_discover()
        self._core_job = {"running": False, "done": False, "error": "", "message": "",
                          "started": 0.0, "result": None}
        self._core_lock = threading.Lock()
        # 启停/重启放后台线程执行并加锁：冷启动（缓存过期 + 订阅刷新 + 起三组件）可能 5–15 秒，
        # 不能让 HTTP 请求一直挂着，也不能让重复点击并发跑两个 start（会互相 stop/抢端口）。
        self._action_lock = threading.Lock()
        self._action = ""
        self._action_started = 0.0
        self._action_finished = 0.0
        self._action_error = ""
        self._action_msg = ""
        self._action_steps = []      # 步骤进度条：当前动作的步骤表（启动：刷新订阅/启动内核/…）
        self._action_step = -1       # 当前走到第几步（-1 = 还没有）
        self._host_probe_lock = threading.Lock()
        self._host_status_lock = threading.Lock()
        self._host_status = None
        self._host_status_ts = 0.0
        self._host_states = {}
        self.httpd = None
        self._npcap_job = {"running": False, "done": False, "error": "", "message": "", "started": 0.0}
        self._npcap_lock = threading.Lock()

    def cfg(self):
        return config_mod.load(self.cfg_path)

    _ACTION_LABELS = {"start": "starting", "stop": "stopping", "restart": "restarting"}
    _ACTION_NAMES = {"starting": "启动", "stopping": "停止", "restarting": "重启"}

    def action(self, action):
        """启停/重启：立即返回，后台线程执行；同一时间只允许一个动作。
        返回 {ok: True, starting: True, action: 'starting'|'stopping'|'restarting'}
        或 {ok: False, busy: True, action: 当前动作, error: ...}。"""
        if action not in self._ACTION_LABELS:
            return {"error": "unknown action"}
        with self._action_lock:
            if self._action:
                name = self._ACTION_NAMES.get(self._action, "处理")
                return {"ok": False, "busy": True, "action": self._action,
                        "error": "正在%s，请稍候…" % name}
            self._action = self._ACTION_LABELS[action]
            self._action_started = time.time()
            self._action_error = ""
            self._action_msg = ""
            self._action_steps = []
            self._action_step = -1
        threading.Thread(target=self._run_action, args=(action,), daemon=True).start()
        return {"ok": True, "starting": True, "action": self._action}

    def _run_action(self, action):
        err = ""
        t0 = time.time()
        try:
            sup = self.supervisor(fresh=True)
            if action == "start":
                sup.start(progress=self._set_action_msg)
            elif action == "stop":
                self._action_steps = ["停止组件"]
                self._action_step = 0
                self._action_msg = "停止组件"
                sup.stop()
            elif action == "restart":
                self._action_steps = ["停止组件"]
                self._action_step = 0
                self._action_msg = "停止组件"
                sup.stop()
                time.sleep(1.5)
                sup.start(progress=self._set_action_msg)
        except Exception as e:
            err = str(e) or repr(e)
        finally:
            with self._action_lock:
                self._action = ""
                self._action_error = err
                self._action_msg = ""
                self._action_steps = []
                self._action_step = -1
                self._action_finished = time.time()
            try:
                self.append_log("action", "ACTION_%s %s in %.1fs" % (
                    action.upper(), ("FAIL " + err) if err else "ok", time.time() - t0))
            except Exception:
                pass

    def _set_action_msg(self, msg):
        """动作进度回调：sup.start 发 dict（steps 计划 + 当前 step）；也兼容纯字符串（旧调用/测试）。"""
        if isinstance(msg, dict):
            if msg.get("steps") is not None:
                self._action_steps = [str(x) for x in (msg.get("steps") or [])]
            step = msg.get("step")
            if step:
                self._action_msg = str(step)
                try:
                    self._action_step = self._action_steps.index(self._action_msg)
                except ValueError:
                    self._action_step = len(self._action_steps) - 1 if self._action_steps else -1
            return
        self._action_msg = msg or ""

    def append_log(self, name, text):
        """把一行写到 logs/<name>.log（目前只给动作错误兜底用；日志目录不存在则跳过）。"""
        try:
            log_dir = (self.resolved()[0].get("paths") or {}).get("logs") or ""
            if not log_dir:
                return
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, name + ".log"), "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), text))
        except Exception:
            pass

    def invalidate(self):
        with self._cache_lock:
            self._cache = None
            self._cache_ts = 0.0
        # 网卡列表与配置无关，不跟着作废（否则每次改配置后 /api/setup 又得等 2.5s PowerShell）
        with self._conflict_lock:
            self._conflict_cache = None
            self._conflict_ts = 0.0

    def conflict_info(self, dns_upstream="", force=False):
        """只读检测 TUN / fake-ip DNS 冲突（系统代理只记录不报警）；检测约 0.1s。
        setup 用 1 秒缓存；实时端点 /api/conflicts 用 force=True 每次都现测。"""
        with self._conflict_lock:
            if not force and self._conflict_cache is not None and time.time() - self._conflict_ts < 1.0:
                return self._conflict_cache
        try:
            info = netinfo.detect_conflicts(dns_upstream)
        except Exception:
            info = {"dns_hijack": False, "fake_answers": [], "sample": "", "system_proxy": "",
                    "tun_adapters": [], "warnings": []}
        info["checked_at"] = time.time()
        with self._conflict_lock:
            self._conflict_cache = info
            self._conflict_ts = time.time()
        return info

    def conflicts(self):
        """轻量实时冲突检测：前端每 2 秒轮询 /api/conflicts，不走完整 setup。"""
        net = self.cfg().get("network") or {}
        info = self.conflict_info(net.get("dns_upstream") or "", force=True)
        return {"ok": True, "conflicts": info, "checked_at": info.get("checked_at") or time.time()}

    def resolved(self, fresh=False):
        """带缓存：解析要调 PowerShell 探测网卡（每次 1-2 秒），
        状态页每 1.5 秒轮询、流量页每 1 秒轮询，不缓存会把接口拖到几秒响应。

        空闲久了缓存过期（600s）时**不再阻塞请求**：先返回旧值、后台刷新一次
        （stale-while-revalidate）；只有冷启动 / fresh=True 才同步解析，而且单飞
        （同一时刻只跑一次 resolve）。旧实现里 5 个并发轮询各拉起一次 PowerShell，
        每次 7.9s > UI 的 6s 超时 →「接口未响应」。"""
        now = time.time()
        with self._cache_lock:
            cached = self._cache
            ts = self._cache_ts
        if cached is not None:
            if not fresh:
                if now - ts < 600:
                    return cached
                with self._cache_lock:
                    kick = not self._refresh_running
                    if kick:
                        self._refresh_running = True
                if kick:
                    threading.Thread(target=self._refresh_resolved, daemon=True).start()
                return cached
            if now - ts < 3.0:
                return cached
        return self._resolve_single()

    def _refresh_resolved(self):
        try:
            self._resolve_single()
        except Exception:
            pass
        finally:
            with self._cache_lock:
                self._refresh_running = False

    def _resolve_single(self):
        with self._resolve_mutex:
            with self._cache_lock:
                if self._cache is not None and time.time() - self._cache_ts < 3.0:
                    return self._cache
            resolved, warns = config_mod.resolve(self.cfg(), allow_missing_console=True)
            resolved["_mihomo_binary"] = config_mod.find_mihomo_binary(resolved)
            with self._cache_lock:
                self._cache = (resolved, warns)
                self._cache_ts = time.time()
            return resolved, warns

    def supervisor(self, fresh=False):
        # fresh=True 给启停动作：必须拿最新配置/网卡解析，不能拿过期缓存去起组件
        resolved, _ = self.resolved(fresh=fresh)
        return sup_mod.Supervisor(resolved)

    def adapters(self):
        """网卡列表（PowerShell 探测约 2.5s）；同样用 SWR + 单飞，过期不卡请求。"""
        now = time.time()
        with self._adapters_lock:
            cached = self._adapters_cache
            ts = self._adapters_ts
        if cached is not None:
            if now - ts < 120:
                return cached
            with self._adapters_lock:
                kick = not self._adapters_refreshing
                if kick:
                    self._adapters_refreshing = True
            if kick:
                threading.Thread(target=self._refresh_adapters, daemon=True).start()
            return cached
        return self._adapters_single()

    def _refresh_adapters(self):
        try:
            self._adapters_single()
        except Exception:
            pass
        finally:
            with self._adapters_lock:
                self._adapters_refreshing = False

    def _adapters_single(self):
        with self._adapters_mutex:
            with self._adapters_lock:
                if self._adapters_cache is not None and time.time() - self._adapters_ts < 2.0:
                    return self._adapters_cache
            raw = netinfo.adapter_info()
            out = []
            for a in raw:
                out.append({
                    "name": a.get("Name") or "",
                    "description": a.get("InterfaceDescription") or a.get("Description") or "",
                    "ip": a.get("Ip") or "",
                    "mac": a.get("MacAddress") or "",
                    "gateway": a.get("Gateway") or "",
                    "link_speed": a.get("LinkSpeed") or "",
                })
            with self._adapters_lock:
                self._adapters_cache = out
                self._adapters_ts = time.time()
            return out

    def is_running(self):
        try:
            resolved, _ = self.resolved()
            st = sup_mod.Supervisor(resolved).status()
            return all(c["alive"] for c in st["components"])
        except Exception:
            return False

    def _any_running(self):
        """pid 文件里是否还有活着的组件（只读文件+进程存活，不触发网卡探测，也不受模式切换影响）。"""
        try:
            cfg = self.cfg()
            run = (cfg.get("paths") or {}).get("run") or "run"
            if not os.path.isabs(run):
                run = os.path.join(config_mod.ROOT, run)
            with open(os.path.join(run, "pids.json"), "r", encoding="utf-8") as f:
                data = json.load(f)
            return any(sup_mod.alive(v) for v in data.values())
        except Exception:
            return False

    # ---------- endpoints ----------

    def status(self):
        resolved, warns = self.resolved()
        sup = sup_mod.Supervisor(resolved)
        st = sup.status()
        uptime = 0
        run_dir = resolved["paths"]["run"]
        started = os.path.join(run_dir, "started_at")
        pidfile = os.path.join(run_dir, "pids.json")
        try:
            if os.path.exists(started):
                with open(started, "r", encoding="utf-8") as f:
                    uptime = int(time.time() - float(f.read().strip()))
            elif os.path.exists(pidfile):
                uptime = int(time.time() - os.path.getmtime(pidfile))
        except Exception:
            uptime = 0
        running = all(c["alive"] for c in st["components"])
        if not running:
            uptime = 0
        net = resolved["network"]
        return {**st, "running": running, "uptime": max(0, uptime), "warnings": warns,
                "action": self._action, "action_error": self._action_error,
                "action_message": self._action_msg,
                "action_steps": list(self._action_steps), "action_step": self._action_step,
                "action_started": self._action_started, "action_finished": self._action_finished,
                "mode": net.get("mode") or "dhcp",
                "config": {"interface": net["interface"],
                           "mode": net.get("mode") or "dhcp",
                           "pc_ip": net["pc_ip"],
                           "console_mac": net.get("console_mac"),
                           "console_ip": net["console_ip"],
                           "hosts": net.get("hosts") or [],
                           "router": net.get("router") or "",
                           "gateway": net.get("gateway"),
                           "dns": net.get("dns"),
                           "subnet_mask": net.get("subnet_mask") or "255.255.255.0",
                           "lease_seconds": net.get("lease_seconds"),
                           "dns_upstream": net["dns_upstream"],
                           "inject_mbps": resolved["relay"]["inject_mbps"],
                           "socks": resolved["relay"]["socks"],
                           "controller": resolved["mihomo"]["controller"],
                           "mixed_port": resolved["mihomo"]["mixed_port"]}}

    def traffic(self):
        self._ensure_sampler()
        if self.sampler is None:
            return {"samples": [], "total_up": 0, "total_down": 0, "active": 0, "mem_mb": 0}
        return self.sampler.snapshot()

    def _ensure_sampler(self):
        if self.sampler is not None:
            return
        resolved, _ = self.resolved()
        controller = resolved["mihomo"]["controller"]
        self.sampler_controller = controller
        sup = sup_mod.Supervisor(resolved)
        self.sampler = TrafficSampler(controller, lambda name: sup.running_pids().get(name))
        threading.Thread(target=self.sampler.run, daemon=True).start()

    def _mihomo_alive(self, resolved):
        """只读 pid 文件判断 mihomo 是否在跑（比 status() 快，避免连关闭端口白等）。"""
        try:
            return bool(sup_mod.Supervisor(resolved).running_pids().get("mihomo"))
        except Exception:
            return False

    def nodes(self):
        """节点列表：内核在跑就问控制口（有实时延迟/当前选中）；
        内核没跑（停止/重启中）就退回本地订阅里的节点，节点页不再报错。"""
        resolved, _ = self.resolved()
        group = resolved["mihomo"].get("group") or "节点选择"
        controller = resolved["mihomo"]["controller"]
        pinned = resolved["mihomo"].get("node") or ""
        out = {"group": group, "now": "", "pinned": pinned, "nodes": [], "error": "",
               "offline": False, "message": ""}
        proxies = None
        if self._mihomo_alive(resolved):
            try:
                proxies = mihomo_mod.proxies(controller)
            except Exception:
                proxies = None
        if proxies is not None:
            info = proxies.get(group) or {}
            out["now"] = info.get("now") or ""
            names = []
            for p in info.get("all") or []:
                if isinstance(p, dict):
                    names.append(p.get("name"))
                else:
                    names.append(p)
            for name in names:
                p = proxies.get(name) or {}
                proto = p.get("type") or ""
                # 嵌套策略组（自动选择等）与“剩余流量/套餐到期”信息节点不能当出口选
                if mihomo_mod.is_group_type(proto) or mihomo_mod.is_info_node(name):
                    continue
                hist = p.get("history") or []
                delay = hist[-1].get("delay") if hist else None
                out["nodes"].append({
                    "name": name,
                    "protocol": proto,
                    "udp_friendly": mihomo_mod.is_udp_friendly(proto),
                    "delay": delay,
                    "selected": name == out["now"],
                })
            return out

        # 内核没在跑：用本地订阅兜底，保证节点页在「已停止」状态下也有内容
        out["offline"] = True
        out["now"] = pinned
        prof = str(resolved["mihomo"].get("profile") or "")
        bundled = subscription_mod.profile_path()
        if (not prof or prof == "auto" or prof.startswith(("http://", "https://"))) and os.path.exists(bundled):
            prof = bundled
        if not prof or prof == "auto" or prof.startswith(("http://", "https://")):
            out["message"] = "加速任务未启动；本地还没有订阅缓存，启动任务后会自动拉取节点。"
            return out
        try:
            items = mihomo_mod.profile_nodes(prof, group)
        except Exception as e:
            out["message"] = "加速任务未启动；读取本地订阅失败：%s" % e
            return out
        out["nodes"] = [{**it, "delay": None, "selected": it["name"] == pinned} for it in items]
        if not items:
            out["message"] = "加速任务未启动；本地订阅里没有可直接选择的节点（可能使用 proxy-providers，需启动内核后加载）。"
        else:
            out["message"] = "加速任务未启动：下拉框里是本地订阅的节点（没有实时延迟），选好后点「启动任务」启动即可生效。"
        return out

    def set_node(self, name):
        """切换出口节点；内核在跑就热切换，没跑就只写 config（下次启动生效）。"""
        name = (name or "").strip()
        if not name:
            raise RuntimeError("节点名为空")
        resolved, _ = self.resolved()
        group = resolved["mihomo"].get("group") or "节点选择"
        offline = False
        if self._mihomo_alive(resolved):
            # 内核在跑：热切换；万一切换瞬间内核挂了，就退化成只写配置
            try:
                mihomo_mod.select_node(resolved["mihomo"]["controller"], group, name)
            except Exception:
                if self._mihomo_alive(resolved):
                    raise
                offline = True
        else:
            # 没在跑：不要在这里等 select_node 的重试（每次重试可能几秒），直接写配置
            offline = True
        cfg = self.cfg()
        cfg["mihomo"]["node"] = name
        config_mod.save(self.cfg_path, cfg)
        # 只同步解析缓存里的 node，不整份作废（整份作废会重新探测网卡，约 2s）
        with self._cache_lock:
            if self._cache is not None:
                try:
                    self._cache[0]["mihomo"]["node"] = name
                except Exception:
                    self._cache = None
                    self._cache_ts = 0.0
        return {"ok": True, "node": name, "offline": offline}

    def nat_test(self):
        """经当前出口节点做一次 NAT 行为测试（需要加速任务在跑）。"""
        resolved, _ = self.resolved()
        if not self._mihomo_alive(resolved):
            raise RuntimeError("加速任务未启动：先启动任务再测 NAT")
        group = resolved["mihomo"].get("group") or "节点选择"
        controller = resolved["mihomo"]["controller"]
        proxy = (resolved.get("relay") or {}).get("socks") or ""
        if not proxy:
            raise RuntimeError("当前是直连模式（未配置 socks 上游），无法经出口节点测 NAT")
        node = mihomo_mod.group_now(controller, group) or resolved["mihomo"].get("node") or ""
        res = natcheck.run(proxy=proxy)
        res["node"] = node
        res["group"] = group
        res["time"] = time.strftime("%H:%M:%S")
        res["ts"] = int(time.time())
        return res

    def refresh_resolved_profile(self):
        """订阅变化后只更新解析缓存里的 profile 路径，不重新探测网卡（省 1-2s）。"""
        new_prof = subscription_mod.profile_path() if os.path.exists(subscription_mod.profile_path()) else None
        with self._cache_lock:
            if self._cache is not None:
                if new_prof:
                    self._cache[0].setdefault("mihomo", {})["profile"] = new_prof
                else:
                    self._cache = None
                    self._cache_ts = 0.0

    # ---------- 多主机管理 ----------

    @staticmethod
    def _hosts_from_cfg(cfg):
        net = (cfg or {}).get("network") or {}
        raw = net.get("hosts")
        out = []
        if isinstance(raw, list):
            for h in raw:
                if isinstance(h, dict):
                    mac = netinfo.mac_dash_norm(h.get("mac"))
                    ip = str(h.get("ip") or "").strip()
                    if mac and ip and ip != "auto":
                        out.append({"mac": mac, "ip": ip})
        if not out and net.get("console_mac") and net.get("console_mac") != "auto" \
                and net.get("console_ip") and net.get("console_ip") != "auto":
            out.append({"mac": netinfo.mac_dash_norm(net["console_mac"]), "ip": str(net["console_ip"]).strip()})
        return out

    def host_status(self, force=False):
        """已添加主机的实时在线状态（连接方式页/仪表盘每 2 秒轮询）。

        主动 ARP 探测已添加主机：在线 = 应答；缓存 = 只在 ARP 缓存；离线 = 都没有。
        结果缓存 1 秒，避免多标签页/连点造成重复探测；探测本身串行化，
        避免页面恢复时多个并发请求各开一轮 ARP（叠起来会拖到 2-3 秒）。"""
        with self._host_probe_lock:
            now = time.time()
            with self._host_status_lock:
                if not force and self._host_status is not None and now - self._host_status_ts < 1.0:
                    return self._host_status
            try:
                cfg = self.cfg()
                hosts = self._hosts_from_cfg(cfg)
                if not hosts:
                    res = {"ok": True, "hosts": [], "online": 0, "total": 0, "checked_at": time.time()}
                else:
                    resolved, _ = self.resolved()
                    net = resolved["network"]
                    iface = net.get("interface") or ""

                    def build(pr):
                        out = []
                        for i, h in enumerate(hosts):
                            mac = netinfo.mac_norm(h["mac"])
                            p = pr.get(mac) or {}
                            state = p.get("state") or "offline"
                            out.append({"mac": mac, "ip": h["ip"], "label": "主机%d" % (i + 1),
                                        "state": state, "online": state == "online",
                                        "cached": state == "cached", "ip_now": p.get("ip_now") or ""})
                        return out

                    rows = build(netinfo.probe_hosts(iface, hosts, timeout=0.8))
                    with self._host_status_lock:
                        prev = dict(self._host_states)
                    # 在线↔缓存/离线变化要复测一次确认：ARP 偶发丢包不应让 UI 来回跳
                    if prev and any(prev.get(x["mac"]) not in (None, x["state"]) for x in rows):
                        rows2 = build(netinfo.probe_hosts(iface, hosts, timeout=0.8))
                        by2 = {x["mac"]: x for x in rows2}
                        for x in rows:
                            old = prev.get(x["mac"])
                            if old is not None and old != x["state"]:
                                r2 = by2.get(x["mac"])
                                if not r2 or r2["state"] != x["state"]:
                                    x["state"] = old
                                    x["online"] = old == "online"
                                    x["cached"] = old == "cached"
                    online = sum(1 for x in rows if x["state"] == "online")
                    with self._host_status_lock:
                        self._host_states = {x["mac"]: x["state"] for x in rows}
                    res = {"ok": True, "hosts": rows, "online": online, "total": len(rows),
                           "checked_at": time.time()}
            except Exception as e:
                res = {"ok": False, "hosts": [], "online": 0, "total": 0,
                       "error": str(e), "checked_at": time.time()}
            with self._host_status_lock:
                self._host_status = res
                self._host_status_ts = time.time()
            return res

    def _apply_hosts_cache(self, hosts, cfg):
        with self._cache_lock:
            if self._cache is not None:
                rnet = self._cache[0].setdefault("network", {})
                rnet["hosts"] = [dict(h) for h in hosts]
                if hosts:
                    rnet["console_mac"] = hosts[0]["mac"]
                    rnet["console_ip"] = hosts[0]["ip"]
                else:
                    rnet["console_mac"] = "auto"
                    rnet["console_ip"] = "auto"

    def host_action(self, body):
        action = str(body.get("action") or "")
        mac = netinfo.mac_dash_norm(body.get("mac"))
        if not mac:
            raise RuntimeError("MAC 格式不对")
        if action == "add":
            return self.add_host(mac, str(body.get("ip") or "").strip())
        if action == "remove":
            return self.remove_host(mac)
        raise RuntimeError("未知操作：%s" % action)

    def add_host(self, mac, ip_hint=""):
        """把设备加入主机列表并分配 IP：优先沿用扫描到的保留段 IP，否则从 .200–.250 挑空闲；运行中只重启 relay+DHCP。"""
        cfg = self.cfg()
        resolved, _ = self.resolved()
        rnet = resolved["network"]
        hosts = self._hosts_from_cfg(cfg)
        mac = netinfo.mac_dash_norm(mac)
        if any(netinfo.mac_dash_norm(h["mac"]) == mac for h in hosts):
            return {"ok": True, "already": True, "applied": {"stopped": False}, "setup": self.setup()}
        if mac == netinfo.mac_dash_norm(rnet.get("pc_mac")):
            raise RuntimeError("这是本机网卡，不能添加为主机")
        iface = rnet["interface"]
        pc_ip = rnet["pc_ip"]
        gw = rnet.get("gateway") or ""
        router = rnet.get("router") or ""
        prefix = int(rnet.get("prefix") or 24)
        try:
            for row in netinfo.arp_table():
                if router and row.get("ip") == router and row.get("mac") and netinfo.mac_dash_norm(row["mac"]) == mac:
                    raise RuntimeError("这是路由器，不能添加为主机")
        except RuntimeError:
            raise
        except Exception:
            pass
        used = [h["ip"] for h in hosts]
        chosen = ""
        try:
            net = ipaddress.ip_network("%s/%d" % (pc_ip, prefix), strict=False)
            if ip_hint:
                ip_obj = ipaddress.ip_address(ip_hint)
                last = int(ip_hint.rsplit(".", 1)[1])
                if ip_obj in net and 200 <= last <= 250 and ip_hint not in used and ip_hint not in (pc_ip, gw, router):
                    chosen = ip_hint
        except Exception:
            chosen = ""
        if not chosen:
            chosen = netinfo.pick_free_ip(iface, gw, pc_ip, prefix, exclude=tuple(used)) or ""
        if not chosen:
            raise RuntimeError("找不到空闲 IP（200–250 段全被占用）")
        hosts.append({"mac": mac, "ip": chosen})
        cfg.setdefault("network", {})["hosts"] = hosts
        cfg["network"]["console_mac"] = hosts[0]["mac"]
        cfg["network"]["console_ip"] = hosts[0]["ip"]
        config_mod.save(self.cfg_path, cfg)
        self._apply_hosts_cache(hosts, cfg)
        applied = {"stopped": False}
        if self._any_running():
            try:
                applied = sup_mod.Supervisor(self.resolved()[0]).sync_hosts()
            except Exception as e:
                applied = {"stopped": False, "error": str(e)}
        return {"ok": True, "added": {"mac": mac, "ip": chosen}, "applied": applied, "setup": self.setup()}

    def remove_host(self, mac):
        """从主机列表移除；若还剩其他主机则同步 relay+DHCP；删光则停止加速组件。"""
        cfg = self.cfg()
        self.resolved()
        hosts = self._hosts_from_cfg(cfg)
        mac = netinfo.mac_dash_norm(mac)
        rest = [h for h in hosts if netinfo.mac_dash_norm(h["mac"]) != mac]
        if len(rest) == len(hosts):
            raise RuntimeError("主机不存在（可能已删除）")
        if rest:
            cfg.setdefault("network", {})["hosts"] = rest
            cfg["network"]["console_mac"] = rest[0]["mac"]
            cfg["network"]["console_ip"] = rest[0]["ip"]
        else:
            cfg.setdefault("network", {})["hosts"] = []
            cfg["network"]["console_mac"] = "auto"
            cfg["network"]["console_ip"] = "auto"
        config_mod.save(self.cfg_path, cfg)
        self._apply_hosts_cache(rest, cfg)
        applied = {"stopped": False}
        if self._any_running():
            try:
                sup = sup_mod.Supervisor(self.resolved()[0])
                if rest:
                    applied = sup.sync_hosts()
                else:
                    stopped = sup.stop()
                    applied = {"stopped": True, "stopped_pids": stopped}
            except Exception as e:
                applied = {"stopped": bool(not rest), "error": str(e)}
        return {"ok": True, "removed": mac, "applied": applied, "setup": self.setup()}

    def apply_subscription(self):
        """订阅激活/刷新后让内核生效：优先控制口热重载（毫秒级）；失败再整组重启。"""
        if not self._any_running():
            return {"reloaded": False, "restarted": False}
        try:
            resolved, _ = self.resolved()
            conf_path, _ = mihomo_mod.prepare(resolved)
            mihomo_mod.api(resolved["mihomo"]["controller"], "/configs?force=true", "PUT",
                           {"path": conf_path}, timeout=10)
            node = (resolved["mihomo"] or {}).get("node") or ""
            if node:
                try:
                    mihomo_mod.select_node(resolved["mihomo"]["controller"],
                                           resolved["mihomo"].get("group") or "节点选择", node)
                except Exception:
                    pass
            return {"reloaded": True, "restarted": False}
        except Exception:
            try:
                sup = sup_mod.Supervisor(self.resolved()[0])
                sup.stop()
                time.sleep(0.8)
                sup.start()
                return {"reloaded": False, "restarted": True}
            except Exception as e:
                return {"reloaded": False, "restarted": False, "error": str(e)}

    def sub_action(self, body):
        action = str(body.get("action") or "")
        changed = False
        apply_it = False
        extra = {}
        # 只读 / 本机打开类：不涉及订阅列表变更
        if action == "read_file":
            iid = str(body.get("id") or "")
            item = subscription_mod.get_item(iid)
            return {"ok": True, "id": iid, "name": item.get("name") or "",
                    "text": subscription_mod.read_item_file(iid)}
        if action == "share":
            return subscription_mod.share_item(str(body.get("id") or ""))
        if action == "open":
            iid = str(body.get("id") or "")
            what = str(body.get("what") or "file")
            item = subscription_mod.get_item(iid)
            if what == "home":
                home = (item.get("home_url") or "").strip()
                if not home.startswith(("http://", "https://")):
                    raise RuntimeError("该订阅没有主页地址（先刷新一次订阅）")
                webbrowser.open(home)
                return {"ok": True, "opened": home}
            path = subscription_mod.item_file_path(iid)
            if not os.path.exists(path):
                raise RuntimeError("订阅缓存文件不存在")
            if hasattr(os, "startfile"):
                os.startfile(path)
            else:
                webbrowser.open("file://" + path)
            return {"ok": True, "opened": path}
        if action == "edit_info":
            res = subscription_mod.update_item_info(str(body.get("id") or ""),
                                                    name=body.get("name"), home_url=body.get("home_url"))
            data = subscription_mod.list_all()
            return {"ok": True, **data, "item": res.get("item")}
        if action == "import_url":
            url = str(body.get("url") or "").strip()
            if not url:
                raise RuntimeError("订阅链接为空")
            subscription_mod.import_source(url, cfg_path=self.cfg_path, name=body.get("name") or None)
            changed = True
            apply_it = True
        elif action == "add":
            name = (body.get("name") or "").strip() or None
            if body.get("content"):
                subscription_mod.import_text(str(body["content"]), cfg_path=self.cfg_path, name=name)
            elif body.get("url"):
                subscription_mod.import_source(str(body["url"]).strip(), cfg_path=self.cfg_path, name=name)
            elif body.get("file"):
                subscription_mod.import_source(str(body["file"]).strip(), cfg_path=self.cfg_path, name=name)
            else:
                raise RuntimeError("请填写订阅链接、本地 YAML 路径或粘贴 YAML 内容")
            changed = True
            apply_it = True
        elif action == "import_verge":
            res = subscription_mod.import_verge_all(cfg_path=self.cfg_path)
            changed = True
            apply_it = True
            extra = {"imported": len(res.get("imported") or []), "skipped": res.get("skipped") or []}
        elif action == "activate":
            subscription_mod.activate(str(body.get("id") or ""), cfg_path=self.cfg_path)
            changed = True
            apply_it = True
        elif action == "refresh":
            iid = str(body.get("id") or "")
            if not iid:
                iid = subscription_mod.info().get("id") or ""
            proxy = ""
            if body.get("proxy"):
                try:
                    resolved, _ = self.resolved()
                    proxy = ((resolved.get("relay") or {}).get("socks") or "127.0.0.1:17890")
                except Exception:
                    proxy = "127.0.0.1:17890"
            res = subscription_mod.refresh_item(iid, cfg_path=self.cfg_path, proxy=proxy)
            changed = bool(res.get("active"))
            apply_it = changed
            extra = {"proxied": bool(proxy)}
        elif action == "save_file":
            res = subscription_mod.save_item_file(str(body.get("id") or ""),
                                                  str(body.get("text") or ""),
                                                  cfg_path=self.cfg_path)
            changed = True
            apply_it = bool(res.get("active"))
            extra = {"edited": True}
        elif action == "delete":
            res = subscription_mod.delete_item(str(body.get("id") or ""), cfg_path=self.cfg_path)
            changed = True
            # 删掉最后一个订阅时没有可生效的 profile，不动正在跑的内核
            apply_it = bool(subscription_mod.list_all().get("active"))
            extra = {"was_active": res.get("was_active")}
        else:
            raise RuntimeError("未知操作：%s" % action)
        if changed:
            self.refresh_resolved_profile()
        applied = self.apply_subscription() if apply_it else {"reloaded": False, "restarted": False}
        data = subscription_mod.list_all()
        return {"ok": True, **data, "applied": applied, **extra}

    def logs(self, which, lines=160):
        resolved, _ = self.resolved()
        path = os.path.join(resolved["paths"]["logs"], "%s.log" % which)
        return self._tail(path, lines)

    @staticmethod
    def _tail(path, lines):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.readlines()[-int(lines):]
            return {"lines": [ln.rstrip() for ln in content]}
        except Exception as e:
            return {"lines": [], "error": str(e)}

    # ---------- 首次设置 / 主机发现 / 内核 / 订阅 ----------

    def setup(self):
        cfg = self.cfg()
        warns = []
        resolved = None
        resolve_error = ""
        try:
            resolved, warns = self.resolved()
        except Exception as e:
            resolve_error = str(e)
        net = ((resolved or {}).get("network") or cfg.get("network") or {})
        adapters = self.adapters()
        if resolved is not None and "_mihomo_binary" in resolved:
            binary = resolved.get("_mihomo_binary")
        else:
            binary = config_mod.find_mihomo_binary(cfg)
        prof = config_mod.profile_info(cfg)
        sub = subscription_mod.info()
        sub.pop("source", None)  # 不把带 token 的订阅 URL 暴露给页面
        core = corefetch.info(cfg, binary=binary)
        npcap = os.path.exists(NPCAP_DLL)
        console_mac = net.get("console_mac") or "auto"
        console_configured = bool(console_mac and console_mac != "auto")
        hosts = []
        for i, h in enumerate(net.get("hosts") or []):
            if isinstance(h, dict) and h.get("mac"):
                hosts.append({"mac": h.get("mac"), "ip": h.get("ip") or "", "label": "主机%d" % (i + 1)})
        if not hosts and console_configured:
            hosts = [{"mac": console_mac, "ip": net.get("console_ip") or "", "label": "主机1"}]
        selected = None
        for a in adapters:
            if a["name"] == net.get("interface"):
                selected = a
                break
        missing = []
        if resolve_error or not net.get("interface"):
            missing.append("adapter")
        if not console_configured:
            missing.append("console")
        if not prof.get("exists"):
            missing.append("subscription")
        if not binary:
            missing.append("core")
        if not npcap:
            missing.append("npcap")
        ready = not missing and not resolve_error
        try:
            os_name = platform.platform()
        except Exception:
            os_name = "Windows"
        try:
            verge_sub = bool(config_mod.detect_verge_subscription())
        except Exception:
            verge_sub = False
        conflicts = self.conflict_info((net or {}).get("dns_upstream") or "")
        all_warns = list(warns) + list(conflicts.get("warnings") or [])
        return {
            "version": APP_VERSION,
            "config_exists": os.path.exists(self.cfg_path),
            "ready": ready,
            "missing": missing,
            "resolve_error": resolve_error,
            "warnings": all_warns,
            "conflicts": conflicts,
            "mode": net.get("mode") or "dhcp",
            "network": {
                "mode": net.get("mode") or "dhcp",
                "interface": net.get("interface") or "",
                "pc_ip": net.get("pc_ip") or "",
                "pc_mac": net.get("pc_mac") or "",
                "console_mac": console_mac,
                "console_ip": net.get("console_ip") or "",
                "hosts": hosts,
                "subnet_mask": net.get("subnet_mask") or "255.255.255.0",
                "router": net.get("router") or "",
                "gateway": net.get("gateway") or net.get("pc_ip") or "",
                "dns": net.get("dns") or net.get("pc_ip") or "",
                "dns_upstream": net.get("dns_upstream") or "",
                "lease_seconds": net.get("lease_seconds"),
            },
            "adapter": selected or {},
            "adapters": adapters,
            "hosts": hosts,
            "console": {"mac": console_mac, "ip": net.get("console_ip") or "",
                        "configured": console_configured},
            "profile": prof,
            "subscription": sub,
            "verge_subscription_available": verge_sub,
            "core": core,
            "npcap": npcap,
            "system": {
                "os": os_name,
                "python": platform.python_version(),
                "npcap": npcap,
                "link_speed": (selected or {}).get("link_speed") or "",
                "mihomo": core.get("version") or "",
                "mihomo_bundled": core.get("bundled") or False,
            },
            "discover": self.discover_state(),
            "core_job": self.core_state(),
            "npcap_job": self.npcap_job(),
        }

    def update_setup(self, body):
        cfg = self.cfg()
        changed = False
        mode_changed = False
        needs_restart = False      # relay/mihomo 启动参数或订阅变了 → 整体重启
        dhcp_restart = False       # 只影响 DHCP 抢答参数（掩码）
        iface_changed = False      # 换网卡：旧扫描结果作废
        was_running = self._any_running()
        old_mode = cfg["network"].get("mode") or "dhcp"
        desired_mode = old_mode
        if "mode" in body:
            mode = str(body.get("mode") or "").strip().lower()
            if mode not in ("dhcp", "manual"):
                raise RuntimeError("连接方式只支持 dhcp（自动）或 manual（手动 IP）：%r" % (body.get("mode"),))
            desired_mode = mode
            if old_mode != mode:
                cfg["network"]["mode"] = mode
                changed = True
                mode_changed = True
        # 切手动且 console_ip 还是 auto：固化当前解析出的地址，保证和正在用的 relay 参数一致
        pin_ip = ""
        if desired_mode == "manual" and not body.get("console_ip") and str(cfg["network"].get("console_ip") or "auto") == "auto":
            try:
                pin_ip = self.resolved()[0]["network"].get("console_ip") or ""
            except Exception:
                pin_ip = ""
        if body.get("interface"):
            name = str(body["interface"])
            names = [a["name"] for a in self.adapters()]
            if names and name not in names:
                raise RuntimeError("网卡不存在：%s" % name)
            if cfg["network"].get("interface") != name:
                cfg["network"]["interface"] = name
                changed = True
                needs_restart = True
                iface_changed = True
        if "console_mac" in body:
            mac = netinfo.mac_dash_norm(body.get("console_mac"))
            if not mac:
                raise RuntimeError("MAC 格式不对（示例：E8-A0-CD-D5-56-9B）")
            if cfg["network"].get("console_mac") != mac:
                cfg["network"]["console_mac"] = mac
                changed = True
                needs_restart = True
        if body.get("console_ip"):
            ip = str(body["console_ip"]).strip()
            try:
                ipaddress.ip_address(ip)
            except Exception:
                raise RuntimeError("IP 格式不对：%s" % ip)
            if cfg["network"].get("console_ip") != ip:
                cfg["network"]["console_ip"] = ip
                changed = True
                needs_restart = True
        if body.get("subnet_mask"):
            mask = str(body["subnet_mask"]).strip()
            try:
                ipaddress.IPv4Network("0.0.0.0/%s" % mask)
            except Exception:
                raise RuntimeError("子网掩码格式不对（示例：255.255.255.0）：%s" % mask)
            if (cfg["network"].get("subnet_mask") or "255.255.255.0") != mask:
                cfg["network"]["subnet_mask"] = mask
                changed = True
                if desired_mode == "dhcp":
                    dhcp_restart = True
        if body.get("dns_upstream"):
            dns_up = str(body["dns_upstream"]).strip()
            try:
                ipaddress.IPv4Address(dns_up)
            except Exception:
                raise RuntimeError("DNS 上游 IP 格式不对：%s" % dns_up)
            if (cfg["network"].get("dns_upstream") or "") != dns_up:
                cfg["network"]["dns_upstream"] = dns_up
                changed = True
                needs_restart = True
        imported = False
        if body.get("subscription"):
            subscription_mod.import_source(str(body["subscription"]), cfg=cfg)
            changed = True
            imported = True
            needs_restart = True
        elif body.get("subscription_content"):
            subscription_mod.import_text(str(body["subscription_content"]), cfg=cfg)
            changed = True
            imported = True
            needs_restart = True
        elif body.get("import_verge"):
            subscription_mod.import_verge(cfg=cfg)
            changed = True
            imported = True
            needs_restart = True
        # 旧接口改 console_mac/console_ip（主机1）时同步 network.hosts，避免与主机列表脱节
        hlist = [h for h in (cfg["network"].get("hosts") or []) if isinstance(h, dict)]
        if not hlist and cfg["network"].get("console_mac") not in (None, "", "auto"):
            hlist = [{"mac": cfg["network"].get("console_mac"), "ip": cfg["network"].get("console_ip") or "auto"}]
        if hlist:
            if body.get("console_mac"):
                hlist[0]["mac"] = netinfo.mac_dash_norm(body["console_mac"])
            if body.get("console_ip"):
                hlist[0]["ip"] = str(body["console_ip"]).strip()
            if pin_ip:
                hlist[0]["ip"] = pin_ip
            cfg["network"]["hosts"] = hlist
        restarted = False
        mode_synced = False
        restart_error = ""
        if changed:
            if pin_ip:
                cfg["network"]["console_ip"] = pin_ip
            config_mod.save(self.cfg_path, cfg)
            if needs_restart:
                self.invalidate()
            else:
                # 只动 mode / subnet_mask / 固化 IP：就地改解析缓存，不重新探测网卡（省 1-2s）
                with self._cache_lock:
                    if self._cache is not None:
                        try:
                            r_net = self._cache[0]["network"]
                            r_net["mode"] = cfg["network"].get("mode") or "dhcp"
                            r_net["subnet_mask"] = cfg["network"].get("subnet_mask") or "255.255.255.0"
                            if pin_ip:
                                r_net["console_ip"] = pin_ip
                        except Exception:
                            self._cache = None
                            self._cache_ts = 0.0
            # 换网卡才清空设备列表；只改主机 MAC / 模式 / 掩码时保留扫描结果（“提前锁定”后卡片仍显示 主机1/2/3…）
            if iface_changed:
                with self._discover_lock:
                    self._discover = {"running": False, "done": False, "found": [], "error": "",
                                      "stage": "", "seconds": 0, "started": 0.0, "scanned_at": 0.0}
                self._save_devices([], 0)
            elif "console_mac" in body:
                cur = netinfo.mac_norm(cfg["network"].get("console_mac"))
                with self._discover_lock:
                    for x in self._discover.get("found") or []:
                        x["current"] = bool(cur and x.get("mac") == cur)
            if body.get("restart", True) and was_running:
                try:
                    sup = sup_mod.Supervisor(self.resolved()[0])
                    if needs_restart:
                        sup.stop()
                        time.sleep(0.8)
                        sup.start()
                        restarted = True
                    elif mode_changed or dhcp_restart:
                        # 只切 DHCP 抢答的启停：mihomo/relay 保持不动，模式切换几乎瞬时完成
                        sup.sync_dhcp(force=dhcp_restart)
                        mode_synced = True
                except Exception as e:
                    restart_error = str(e)
        return {"ok": True, "changed": changed, "imported": imported,
                "restarted": restarted, "mode_synced": mode_synced,
                "restart_error": restart_error, "setup": self.setup()}

    def _load_discover(self):
        base = {"running": False, "done": False, "found": [], "error": "",
                "stage": "", "seconds": 0, "started": 0.0, "scanned_at": 0.0}
        try:
            with open(self.devices_path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            items = [x for x in (data.get("found") or []) if isinstance(x, dict) and x.get("mac")]
            ts = float(data.get("scanned_at") or 0)
            if items:
                base.update({"done": True, "found": items, "stage": "done", "scanned_at": ts})
        except Exception:
            pass
        return base

    def _save_devices(self, found, scanned_at):
        try:
            os.makedirs(os.path.dirname(self.devices_path), exist_ok=True)
            clean = [{k: v for k, v in x.items() if k != "current"} for x in (found or [])]
            tmp = self.devices_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"found": clean, "scanned_at": scanned_at}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.devices_path)
        except Exception:
            pass

    def discover_state(self):
        with self._discover_lock:
            return dict(self._discover)

    def start_discover(self, seconds=12):
        seconds = max(4, min(60, int(seconds or 12)))
        with self._discover_lock:
            if self._discover.get("running"):
                return dict(self._discover)
            prev = list(self._discover.get("found") or [])
            self._discover = {"running": True, "done": False, "found": prev, "error": "",
                              "stage": "arp", "seconds": seconds, "started": time.time(),
                              "scanned_at": self._discover.get("scanned_at") or 0.0}
        threading.Thread(target=self._discover_worker, args=(seconds,), daemon=True).start()
        return self.discover_state()

    def _discover_worker(self, seconds):
        try:
            resolved, _ = self.resolved()
            net = resolved["network"]

            def on_progress(p):
                with self._discover_lock:
                    self._discover["stage"] = p.get("stage") or ""
                    self._discover["found"] = p.get("found") or []

            found = netinfo.discover_console(
                net["interface"], net["pc_mac"], net["pc_ip"], net.get("prefix") or 24,
                seconds=seconds, on_progress=on_progress,
                listen_dhcp=((net.get("mode") or "dhcp") != "manual"),
                all_devices=True)
            try:
                cur_cfg = self.cfg()
                current = netinfo.mac_norm((cur_cfg.get("network") or {}).get("console_mac"))
                if current == "auto":
                    current = ""
            except Exception:
                current = ""
            for item in found:
                item["current"] = bool(current and item.get("mac") == current)
                item.setdefault("online", True)
            scanned = time.time()
            with self._discover_lock:
                self._discover.update({"found": found, "running": False, "done": True,
                                       "stage": "done", "error": "", "scanned_at": scanned})
            self._save_devices(found, scanned)
        except Exception as e:
            with self._discover_lock:
                self._discover.update({"running": False, "done": True, "stage": "done",
                                       "error": str(e)})

    def core_state(self):
        with self._core_lock:
            return dict(self._core_job)

    def start_core_install(self, force=False):
        with self._core_lock:
            if self._core_job.get("running"):
                return dict(self._core_job)
            self._core_job = {"running": True, "done": False, "error": "", "message": "准备下载…",
                              "started": time.time(), "result": None}
        threading.Thread(target=self._core_worker, args=(bool(force),), daemon=True).start()
        return self.core_state()

    def _core_worker(self, force):
        def log(msg):
            with self._core_lock:
                self._core_job["message"] = str(msg)

        try:
            res = corefetch.install_core(force=force, log=log)
            self.invalidate()
            with self._core_lock:
                self._core_job.update({"running": False, "done": True, "error": "",
                                       "message": "内核与 geodata 已就绪", "result": res})
        except Exception as e:
            with self._core_lock:
                self._core_job.update({"running": False, "done": True, "error": str(e),
                                       "message": "安装失败"})

    def stop_all(self):
        try:
            resolved, _ = self.resolved()
            return sup_mod.Supervisor(resolved).stop(quiet=True)
        except Exception:
            return {}

    # ---------- 打开目录 / 链接（白名单；给设置页快捷操作） ----------

    _OPEN_URLS = {
        "release": "https://github.com/silicon-sbt/Sirocco/releases/latest",
        "web": "https://silicon-sbt.github.io/Sirocco/",
        "npcap": "https://npcap.com/#download",
    }

    def open_target(self, target):
        """在资源管理器 / 默认浏览器里打开固定目标。只接受白名单，不接任意路径 / URL。"""
        target = str(target or "").strip().lower()
        url = self._OPEN_URLS.get(target)
        if url:
            webbrowser.open(url)
            return {"ok": True, "opened": url}
        if target in ("logs", "run", "data"):
            resolved, _ = self.resolved()
            paths = resolved.get("paths") or {}
            if target == "data":
                d = os.path.join(os.path.dirname(os.path.abspath(self.cfg_path)), "data")
            else:
                d = paths.get(target) or os.path.join(ROOT, target)
            os.makedirs(d, exist_ok=True)
            os.startfile(d)  # Windows: 用资源管理器打开
            return {"ok": True, "opened": d}
        raise RuntimeError("未知的打开目标：%r" % (target,))

    # ---------- 前置依赖（Npcap）一键安装 ----------

    def npcap_job(self):
        with self._npcap_lock:
            return dict(self._npcap_job)

    def start_npcap_install(self):
        """从 npcap.com 下载官方安装包并启动其安装向导。

        Npcap 免费版许可不允许随应用再分发、也没有静默安装参数，所以这里只做
        「自动下载官方安装包 + 拉起安装向导（UAC 提权，用户点几下）」。
        后台执行，立即返回；进度见 setup().npcap_job。"""
        if os.path.exists(NPCAP_DLL):
            return {"ok": True, "already": True}
        with self._npcap_lock:
            if self._npcap_job.get("running"):
                return {"ok": True, "started": True, "job": dict(self._npcap_job)}
            self._npcap_job = {"running": True, "done": False, "error": "",
                               "message": "正在从 npcap.com 下载官方安装包…", "started": time.time()}
        threading.Thread(target=self._npcap_worker, daemon=True).start()
        return {"ok": True, "started": True}

    def _npcap_set(self, message=""):
        with self._npcap_lock:
            j = dict(self._npcap_job)
            j["message"] = message
            self._npcap_job = j

    def _npcap_worker(self):
        err = ""
        msg = ""
        try:
            run_dir = (self.resolved()[0].get("paths") or {}).get("run") or os.path.join(ROOT, "run")
            os.makedirs(run_dir, exist_ok=True)
            dest = os.path.join(run_dir, "npcap-setup.exe")
            url = prereq.npcap_latest_url()
            self._npcap_set(message="正在下载 Npcap 安装包（%s）…" % url)
            prereq.download(url, dest, timeout=180)
            self._npcap_set(message="下载完成，正在启动 Npcap 安装向导…")
            try:
                os.startfile(dest)  # ShellExecute：会触发 UAC 提权
            except Exception:
                subprocess.Popen([dest])
            msg = "已启动 Npcap 安装向导：按提示点 Install 完成（需要管理员权限），装完回到这里点「刷新」"
        except Exception as e:
            err = str(e) or repr(e)
        finally:
            with self._npcap_lock:
                self._npcap_job = {"running": False, "done": True, "error": err,
                                   "message": err or msg,
                                   "started": self._npcap_job.get("started", time.time())}

    def shutdown(self):
        """停止加速组件并关掉 HTTP 服务（Tauri 壳退出时调用）。"""
        try:
            self.stop_all()
        except Exception:
            pass
        httpd = self.httpd
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SiroccoUI/0.2"

        def log_message(self, fmt, *args):
            pass

        def _note(self):
            try:
                line = "[%s] %s %s origin=%r ua=%r\n" % (
                    time.strftime("%H:%M:%S"), self.command, self.path,
                    self.headers.get("Origin"), (self.headers.get("User-Agent") or "")[:40])
                with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                       "logs", "ui-access.log"), "a", encoding="utf-8") as f:
                    f.write(line)
            except Exception:
                pass

        def _slow(self, t0):
            """慢请求留痕（logs/slow.log，≥1.5s 才记），方便回头查「接口未响应」。"""
            try:
                dt = time.time() - t0
                if dt < 1.5:
                    return
                with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                       "logs", "slow.log"), "a", encoding="utf-8") as f:
                    f.write("[%s] %.2fs %s %s\n" % (time.strftime("%H:%M:%S"), dt, self.command, self.path))
            except Exception:
                pass

        def _cors(self):
            # 只监听 127.0.0.1；允许本机页面（含将来 Tauri 的 tauri:// 源）访问
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def _static(self, path):
            rel = path.split("?")[0].lstrip("/") or "index.html"
            if ".." in rel:
                self._json({"error": "bad path"}, 400)
                return
            full = os.path.join(UI_DIR, rel)
            if os.path.isdir(full):
                full = os.path.join(full, "index.html")
            if not os.path.exists(full):
                self._json({"error": "not found"}, 404)
                return
            ctype = {"html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8",
                     "js": "application/javascript; charset=utf-8",
                     "svg": "image/svg+xml", "png": "image/png"}.get(rel.rsplit(".", 1)[-1], "text/plain")
            with open(full, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._note()
            t0 = time.time()
            url = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(url.query)
            try:
                if url.path == "/api/status":
                    self._json(app.status())
                elif url.path == "/api/traffic":
                    self._json(app.traffic())
                elif url.path == "/api/nodes":
                    self._json(app.nodes())
                elif url.path == "/api/logs":
                    self._json(app.logs(qs.get("name", ["relay"])[0],
                                        int(qs.get("lines", ["160"])[0])))
                elif url.path == "/api/setup":
                    self._json(app.setup())
                elif url.path == "/api/conflicts":
                    self._json(app.conflicts())
                elif url.path == "/api/host-status":
                    self._json(app.host_status())
                elif url.path == "/api/discover":
                    self._json(app.discover_state())
                elif url.path == "/api/core":
                    self._json({"job": app.core_state(),
                                "core": corefetch.info(app.cfg())})
                elif url.path == "/api/subscriptions":
                    self._json({"ok": True, **subscription_mod.list_all()})
                elif url.path.startswith("/api/"):
                    self._json({"error": "unknown api"}, 404)
                else:
                    self._static(url.path)
            except Exception as e:
                self._json({"error": str(e)}, 500)
            finally:
                self._slow(t0)

        def do_POST(self):
            self._note()
            t0 = time.time()
            url = urllib.parse.urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                body = json.loads(raw.decode() or "{}")
            except Exception:
                body = {}
            try:
                if url.path == "/api/action":
                    res = app.action(body.get("action") or "")
                    if res.get("error") == "unknown action":
                        self._json(res, 400)
                    else:
                        self._json(res)
                elif url.path == "/api/node":
                    self._json(app.set_node(body.get("name") or ""))
                elif url.path == "/api/nat":
                    self._json(app.nat_test())
                elif url.path == "/api/subscriptions":
                    self._json(app.sub_action(body))
                elif url.path == "/api/hosts":
                    self._json(app.host_action(body))
                elif url.path == "/api/config":
                    cfg = app.cfg()
                    for key in ("inject_mbps",):
                        if key in body:
                            cfg["relay"][key] = body[key]
                    if "node" in body:
                        cfg["mihomo"]["node"] = body["node"]
                    config_mod.save(app.cfg_path, cfg)
                    app.invalidate()
                    self._json({"ok": True})
                elif url.path == "/api/setup":
                    self._json(app.update_setup(body))
                elif url.path == "/api/discover":
                    self._json(app.start_discover(body.get("seconds", 12)))
                elif url.path == "/api/core":
                    if body.get("action") == "install":
                        self._json(app.start_core_install(force=bool(body.get("force"))))
                    else:
                        self._json({"error": "unknown action"}, 400)
                elif url.path == "/api/npcap":
                    if body.get("action") == "install":
                        self._json(app.start_npcap_install())
                    else:
                        self._json({"error": "unknown action"}, 400)
                elif url.path == "/api/open":
                    self._json(app.open_target(body.get("target") or ""))
                elif url.path == "/api/shutdown":
                    self._json({"ok": True})
                    threading.Thread(target=app.shutdown, daemon=True).start()
                else:
                    self._json({"error": "unknown api"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 500)
            finally:
                self._slow(t0)

    return Handler


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    # Windows 上 SO_REUSEADDR 会让两个进程同时绑定同一端口（之前出现过后端起了两份）
    allow_reuse_address = False
    daemon_threads = True
    # 默认 backlog 只有 5：启动期间前端多个轮询 + 多个标签页同时刷时可能被拒/连接重置 → 接口未响应
    request_queue_size = 64


def serve(port=18765):
    app = App()
    app._ensure_sampler()
    try:
        httpd = _ExclusiveHTTPServer(("127.0.0.1", int(port)), make_handler(app))
    except OSError as e:
        try:
            print("端口 %d 已被占用（多半是已经有一个 Sirocco 后端在跑）: %r" % (int(port), e), flush=True)
        except Exception:
            pass
        return
    app.httpd = httpd
    try:
        print("Sirocco UI: http://127.0.0.1:%d" % int(port), flush=True)
    except Exception:
        pass  # pythonw.exe 没有 stdout
    httpd.serve_forever()
    try:
        httpd.server_close()
    except Exception:
        pass
