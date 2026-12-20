"""下载/检查官方 mihomo 内核与 geodata 到 core/。

core/ 里的二进制与数据文件不入 git（见 .gitignore）；发行包会把它们打进 zip。
"""
import hashlib
import json
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
import zipfile

from . import config as config_mod
from . import proc

MIHOMO_RELEASE_API = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"
RULES_RELEASE_API = "https://api.github.com/repos/MetaCubeX/meta-rules-dat/releases/latest"
VERSION_FILE = "VERSION"
UA = "sirocco-accelerator"

GEODATA_ASSETS = {
    "Country.mmdb": "country.mmdb",
    "geoip.dat": "geoip.dat",
    "geosite.dat": "geosite.dat",
    "ASN.mmdb": "GeoLite2-ASN.mmdb",
}
REQUIRED_GEODATA = ("Country.mmdb", "geoip.dat", "geosite.dat")

_version_cache = {}


# GitHub 直连在部分网络下会超时/空回复；直连失败后回退到镜像（可用 SIROCCO_GH_PROXY 覆盖，逗号分隔）。
MIRROR_PREFIXES = ("https://gh-proxy.org/", "https://gh-proxy.com/")
DIRECT_TIMEOUT = 25


def _mirror_prefixes():
    env = (os.environ.get("SIROCCO_GH_PROXY") or "").strip()
    if env:
        return [p.strip().rstrip("/") + "/" for p in env.split(",") if p.strip()]
    return list(MIRROR_PREFIXES)


def _candidate_urls(url):
    """直连优先；GitHub 地址追加镜像候选。"""
    urls = [url]
    if url.startswith(("https://github.com/", "https://api.github.com/", "https://raw.githubusercontent.com/")):
        for p in _mirror_prefixes():
            urls.append(p + url)
    return urls


def _raw_get(url, timeout, dest=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if dest:
            with open(dest, "wb") as f:
                shutil.copyfileobj(r, f)
            return None
        return r.read()


def _http_get(url, timeout=120, dest=None, log=None):
    """下载；直连最多等 DIRECT_TIMEOUT 秒，失败后自动尝试镜像。"""
    errors = []
    cands = _candidate_urls(url)
    for i, cand in enumerate(cands):
        direct = i == 0
        t = min(timeout, DIRECT_TIMEOUT) if direct else timeout
        try:
            return _raw_get(cand, t, dest)
        except Exception as e:
            if dest:
                try:
                    if os.path.exists(dest):
                        os.remove(dest)
                except Exception:
                    pass
            host = urllib.parse.urlparse(cand).netloc
            errors.append("%s: %s" % (host, e))
            if log:
                log("  ! %s 失败：%s%s" % (host, e, "，切换镜像…" if i + 1 < len(cands) else ""))
    raise RuntimeError("下载失败（直连与镜像均失败）：" + "；".join(errors))


def _get_json(url, timeout=25):
    raw = _http_get(url, timeout=timeout)
    return json.loads(raw.decode("utf-8", "ignore"))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def pick_mihomo_asset(release):
    """从 release JSON 里挑 Windows amd64 资产：优先 compatible 版，其次标准版。"""
    assets = [a for a in (release or {}).get("assets") or [] if a.get("name") and a.get("browser_download_url")]
    patterns = [
        r"^mihomo-windows-amd64-compatible-v[\d.]+\.zip$",
        r"^mihomo-windows-amd64-v[\d.]+\.zip$",
        r"^mihomo-windows-amd64-v\d+-v[\d.]+\.zip$",
    ]
    for pat in patterns:
        rx = re.compile(pat, re.I)
        for a in assets:
            if rx.match(a["name"]):
                return a
    return None


def pick_geodata_assets(release):
    """返回 {目标文件名: {asset, sha_asset}}。"""
    assets = {a.get("name"): a for a in (release or {}).get("assets") or []}
    out = {}
    for target, name in GEODATA_ASSETS.items():
        a = assets.get(name)
        if not a:
            continue
        out[target] = {"asset": a, "sha_asset": assets.get(name + ".sha256sum")}
    return out


def _verify_sha(path, sha_url, log=None):
    if not sha_url:
        return None
    try:
        raw = _http_get(sha_url, timeout=25).decode("utf-8", "ignore").strip()
        expected = raw.split()[0].lower()
    except Exception as e:
        if log:
            log("  ! 取校验和失败（跳过校验）：%s" % e)
        return None
    actual = _sha256(path).lower()
    if expected != actual:
        raise RuntimeError("SHA256 校验失败：%s（期望 %s… 实际 %s…）" % (
            os.path.basename(path), expected[:12], actual[:12]))
    return actual


def _install_binary(core_dir, force=False, log=None):
    exe = os.path.join(core_dir, "mihomo.exe")
    if os.path.exists(exe) and not force:
        if log:
            log("mihomo 已存在，跳过（--force 可重装）")
        return {"ok": True, "skipped": True, "path": exe}
    log = log or (lambda s: None)
    release = _get_json(MIHOMO_RELEASE_API)
    tag = release.get("tag_name") or ""
    asset = pick_mihomo_asset(release)
    if not asset:
        raise RuntimeError("GitHub release 里没找到 Windows amd64 的 mihomo 资产")
    log("下载 mihomo %s（%s，%.1f MB）…" % (tag, asset["name"], (asset.get("size") or 0) / 1048576.0))
    tmp_zip = os.path.join(core_dir, "mihomo.download.zip")
    _http_get(asset["browser_download_url"], timeout=180, dest=tmp_zip, log=log)
    tmp_exe = os.path.join(core_dir, "mihomo.exe.tmp")
    try:
        with zipfile.ZipFile(tmp_zip) as zf:
            members = [m for m in zf.namelist() if m.lower().endswith(".exe")]
            if not members:
                raise RuntimeError("压缩包里没有 exe：%r" % (zf.namelist()[:5],))
            members.sort(key=lambda m: (os.path.basename(m).lower() != "mihomo.exe", len(m)))
            with zf.open(members[0]) as src, open(tmp_exe, "wb") as dst:
                shutil.copyfileobj(src, dst)
        os.replace(tmp_exe, exe)
    finally:
        for p in (tmp_zip, tmp_exe):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
    meta = {
        "tag": tag,
        "asset": asset["name"],
        "url": asset["browser_download_url"],
        "sha256": _sha256(exe),
        "size": os.path.getsize(exe),
        "downloaded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(os.path.join(core_dir, VERSION_FILE), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    log("已安装 %s → %s（%.1f MB）" % (tag, exe, meta["size"] / 1048576.0))
    return {"ok": True, "skipped": False, "path": exe, **meta}


def _install_geodata(core_dir, force=False, log=None):
    log = log or (lambda s: None)
    wanted = [n for n in GEODATA_ASSETS if force or not os.path.exists(os.path.join(core_dir, n))]
    if not wanted:
        if log:
            log("geodata 已齐全，跳过")
        return {"ok": True, "skipped": True, "installed": []}
    release = _get_json(RULES_RELEASE_API)
    picks = pick_geodata_assets(release)
    installed = []
    for target in wanted:
        item = picks.get(target)
        if not item:
            if target in REQUIRED_GEODATA:
                raise RuntimeError("meta-rules-dat release 里缺少 %s" % target)
            log("  ! 跳过可选文件 %s（上游没有该资产）" % target)
            continue
        a = item["asset"]
        tmp = os.path.join(core_dir, target + ".tmp")
        log("下载 %s（%.1f MB）…" % (target, (a.get("size") or 0) / 1048576.0))
        try:
            _http_get(a["browser_download_url"], timeout=180, dest=tmp, log=log)
            _verify_sha(tmp, (item.get("sha_asset") or {}).get("browser_download_url"), log)
            os.replace(tmp, os.path.join(core_dir, target))
            installed.append(target)
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
    return {"ok": True, "skipped": False, "installed": installed}


def install_core(force=False, log=None):
    """下载 mihomo 与 geodata 到 core/。返回摘要。"""
    core_dir = config_mod.CORE_DIR
    os.makedirs(core_dir, exist_ok=True)
    log = log or (lambda s: None)
    bin_res = _install_binary(core_dir, force=force, log=log)
    geo_res = _install_geodata(core_dir, force=force, log=log)
    return {"ok": True, "binary": bin_res, "geodata": geo_res, "core_dir": core_dir}


def core_version(binary, fresh=False):
    if not binary:
        return ""
    try:
        st = os.stat(binary)
        key = (binary, st.st_size, st.st_mtime)
    except Exception:
        return ""
    if not fresh and key in _version_cache:
        return _version_cache[key]
    version = ""
    tag = None
    try:
        with open(os.path.join(os.path.dirname(binary), VERSION_FILE), "r", encoding="utf-8") as f:
            tag = (json.load(f) or {}).get("tag")
    except Exception:
        tag = None
    if tag:
        version = tag
    else:
        try:
            out = proc.run([binary, "-v"], timeout=8)
            text = (out.stdout or b"").decode("utf-8", "replace")
            m = re.search(r"v\d+\.\d+\.\d+", text)
            if m:
                version = m.group(0)
        except Exception:
            version = ""
    _version_cache[key] = version
    return version


def geodata_dirs():
    dirs = [config_mod.CORE_DIR, os.path.join(config_mod.ROOT, "tools", "mihomo")]
    if config_mod.VERGE_PROFILE_DIR:
        dirs.append(config_mod.VERGE_PROFILE_DIR)
    return dirs


def missing_geodata():
    have = set()
    for d in geodata_dirs():
        for name in GEODATA_ASSETS:
            if os.path.exists(os.path.join(d, name)):
                have.add(name)
    return [n for n in REQUIRED_GEODATA if n not in have]


_UNSET = object()


def info(cfg=None, binary=_UNSET):
    """内核信息：路径、版本、是否自带、geodata 是否齐全。

    binary 省略时自动查找；显式传 None 表示“按未找到处理”。
    """
    if binary is _UNSET:
        binary = config_mod.find_mihomo_binary(cfg or config_mod.load())
    core_dir = config_mod.CORE_DIR
    bundled = False
    if binary:
        try:
            bundled = os.path.normcase(os.path.dirname(os.path.abspath(binary))) == os.path.normcase(os.path.abspath(core_dir))
        except Exception:
            bundled = False
    missing = missing_geodata()
    return {
        "found": bool(binary),
        "path": binary or "",
        "version": core_version(binary) if binary else "",
        "bundled": bundled,
        "core_dir": core_dir,
        "geodata_ok": not missing,
        "geodata_missing": missing,
    }
