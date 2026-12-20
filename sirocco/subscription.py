"""订阅管理：多订阅卡片 + 当前激活缓存。

存储：
  data/subs.json          订阅列表（active + items）与用量（subscription-userinfo）
  data/subs/<id>.yaml     每个订阅的 Clash YAML 缓存
  data/profile.yaml       当前激活订阅的缓存（mihomo 边车直接读它）
  data/profile.json       当前激活订阅的元信息

兼容旧接口：import_source / import_text / import_verge / refresh / info。
所有 data/ 文件含节点凭据，已 gitignore，绝不入库；对外只暴露 host/名称，不暴露 URL token。
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from . import proc
import uuid

import yaml

from . import config as config_mod

USER_AGENT = "clash-verge/v2.0.0"
PROFILE_NAME = "profile.yaml"
META_NAME = "profile.json"
STORE_NAME = "subs.json"
SUBS_DIR = "subs"


class SubscriptionError(RuntimeError):
    pass


# ---------------- HTTP / 解析 ----------------

def _http_get_meta(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            headers = {str(k).lower(): str(v) for k, v in r.headers.items()}
            return r.read(), headers
    except Exception as e:
        raise SubscriptionError("下载订阅失败：%s" % e)


def _http_get(url, timeout=30):
    return _http_get_meta(url, timeout=timeout)[0]


def _http_get_meta_proxy(url, proxy, timeout=45):
    """经本地 socks5（中继的 --socks 入口）用系统 curl 下载订阅；仅「更新（代理）」用。"""
    curl = shutil.which("curl") or r"C:\Windows\System32\curl.exe"
    if not curl or not os.path.exists(curl):
        raise SubscriptionError("系统里没有 curl，无法走代理更新")
    hdr = tempfile.NamedTemporaryFile(delete=False)
    body = tempfile.NamedTemporaryFile(delete=False)
    hdr.close()
    body.close()
    try:
        cmd = [curl, "-sS", "-L", "--max-time", str(timeout), "--socks5-hostname", proxy,
               "-A", USER_AGENT, "-D", hdr.name, "-o", body.name, url]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10, **proc.quiet_kwargs())
        except Exception as e:
            raise SubscriptionError("代理更新失败：%s" % e)
        if p.returncode != 0:
            msg = (p.stderr or b"").decode("utf-8", "ignore").strip() or ("curl exit %d" % p.returncode)
            raise SubscriptionError("代理更新失败：%s" % msg)
        headers = {}
        try:
            with open(hdr.name, "r", encoding="iso-8859-1", errors="ignore") as f:
                raw_hdr = f.read()
            for block in re.split(r"\r?\n\r?\n", raw_hdr):
                if not block.strip() or not block.lstrip().startswith("HTTP/"):
                    continue
                cur = {}
                for line in block.splitlines()[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        cur[k.strip().lower()] = v.strip()
                if cur:
                    headers = cur
        except Exception:
            headers = {}
        with open(body.name, "rb") as f:
            raw = f.read()
        if not raw:
            raise SubscriptionError("代理更新失败：订阅返回空内容")
        return raw, headers
    finally:
        for pth in (hdr.name, body.name):
            try:
                os.remove(pth)
            except Exception:
                pass


def parse_profile(raw, source="<subscription>"):
    """把订阅内容解析成 (data, text_to_save)。支持 Clash YAML 与 base64 包装。"""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    text = (raw or b"").decode("utf-8-sig", "ignore").strip()
    if not text:
        raise SubscriptionError("订阅内容为空（%s）" % source)
    data = None
    direct = None
    try:
        direct = yaml.safe_load(text)
        if isinstance(direct, dict):
            data = direct
    except Exception:
        data = None
    if not isinstance(data, dict):
        compact = "".join(text.split())
        try:
            decoded = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=False)
            decoded_text = decoded.decode("utf-8", "ignore")
            decoded_data = yaml.safe_load(decoded_text)
            if isinstance(decoded_data, dict):
                data = decoded_data
                text = decoded_text
        except Exception:
            data = None
    if not isinstance(data, dict):
        raise SubscriptionError("订阅内容不是 Clash YAML（需要包含 proxies 或 proxy-providers）")
    if not (data.get("proxies") or data.get("proxy-providers")):
        raise SubscriptionError("订阅里没有 proxies / proxy-providers，可能不是 Clash 格式订阅")
    saved = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=4096)
    return data, saved


def _parse_userinfo(headers):
    raw = (headers or {}).get("subscription-userinfo") or ""
    out = {}
    for part in raw.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip().lower()
            v = v.strip()
            try:
                out[k] = int(v)
            except Exception:
                out[k] = 0
    if not out:
        return None
    for key in ("upload", "download", "total", "expire"):
        out.setdefault(key, 0)
    return out


def _name_from_headers(headers, fallback=""):
    headers = headers or {}
    cd = headers.get("content-disposition") or ""
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I)
    if m:
        try:
            return urllib.parse.unquote(m.group(1).strip())
        except Exception:
            pass
    m = re.search(r'filename="?([^";]+)"?', cd)
    if m:
        return m.group(1).strip()
    pt = (headers.get("profile-title") or "").strip()
    if pt:
        if pt.lower().startswith("base64:"):
            try:
                return base64.b64decode(pt[7:]).decode("utf-8", "ignore").strip()
            except Exception:
                pass
        try:
            if re.fullmatch(r"[A-Za-z0-9+/=]+", pt):
                decoded = base64.b64decode(pt).decode("utf-8", "ignore").strip()
                if decoded:
                    return decoded
        except Exception:
            pass
        return pt
    return fallback or ""


def _refresh_name(item, headers):
    """刷新时更新名称：保留用户/Verge 自定义名（如「1111」），只在当前名是空的或等于域名时采用订阅头里的名称。"""
    hname = _name_from_headers(headers, "")
    if not hname:
        return
    cur = (item.get("name") or "").strip()
    host = (item.get("host") or "").strip()
    if not cur or cur == host or cur == (item.get("source") or ""):
        item["name"] = hname


def _refresh_home(item, headers):
    home = (headers.get("profile-web-page-url") or "").strip()
    if home.startswith(("http://", "https://")):
        item["home_url"] = home


def _host_of(source, kind):
    source = (source or "").strip()
    if kind == "url" or source.startswith(("http://", "https://")):
        try:
            return urllib.parse.urlparse(source).netloc or source
        except Exception:
            return source
    if source:
        return os.path.basename(source) or source
    return "粘贴内容"


def _id_for(source, kind):
    if kind in ("url", "file") and source:
        return hashlib.sha1(source.encode("utf-8")).hexdigest()[:10]
    return "p-" + uuid.uuid4().hex[:8]


# ---------------- 存储 ----------------

def profile_path():
    return config_mod.BUNDLED_PROFILE


def meta_path():
    return os.path.join(os.path.dirname(config_mod.BUNDLED_PROFILE), META_NAME)


def _data_dir():
    return os.path.dirname(config_mod.BUNDLED_PROFILE)


def subs_path():
    return os.path.join(_data_dir(), STORE_NAME)


def subs_dir():
    return os.path.join(_data_dir(), SUBS_DIR)


def _sub_file(iid):
    return os.path.join(subs_dir(), iid + ".yaml")


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _item_from_meta(meta, iid, src, kind):
    host = meta.get("host") or _host_of(src, kind)
    return {
        "id": iid,
        "name": meta.get("name") or host or "订阅",
        "host": host,
        "source": src,
        "kind": kind,
        "source_label": meta.get("source_label") or config_mod.mask_source(src),
        "added_ts": meta.get("added_ts") or meta.get("updated_ts") or int(time.time()),
        "updated_at": meta.get("updated_at") or "",
        "updated_ts": meta.get("updated_ts") or 0,
        "proxies": meta.get("proxies") or 0,
        "groups": meta.get("groups") or 0,
        "rules": meta.get("rules") or 0,
        "bytes": meta.get("bytes") or 0,
        "usage": meta.get("usage") or None,
        "home_url": meta.get("home_url") or "",
    }


def _load_store():
    path = subs_path()
    if os.path.exists(path):
        try:
            store = _read_json(path)
            if isinstance(store, dict) and isinstance(store.get("items"), list):
                store.setdefault("active", "")
                return store
        except Exception:
            pass
    # 迁移旧版单一订阅（data/profile.json + data/profile.yaml）
    store = {"active": "", "items": []}
    meta = _read_json(meta_path())
    if meta and os.path.exists(profile_path()):
        src = meta.get("source") or ""
        kind = meta.get("source_kind") or ("url" if src.startswith(("http://", "https://")) else ("file" if src else "paste"))
        iid = meta.get("id") or _id_for(src or "legacy", kind)
        item = _item_from_meta(meta, iid, src, kind)
        try:
            os.makedirs(subs_dir(), exist_ok=True)
            if not os.path.exists(_sub_file(iid)):
                shutil.copy2(profile_path(), _sub_file(iid))
        except Exception:
            pass
        store["active"] = iid
        store["items"] = [item]
        _save_store(store)
    return store


def _save_store(store):
    _write_json(subs_path(), {"active": store.get("active") or "", "items": store.get("items") or []})


def _public_item(item, active_id):
    return {
        "id": item.get("id") or "",
        "name": item.get("name") or "",
        "host": item.get("host") or "",
        "kind": item.get("kind") or "",
        "source_label": item.get("source_label") or "",
        "updated_at": item.get("updated_at") or "",
        "updated_ts": item.get("updated_ts") or 0,
        "proxies": item.get("proxies") or 0,
        "groups": item.get("groups") or 0,
        "rules": item.get("rules") or 0,
        "bytes": item.get("bytes") or 0,
        "usage": item.get("usage") or None,
        "home_url": item.get("home_url") or "",
        "active": item.get("id") == active_id,
    }


def _meta_for(item, data, saved):
    return {
        "id": item["id"],
        "name": item.get("name") or "",
        "host": item.get("host") or "",
        "source": item.get("source") or "",
        "source_kind": item.get("kind") or "",
        "source_label": item.get("source_label") or "",
        "updated_at": item.get("updated_at") or "",
        "updated_ts": item.get("updated_ts") or int(time.time()),
        "added_ts": item.get("added_ts") or int(time.time()),
        "proxies": len(data.get("proxies") or []),
        "groups": len(data.get("proxy-groups") or []),
        "rules": len(data.get("rules") or []),
        "bytes": len(saved.encode("utf-8")),
        "sha256": hashlib.sha256(saved.encode("utf-8")).hexdigest(),
        "usage": item.get("usage") or None,
        "home_url": item.get("home_url") or "",
    }


def _write_item(item, data, saved):
    _write_text(_sub_file(item["id"]), saved)
    item.update({
        "proxies": len(data.get("proxies") or []),
        "groups": len(data.get("proxy-groups") or []),
        "rules": len(data.get("rules") or []),
        "bytes": len(saved.encode("utf-8")),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated_ts": int(time.time()),
    })


def _write_active(item, data, saved):
    _write_text(profile_path(), saved)
    _write_json(meta_path(), _meta_for(item, data, saved))


def _apply_cfg(cfg, source, kind):
    m = cfg.setdefault("mihomo", {})
    m["subscription"] = source if kind in ("url", "file") else ""
    m["profile"] = "auto"


# ---------------- 导入 ----------------

def _finish(item, data, saved, headers, name, cfg=None, cfg_path=None, activate=True):
    store = _load_store()
    iid = item["id"]
    existing = next((x for x in store["items"] if x["id"] == iid), None)
    if existing and existing.get("added_ts"):
        item["added_ts"] = existing["added_ts"]
    hname = _name_from_headers(headers, "")
    item["name"] = (name or (existing or {}).get("name") or hname or item.get("host") or "订阅").strip() or "订阅"
    if item["kind"] == "paste" and not name and not hname and not existing:
        item["name"] = "粘贴的订阅"
    item["usage"] = _parse_userinfo(headers) if item["kind"] == "url" else None
    home = (headers.get("profile-web-page-url") or "").strip()
    if home.startswith(("http://", "https://")):
        item["home_url"] = home
    else:
        item["home_url"] = (existing or {}).get("home_url") or item.get("home_url") or ""
    _write_item(item, data, saved)
    if existing:
        store["items"][store["items"].index(existing)] = item
    else:
        store["items"].append(item)
    if activate:
        store["active"] = iid
        _write_active(item, data, saved)
        if cfg is not None:
            _apply_cfg(cfg, item["source"], item["kind"])
        elif cfg_path:
            c = config_mod.load(cfg_path)
            _apply_cfg(c, item["source"], item["kind"])
            config_mod.save(cfg_path, c)
    _save_store(store)
    out = {"ok": True, **_public_item(item, store.get("active") or "")}
    out["source"] = item.get("source") or ""
    out["source_kind"] = item.get("kind") or ""
    return out


def import_source(source, cfg=None, cfg_path=None, name=None, activate=True):
    """导入 URL 或本地文件；默认设为当前激活订阅。"""
    source = (source or "").strip().strip('"').strip("'")
    if not source:
        raise SubscriptionError("订阅来源为空")
    if source.startswith(("http://", "https://")):
        raw, headers = _http_get_meta(source)
        data, saved = parse_profile(raw, config_mod.mask_source(source))
        kind = "url"
        host = _host_of(source, "url")
        iid = _id_for(source, kind)
    else:
        path = os.path.abspath(os.path.expanduser(source))
        if not os.path.exists(path):
            raise SubscriptionError("找不到订阅文件：%s" % source)
        with open(path, "rb") as f:
            raw = f.read()
        data, saved = parse_profile(raw, os.path.basename(path))
        headers = {}
        kind = "file"
        host = _host_of(path, "file")
        iid = _id_for(path, kind)
        source = path
    item = {
        "id": iid, "name": name or "", "host": host, "source": source, "kind": kind,
        "source_label": config_mod.mask_source(source), "added_ts": int(time.time()),
    }
    return _finish(item, data, saved, headers, name, cfg=cfg, cfg_path=cfg_path, activate=activate)


def import_text(text, cfg=None, cfg_path=None, name=None, activate=True):
    data, saved = parse_profile(text, "粘贴内容")
    iid = _id_for("", "paste")
    item = {
        "id": iid, "name": name or "", "host": "粘贴内容", "source": "", "kind": "paste",
        "source_label": "粘贴导入", "added_ts": int(time.time()),
    }
    return _finish(item, data, saved, {}, name, cfg=cfg, cfg_path=cfg_path, activate=activate)


def import_verge(cfg=None, cfg_path=None):
    """从 Clash Verge 当前订阅导入（单个）。"""
    url = config_mod.detect_verge_subscription()
    if not url:
        raise SubscriptionError("没有在 Clash Verge 里找到当前远程订阅（可能是本地文件）")
    name = ""
    for it in config_mod.detect_verge_subscriptions():
        if it.get("url") == url:
            name = it.get("name") or ""
            break
    return import_source(url, cfg=cfg, cfg_path=cfg_path, name=name or None)


def import_verge_all(cfg=None, cfg_path=None):
    """把 Clash Verge 里的全部远程订阅都导入成卡片；当前激活保持不变。"""
    items = config_mod.detect_verge_subscriptions()
    if not items:
        raise SubscriptionError("Clash Verge 里没有远程订阅")
    cfg_obj = cfg
    if cfg_obj is None and cfg_path:
        cfg_obj = config_mod.load(cfg_path)
    cur_url = ((cfg_obj or {}).get("mihomo") or {}).get("subscription") or ""
    imported, skipped = [], []
    for it in items:
        try:
            res = import_source(it["url"], name=it.get("name") or None, activate=False)
            imported.append(res)
        except Exception as e:
            skipped.append({"name": it.get("name") or "", "error": str(e)})
    store = _load_store()
    ids = {x["id"] for x in store["items"]}
    active = store.get("active") or ""
    if active not in ids:
        by_src = {x.get("source"): x["id"] for x in store["items"]}
        active = by_src.get(cur_url) or (imported[0]["id"] if imported else (store["items"][0]["id"] if store["items"] else ""))
    if active:
        activate(active, cfg=cfg, cfg_path=cfg_path)
    else:
        _save_store(store)
    data = list_all()
    return {"ok": True, "imported": imported, "skipped": skipped, "active": data.get("active") or "",
            "items": data.get("items") or []}


# ---------------- 查询 / 切换 / 刷新 / 删除 ----------------

def list_all():
    store = _load_store()
    items = store.get("items") or []
    active = store.get("active") or ""
    if items and active not in {i["id"] for i in items}:
        active = items[0]["id"]
    return {"active": active, "items": [_public_item(i, active) for i in items]}


def activate(iid, cfg=None, cfg_path=None):
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    if not os.path.exists(_sub_file(iid)):
        refresh_item(iid, cfg=cfg, cfg_path=cfg_path)
        store = _load_store()
        item = next((x for x in store["items"] if x["id"] == iid), None)
        if not item:
            raise SubscriptionError("订阅缓存丢失，且刷新失败：%s" % iid)
    with open(_sub_file(iid), "r", encoding="utf-8") as f:
        cached = f.read()
    data, saved = parse_profile(cached, item.get("name") or "")
    store["active"] = iid
    _save_store(store)
    _write_active(item, data, saved)
    if cfg is not None:
        _apply_cfg(cfg, item.get("source") or "", item.get("kind") or "")
    elif cfg_path:
        c = config_mod.load(cfg_path)
        _apply_cfg(c, item.get("source") or "", item.get("kind") or "")
        config_mod.save(cfg_path, c)
    return {"ok": True, "item": _public_item(item, iid), "active": iid}


def refresh_item(iid, cfg=None, cfg_path=None, timeout=30, proxy=""):
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    src = item.get("source") or ""
    kind = item.get("kind") or ""
    if not src or kind not in ("url", "file"):
        raise SubscriptionError("该订阅没有可刷新的来源（粘贴导入）")
    if kind == "url":
        if proxy:
            raw, headers = _http_get_meta_proxy(src, proxy, timeout=timeout)
        else:
            raw, headers = _http_get_meta(src, timeout=timeout)
        data, saved = parse_profile(raw, config_mod.mask_source(src))
        _refresh_name(item, headers)
        _refresh_home(item, headers)
        item["usage"] = _parse_userinfo(headers)
    else:
        path = os.path.abspath(os.path.expanduser(src))
        if not os.path.exists(path):
            raise SubscriptionError("订阅文件不存在：%s" % src)
        with open(path, "rb") as f:
            raw = f.read()
        data, saved = parse_profile(raw, os.path.basename(path))
        item["usage"] = None
    _write_item(item, data, saved)
    is_active = store.get("active") == iid
    if is_active:
        _write_active(item, data, saved)
    _save_store(store)
    return {"ok": True, "active": is_active, "item": _public_item(item, store.get("active") or "")}


def delete_item(iid, cfg=None, cfg_path=None):
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    was_active = store.get("active") == iid
    store["items"] = [x for x in store["items"] if x["id"] != iid]
    try:
        if os.path.exists(_sub_file(iid)):
            os.remove(_sub_file(iid))
    except Exception:
        pass
    if was_active:
        new_active = store["items"][0]["id"] if store["items"] else ""
        store["active"] = new_active
        _save_store(store)
        if new_active:
            activate(new_active, cfg=cfg, cfg_path=cfg_path)
        else:
            for p in (profile_path(), meta_path()):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass
            if cfg is not None:
                _apply_cfg(cfg, "", "paste")
                cfg["mihomo"]["subscription"] = ""
            elif cfg_path:
                c = config_mod.load(cfg_path)
                c.setdefault("mihomo", {})["subscription"] = ""
                c["mihomo"]["profile"] = "auto"
                config_mod.save(cfg_path, c)
    else:
        _save_store(store)
    data = list_all()
    return {"ok": True, "active": data.get("active") or "", "items": data.get("items") or [], "was_active": was_active}


def get_item(iid):
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    return item


def item_file_path(iid):
    item = get_item(iid)
    p = _sub_file(iid)
    if not os.path.exists(p):
        store = _load_store()
        if store.get("active") == iid and os.path.exists(profile_path()):
            return profile_path()
    return p


def read_item_file(iid):
    """读取某订阅的 YAML 缓存（编辑文件 / 编辑规则 / 编辑节点 / 编辑代理组用）。"""
    path = item_file_path(iid)
    if not os.path.exists(path):
        raise SubscriptionError("订阅缓存文件不存在：%s" % iid)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def save_item_file(iid, text, cfg=None, cfg_path=None):
    """保存编辑后的 YAML：先按 Clash 订阅规则校验；active 时同时更新当前缓存，由 serve 触发热重载。"""
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    data, saved = parse_profile(text, item.get("name") or "")
    _write_item(item, data, saved)
    is_active = store.get("active") == iid
    if is_active:
        _write_active(item, data, saved)
    _save_store(store)
    return {"ok": True, "active": is_active, "item": _public_item(item, store.get("active") or "")}


def update_item_info(iid, name=None, home_url=None):
    """编辑信息：改名称 / 首页地址（不影响内核）。"""
    store = _load_store()
    item = next((x for x in store["items"] if x["id"] == iid), None)
    if not item:
        raise SubscriptionError("订阅不存在：%s" % iid)
    if name is not None:
        n = str(name).strip()
        if not n:
            raise SubscriptionError("名称不能为空")
        if len(n) > 60:
            raise SubscriptionError("名称太长（最多 60 字）")
        item["name"] = n
    if home_url is not None:
        h = str(home_url).strip()
        if h and not h.startswith(("http://", "https://")):
            raise SubscriptionError("首页地址需以 http:// 或 https:// 开头")
        item["home_url"] = h
    _save_store(store)
    if store.get("active") == iid:
        meta = _read_json(meta_path())
        meta["name"] = item.get("name") or ""
        meta["home_url"] = item.get("home_url") or ""
        _write_json(meta_path(), meta)
    return {"ok": True, "item": _public_item(item, store.get("active") or ""), "active": store.get("active") == iid}


def share_item(iid):
    """返回带 token 的订阅链接，仅供本地「分享二维码」使用。"""
    item = get_item(iid)
    src = item.get("source") or ""
    if (item.get("kind") or "") != "url" or not src.startswith(("http://", "https://")):
        raise SubscriptionError("本地 / 粘贴导入的订阅没有可分享的订阅链接")
    return {"ok": True, "id": iid, "name": item.get("name") or "", "host": item.get("host") or "", "url": src}


def refresh(cfg, timeout=30):
    """启动前刷新当前激活订阅。成功返回 meta；失败但有缓存时返回 {ok:False,cached:True}；无缓存则抛错。"""
    m = (cfg or {}).get("mihomo") or {}
    sub = (m.get("subscription") or "").strip()
    if not sub:
        return None
    has_cache = os.path.exists(profile_path())
    try:
        kind = "url" if sub.startswith(("http://", "https://")) else "file"
        store = _load_store()
        active_id = store.get("active") or ""
        item = next((x for x in store["items"] if x["id"] == active_id), None)
        if item is None or (item.get("source") or "") != sub:
            iid = _id_for(sub, kind)
            item = next((x for x in store["items"] if x["id"] == iid), None)
            if item is None:
                old = _read_json(meta_path())
                item = _item_from_meta(old, iid, sub, kind)
            store["active"] = item["id"]
            if item not in store["items"]:
                store["items"].append(item)
        item["source"] = sub
        item["kind"] = kind
        item["host"] = _host_of(sub, kind)
        item["source_label"] = config_mod.mask_source(sub)
        if kind == "url":
            raw, headers = _http_get_meta(sub, timeout=timeout)
            data, saved = parse_profile(raw, config_mod.mask_source(sub))
            _refresh_name(item, headers)
            _refresh_home(item, headers)
            item["usage"] = _parse_userinfo(headers)
        else:
            path = os.path.abspath(os.path.expanduser(sub))
            if not os.path.exists(path):
                raise SubscriptionError("订阅文件不存在：%s" % sub)
            with open(path, "rb") as f:
                raw = f.read()
            data, saved = parse_profile(raw, os.path.basename(path))
            item["usage"] = None
        _write_item(item, data, saved)
        _save_store(store)
        _write_active(item, data, saved)
        return {"ok": True, **_public_item(item, store.get("active") or "")}
    except Exception as e:
        if has_cache:
            return {"ok": False, "cached": True, "error": str(e)}
        raise


def info():
    """当前激活订阅的信息（给 UI / CLI / 首次设置页用）。"""
    path = profile_path()
    meta = _read_json(meta_path())
    exists = os.path.exists(path)
    out = {
        "exists": exists,
        "path": path,
        "source": meta.get("source") or "",
        "source_kind": meta.get("source_kind") or "",
        "source_label": meta.get("source_label") or ("本地订阅缓存" if exists else ""),
        "updated_at": meta.get("updated_at") or "",
        "proxies": meta.get("proxies") or 0,
        "groups": meta.get("groups") or 0,
        "rules": meta.get("rules") or 0,
        "bytes": meta.get("bytes") or 0,
        "id": meta.get("id") or "",
        "name": meta.get("name") or "",
        "host": meta.get("host") or "",
        "usage": meta.get("usage") or None,
        "home_url": meta.get("home_url") or "",
    }
    if exists and not meta.get("bytes"):
        try:
            st = os.stat(path)
            out["bytes"] = st.st_size
            out["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        except Exception:
            pass
    return out
