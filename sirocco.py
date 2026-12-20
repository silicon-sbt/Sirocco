#!/usr/bin/env python3
"""Sirocco 命令行：一键编排主机加速器。

    python sirocco.py core --install  # 下载官方 mihomo + geodata 到 core/
    python sirocco.py sub <url|文件>  # 导入 Clash 订阅（缓存到 data/profile.yaml）
    python sirocco.py init            # 探测网卡/IP，生成 config.yaml
    python sirocco.py discover        # 抓主机 DHCP 请求，识别主机 MAC
    python sirocco.py plan            # 打印解析后的完整配置（不启动）
    python sirocco.py doctor          # 体检：Npcap/依赖/内核/订阅/端口/主机
    python sirocco.py start           # 启动 mihomo 边车 + 中继 + DHCP 抢答
    python sirocco.py stop            # 全部停止并清理历史遗留改动
    python sirocco.py status          # 运行状态 + 各组件日志尾巴
    python sirocco.py serve           # 启动本地 UI（默认 http://127.0.0.1:18765）
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(ROOT, "config.yaml")

if os.name == "nt" and sys.stdout is not None and sys.stdout.isatty():
    # 只有真的挂在控制台上时才改代码页；否则 os.system("chcp") 会新开一个黑窗
    try:
        os.system("chcp 65001 >nul")
    except Exception:
        pass
    try:
        # pythonw.exe 下 sys.stdout/stderr 是 None，直接 reconfigure 会崩
        if sys.stdout is not None:
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr is not None:
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, ROOT)

from sirocco import config as config_mod
from sirocco import corefetch
from sirocco import mihomo as mihomo_mod
from sirocco import netinfo
from sirocco import subscription as subscription_mod
from sirocco import supervisor as sup_mod


def _resolved(cfg):
    resolved, warns = config_mod.resolve(cfg, allow_missing_console=True)
    resolved["_mihomo_binary"] = config_mod.find_mihomo_binary(resolved)
    return resolved, warns


def cmd_init(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, warns = _resolved(cfg)
    out = config_mod.load(CONFIG_PATH)          # 保留用户已填的 auto
    out["network"]["interface"] = resolved["network"]["interface"]
    out["network"]["pc_ip"] = resolved["network"]["pc_ip"]
    out["network"]["pc_mac"] = resolved["network"]["pc_mac"]
    if resolved["network"]["console_mac"] != "auto":
        out["network"]["console_mac"] = resolved["network"]["console_mac"]
    if args.console_mac:
        out["network"]["console_mac"] = netinfo.mac_dash_norm(args.console_mac) or args.console_mac
    if args.console_ip:
        out["network"]["console_ip"] = args.console_ip
    if resolved["mihomo"]["profile"] != "auto":
        out["mihomo"]["profile"] = resolved["mihomo"]["profile"]
    config_mod.save(CONFIG_PATH, out)
    resolved, warns = _resolved(out)
    print("已写入 %s" % os.path.abspath(CONFIG_PATH))
    for w in warns:
        print("  ! %s" % w)
    print("网卡: %s  本机: %s/%s" % (resolved["network"]["interface"],
                                    resolved["network"]["pc_ip"], resolved["network"]["pc_mac"]))
    return 0


def cmd_discover(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, _ = _resolved(cfg)
    net = resolved["network"]
    print("正在监听 DHCP（%s，%d 秒）……请让主机开机连上 WiFi。" % (net["interface"], args.seconds))
    found = netinfo.dhcp_discover_macs(net["interface"], args.seconds,
                                       exclude=(net["pc_mac"].lower(),
                                                net["pc_mac"].replace("-", ":").lower()))
    if not found:
        print("没抓到任何 DHCP 请求（主机可能不在线，或还没重连 WiFi）")
        return 1
    for item in found:
        print("  MAC %s  (%s)" % (item["mac"], item["dhcp_type"] or "dhcp"))
    if args.save and found:
        cfg["network"]["console_mac"] = netinfo.mac_dash_norm(found[0]["mac"]) or found[0]["mac"]
        config_mod.save(CONFIG_PATH, cfg)
        print("已写入 console_mac = %s" % cfg["network"]["console_mac"])
    return 0


def cmd_plan(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, warns = _resolved(cfg)
    show = {k: v for k, v in resolved.items() if not k.startswith("_")}
    show["mihomo"]["binary_resolved"] = resolved.get("_mihomo_binary")
    print(json.dumps(show, ensure_ascii=False, indent=2))
    for w in warns:
        print("! %s" % w)
    return 0


def cmd_doctor(args):
    cfg = config_mod.load(CONFIG_PATH)
    ok = True
    checks = []

    def check(name, fn):
        nonlocal ok
        try:
            detail = fn()
            checks.append((True, name, detail))
        except Exception as e:
            ok = False
            checks.append((False, name, str(e)))

    def check_npcap():
        p = r"C:\Windows\System32\Npcap\wpcap.dll"
        if not os.path.exists(p):
            raise RuntimeError("未安装 Npcap（装 Wireshark 时勾选 Npcap 即可）")
        return "Npcap 已安装"

    def check_deps():
        import yaml  # noqa
        import scapy.all  # noqa
        return "scapy + pyyaml 可用"

    def check_binary():
        b = config_mod.find_mihomo_binary(cfg)
        if not b:
            raise RuntimeError("找不到 mihomo 内核：先运行 python sirocco.py core --install")
        ver = corefetch.core_version(b)
        return "%s%s%s" % (b, " (%s)" % ver if ver else "", " [core/]" if os.path.dirname(b) == config_mod.CORE_DIR else "")

    def check_geodata():
        missing = corefetch.missing_geodata()
        if missing:
            raise RuntimeError("缺少 geodata: %s（运行 python sirocco.py core --install）" % missing)
        return "Country.mmdb / geoip.dat / geosite.dat 齐全"

    def check_profile():
        prof = config_mod.profile_info(cfg)
        if not prof.get("exists"):
            raise RuntimeError("没有订阅：python sirocco.py sub <url|文件>，或在界面「首次设置」导入")
        return "%s（%s）" % (prof.get("source"), prof.get("mode"))

    def check_adapter():
        resolved, _ = _resolved(cfg)
        n = resolved["network"]
        return "%s %s %s (gw %s)" % (n["interface"], n["pc_ip"], n["pc_mac"], n["gateway"])

    def check_console():
        resolved, w = _resolved(cfg)
        n = resolved["network"]
        if n["console_mac"] == "auto":
            raise RuntimeError("console_mac 未配置（界面点「发现主机」或跑 discover）")
        free = not netinfo.ip_in_use(n["console_ip"], n["interface"])
        return "主机 %s 租约 %s（%s）" % (n["console_mac"], n["console_ip"],
                                     "当前空闲" if free else "警告：该 IP 已被占用")

    def check_ports():
        used = []
        for port in (17890, 19090):
            if sup_mod.port_open("127.0.0.1", port):
                used.append(port)
        if used:
            raise RuntimeError("端口已被占用: %s（加速器正在运行？先 stop 或找出占用进程）" % used)
        return "17890/19090 空闲"

    check("Npcap", check_npcap)
    check("Python 依赖", check_deps)
    check("mihomo 内核", check_binary)
    check("geodata", check_geodata)
    check("订阅 profile", check_profile)
    check("网卡", check_adapter)
    check("端口", check_ports)
    check("主机", check_console)
    for good, name, detail in checks:
        print("%s %-12s %s" % ("OK  " if good else "FAIL", name, detail))
    print("\n%s" % ("体检通过，可以 start" if ok else "有项目未通过，先按提示处理"))
    return 0 if ok else 2


def cmd_start(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, warns = _resolved(cfg)
    if resolved["network"]["console_mac"] == "auto":
        print("主机 MAC 未配置，先运行: python sirocco.py discover --save（或界面点「发现主机」）")
        return 2
    if not resolved.get("_mihomo_binary"):
        print("找不到 mihomo 内核：运行 python sirocco.py core --install（或填 mihomo.binary）")
        return 2
    for w in warns:
        print("! %s" % w)
    sup = sup_mod.Supervisor(resolved)
    info = sup.start()
    print("已启动:")
    for k, v in info["pids"].items():
        print("  %-7s pid=%s" % (k, v))
    print("快照: %s" % info["snapshot"])
    print("日志: %s" % os.path.abspath(resolved["paths"]["logs"]))
    return 0


def cmd_stop(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, _ = _resolved(cfg)
    sup = sup_mod.Supervisor(resolved)
    pids = sup.stop()
    print("已停止: %s" % (pids or "（本来就没在跑）"))
    print("历史遗留（静态 ARP / 旧防火墙规则 / 旧计划任务）已清理")
    return 0


def cmd_status(args):
    cfg = config_mod.load(CONFIG_PATH)
    try:
        resolved, _ = _resolved(cfg)
    except Exception as e:
        print("配置解析失败: %s" % e)
        return 2
    sup = sup_mod.Supervisor(resolved)
    st = sup.status()
    for row in st["components"]:
        print("%-7s %s  pid=%s" % (row["component"], "RUNNING" if row["alive"] else "stopped",
                                   row["pid"] or "-"))
    print("socks 入口: %s" % ("READY" if st["socks_ready"] else "DOWN"))
    node = st.get("node") or {}
    print("节点: %s -> %s%s" % (node.get("group"),
                                node.get("now") or "(未知)",
                                "  [已固定]" if node.get("pinned") else "  [自动选择，会跳]"))
    c = st["console"]
    print("主机: %s -> %s  网关/DNS: %s" % (c["mac"], c["ip"], c["gateway"]))
    for name, lines in st["tails"].items():
        if lines:
            print("\n[%s]" % name)
            for ln in lines:
                print("  " + ln)
    return 0


def cmd_node(args):
    cfg = config_mod.load(CONFIG_PATH)
    resolved, _ = _resolved(cfg)
    controller = resolved["mihomo"]["controller"]
    group = resolved["mihomo"].get("group") or "节点选择"
    if args.name:
        mihomo_mod.select_node(controller, group, args.name)
        cfg["mihomo"]["node"] = args.name
        config_mod.save(CONFIG_PATH, cfg)
        print("已固定 %s -> %s（并写入 config.yaml）" % (group, args.name))
        return 0
    now = mihomo_mod.group_now(controller, group)
    print("%s 当前: %s" % (group, now or "(未知，边车可能没起)"))
    protos = mihomo_mod.node_protocols(controller)
    udp_friendly = [n for n, p in protos.items()
                    if p in ("Hysteria2", "Hysteria", "Tuic", "Wireguard")]
    if udp_friendly:
        print("\nUDP 友好（主机 NAT 更好，A/B）：")
        for n in udp_friendly[:12]:
            print("  " + n)
    print("\n用法: python sirocco.py node \"香港HK-HY2\"")
    return 0


def cmd_topology(args):
    from sirocco import topology as topo_mod
    cfg = config_mod.load(CONFIG_PATH)
    current = (cfg.get("network") or {}).get("topology") or "same_lan_gateway"
    print("可用拓扑：")
    for t in topo_mod.all_topologies():
        mark = "*" if t["key"] == current else " "
        print(" %s %-18s %s" % (mark, t["key"], t["title"]))
        print("   %s" % t["requires"])
    if args.check:
        try:
            resolved, _ = _resolved(cfg)
        except Exception as e:
            print("\n配置解析失败：%s" % e)
            return 2
        topo = topo_mod.get(current)
        ok, notes = topo.preflight(cfg, resolved)
        print("\n当前拓扑 %s 体检：%s" % (current, "通过" if ok else "未通过"))
        for n in notes:
            print("  - %s" % n)
        return 0 if ok else 2
    return 0


def cmd_core(args):
    if args.install:
        res = corefetch.install_core(force=args.force, log=lambda s: print(s, flush=True))
        print("\n完成：%s" % res["core_dir"])
    info = corefetch.info(config_mod.load(CONFIG_PATH))
    print("mihomo: %s" % (info["path"] or "未找到"))
    if info["found"]:
        print("版本: %s  自带: %s  geodata: %s" % (
            info["version"] or "未知", "是" if info["bundled"] else "否",
            "齐全" if info["geodata_ok"] else "缺 %s" % info["geodata_missing"]))
    if not info["found"] or not info["geodata_ok"]:
        print("运行 python sirocco.py core --install 一键下载到 core/")
        return 2
    return 0


def cmd_sub(args):
    cfg = config_mod.load(CONFIG_PATH)
    if args.refresh:
        res = subscription_mod.refresh(cfg)
        if res and res.get("ok"):
            print("订阅已刷新：%s 个节点 / %s 个策略组 / %s 条规则" % (
                res.get("proxies"), res.get("groups"), res.get("rules")))
            return 0
        print("刷新失败：%s" % ((res or {}).get("error") or "没有配置订阅来源"))
        return 2
    if args.from_verge:
        res = subscription_mod.import_verge(cfg=cfg)
        config_mod.save(CONFIG_PATH, cfg)
    elif args.source:
        res = subscription_mod.import_source(args.source, cfg=cfg)
        config_mod.save(CONFIG_PATH, cfg)
    else:
        info = subscription_mod.info()
        print("订阅：%s" % (info["source_label"] or "（未导入）"))
        if info["exists"]:
            print("缓存：%s（%s 字节，更新于 %s）" % (info["path"], info["bytes"], info["updated_at"]))
            print("内容：%s 个节点 / %s 个策略组 / %s 条规则" % (
                info["proxies"], info["groups"], info["rules"]))
        prof = config_mod.profile_info(cfg)
        print("当前 profile：%s（%s）" % (prof.get("source") or "无", prof.get("mode")))
        print("用法: python sirocco.py sub <url|本地yaml> | --from-verge | --refresh")
        return 0 if info["exists"] or prof.get("exists") else 2
    print("已导入：%s 个节点 / %s 个策略组 / %s 条规则" % (
        res.get("proxies"), res.get("groups"), res.get("rules")))
    print("来源：%s" % res.get("source_label"))
    print("缓存：%s" % config_mod.BUNDLED_PROFILE)
    print("提示：如果加速器正在运行，请重启使新订阅生效（界面「重启」或 python sirocco.py stop/start）")
    return 0


def cmd_serve(args):
    from sirocco import serve as serve_mod
    serve_mod.serve(port=args.port)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Sirocco 主机加速器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("core", help="下载/检查 mihomo 内核与 geodata")
    p.add_argument("--install", action="store_true", help="下载官方 mihomo 与 geodata 到 core/")
    p.add_argument("--force", action="store_true", help="强制重新下载")
    p.add_argument("--check", action="store_true", help="只检查")
    p.set_defaults(func=cmd_core)

    p = sub.add_parser("sub", help="导入/查看订阅")
    p.add_argument("source", nargs="?", help="订阅 URL 或本地 Clash YAML 路径")
    p.add_argument("--status", action="store_true")
    p.add_argument("--from-verge", action="store_true", help="导入 Clash Verge 当前远程订阅")
    p.add_argument("--refresh", action="store_true", help="刷新当前订阅缓存")
    p.set_defaults(func=cmd_sub)

    p = sub.add_parser("init", help="探测并生成 config.yaml")
    p.add_argument("--console-mac")
    p.add_argument("--console-ip")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("discover", help="抓主机 DHCP 请求识别 MAC")
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--save", action="store_true")
    p.set_defaults(func=cmd_discover)

    sub.add_parser("plan", help="打印解析后的配置").set_defaults(func=cmd_plan)
    sub.add_parser("doctor", help="环境体检").set_defaults(func=cmd_doctor)
    sub.add_parser("start", help="启动全部组件").set_defaults(func=cmd_start)
    sub.add_parser("stop", help="停止全部组件").set_defaults(func=cmd_stop)
    sub.add_parser("status", help="运行状态").set_defaults(func=cmd_status)

    p = sub.add_parser("node", help="查看/固定出口节点")
    p.add_argument("name", nargs="?")
    p.set_defaults(func=cmd_node)

    p = sub.add_parser("topology", help="查看/体检拓扑（同局域网旁路由 / 热点）")
    p.add_argument("--check", action="store_true")
    p.set_defaults(func=cmd_topology)

    p = sub.add_parser("serve", help="启动本地 UI（默认 http://127.0.0.1:18765）")
    p.add_argument("--port", type=int, default=18765)
    p.set_defaults(func=cmd_serve)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        # pythonw.exe 下没有控制台，异常必须落到文件里，否则等于静默失败
        import traceback
        try:
            logdir = os.path.join(ROOT, "logs")
            os.makedirs(logdir, exist_ok=True)
            with open(os.path.join(logdir, "cli-error.log"), "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        raise
