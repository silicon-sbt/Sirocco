import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def load_tool_module(relpath, extra_sys_path=None):
    """按文件路径加载 tools/ 下的脚本（它们不在 sirocco 包里）。"""
    path = os.path.join(ROOT, relpath)
    name = "tool_" + relpath.replace("/", "_").replace("\\", "_").replace(".", "_").replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    if extra_sys_path:
        sys.path.insert(0, extra_sys_path)
    spec.loader.exec_module(mod)
    return mod


def make_profile_yaml(extra=""):
    return (
        "mixed-port: 7890\n"
        "allow-lan: true\n"
        "mode: global\n"
        "proxies:\n"
        "  - name: HK-HY2\n"
        "    type: hysteria2\n"
        "    server: example.com\n"
        "    port: 443\n"
        "    password: secret\n"
        "proxy-groups:\n"
        "  - name: 节点选择\n"
        "    type: select\n"
        "    proxies:\n"
        "      - HK-HY2\n"
        "rules:\n"
        "  - MATCH,节点选择\n"
        + extra
    )
