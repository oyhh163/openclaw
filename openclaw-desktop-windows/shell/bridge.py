"""Windows 采集引擎桥接（对应 Mac OpenClawBridge.swift）。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CONTROL_PORT = 8765
APP_SUPPORT_NAME = "智客源AI获客系统"
DEFAULT_SERVER = "http://streage.cn:8890"
_engine_proc: subprocess.Popen | None = None


def app_data_directory() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or str(Path.home())
    p = Path(base) / APP_SUPPORT_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def launcher_config_path() -> Path:
    return app_data_directory() / "launcher_config.json"


def _resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def bundled_engine_dir() -> Path | None:
    candidates = [
        _resource_root() / "Bundled" / "Engine",
        Path(sys.executable).resolve().parent / "Bundled" / "Engine",
    ]
    for path in candidates:
        if path.is_dir():
            return path
    return None


def bundled_engine_exe() -> Path | None:
    root = bundled_engine_dir()
    if not root:
        return None
    for name in ("ZhiKeYuanEngine.exe", "智客源Engine.exe", "OpenClaw.exe"):
        exe = root / name
        if exe.is_file():
            return exe
    for exe in root.glob("*.exe"):
        if exe.name.lower() not in ("uninstall.exe",):
            return exe
    return None


def embedded_engine_environment() -> dict[str, str]:
    root = bundled_engine_dir()
    env = dict(os.environ)
    env["OPENCLAW_EMBEDDED"] = "1"
    env["OPENCLAW_NO_BROWSER"] = "1"
    env["OPENCLAW_DATA_DIR"] = str(app_data_directory())
    env["OPENCLAW_DEFAULT_SERVER"] = DEFAULT_SERVER
    env["OPENCLAW_WORKSPACE"] = str(app_data_directory() / "engine" / "workspace")
    env["PYTHONUNBUFFERED"] = "1"
    if root:
        internal = root / "_internal"
        workspace = internal / "workspace"
        shared = internal / "shared"
        if workspace.is_dir():
            env["OPENCLAW_BUNDLED_WORKSPACE"] = str(workspace)
        vendor = internal / "vendor-lib"
        if vendor.is_dir():
            env["OPENCLAW_VENDOR_LIB"] = str(vendor)
        parts = [p for p in (str(vendor), str(shared), str(workspace), str(internal)) if Path(p).exists()]
        if parts:
            env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def sync_launcher_config(username: str, server_url: str) -> None:
    path = launcher_config_path()
    cfg: dict = {}
    if path.is_file():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    cfg["auth_username"] = username
    cfg["server_url"] = server_url.rstrip("/")
    cfg["native_panel"] = True
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _pid_on_port(port: int) -> int | None:
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "TCP"],
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
        except Exception:
            return None
        for line in out.splitlines():
            if f":{port}" not in line or "LISTENING" not in line.upper():
                continue
            parts = line.split()
            if parts:
                try:
                    return int(parts[-1])
                except ValueError:
                    continue
        return None
    return None


def terminate_panel_engine() -> None:
    global _engine_proc
    pid = _pid_on_port(CONTROL_PORT)
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    if _engine_proc and _engine_proc.poll() is None:
        _engine_proc.terminate()
        try:
            _engine_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _engine_proc.kill()
    _engine_proc = None


def launch_engine_process() -> bool:
    global _engine_proc
    exe = bundled_engine_exe()
    if not exe:
        return False
    env = embedded_engine_environment()
    _engine_proc = subprocess.Popen(
        [str(exe)],
        cwd=str(exe.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return True


def panel_request(method: str, path: str, body: dict | None = None, timeout: float = 12) -> dict:
    url = f"http://127.0.0.1:{CONTROL_PORT}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def panel_responds_healthy() -> bool:
    try:
        data = panel_request("GET", "/api/status", timeout=3)
        return bool(data.get("version"))
    except Exception:
        return False


def wait_for_panel(timeout: float = 25) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if panel_responds_healthy():
            return True
        time.sleep(0.8)
    return False


def ensure_panel_engine() -> None:
    if panel_responds_healthy():
        return
    if _pid_on_port(CONTROL_PORT):
        terminate_panel_engine()
        time.sleep(0.8)
    if not launch_engine_process():
        raise RuntimeError("未找到内置采集引擎，请重新安装客户端")
    if not wait_for_panel():
        raise RuntimeError("采集引擎未在 25 秒内就绪")


def restart_panel_engine() -> None:
    terminate_panel_engine()
    time.sleep(0.8)
    ensure_panel_engine()


def fetch_panel_status() -> dict:
    return panel_request("GET", "/api/status")


def fetch_panel_task_info() -> dict:
    return panel_request("GET", "/api/task-info")


def disconnect_panel() -> None:
    panel_request("POST", "/api/disconnect", {}, timeout=8)
    time.sleep(0.6)


def connect_panel(server: str, username: str, password: str) -> None:
    if not panel_responds_healthy():
        raise RuntimeError("采集引擎无响应，请稍后重试或重启引擎")
    panel_request(
        "POST",
        "/api/connect",
        {
            "server": server.rstrip("/"),
            "username": username,
            "password": password,
        },
        timeout=20,
    )
    for _ in range(24):
        status = fetch_panel_status()
        if status.get("connected") and (not status.get("logged_in_user") or status.get("logged_in_user") == username):
            return
        time.sleep(0.5)
    raise RuntimeError("连接采集引擎超时，请检查账号密码")


def ensure_connected_as(server: str, username: str, password: str) -> None:
    sync_launcher_config(username, server)
    status = fetch_panel_status()
    if status.get("connected") and status.get("logged_in_user") == username:
        return
    if status.get("connected"):
        disconnect_panel()
    connect_panel(server, username, password)


def save_pending_task(task: dict, username: str = "") -> None:
    payload = {
        "campaign_id": task.get("campaign_id", ""),
        "source_id": task.get("source_id", ""),
        "platform": task.get("platform", "xiaohongshu"),
        "campaign_name": task.get("campaign_name", ""),
        "vocab_id": task.get("vocab_id", ""),
        "vocab_name": task.get("vocab_name", ""),
        "high_target": task.get("high_target", 100),
        "keyword_count": task.get("keyword_count", 0),
        "server": task.get("server_url", DEFAULT_SERVER),
        "username": username,
    }
    if task.get("keywords_preview"):
        payload["keywords_preview"] = task["keywords_preview"]
    panel_request("POST", "/api/pending-task", payload)


def start_chrome(platform: str) -> str:
    data = panel_request("POST", "/api/chrome", {"platform": platform})
    return str(data.get("message") or "Chrome 已启动")


def close_chrome(platform: str) -> str:
    data = panel_request("POST", "/api/chrome/close", {"platform": platform})
    return str(data.get("message") or "Chrome 已关闭")


def shutdown_panel_for_pause() -> None:
    try:
        disconnect_panel()
    except Exception:
        terminate_panel_engine()


def panel_error_message(error: Exception) -> str:
    msg = str(error)
    if any(x in msg for x in ("10054", "10061", "timed out", "无 HTTP", "无响应", "Connection")):
        return "采集引擎无响应（8765 可能卡住），请点「重启引擎」后重试"
    return msg


def installed_engine_version() -> str:
    try:
        return str(fetch_panel_status().get("version") or "")
    except Exception:
        return ""
