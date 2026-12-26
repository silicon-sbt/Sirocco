#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""构建 Sirocco 发布包：自包含便携版 zip + 安装包 exe（完整 / 精简）。

做的事情：
  1. 复用 / 下载 Python 3.12 embeddable 运行时（内置 scapy + PyYAML，用户无需装 Python）
  2. 把 Sirocco.exe（Tauri 壳）+ 后端 + ui + core（mihomo + geodata）+ runtime 组装成 stage
  3. 打便携版 zip（含 core，离线可用）
  4. 用 Inno Setup 编译两个安装包：
       - Sirocco-Setup-<ver>.exe       完整：含 core，离线可用
       - Sirocco-Setup-<ver>-lite.exe  精简：不含 core，首次启动按「首次设置」在线下载内核
  5. 产物复制到 dist/

前置：
  - 已构建桌面壳：cd shell && npx tauri build --no-bundle
  - 已准备 core/：python sirocco.py core --install
  - Inno Setup 6 编译器 ISCC.exe（--iscc 指定，或自动查找常见位置）
  - 首次运行会联网下载 Python embeddable（华为镜像 / python.org）和 scapy、pyyaml 的 wheel；
    之后走缓存。

用法：
  python scripts/build_release.py
  python scripts/build_release.py --build-dir C:\SiroccoBuild --iscc C:\SiroccoBuild\inno-setup\ISCC.exe
  python scripts/build_release.py --no-lite
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = "0.2.1"
PY_VERSION = "3.12.10"
PY_ZIP = "python-%s-embed-amd64.zip" % PY_VERSION
PY_URLS = [
    "https://mirrors.huaweicloud.com/python/%s/%s" % (PY_VERSION, PY_ZIP),
    "https://www.python.org/ftp/python/%s/%s" % (PY_VERSION, PY_ZIP),
]
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"   # Evergreen Bootstrapper（微软允许随应用分发）
WEBVIEW2_NAME = "MicrosoftEdgeWebview2Setup.exe"
NPCAP_PAGE = "https://npcap.com/"
NPCAP_URL_FALLBACK = "https://npcap.com/dist/npcap-1.90.exe"
SHELL_EXE = os.path.join(ROOT, "shell", "src-tauri", "target", "release", "sirocco-shell.exe")
CORE_FILES = ["mihomo.exe", "Country.mmdb", "geoip.dat", "geosite.dat", "ASN.mmdb"]
CORE_REQUIRED = ["mihomo.exe", "Country.mmdb", "geoip.dat", "geosite.dat"]
APP_FILES = ["sirocco.py", "config.example.yaml", "README.md", "LICENSE", "THIRD_PARTY.md", "启动.bat"]
APP_DIRS = ["sirocco", "ui"]
TOOL_FILES = [
    "tools/datapath/gateway_relay5.py",
    "tools/datapath/fastwire.py",
    "tools/dhcp-race/dhcp_racer_fast.py",
]
SKIP_DIRS = {"__pycache__", ".pytest_cache"}


def log(msg):
    print("[build] " + msg, flush=True)


def download(urls, dest, min_size=1000):
    for url in urls:
        try:
            log("download " + url)
            tmp = dest + ".part"
            req = urllib.request.Request(url, headers={"User-Agent": "Sirocco-build"})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f)
            if os.path.getsize(tmp) < min_size:
                raise RuntimeError("too small: %d" % os.path.getsize(tmp))
            os.replace(tmp, dest)
            return True
        except Exception as e:
            log("  failed: %r" % (e,))
            try:
                os.remove(dest + ".part")
            except Exception:
                pass
    return False


def copy_tree(src, dst, skip=SKIP_DIRS):
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in skip]
        rel = os.path.relpath(dirpath, src)
        target_dir = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_dir, exist_ok=True)
        for name in filenames:
            if name.endswith(".pyc") or name.endswith(".map"):
                continue
            shutil.copy2(os.path.join(dirpath, name), os.path.join(target_dir, name))


def ensure_webview2(build_dir, cache_dir):
    """缓存 WebView2 Evergreen Bootstrapper（微软允许随应用分发；缺失时静默安装运行时）。
    返回本地路径；下载失败返回空串（安装器会退化成只提示）。"""
    dest = os.path.join(cache_dir, WEBVIEW2_NAME)
    if os.path.exists(dest) and os.path.getsize(dest) > 1000000:
        return dest
    os.makedirs(cache_dir, exist_ok=True)
    if download([WEBVIEW2_URL], dest, min_size=1000000):
        log("WebView2 bootstrapper cached: %.2f MB" % (os.path.getsize(dest) / 1048576.0))
        return dest
    log("WARN: WebView2 bootstrapper 下载失败（安装器将只提示，不自动装 WebView2）")
    return ""


def npcap_download_url():
    """从 npcap.com 首页解析最新免费版安装包地址（只下载官方安装包，不再分发本体）。"""
    try:
        req = urllib.request.Request(NPCAP_PAGE, headers={"User-Agent": "Mozilla/5.0 Sirocco-build"})
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", "ignore")
        vers = re.findall(r"npcap-(\d+(?:\.\d+)+)\.exe", html)
        if vers:
            vers.sort(key=lambda v: [int(x) for x in v.split(".")], reverse=True)
            return "https://npcap.com/dist/npcap-%s.exe" % vers[0]
    except Exception:
        pass
    return NPCAP_URL_FALLBACK


def ensure_runtime(build_dir, cache_dir):
    """准备 embeddable Python + scapy/pyyaml，返回 runtime/python 路径。"""
    rt = os.path.join(build_dir, "runtime", "python")
    marker = os.path.join(rt, "Lib", "site-packages", "scapy", "__init__.py")
    if not (os.path.exists(os.path.join(rt, "python.exe")) and os.path.exists(marker)):
        os.makedirs(rt, exist_ok=True)
        zpath = os.path.join(cache_dir, PY_ZIP)
        if not os.path.exists(zpath) or os.path.getsize(zpath) < 10000000:
            os.makedirs(cache_dir, exist_ok=True)
            if not download(PY_URLS, zpath, min_size=10000000):
                raise RuntimeError("Python embeddable 下载失败：请检查网络，或手动放到 %s" % zpath)
        log("extract " + zpath)
        with zipfile.ZipFile(zpath) as z:
            z.extractall(rt)
        wheels = os.path.join(cache_dir, "wheels")
        os.makedirs(wheels, exist_ok=True)
        have = [os.path.basename(p) for p in glob.glob(os.path.join(wheels, "*.whl"))]
        if not any(n.lower().startswith("scapy-") for n in have) or not any(n.lower().startswith("pyyaml-") for n in have):
            log("pip download scapy / pyyaml (cp312 win_amd64)")
            cmd = [sys.executable, "-m", "pip", "download", "--only-binary=:all:",
                   "--platform", "win_amd64", "--python-version", "312",
                   "--implementation", "cp", "--abi", "cp312", "--no-deps",
                   "-d", wheels, "scapy", "pyyaml"]
            subprocess.run(cmd, check=True)
        sp = os.path.join(rt, "Lib", "site-packages")
        os.makedirs(sp, exist_ok=True)
        for whl in glob.glob(os.path.join(wheels, "*.whl")):
            log("extract wheel " + os.path.basename(whl))
            with zipfile.ZipFile(whl) as z:
                z.extractall(sp)
        pth = os.path.join(rt, "python312._pth")
        with open(pth, "w", encoding="ascii", newline="\n") as f:
            f.write("python312.zip\n.\nLib\\site-packages\n..\\..\nimport site\n")
    else:
        log("runtime cached: " + rt)
    return rt


def stage_app(stage_dir, runtime_dir, include_core=True):
    if os.path.isdir(stage_dir):
        shutil.rmtree(stage_dir)
    os.makedirs(stage_dir)
    shutil.copy2(SHELL_EXE, os.path.join(stage_dir, "Sirocco.exe"))
    for rel in APP_FILES:
        src = os.path.join(ROOT, rel)
        if not os.path.exists(src):
            raise RuntimeError("缺少文件：%s" % rel)
        shutil.copy2(src, os.path.join(stage_dir, rel))
    for rel in APP_DIRS:
        copy_tree(os.path.join(ROOT, rel), os.path.join(stage_dir, rel))
    for rel in TOOL_FILES:
        dst = os.path.join(stage_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), dst)
    shutil.copytree(runtime_dir, os.path.join(stage_dir, "runtime", "python"))
    core_dst = os.path.join(stage_dir, "core")
    if include_core:
        os.makedirs(core_dst, exist_ok=True)
        for name in CORE_FILES:
            src = os.path.join(ROOT, "core", name)
            if not os.path.exists(src):
                if name in CORE_REQUIRED:
                    raise RuntimeError("core/ 缺少 %s；先执行: python sirocco.py core --install" % name)
                continue
            shutil.copy2(src, os.path.join(core_dst, name))
    manifest = {
        "name": "Sirocco",
        "version": VERSION,
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "runtime": "python-%s-embed-amd64 (+scapy, pyyaml)" % PY_VERSION,
        "core_included": bool(include_core and os.path.exists(os.path.join(core_dst, "mihomo.exe"))),
        "prerequisites": ["Windows 10/11 x64", "Npcap", "WebView2 Runtime"],
        "license": "GPL-3.0",
    }
    with open(os.path.join(stage_dir, "BUILD-INFO.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return stage_dir


def test_bundled_backend(stage_dir):
    """确认内置 Python 能 import scapy/pyyaml/sirocco（不启动服务）。"""
    exe = os.path.join(stage_dir, "runtime", "python", "python.exe")
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    p = subprocess.run([exe, "-c", "import scapy, yaml, sirocco; print('runtime-ok', scapy.__version__, yaml.__version__)"],
                       cwd=stage_dir, capture_output=True, timeout=60, env=env)
    out = (p.stdout or b"").decode("utf-8", "ignore").strip()
    err = (p.stderr or b"").decode("utf-8", "ignore").strip()
    if p.returncode != 0 or "runtime-ok" not in out:
        raise RuntimeError("内置运行时自检失败：rc=%s out=%r err=%r" % (p.returncode, out, err))
    log("runtime self-test: " + out)


def zip_dir(src_dir, zpath, arc_root):
    if os.path.exists(zpath):
        os.remove(zpath)
    total = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, _, filenames in os.walk(src_dir):
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                arc = os.path.join(arc_root, os.path.relpath(full, src_dir))
                zf.write(full, arc)
                total += 1
    log("zip %s (%d files, %.1f MB)" % (zpath, total, os.path.getsize(zpath) / 1048576.0))


def find_iscc(arg):
    cands = []
    if arg:
        cands.append(arg)
    cands += [
        r"C:\SiroccoBuild\inno-setup\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        r"C:\Users\A\AppData\Local\Programs\Inno Setup 6\ISCC.exe",
        shutil.which("ISCC.exe") or "",
        shutil.which("iscc") or "",
    ]
    for c in cands:
        if c and os.path.exists(c):
            return c
    raise RuntimeError("找不到 Inno Setup 编译器 ISCC.exe；用 --iscc 指定，或先安装 Inno Setup 6")


def build_installer(iscc, stage_dir, output_dir, setup_name, icon_file, webview2="", npcap_url=""):
    os.makedirs(output_dir, exist_ok=True)
    iss = os.path.join(ROOT, "installer", "Sirocco.iss")
    cmd = [iscc, "/Qp", "/DStage=" + stage_dir, "/DVersion=" + VERSION,
           "/DOutputDir=" + output_dir, "/DSetupName=" + setup_name, "/DIconFile=" + icon_file]
    if webview2:
        cmd.append("/DWebView2Setup=" + webview2)
    if npcap_url:
        cmd.append("/DNpcapUrl=" + npcap_url)
    cmd.append(iss)
    log("ISCC " + setup_name)
    p = subprocess.run(cmd, capture_output=True, timeout=600)
    out = (p.stdout or b"") + (p.stderr or b"")
    if p.returncode != 0:
        sys.stderr.write(out.decode("utf-8", "ignore")[-4000:] + "\n")
        raise RuntimeError("Inno Setup 编译失败（exit %s）" % p.returncode)
    exe = os.path.join(output_dir, setup_name + ".exe")
    if not os.path.exists(exe):
        raise RuntimeError("找不到安装包输出：%s" % exe)
    log("installer %s (%.1f MB)" % (exe, os.path.getsize(exe) / 1048576.0))
    return exe


def dir_size(path):
    total = 0
    for dirpath, _, filenames in os.walk(path):
        for fn in filenames:
            total += os.path.getsize(os.path.join(dirpath, fn))
    return total


def assemble_release(dist_dir, version):
    """Build the upload set for a GitHub Release into dist/release/.

    Stable, unversioned names (Sirocco-Setup.exe / -lite.exe / portable.zip) make
    https://github.com/<repo>/releases/latest/download/<name> work forever, so
    users get a one-click download link that never needs updating.
    """
    rel = os.path.join(dist_dir, "release")
    if os.path.isdir(rel):
        shutil.rmtree(rel)
    os.makedirs(rel)
    src = {
        "full": os.path.join(dist_dir, "Sirocco-Setup-%s.exe" % version),
        "lite": os.path.join(dist_dir, "Sirocco-Setup-%s-lite.exe" % version),
        "zip": os.path.join(dist_dir, "Sirocco-%s-portable.zip" % version),
    }
    pairs = [
        (src["full"], "Sirocco-Setup-%s.exe" % version, "Sirocco-Setup.exe"),
        (src["lite"], "Sirocco-Setup-%s-lite.exe" % version, "Sirocco-Setup-lite.exe"),
        (src["zip"], "Sirocco-%s-portable.zip" % version, "Sirocco-portable.zip"),
    ]
    for path, vname, stable in pairs:
        if not os.path.exists(path):
            raise RuntimeError("缺少构建产物：%s" % path)
        shutil.copy2(path, os.path.join(rel, vname))
        shutil.copy2(path, os.path.join(rel, stable))
    inst = os.path.join(ROOT, "install.ps1")
    if os.path.exists(inst):
        shutil.copy2(inst, os.path.join(rel, "install.ps1"))
    else:
        log("WARN: install.ps1 不存在，发布目录里将没有一键安装脚本")
    sums = []
    for name in sorted(os.listdir(rel)):
        p = os.path.join(rel, name)
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        sums.append("%s  %s" % (h.hexdigest(), name))
    with open(os.path.join(rel, "SHA256SUMS.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(sums) + "\n")
    log("release dir: %s (%d files, %.1f MB)" % (rel, len(os.listdir(rel)), dir_size(rel) / 1048576.0))
    return rel


def main():
    global VERSION
    ap = argparse.ArgumentParser(description="构建 Sirocco 发布包")
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--build-dir", default=r"C:\SiroccoBuild", help="构建目录（必须纯 ASCII，Inno 要求）")
    ap.add_argument("--iscc", default="", help="ISCC.exe 路径")
    ap.add_argument("--no-lite", action="store_true", help="不构建精简安装包（不含内核）")
    ap.add_argument("--no-zip", action="store_true", help="不打便携版 zip")
    ap.add_argument("--keep-stage", action="store_true", help="把完整 stage 复制到 dist/Sirocco-<ver>-portable/")
    ap.add_argument("--assemble-only", action="store_true", help="不重新构建，只用 dist/ 已有产物生成 dist/release/（发布上传目录）")
    args = ap.parse_args()
    VERSION = args.version

    if args.assemble_only:
        assemble_release(os.path.join(ROOT, "dist"), VERSION)
        return 0

    if not os.path.exists(SHELL_EXE):
        raise RuntimeError("找不到桌面壳：%s（先 cd shell; npx tauri build --no-bundle）" % SHELL_EXE)
    for name in CORE_REQUIRED:
        if not os.path.exists(os.path.join(ROOT, "core", name)):
            raise RuntimeError("core/ 缺少 %s；先执行: python sirocco.py core --install" % name)
    build_dir = os.path.abspath(args.build_dir)
    if any(ord(c) > 127 for c in build_dir):
        raise RuntimeError("--build-dir 必须是纯 ASCII 路径（Inno Setup 限制）：%s" % build_dir)
    cache_dir = os.path.join(build_dir, "cache")
    os.makedirs(cache_dir, exist_ok=True)
    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    iscc = find_iscc(args.iscc)

    runtime_dir = ensure_runtime(build_dir, cache_dir)
    webview2 = ensure_webview2(build_dir, cache_dir)
    if not webview2:
        raise RuntimeError("WebView2 bootstrapper 下载失败（安装包需要它来自动装 WebView2）；检查网络或把文件放到 cache/%s" % WEBVIEW2_NAME)
    npcap_url = npcap_download_url()
    log("npcap installer url: " + npcap_url)

    icon_src = os.path.join(ROOT, "shell", "src-tauri", "icons", "icon.ico")
    icon_file = os.path.join(build_dir, "icon.ico")
    if os.path.exists(icon_src):
        shutil.copy2(icon_src, icon_file)
    else:
        raise RuntimeError("缺少图标：%s" % icon_src)

    stage_full = stage_app(os.path.join(build_dir, "stage-full"), runtime_dir, include_core=True)
    test_bundled_backend(stage_full)
    log("stage-full: %.1f MB" % (dir_size(stage_full) / 1048576.0,))

    results = {}
    if not args.no_zip:
        zpath = os.path.join(dist, "Sirocco-%s-portable.zip" % VERSION)
        zip_dir(stage_full, zpath, "Sirocco-%s-portable" % VERSION)
        results["portable_zip"] = zpath
    if args.keep_stage:
        folder = os.path.join(dist, "Sirocco-%s-portable" % VERSION)
        if os.path.isdir(folder):
            shutil.rmtree(folder)
        shutil.copytree(stage_full, folder)

    out_dir = os.path.join(build_dir, "out")
    setup_full = build_installer(iscc, stage_full, out_dir, "Sirocco-Setup-%s" % VERSION, icon_file, webview2, npcap_url)
    dst_full = os.path.join(dist, os.path.basename(setup_full))
    shutil.copy2(setup_full, dst_full)
    results["setup_full"] = dst_full

    if not args.no_lite:
        stage_lite = stage_app(os.path.join(build_dir, "stage-lite"), runtime_dir, include_core=False)
        test_bundled_backend(stage_lite)
        setup_lite = build_installer(iscc, stage_lite, out_dir, "Sirocco-Setup-%s-lite" % VERSION, icon_file, webview2, npcap_url)
        dst_lite = os.path.join(dist, os.path.basename(setup_lite))
        shutil.copy2(setup_lite, dst_lite)
        results["setup_lite"] = dst_lite

    log("done:")
    for k, v in results.items():
        print("  %-12s %s (%.1f MB)" % (k, v, os.path.getsize(v) / 1048576.0))
    assemble_release(dist, VERSION)
    return 0


if __name__ == "__main__":
    sys.exit(main())
