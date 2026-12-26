"""前置依赖（Npcap / WebView2）的检测与在线获取辅助。

Npcap 免费版许可不允许随应用再分发（也不带静默安装参数），所以这里只做
「从 npcap.com 下载官方安装包 → 启动它的安装向导」，不打包 Npcap 本体。
"""
import os
import re
import urllib.request

try:
    import winreg
except Exception:  # 非 Windows 下仅用于单测导入
    winreg = None

NPCAP_PAGE = "https://npcap.com/"
NPCAP_URL_FALLBACK = "https://npcap.com/dist/npcap-1.90.exe"
NPCAP_DLLS = ["C:/Windows/System32/Npcap/wpcap.dll", "C:/Windows/System32/wpcap.dll"]
WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_KEYS = [
    ("SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients", "HKLM"),
    ("SOFTWARE\\Microsoft\\EdgeUpdate\\Clients", "HKLM"),
    ("Software\\Microsoft\\EdgeUpdate\\Clients", "HKCU"),
]


def npcap_installed():
    return any(os.path.exists(p) for p in NPCAP_DLLS)


def webview2_installed():
    """检测 WebView2 Runtime（与 Inno 安装器同一套注册表键）。"""
    if winreg is None:
        return False
    roots = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    for sub, root in WEBVIEW2_KEYS:
        try:
            with winreg.OpenKey(roots[root], sub + "\\" + WEBVIEW2_CLIENT) as k:
                winreg.QueryValueEx(k, "pv")
                return True
        except OSError:
            continue
        except Exception:
            continue
    return False


def npcap_latest_url(timeout=15):
    """从 npcap.com 首页解析最新免费版安装包地址；失败回退到已知版本。"""
    try:
        req = urllib.request.Request(NPCAP_PAGE, headers={"User-Agent": "Mozilla/5.0 Sirocco"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            html = r.read().decode("utf-8", "ignore")
        vers = re.findall(r"npcap-(\d+(?:\.\d+)+)\.exe", html)
        if vers:
            vers.sort(key=lambda v: [int(x) for x in v.split(".")], reverse=True)
            return "https://npcap.com/dist/npcap-%s.exe" % vers[0]
    except Exception:
        pass
    return NPCAP_URL_FALLBACK


def download(url, dest, timeout=180, progress=None):
    """下载 URL 到 dest（先写 .part 再原子替换）；progress(done, total, url) 可选。"""
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Sirocco"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        try:
            total = int(r.headers.get("Content-Length") or 0)
        except Exception:
            total = 0
        done = 0
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                try:
                    progress(done, total, url)
                except Exception:
                    pass
    os.replace(tmp, dest)
    return dest
