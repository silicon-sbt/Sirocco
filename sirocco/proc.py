"""子进程启动方式：GUI 应用下绝不弹控制台窗口。

Windows 的坑：由 pythonw.exe（无控制台）启动的控制台程序，如果没有
CREATE_NO_WINDOW / STARTF_USESHOWWINDOW，会**新开一个控制台窗口**。
应用里所有外部命令（taskkill / netsh / powershell / mihomo / python 子进程）
都必须走这里。
"""
import os
import subprocess

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
SW_HIDE = 0


def quiet_kwargs():
    """给 subprocess 用的关键参数：不建控制台 + 隐藏窗口。"""
    if not IS_WINDOWS:
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = SW_HIDE
    return {"creationflags": CREATE_NO_WINDOW, "startupinfo": startupinfo}


def run(cmd, timeout=20):
    """静默执行并返回 CompletedProcess（stdout/stderr 用 bytes 解码由调用方处理）。"""
    return subprocess.run(cmd, capture_output=True, timeout=timeout, **quiet_kwargs())


def popen(cmd, stdout=None, stderr=None, cwd=None, env=None):
    """静默启动长驻进程（中继 / DHCP / mihomo / python）。"""
    return subprocess.Popen(cmd, stdout=stdout, stderr=stderr, cwd=cwd, env=env,
                            **quiet_kwargs())


def run_text(cmd, timeout=20):
    """静默执行并返回 (stdout_text, returncode)。"""
    try:
        p = run(cmd, timeout=timeout)
        text = (p.stdout or b"").decode("utf-8", "replace")
        if not text.strip():
            text = (p.stderr or b"").decode("utf-8", "replace")
        return text, p.returncode
    except Exception as e:
        return "", -1
