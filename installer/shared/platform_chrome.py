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
    """在指定 CDP 端口上打开 URL。

    策略:
      1. 先扫描现有 page tab, 找到 URL 匹配的 (完全匹配或同源) 就激活它 (避免重复开 tab)
      2. 否则创建一个 about:blank tab, 然后通过 WebSocket Page.navigate 到目标 URL
         (注意: /json/new?url=... 在 macOS Chrome 上经常被忽略, URL 变成 about:blank)
      3. 顺手清理空白 tab (about:blank / chrome://newtab) 防止累积
    """
    import urllib.parse

    # ---- 1. 找匹配的现有 tab 并激活 ----
    try:
        existing = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read()
        )
    except Exception:
        existing = []

    target_host = ""
    try:
        target_host = urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        target_host = ""

    matched_id = None
    for tab in existing or []:
        if tab.get("type") != "page":
            continue
        tab_url = str(tab.get("url") or "").strip()
        tab_id = str(tab.get("id") or "").strip()
        if not tab_id:
            continue
        if not tab_url or tab_url in ("about:blank", "chrome://newtab/", "chrome://newtab"):
            continue  # 跳过空白
        if target_host and target_host in tab_url.lower():
            matched_id = tab_id
            break
        if tab_url == url:
            matched_id = tab_id
            break

    if matched_id:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/json/activate/{matched_id}", method="PUT"
            )
            urllib.request.urlopen(req, timeout=5)
        except Exception:
            pass  # 激活失败也继续走清理+返回
        # 顺手清理多余的空白 tab (跟激活与否无关, 防止累积)
        _cleanup_blank_tabs(port, exclude_id=matched_id)
        return True

    # ---- 2. 没有匹配, 创建新 tab + WS navigate ----
    new_id = None
    new_ws_url = None
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/json/new", method="PUT"
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        new_id = data.get("id")
        new_ws_url = data.get("webSocketDebuggerUrl")
    except Exception:
        return False

    if not new_id or not new_ws_url:
        return False

    # ---- 3. 通过 WebSocket Page.navigate 真正跳到目标 URL ----
    navigated = False
    try:
        import importlib

        try:
            ws_mod = importlib.import_module("websockets.sync.client")
        except Exception:
            ws_mod = None
        if ws_mod is not None:
            try:
                ws = ws_mod.connect(new_ws_url, timeout=10)
                try:
                    msg_id = 1
                    ws.send(json.dumps({"id": msg_id, "method": "Page.navigate", "params": {"url": url}}))
                    # 不等响应, navigate 后台跑
                    navigated = True
                finally:
                    try:
                        ws.close()
                    except Exception:
                        pass
            except Exception:
                navigated = False
    except Exception:
        navigated = False

    if not navigated:
        # WS 不可用: 退而求其次, 接受 about:blank (用户后续可在浏览器手动导航)
        pass

    # ---- 4. 清理多余空白 tab (避免累积) ----
    _cleanup_blank_tabs(port, exclude_id=new_id)

    return True


def _cleanup_blank_tabs(port: int, exclude_id: str = "") -> int:
    """关闭端口上所有 about:blank / chrome://newtab 的 page tab, 排除 exclude_id.

    返回关闭的 tab 数量.
    """
    closed = 0
    try:
        after = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read()
        )
        for tab in after or []:
            if tab.get("type") != "page":
                continue
            tab_url = str(tab.get("url") or "").strip()
            tab_id = str(tab.get("id") or "").strip()
            if not tab_id or tab_id == exclude_id:
                continue
            if tab_url in ("about:blank", "chrome://newtab/", "chrome://newtab"):
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(
                            f"http://127.0.0.1:{port}/json/close/{tab_id}", method="PUT"
                        ),
                        timeout=3,
                    )
                    closed += 1
                except Exception:
                    pass
    except Exception:
        pass
    return closed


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
    # 防御: 调用方可能传了含字面 "~" 的路径 (历史 bug: PLATFORM_DEFAULTS 用 "~/.openclaw/..."
    # 未 expanduser). 这里统一展开, 避免 mkdir 在 cwd 创建 "~/..." 失败.
    user_data_dir = os.path.expanduser(user_data_dir)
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
