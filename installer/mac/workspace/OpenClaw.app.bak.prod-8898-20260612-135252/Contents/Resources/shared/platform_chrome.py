"""OpenClaw 本地控制器 · 跨平台 Chrome / CDP 工具（macOS + Windows）"""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"


def find_chrome_path() -> str | None:
    if IS_WINDOWS:
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        ]
        for p in candidates:
            if p and os.path.isfile(p):
                return p
        return None

    for p in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ):
        if os.path.isfile(p):
            return p
    return None


def _port_is_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.5):
            return True
    except OSError:
        return False


def is_chrome_running_on_port(port: int) -> bool:
    if _port_is_listening(port):
        return True
    if IS_WINDOWS:
        try:
            r = subprocess.run(
                ["netstat", "-ano"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            pat = re.compile(rf":{port}\s")
            return any(pat.search(line) and "LISTENING" in line.upper() for line in r.stdout.splitlines())
        except Exception:
            return False
    try:
        r = subprocess.run(
            ["lsof", f"-iTCP:{port}", "-sTCP:LISTEN", "-P", "-n"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return bool(re.findall(r":(\d+)\s+\(LISTEN\)", r.stdout))
    except Exception:
        return False


def pid_on_port(port: int) -> int | None:
    if IS_WINDOWS:
        try:
            r = subprocess.run(
                ["netstat", "-ano"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            pat = re.compile(rf":{port}\s")
            for line in r.stdout.splitlines():
                if not pat.search(line) or "LISTENING" not in line.upper():
                    continue
                parts = line.split()
                if parts and parts[-1].isdigit():
                    return int(parts[-1])
        except Exception:
            pass
        return None

    try:
        r = subprocess.run(
            ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        for token in r.stdout.strip().split():
            if token.isdigit():
                return int(token)
    except Exception:
        pass
    return None


def open_url_in_chrome(url: str) -> bool:
    chrome = find_chrome_path()
    if not chrome:
        return False
    try:
        if IS_WINDOWS:
            subprocess.Popen(
                [chrome, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            subprocess.Popen(["open", "-a", "Google Chrome", url])
        return True
    except Exception:
        return False


def open_url_on_cdp(port: int, url: str) -> bool:
    import urllib.parse

    try:
        q = urllib.parse.urlencode({"url": url})
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/json/new?{q}",
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            json.loads(resp.read().decode("utf-8"))
        return True
    except Exception:
        return False


def _command_line_for_pid(pid: int) -> str:
    if IS_WINDOWS:
        try:
            r = subprocess.run(
                ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/value"],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in r.stdout.splitlines():
                if line.startswith("CommandLine="):
                    return line.split("=", 1)[1]
        except Exception:
            pass
        return ""
    try:
        r = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return r.stdout.strip()
    except Exception:
        return ""


def pids_for_openclaw_chrome(port: int, user_data_dir: str) -> list[int]:
    pids: set[int] = set()
    ud = str(Path(user_data_dir).resolve())
    ud_key = ud.replace("\\", "\\\\") if IS_WINDOWS else ud

    if IS_WINDOWS:
        try:
            r = subprocess.run(
                ["wmic", "process", "where", "name='chrome.exe'", "get", "ProcessId,CommandLine", "/format:csv"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in r.stdout.splitlines():
                if "chrome.exe" not in line.lower() and "user-data-dir" not in line.lower():
                    continue
                if ud not in line and ud_key not in line.replace("\\\\", "\\"):
                    continue
                parts = line.split(",")
                if parts and parts[-1].strip().isdigit():
                    pids.add(int(parts[-1].strip()))
        except Exception:
            pass
    else:
        try:
            r = subprocess.run(
                ["ps", "ax", "-o", "pid=,command="],
                capture_output=True,
                text=True,
                timeout=5,
            )
            for line in r.stdout.splitlines():
                if "Google Chrome" not in line and "Chrome Helper" not in line:
                    continue
                if "user-data-dir" not in line or ud not in line:
                    continue
                parts = line.strip().split(None, 1)
                if parts and parts[0].isdigit():
                    pids.add(int(parts[0]))
        except Exception:
            pass

    if not pids:
        pid = pid_on_port(port)
        if pid:
            cmd = _command_line_for_pid(pid)
            if "user-data-dir" in cmd and (ud in cmd or ud.replace("\\", "/") in cmd):
                pids.add(pid)
            elif pid_on_port(port):
                pids.add(pid)
    return sorted(pids)


def _terminate_pid(pid: int, force: bool = False) -> None:
    if IS_WINDOWS:
        args = ["taskkill", "/PID", str(pid)]
        if force:
            args.append("/F")
        subprocess.run(
            args,
            capture_output=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return
    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass


def close_openclaw_chrome(port: int, user_data_dir: str) -> tuple[bool, str]:
    if not is_chrome_running_on_port(port):
        return True, "Chrome 未在运行"

    pids = pids_for_openclaw_chrome(port, user_data_dir)
    if not pids and is_chrome_running_on_port(port):
        pid = pid_on_port(port)
        if pid:
            pids = [pid]

    for pid in pids:
        _terminate_pid(pid, force=False)

    for _ in range(25):
        if not is_chrome_running_on_port(port):
            break
        time.sleep(0.2)

    if is_chrome_running_on_port(port):
        for pid in pids:
            _terminate_pid(pid, force=True)
        time.sleep(0.4)

    if is_chrome_running_on_port(port):
        return False, "Chrome 关闭失败，请手动退出"
    return True, "Chrome 已关闭"


def launch_chrome(port: int, user_data_dir: str, open_url: str = "about:blank") -> bool:
    chrome_path = find_chrome_path()
    if not chrome_path:
        return False
    Path(user_data_dir).mkdir(parents=True, exist_ok=True)
    cmd = [
        chrome_path,
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        f"--user-data-dir={user_data_dir}",
        open_url or "about:blank",
    ]
    popen_kw: dict = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if IS_WINDOWS:
        popen_kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kw["start_new_session"] = True
    try:
        subprocess.Popen(cmd, **popen_kw)
        for _ in range(30):
            if is_chrome_running_on_port(port):
                return True
            time.sleep(0.5)
        return True
    except Exception:
        return False


def terminate_pid_on_port(port: int, exclude_pid: int | None = None) -> bool:
    pid = pid_on_port(port)
    if pid is None:
        return True
    if exclude_pid and pid == exclude_pid:
        return True
    _terminate_pid(pid, force=False)
    time.sleep(0.8)
    if pid_on_port(port) is not None:
        _terminate_pid(pid, force=True)
        time.sleep(0.3)
    return pid_on_port(port) is None
