#!/usr/bin/env python3
"""
OpenClaw 本地执行器 - 桌面版（macOS / Windows）
启动后在浏览器打开本地控制面板（避免 PyInstaller + Tkinter 渲染问题）
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

_INSTALLER_ROOT = Path(__file__).resolve().parent.parent
_SHARED_DIR = _INSTALLER_ROOT / "shared"
if _SHARED_DIR.is_dir() and str(_SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(_SHARED_DIR))

from platform_chrome import (  # noqa: E402
    close_openclaw_chrome as _close_chrome_impl,
    find_chrome_path,
    is_chrome_running_on_port,
    launch_chrome,
    open_url_in_chrome,
    open_url_on_cdp,
    pid_on_port as _pid_on_port,
    pids_for_openclaw_chrome as _pids_for_openclaw_chrome,
    terminate_pid_on_port,
)

APP_NAME = "OpenClaw"
APP_VERSION = "1.5.11"
OS_LABEL = "Windows" if sys.platform == "win32" else "macOS"
CONFIG_DIR = Path.home() / ".openclaw"
CONFIG_FILE = CONFIG_DIR / "launcher_config.json"
CHROME_USER_DATA = CONFIG_DIR / "browser" / "openclaw" / "user-data"
CDP_PORT = 9222
POLL_INTERVAL = 6
CONTROL_PORT = 8765
DEFAULT_SERVER = os.environ.get("OPENCLAW_DEFAULT_SERVER", "http://streage.cn:8898")
# OPENCLAW_DEFAULT_SERVER 在 PyInstaller 打包时通过 build.sh 注入:
#   - prod 环境: bash build.sh  (或 OPENCLAW_DEFAULT_SERVER=http://streage.cn:8898 bash build.sh)
#   - test 环境: bash build.sh --env=test
#   (或 OPENCLAW_DEFAULT_SERVER=http://streage.cn:8080 bash build.sh)
# 不传时默认 prod, 保持旧版行为不变.
XHS_LOGIN_URL = "https://www.xiaohongshu.com"

PLATFORM_HOME_URLS: dict[str, str] = {
    "xiaohongshu": "https://www.xiaohongshu.com",
    "douyin": "https://www.douyin.com",
    "gongzhonghao": "https://mp.weixin.qq.com",
    "pengyouquan": "https://wx.qq.com",
}

PLATFORM_LABELS: dict[str, str] = {
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "gongzhonghao": "公众号",
    "pengyouquan": "朋友圈",
}

_LOGS: list[str] = []
_ACQ_LOG_CURSOR: dict[str, int] = {}
_SILENT_POLL_REASONS = frozenset({"采集任务已在运行", "任务已在执行中"})


# =====================================================================
# 多 Chrome 启动: 按 platform 维度管理多个 Chrome 实例
# =====================================================================
# 每个平台独立 CDP 端口 + 独立 user-data-dir, 互不干扰.
# 向后兼容: 旧配置 (无 platforms 字段) 等价于只启 xiaohongshu, 行为同前.
def _platform_configs() -> dict[str, dict]:
    """读取所有启用平台的配置: {plat: {cdp_port, user_data_dir, ...}}.

    委托给 platform_config.py, 本模块只关心 cdp_port + user_data_dir.
    """
    try:
        from centers.tasks.platform_config import get_enabled_platforms
        return get_enabled_platforms()
    except Exception:
        # platform_config 加载失败时, fallback 到单平台 (旧行为)
        cfg = load_config()
        return {
            "xiaohongshu": {
                "enabled": True,
                "cdp_port": int(cfg.get("cdp_port", CDP_PORT)),
                "user_data_dir": str(CHROME_USER_DATA),
            }
        }


def _first_platform_config() -> dict | None:
    """返回第一个启用的平台配置 (用于向后兼容的单 Chrome 路径)."""
    for _plat, pcfg in _platform_configs().items():
        if pcfg.get("enabled"):
            return pcfg
    return None


def _chrome_pid_for_port(port: int, user_data_dir: str) -> int:
    """取指定 (port, user_data_dir) 组合的 Chrome PID. 0 = 未启动."""
    try:
        if not is_chrome_running_on_port(port):
            return 0
        pid = _pid_on_port(port)
        if pid:
            return int(pid)
        pids = _pids_for_openclaw_chrome(port, user_data_dir)
        if pids:
            return int(pids[0])
    except Exception:
        pass
    return 0


def chrome_status_per_platform() -> dict[str, dict]:
    """返回每个启用平台的 Chrome 状态: {plat: {port, running, pid}}.

    供 UI 展示 (多 Chrome 卡片).
    """
    out: dict[str, dict] = {}
    for plat, pcfg in _platform_configs().items():
        if not pcfg.get("enabled"):
            continue
        port = int(pcfg.get("cdp_port") or 0)
        udd = str(pcfg.get("user_data_dir") or "")
        pid = _chrome_pid_for_port(port, udd)
        out[plat] = {
            "label": platform_label(plat),
            "port": port,
            "running": pid > 0,
            "pid": pid,
        }
    return out


def start_chrome_for_platform(platform: str) -> tuple[bool, str]:
    """启动指定平台的 Chrome. 已在运行则只打开对应首页."""
    pcfg = _platform_configs().get(platform) or {}
    if not pcfg.get("enabled"):
        return False, f"平台 [{platform}] 未启用"
    port = int(pcfg.get("cdp_port") or 0)
    udd = str(pcfg.get("user_data_dir") or "")
    if not port or not udd:
        return False, f"平台 [{platform}] 配置缺失"
    url = platform_home_url(platform)
    label = platform_label(platform)
    if is_chrome_running_on_port(port):
        if open_url_on_cdp(port, url):
            log(f"🟢 [{label}] Chrome 已在运行, 已打开首页")
            # 关键: 同步更新 _STATE, 否则 launcher UI 一直显示 "Chrome 未启动"
            _STATE["chrome"] = "已在运行"
            _STATE["chrome_launched"] = True
            return True, f"已打开{label}"
        log(f"⚠️ [{label}] CDP 端口被占用但无法打开页面, 尝试重启...")
    log(f"正在启动 [{label}] Chrome (port={port})...")
    if not launch_chrome(port, udd, open_url=url):
        return False, "未找到 Google Chrome, 请先安装"
    # 回写 PID
    pid = _chrome_pid_for_port(port, udd)
    if pid:
        try:
            from centers.tasks.platform_config import set_platform_chrome_pid
            set_platform_chrome_pid(platform, pid)
        except Exception:
            pass
    log(f"✅ [{label}] Chrome 已启动, 请在浏览器中登录{label}")
    return True, f"Chrome 已启动, 请登录{label}"


def close_chrome_for_platform(platform: str) -> tuple[bool, str]:
    """关闭指定平台的 Chrome."""
    pcfg = _platform_configs().get(platform) or {}
    if not pcfg.get("enabled"):
        return False, f"平台 [{platform}] 未启用"
    port = int(pcfg.get("cdp_port") or 0)
    udd = str(pcfg.get("user_data_dir") or "")
    if not port:
        return False, f"平台 [{platform}] 配置缺失"
    if not is_chrome_running_on_port(port):
        return True, "Chrome 未在运行"
    pids = _pids_for_openclaw_chrome(port, udd)
    if not pids and is_chrome_running_on_port(port):
        pid = _pid_on_port(port)
        if pid:
            pids = [pid]
    if not pids:
        return False, "该端口上的浏览器不是由 OpenClaw 启动, 无法安全关闭"
    ok, _msg = _close_chrome_impl(port, udd)
    if is_chrome_running_on_port(port):
        log(f"❌ [{platform_label(platform)}] Chrome 关闭失败, 请手动退出")
        return False, "Chrome 关闭失败, 请手动退出"
    log(f"🛑 [{platform_label(platform)}] Chrome 已关闭")
    return True, "Chrome 已关闭"


def start_all_chrome(platforms: list[str] | None = None) -> dict[str, dict]:
    """批量启动多个平台的 Chrome.

    Args:
        platforms: 显式指定要启动的平台列表. None = 启动所有启用平台.

    Returns:
        {plat: {"ok": bool, "message": str}}
    """
    if platforms is None:
        platforms = [p for p, c in _platform_configs().items() if c.get("enabled")]
    results: dict[str, dict] = {}
    for plat in platforms:
        ok, msg = start_chrome_for_platform(plat)
        results[plat] = {"ok": ok, "message": msg, "label": platform_label(plat)}
    return results


def close_all_chrome(platforms: list[str] | None = None) -> dict[str, dict]:
    """批量关闭多个平台的 Chrome."""
    if platforms is None:
        platforms = [p for p, c in _platform_configs().items() if c.get("enabled")]
    results: dict[str, dict] = {}
    for plat in platforms:
        ok, msg = close_chrome_for_platform(plat)
        results[plat] = {"ok": ok, "message": msg, "label": platform_label(plat)}
    return results


def _all_platforms_for_ui() -> list[str]:
    """返回 UI 应展示的所有平台列表 (含已禁用)."""
    try:
        from centers.tasks.platform_config import all_platforms
        return all_platforms()
    except Exception:
        return ["xiaohongshu"]


def _enabled_platforms_for_ui() -> list[str]:
    """返回当前启用的平台列表."""
    return [p for p, c in _platform_configs().items() if c.get("enabled")]


def _action_task_label(action: dict, engine: Any = None) -> str:
    label = str(action.get("task_name") or "").strip()
    if label:
        return label
    tid = str(action.get("task_id") or "").strip()
    if engine is not None and tid:
        try:
            from centers.tasks.local_engine import iter_all_tasks

            ac = getattr(engine, "ac", None)
            if ac is not None:
                for _p, _a, task_id, task in iter_all_tasks(ac):
                    if task_id == tid:
                        cfg = task.get("config") or {}
                        for key in ("project_name", "campaign_name", "pending_campaign_name", "name"):
                            val = str(cfg.get(key) or "").strip()
                            if val:
                                return val
        except Exception:
            pass
    try:
        info = (_TASK_INFO_CACHE.get("data") or {})
        for key in ("campaign_name", "project_name", "task_name"):
            val = str(info.get(key) or "").strip()
            if val and not val.startswith("task_"):
                return val
    except Exception:
        pass
    try:
        name = str(load_config().get("pending_campaign_name") or "").strip()
        if name:
            return name
    except Exception:
        pass
    return tid or "任务"


_STATE: dict[str, Any] = {
    "connected": False,
    "server": DEFAULT_SERVER,
    "chrome": "未检测",
    "footer": "就绪",
}
_LOCK = threading.Lock()
_EXECUTOR = None
_TASK_INFO_CACHE: dict[str, Any] = {"data": {"has_task": False, "message": "加载中..."}, "ts": 0.0}
_TASK_INFO_REFRESHING = False


def _bundled_workspace() -> Path | None:
    if not getattr(sys, "frozen", False):
        return None
    meipass = Path(getattr(sys, "_MEIPASS", ""))
    # 兼容: 旧 build 期望 workspace/ 子目录, 新 build 把 skills/centers 等
    # 直接放在 _MEIPASS 根 (PyInstaller onedir 默认). 这里先看 workspace/,
    # 找不到再回退到 _MEIPASS 自身.
    p = meipass / "workspace"
    if p.is_dir():
        return p
    return meipass if meipass.is_dir() else None


def _writable_workspace() -> Path:
    p = Path.home() / ".openclaw" / "workspace"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _workspace_root() -> str:
    env = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    if env:
        return os.path.expanduser(env)
    if getattr(sys, "frozen", False):
        return str(_writable_workspace())
    return str(_writable_workspace())


def _ensure_runtime_deps() -> None:
    """采集任务依赖 websockets，桌面版启动时检查。"""
    if getattr(sys, "frozen", False):
        res = Path(getattr(sys, "_MEIPASS", ""))
        if res.is_dir() and str(res) not in sys.path:
            sys.path.insert(0, str(res))

    try:
        __import__("websockets")
    except ImportError:
        if getattr(sys, "frozen", False):
            log("缺少依赖 websockets，请重新安装最新版 OpenClaw")
        else:
            log("缺少依赖 websockets，正在安装...")
            try:
                subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--quiet", "websockets"],
                    capture_output=True, text=True, timeout=180,
                )
                log("依赖安装完成")
            except Exception as e:
                log(f"依赖安装出错: {e}")


def _sync_bundled_code(bundled: Path, ws: Path) -> None:
    """把 App 内置代码同步到可写工作区，避免旧目录缺少新模块。"""
    import shutil

    sync_dirs = (
        "centers/tasks",
        "centers/intent",
        "centers/accounts",
        "centers/vocab",
        "platforms/xiaohongshu",
        "skills/account_ops",
        "skills/library",
    )
    for rel in sync_dirs:
        src = bundled / rel
        if not src.is_dir():
            continue
        dst = ws / rel
        dst.mkdir(parents=True, exist_ok=True)
        for item in src.rglob("*"):
            if item.is_dir():
                if item.name in ("__pycache__", "data", "venv"):
                    continue
                rel_dir = item.relative_to(src)
                (dst / rel_dir).mkdir(parents=True, exist_ok=True)
                continue
            if item.suffix not in (".py", ".json", ".md"):
                continue
            if "data" in item.parts and item.suffix == ".json":
                continue
            rel_file = item.relative_to(src)
            target = dst / rel_file
            if not target.exists() or item.stat().st_mtime > target.stat().st_mtime:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)


def _ensure_workspace_path() -> str:
    bundled = _bundled_workspace()
    ws = _writable_workspace()
    if bundled:
        res = Path(getattr(sys, "_MEIPASS", ""))
        for sub in (
            "centers/intent/data",
            "centers/intent",
            "centers/tasks",
            "centers/vocab",
            "centers/accounts",
            "platforms/xiaohongshu",
        ):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        os.environ["OPENCLAW_WORKSPACE"] = str(ws)
        _sync_bundled_code(bundled, ws)

        # 用户工作区代码优先（可热更新），App 内置代码兜底
        for p in (str(ws), str(bundled), str(res)):
            while p in sys.path:
                sys.path.remove(p)
        sys.path.insert(0, str(ws))
        sys.path.insert(1, str(bundled))
        if str(res) not in sys.path:
            sys.path.insert(2, str(res))

        if str(Path(sys.executable)).find("/Volumes/") >= 0 or str(bundled).find("/Volumes/") >= 0:
            if not _STATE.get("_logged_workspace"):
                log(f"数据写入用户目录（DMG 只读）: {ws}")
                _STATE["_logged_workspace"] = True
        else:
            log(f"工作区: {ws}")
        return str(ws)

    ws = Path(_workspace_root())
    os.environ.setdefault("OPENCLAW_WORKSPACE", str(ws))
    if str(ws) not in sys.path:
        sys.path.insert(0, str(ws))
    return str(ws)


def load_config() -> dict:
    defaults = {"server_url": DEFAULT_SERVER, "cdp_port": CDP_PORT, "poll_interval": POLL_INTERVAL}
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, encoding="utf-8") as f:
                saved = json.load(f)
                saved.pop("auth_password", None)
                defaults.update(saved)
    except Exception:
        pass
    if not defaults.get("node_id"):
        defaults["node_id"] = uuid.uuid4().hex
        save_config(defaults)
    return defaults


def node_id() -> str:
    return str(load_config().get("node_id") or "").strip()


def host_label() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "local"


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        to_save = dict(cfg)
        to_save.pop("auth_password", None)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(to_save, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def log(msg: str) -> None:
    log_line(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


def log_line(line: str) -> None:
    """追加已带时间戳的日志行（如采集实时日志）。"""
    with _LOCK:
        _LOGS.append(line)
        if len(_LOGS) > 500:
            del _LOGS[: len(_LOGS) - 500]
    # 同时写到本地 log 文件, 方便排查 windowed app 的 print() 不可见问题
    try:
        import os as _os
        _log_path = _os.path.join(
            _os.path.expanduser("~"), ".openclaw", "launcher.log"
        )
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line, flush=True)


def platform_label(platform: str) -> str:
    return PLATFORM_LABELS.get((platform or "").strip(), platform or "平台")


def platform_home_url(platform: str) -> str:
    return PLATFORM_HOME_URLS.get((platform or "").strip(), XHS_LOGIN_URL)


def _current_task_platform() -> str:
    data = _TASK_INFO_CACHE.get("data") or {}
    if isinstance(data, dict) and data.get("has_task"):
        return str(data.get("platform") or "xiaohongshu").strip() or "xiaohongshu"
    return "xiaohongshu"


def _available_task_platforms(server: str | None = None) -> list[str]:
    """返回当前用户所有"本地运行时"任务关联的 platform 列表（去重, 保序）。

    实现思路:
      1. 调 /api/centers/account 拿账号/任务快照 (已按 owner 过滤)
      2. 遍历所有 block, 找出 runtime=local 的任务
      3. 收集它们的 platform 字段, 去重

    与 _current_task_platform() 的区别:
      - _current_task_platform() 返回 _TASK_INFO_CACHE 里"优先级最高"那个任务的 platform (1 个)
      - _available_task_platforms() 返回所有平台 (可能多个), 用于"启动浏览器前先选平台"

    Args:
        server: 看板服务器 URL, 缺省取 _STATE / cfg.server_url
    """
    if not server:
        server = (_STATE.get("server") or "").strip()
    if not server:
        try:
            cfg = load_config()
            server = (cfg.get("server_url") or "").strip()
        except Exception:
            server = ""
    if not server:
        return []
    try:
        snapshot = api_request(server, "/api/centers/account", timeout=6)
    except Exception:
        return []
    if not isinstance(snapshot, dict):
        return []
    plats: list[str] = []
    seen: set[str] = set()
    for platform, block in snapshot.items():
        if platform == "time" or not isinstance(block, dict):
            continue
        for _account_id, acc in (block.get("accounts") or {}).items():
            if not isinstance(acc, dict) or acc.get("status") != "active":
                continue
            for _task_id, task in (acc.get("tasks") or {}).items():
                if not isinstance(task, dict):
                    continue
                tcfg = task.get("config") or {}
                if tcfg.get("runtime") != "local":
                    continue
                p = str(platform or "").strip()
                if p and p not in seen:
                    seen.add(p)
                    plats.append(p)
    return plats


def close_openclaw_chrome(port: int) -> tuple[bool, str]:
    """关闭 OpenClaw 专用 Chrome，任务保持运行，重新打开后自动重连 CDP。

    ⚠️ 已弃用: 多 Chrome 模式下请用 close_chrome_for_platform() 或 close_all_chrome().
    保留此函数仅为向后兼容.
    """
    user_data = str(CHROME_USER_DATA)
    if not is_chrome_running_on_port(port) and not _STATE.get("chrome_launched"):
        _STATE["chrome"] = "未启动"
        _STATE["chrome_launched"] = False
        return True, "Chrome 未在运行"

    pids = _pids_for_openclaw_chrome(port, user_data)
    if not pids and is_chrome_running_on_port(port):
        if _STATE.get("chrome_launched"):
            pid = _pid_on_port(port)
            if pid:
                pids = [pid]
        else:
            return False, "该端口上的浏览器不是由 OpenClaw 启动，无法安全关闭"

    ok, _msg = _close_chrome_impl(port, user_data)
    still_up = is_chrome_running_on_port(port)
    _STATE["chrome"] = "未启动" if not still_up else "关闭失败"
    _STATE["chrome_launched"] = False
    if still_up:
        log("Chrome 关闭失败，请手动退出浏览器窗口")
        return False, "Chrome 关闭失败，请手动退出"

    task_running = (_TASK_INFO_CACHE.get("data") or {}).get("run_state") == "running"
    log("Chrome 已关闭")
    if task_running:
        log("采集任务仍在运行，重新打开 Chrome 后将自动连接（约数秒）")
    return True, "Chrome 已关闭"


def start_openclaw_chrome(port: int, platform: str) -> tuple[bool, str]:
    """手动启动 OpenClaw 专用 Chrome，并打开任务对应平台首页。

    ⚠️ 已弃用: 多 Chrome 模式下请用 start_chrome_for_platform() 或 start_all_chrome().
    保留此函数仅为向后兼容.
    """
    url = platform_home_url(platform)
    label = platform_label(platform)
    if is_chrome_running_on_port(port):
        if open_url_on_cdp(port, url):
            _STATE["chrome"] = "已在运行"
            _STATE["chrome_launched"] = True
            log(f"Chrome 已在运行，已打开{label}")
            if (_TASK_INFO_CACHE.get("data") or {}).get("run_state") == "running":
                log("运行中的采集任务将自动连接到此浏览器（约数秒）")
            return True, f"已打开{label}"
        log("CDP 端口被占用但无法打开页面，尝试重新启动 OpenClaw Chrome...")
    log(f"正在启动 Chrome 并打开{label}...")
    if not launch_chrome(port, str(CHROME_USER_DATA), open_url=url):
        _STATE["chrome"] = "未找到 Chrome"
        return False, "未找到 Google Chrome，请先安装"
    _STATE["chrome"] = "已启动"
    _STATE["chrome_launched"] = True
    log(f"Chrome 已启动，请在浏览器中登录{label}")
    if (_TASK_INFO_CACHE.get("data") or {}).get("run_state") == "running":
        log("运行中的采集任务将自动连接到此浏览器（约数秒）")
    return True, f"Chrome 已启动，请登录{label}"


def _probe_control_server() -> dict | None:
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{CONTROL_PORT}/api/status", timeout=2) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _control_server_usable() -> bool:
    info = _probe_control_server()
    if not info:
        return False
    return info.get("version") == APP_VERSION


def _ensure_control_port() -> None:
    pid = _pid_on_port(CONTROL_PORT)
    if pid is None:
        return
    if _control_server_usable():
        log(f"控制面板已在运行 (v{APP_VERSION})")
        webbrowser.open(f"http://127.0.0.1:{CONTROL_PORT}")
        sys.exit(0)
    if pid != os.getpid():
        log(f"检测到旧版控制面板 (pid {pid})，正在重启...")
        terminate_pid_on_port(CONTROL_PORT, exclude_pid=os.getpid())


def api_request(server: str, path: str, body: dict | None = None, timeout: int = 12) -> dict:
    url = f"{server.rstrip('/')}{path}"
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    token = _STATE.get("auth_token")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        url, data=data,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _resolve_high_target(cfg: dict | None = None, *sources: dict | None) -> int:
    """从 pending / 任务 config / 进度里解析高意向目标（任务 config 优先于旧进度快照）。"""
    cfg = cfg or {}
    ordered: list[Any] = [
        {"high_target": cfg.get("pending_high_target")},
        *sources,
        cfg,
    ]
    for src in ordered:
        if not isinstance(src, dict):
            continue
        for key in ("high_target", "pending_high_target", "highTarget"):
            raw = src.get(key)
            if raw is None or str(raw).strip() == "":
                continue
            try:
                val = int(raw)
            except (TypeError, ValueError):
                continue
            if val > 0:
                return val
    return 100


def _apply_high_target_to_progress(progress: dict | None, high_target: int) -> dict:
    prog = dict(progress or {})
    target = max(1, int(high_target or 100))
    prog["high_target"] = target
    prog["progress_pct"] = min(
        100,
        round(int(prog.get("high") or 0) * 100 / target),
    )
    return prog


def _apply_pending_campaign_overlay(data: dict, cfg: dict | None = None) -> dict:
    """网页跳转新任务时，用 pending 配置覆盖 stale 缓存里的活动/进度。"""
    cfg = cfg or load_config()
    pending_cid = str(cfg.get("pending_campaign_id") or "").strip()
    if not pending_cid:
        return data

    server_cid = str(data.get("campaign_id") or "").strip()
    switched = bool(server_cid and server_cid != pending_cid)

    if cfg.get("pending_campaign_name"):
        data["campaign_name"] = str(cfg.get("pending_campaign_name") or "").strip()
        data["project_name"] = data["campaign_name"]
    if cfg.get("pending_vocab_id"):
        data["vocab_id"] = str(cfg.get("pending_vocab_id") or "").strip()
    if cfg.get("pending_vocab_name"):
        data["vocab_name"] = str(cfg.get("pending_vocab_name") or "").strip()
    try:
        kc = int(cfg.get("pending_keyword_count") or 0)
    except (TypeError, ValueError):
        kc = 0
    if kc > 0:
        data["keyword_count"] = kc
    preview = cfg.get("pending_keywords_preview") or []
    if isinstance(preview, list) and preview:
        data["keywords_preview"] = preview[:8]

    pending_sid = str(cfg.get("pending_source_id") or data.get("source_id") or "xiaohongshu").strip()
    data["campaign_id"] = pending_cid
    data["source_id"] = pending_sid or "xiaohongshu"
    data["intent_detail_url"] = (
        f"/intent-data-detail.html?campaign_id={pending_cid}&source={data['source_id']}"
    )

    target = _resolve_high_target(cfg, data.get("progress") or {})
    if switched:
        local_prog = _read_local_progress(pending_cid, data["source_id"])
        data["progress"] = _apply_high_target_to_progress(local_prog, target)
    else:
        data["progress"] = _apply_high_target_to_progress(data.get("progress"), target)
    return data


def _enrich_task_info_from_config(data: dict) -> dict:
    """用 URL/本地 pending 配置补全控制面板展示字段。"""
    if not isinstance(data, dict):
        return data
    cfg = load_config()
    pending_cid = str(cfg.get("pending_campaign_id") or "").strip()
    if pending_cid:
        data = _apply_pending_campaign_overlay(data, cfg)
        return data

    if not str(data.get("campaign_name") or "").strip():
        data["campaign_name"] = str(cfg.get("pending_campaign_name") or "").strip()
    if not str(data.get("project_name") or "").strip():
        data["project_name"] = data.get("campaign_name") or str(cfg.get("pending_campaign_name") or "").strip()
    if not str(data.get("vocab_id") or "").strip():
        data["vocab_id"] = str(cfg.get("pending_vocab_id") or "").strip()
    if not str(data.get("vocab_name") or "").strip() or str(data.get("vocab_name")) == str(data.get("vocab_id")):
        vn = str(cfg.get("pending_vocab_name") or "").strip()
        if vn:
            data["vocab_name"] = vn
    if not int(data.get("keyword_count") or 0):
        try:
            data["keyword_count"] = int(cfg.get("pending_keyword_count") or 0)
        except (TypeError, ValueError):
            data["keyword_count"] = 0
    if not data.get("keywords_preview") and int(data.get("keyword_count") or 0) > 0:
        preview = cfg.get("pending_keywords_preview") or []
        if isinstance(preview, list) and preview:
            data["keywords_preview"] = preview[:8]

    target = _resolve_high_target(cfg, data.get("progress") or {})
    data["progress"] = _apply_high_target_to_progress(data.get("progress"), target)
    return data


def _fetch_vocab_document(server: str, vocab_id: str) -> dict | None:
    """按词库 ID 从服务器拉完整词库（task-package 不可用时的兜底）。"""
    import urllib.parse

    vid = urllib.parse.quote(str(vocab_id or "").strip())
    if not vid:
        return None
    for path in (
        f"/api/centers/intent/vocab/get?name={vid}",
        f"/api/intent/vocab/get?name={vid}",
        f"/api/centers/vocab?name={vid}",
    ):
        try:
            resp = api_request(server, path, body=None, timeout=15)
        except Exception:
            continue
        if not isinstance(resp, dict):
            continue
        vocab = resp.get("vocab") if isinstance(resp.get("vocab"), dict) else resp
        if isinstance(vocab, dict) and (vocab.get("search_keywords") or vocab.get("keywords")):
            return vocab
    return None


def _write_confirmed_vocab(cfg: dict, vocab: dict, *, vocab_id: str = "") -> dict:
    vid = str(vocab.get("id") or vocab_id or cfg.get("pending_vocab_id") or "").strip()
    keywords = list(vocab.get("search_keywords") or [])
    if not keywords:
        return cfg
    cfg["vocab_confirmed"] = True
    cfg["confirmed_task_vocab"] = {
        "id": vid,
        "name": vocab.get("name") or cfg.get("pending_vocab_name") or vid,
        "search_keywords": keywords,
        "keywords": vocab.get("keywords") or {},
        "ban_keywords": vocab.get("ban_keywords") or [],
        "title_filters": vocab.get("title_filters") or [],
    }
    if vid:
        cfg["pending_vocab_id"] = vid
    cfg["pending_keyword_count"] = len(keywords)
    cfg["pending_keywords_preview"] = keywords[:8]
    save_config(cfg)
    return cfg


def confirm_task_vocab_from_server(server: str) -> bool:
    """从服务器 task-package 或词库 ID 拉取词库并写入 launcher_config。"""
    cfg = load_config()
    server = (server or cfg.get("server_url") or "").strip().rstrip("/")
    if not server:
        return False

    pending_vid = str(cfg.get("pending_vocab_id") or "").strip()
    confirmed_vid = str((cfg.get("confirmed_task_vocab") or {}).get("id") or "").strip()
    if pending_vid and confirmed_vid and pending_vid != confirmed_vid:
        cfg["vocab_confirmed"] = False
        cfg.pop("confirmed_task_vocab", None)
        save_config(cfg)

    if cfg.get("vocab_confirmed") and isinstance(cfg.get("confirmed_task_vocab"), dict):
        cv = cfg["confirmed_task_vocab"]
        if cv.get("search_keywords") and (not pending_vid or cv.get("id") == pending_vid):
            return True

    try:
        info = fetch_current_task_info(server)
    except Exception:
        info = {}
    platform = str(info.get("platform") or cfg.get("pending_platform") or "xiaohongshu").strip()
    account_id = str(info.get("account_id") or "").strip()
    task_id = str(info.get("task_id") or "").strip()

    vocab: dict | None = None
    if task_id:
        try:
            pkg = api_request(server, "/api/centers/task-package", {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
            })
            if isinstance(pkg, dict) and pkg.get("success"):
                vocab = pkg.get("vocab") or {}
                task_cfg = (pkg.get("task") or {}).get("config") or {}
                camp = pkg.get("campaign") or {}
                ht = int(task_cfg.get("high_target") or 0)
                if not ht:
                    ht = int(((camp.get("config") or {}).get("high_target") or 0))
                if ht > 0:
                    cfg["pending_high_target"] = ht
        except Exception as e:
            log(f"自动确认词库失败: {e}")

    if not vocab or not vocab.get("search_keywords"):
        fallback_id = pending_vid or str((vocab or {}).get("id") or "").strip()
        if fallback_id:
            vocab = _fetch_vocab_document(server, fallback_id)
            if not vocab:
                log(f"自动确认词库失败: 无法拉取词库 {fallback_id}")
                return False
        else:
            if not task_id:
                log("自动确认词库失败: 无 task_id 且无 pending_vocab_id")
            else:
                log("自动确认词库失败: 任务包中无搜索词")
            return False

    keywords = list(vocab.get("search_keywords") or [])
    if not keywords:
        log("自动确认词库失败: 词库无搜索词")
        return False

    vid = str(vocab.get("id") or pending_vid or "").strip()
    cfg = _write_confirmed_vocab(cfg, vocab, vocab_id=vid)
    name = cfg["confirmed_task_vocab"].get("name") or vid
    log(f"已自动确认词库: {name}（{len(keywords)} 个搜索词）")
    return True


def _sync_chrome_state_from_ports() -> None:
    """CDP 端口已有 OpenClaw Chrome 在跑时，同步控制面板状态（含手动启动的 Chrome）。"""
    try:
        per = chrome_status_per_platform()
    except Exception:
        return
    if not any((p or {}).get("running") for p in per.values()):
        return
    if _STATE.get("chrome") not in ("已在运行", "已启动"):
        _STATE["chrome"] = "已在运行"
    _STATE["chrome_launched"] = True


def save_pending_task(payload: dict) -> dict:
    cfg = load_config()
    mapping = {
        "pending_campaign_id": ("campaign_id", "pending_campaign_id"),
        "pending_source_id": ("source_id", "source", "pending_source_id"),
        "pending_platform": ("platform", "pending_platform"),
        "pending_campaign_name": ("campaign_name", "pending_campaign_name"),
        "pending_vocab_id": ("vocab_id", "pending_vocab_id"),
        "pending_vocab_name": ("vocab_name", "pending_vocab_name"),
        "pending_keyword_count": ("keyword_count", "pending_keyword_count"),
        "pending_high_target": ("high_target", "pending_high_target"),
        "server_url": ("server", "server_url"),
    }
    for cfg_key, src_keys in mapping.items():
        for src in src_keys:
            if src not in payload or payload[src] is None:
                continue
            val = str(payload[src]).strip()
            if not val:
                continue
            if cfg_key == "server_url":
                cfg[cfg_key] = val.rstrip("/")
            elif cfg_key == "pending_keyword_count":
                try:
                    cfg[cfg_key] = int(val)
                except ValueError:
                    cfg[cfg_key] = val
            elif cfg_key == "pending_high_target":
                try:
                    cfg[cfg_key] = int(val)
                except ValueError:
                    cfg[cfg_key] = val
            else:
                cfg[cfg_key] = val
            break
    preview = payload.get("keywords_preview")
    if isinstance(preview, list):
        cfg["pending_keywords_preview"] = preview
    save_config(cfg)
    server = (cfg.get("server_url") or "").strip()
    if server and _STATE.get("connected"):
        confirm_task_vocab_from_server(server)
        _schedule_task_info_refresh(server, force=True)
    elif cfg.get("pending_vocab_id"):
        cfg["vocab_confirmed"] = False
        cfg.pop("confirmed_task_vocab", None)
        save_config(cfg)
    return cfg


def bootstrap_pending_campaign(server: str) -> bool:
    cfg = load_config()
    cid = (cfg.get("pending_campaign_id") or "").strip()
    if not cid:
        return False
    try:
        result = api_request(server, "/api/centers/intent/campaign/start", {
            "campaign_id": cid,
            "source_id": cfg.get("pending_source_id") or "main",
            "platform": cfg.get("pending_platform") or "xiaohongshu",
        })
        if result.get("success") is False:
            log(f"同步网页任务失败: {result.get('error') or '未知错误'}")
            return False
        name = cfg.get("pending_campaign_name") or cid
        log(f"已同步网页采集任务: {name}")
        return True
    except Exception as e:
        log(f"同步网页任务失败: {e}")
        return False


def _clear_local_heartbeat() -> None:
    try:
        from centers.tasks.local_engine import clear_heartbeat

        clear_heartbeat()
    except Exception:
        try:
            hb = Path(_workspace_root()) / "centers" / "tasks" / ".local_runner_heartbeat.json"
            hb.unlink(missing_ok=True)
        except Exception:
            pass


def _notify_server_offline(server: str) -> None:
    server = (server or "").strip().rstrip("/")
    if not server:
        return
    try:
        api_request(server, "/api/centers/local/heartbeat", {
            "offline": True,
            "mode": "desktop",
            "pid": os.getpid(),
            "version": APP_VERSION,
        }, timeout=5)
    except Exception:
        pass


def login_to_server(server: str, username: str, password: str) -> tuple[bool, str]:
    try:
        url = f"{server.rstrip('/')}/api/auth/login"
        data = json.dumps({"username": username, "password": password}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {"error": f"HTTP {e.code}"}
        return False, payload.get("error") or f"HTTP {e.code}"
    except Exception as e:
        return False, str(e)
    if not payload.get("success"):
        return False, payload.get("error") or "登录失败"
    token = payload.get("token")
    if not token:
        return False, "服务器未返回 token"
    with _LOCK:
        _STATE["auth_token"] = token
        _STATE["logged_in_user"] = username
        cfg = load_config()
        cfg["server_url"] = server
        cfg["auth_username"] = username
        save_config(cfg)
    return True, "ok"


def check_server(server: str) -> bool:
    try:
        url = f"{server.rstrip('/')}/api/centers/local/status"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as e:
        return 200 <= e.code < 500
    except Exception:
        return False


class LocalExecutor:
    def __init__(self, server: str, cdp_port: int, username: str = "", password: str = ""):
        """cdp_port 参数保留向后兼容 (单 Chrome 旧行为).

        多 Chrome 模式从 _platform_configs() 读, 忽略 cdp_port.
        """
        self.server = server.rstrip("/")
        # cdp_port 保留作 fallback (单平台旧行为)
        self.cdp_port = cdp_port
        self._username = username.strip()
        self._password = password
        self._running = False
        self._thread: threading.Thread | None = None
        self._engine = None
        self._poll_interval = POLL_INTERVAL

    def start(self) -> bool:
        if self._running:
            return True
        log("正在连接服务器...")
        if not check_server(self.server):
            log("无法连接服务器，请检查地址")
            return False
        log("服务器连接成功")

        # 立即发一条"未登录"的心跳, 让服务器知道本机 app 已启动 (即使还没登录)
        # 这样桌面客户端页面能识别"本机 OpenClaw 已安装/已启动"
        try:
            api_request(self.server, "/api/centers/local/heartbeat", {
                "mode": "desktop",
                "pid": os.getpid(),
                "launcher_pid": os.getpid(),
                "node_id": node_id(),
                "host_label": host_label(),
                "version": APP_VERSION,
                "cdp_port": self.cdp_port,
                "chrome_pid": 0,
                "chrome_pids": {},
                "binding_valid": True,
                "tasks": [],
                "poll_stats": {"status": "not_logged_in"},
            }, timeout=5)
            log(f"已上报本机版本 v{APP_VERSION}")
        except Exception as e:
            log(f"心跳上报失败 (非阻塞): {e}")

        if not self._username or not self._password:
            log("请先填写账号和密码")
            return False

        ok, msg = login_to_server(self.server, self._username, self._password)
        if ok:
            log(f"已登录: {self._username}")
            token = _STATE.get("auth_token", "")
            if token:
                os.environ["OPENCLAW_AUTH_TOKEN"] = token
            bootstrap_pending_campaign(self.server)
            confirm_task_vocab_from_server(self.server)
        else:
            log(f"登录失败: {msg}")
            return False

        ws = _ensure_workspace_path()
        if not os.path.isdir(os.path.join(ws, "centers")):
            log(f"工作区不完整: {ws}")
            return False

        os.environ["OPENCLAW_SERVER"] = self.server
        os.environ["OPENCLAW_LOCAL_STANDALONE"] = "0"
        # OPENCLAW_CDP_PORT 保留作 fallback (单平台旧行为). 多平台由 local_engine 按 platform 注入.
        first_pcfg = _first_platform_config()
        fallback_port = first_pcfg.get("cdp_port", self.cdp_port) if first_pcfg else self.cdp_port
        os.environ["OPENCLAW_CDP_PORT"] = str(fallback_port)
        os.environ["OPENCLAW_NODE"] = "local"
        _ensure_runtime_deps()

        _STATE["chrome"] = "未启动"
        _STATE["chrome_launched"] = False
        _sync_chrome_state_from_ports()

        try:
            for mod in list(sys.modules):
                if mod == "centers.tasks.local_engine" or mod.startswith("centers.tasks.local_engine."):
                    del sys.modules[mod]
            from centers.tasks.local_engine import LocalTaskEngine
            self._engine = LocalTaskEngine(mode="remote")
            if hasattr(self._engine, "set_panel_log"):
                self._engine.set_panel_log(log)
            log("本地引擎就绪")
            self._schedule_post_connect_sync()
        except Exception as e:
            log(f"本地引擎初始化失败: {e}")
            return False

        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def _schedule_post_connect_sync(self) -> None:
        """连接成功后后台推送本地已有快照，补全登录前采集但未同步的数据。"""
        def _worker() -> None:
            try:
                cfg = load_config()
                cid = (cfg.get("pending_campaign_id") or "").strip()
                sid = (cfg.get("pending_source_id") or "xiaohongshu").strip() or "xiaohongshu"
                if not cid:
                    return
                token = (_STATE.get("auth_token") or os.environ.get("OPENCLAW_AUTH_TOKEN") or "").strip()
                if not token:
                    return
                ht = int(cfg.get("pending_high_target") or 20)

                def fetch(path: str, body: dict | None = None) -> dict:
                    url = f"{self.server}{path}"
                    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
                    headers = {
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {token}",
                    }
                    req = urllib.request.Request(
                        url,
                        data=data,
                        headers=headers,
                        method="POST" if body is not None else "GET",
                    )
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        return json.loads(resp.read().decode("utf-8"))

                for mod in list(sys.modules):
                    if mod == "centers.tasks.local_engine" or mod.startswith("centers.tasks.local_engine."):
                        del sys.modules[mod]
                from centers.tasks.local_engine import LocalTaskEngine

                engine = LocalTaskEngine(mode="remote")
                engine.server = self.server
                config = {
                    "intent_campaign_id": cid,
                    "campaign_id": cid,
                    "source_id": sid,
                    "high_target": ht,
                }
                engine._sync_intent_data_to_server(fetch, cid, config)
                log(f"已补同步本地数据到服务器: {cid}/{sid}")
            except Exception as e:
                log(f"补同步失败 (非阻塞): {e}")

        threading.Thread(target=_worker, daemon=True, name="post-connect-sync").start()

    def stop(self) -> None:
        self._running = False
        self._release_all_leases("控制器停止")
        engine = getattr(self, "_engine", None)
        if engine and hasattr(engine, "stop_remote_workers"):
            try:
                engine.stop_remote_workers()
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def _release_all_leases(self, reason: str = "") -> None:
        nid = node_id()
        if not nid:
            return
        try:
            api_request(self.server, "/api/centers/local/task-release", {
                "node_id": nid,
                "release_all": True,
                "reason": reason,
            }, timeout=5)
            if reason:
                log(f"已解除任务绑定 ({reason})")
        except Exception:
            pass

    def _has_active_remote_tasks(self) -> bool:
        engine = self._engine
        if engine is None:
            return False
        try:
            with engine._remote_lock:
                return any(t.is_alive() for t in engine._remote_threads.values())
        except Exception:
            return False

    def _handle_binding_break(self, reason: str) -> None:
        """进程或浏览器异常退出时，主动解除服务端绑定。"""
        if not self._has_active_remote_tasks() and not (_TASK_INFO_CACHE.get("data") or {}).get("has_task"):
            return
        log(f"绑定解除: {reason}")
        self._release_all_leases(reason)
        engine = self._engine
        if engine is not None:
            try:
                n = engine.restart_all_acquisition_threads()
                if n:
                    log(f"已停止 {n} 个本地采集线程")
            except Exception:
                pass

    def _chrome_pid(self) -> int:
        """向后兼容: 返回任一启用平台 Chrome 的 PID (旧接口)."""
        for plat, pcfg in _platform_configs().items():
            if not pcfg.get("enabled"):
                continue
            port = int(pcfg.get("cdp_port") or 0)
            udd = str(pcfg.get("user_data_dir") or "")
            if not port or not udd:
                continue
            pid = _chrome_pid_for_port(port, udd)
            if pid:
                return pid
        return 0

    def _chrome_pids(self) -> dict[str, int]:
        """返回每个启用平台的 Chrome PID: {plat: pid}. 0 = 未启动."""
        out: dict[str, int] = {}
        for plat, pcfg in _platform_configs().items():
            if not pcfg.get("enabled"):
                continue
            port = int(pcfg.get("cdp_port") or 0)
            udd = str(pcfg.get("user_data_dir") or "")
            if not port or not udd:
                out[plat] = 0
                continue
            out[plat] = _chrome_pid_for_port(port, udd)
        return out

    def _heartbeat_tasks(self) -> list[dict[str, Any]]:
        tasks: list[dict[str, Any]] = []
        cfg = load_config()
        pending = (cfg.get("pending_campaign_id") or "").strip()
        platform = (cfg.get("pending_source_id") or cfg.get("pending_platform") or "xiaohongshu").strip()
        if pending:
            tasks.append({
                "platform": platform,
                "account_id": "",
                "task_id": pending,
                "campaign_id": pending,
            })
        engine = self._engine
        if engine is not None:
            try:
                with engine._remote_lock:
                    for key in engine._remote_threads:
                        plat, acc_id, tid = key
                        tasks.append({
                            "platform": plat,
                            "account_id": acc_id,
                            "task_id": tid,
                        })
            except Exception:
                pass
        return tasks

    def _chrome_binding_ok(self) -> bool:
        """CDP 端口可用即视为浏览器就绪（比 PID 检测更可靠）。"""
        for _plat, pcfg in _platform_configs().items():
            if not pcfg.get("enabled"):
                continue
            port = int(pcfg.get("cdp_port") or 0)
            if port and is_chrome_running_on_port(port):
                return True
        return False

    def _send_heartbeat(self, stats: dict | None = None) -> None:
        if not self._running:
            return
        try:
            chrome_pid = self._chrome_pid()
            chrome_pids = self._chrome_pids()
            chrome_ok = self._chrome_binding_ok()
            if not chrome_ok and self._has_active_remote_tasks():
                self._handle_binding_break("浏览器进程已退出")
                chrome_pid = 0
                chrome_pids = {p: 0 for p in chrome_pids}
            elif chrome_ok:
                if not chrome_pid:
                    chrome_pid = next((p for p in chrome_pids.values() if p), 0)
                cfg = load_config()
                if chrome_pid and cfg.get("last_chrome_pid") != chrome_pid:
                    cfg["last_chrome_pid"] = chrome_pid
                    save_config(cfg)
            api_request(self.server, "/api/centers/local/heartbeat", {
                "mode": "desktop",
                "pid": os.getpid(),
                "launcher_pid": os.getpid(),
                "node_id": node_id(),
                "host_label": host_label(),
                "version": APP_VERSION,
                "cdp_port": self.cdp_port,
                "chrome_pid": chrome_pid if chrome_ok else 0,
                "chrome_pids": chrome_pids,  # 多 Chrome: {plat: pid}
                "binding_valid": chrome_ok or not self._has_active_remote_tasks(),
                "tasks": self._heartbeat_tasks(),
                "poll_stats": stats or {},
            }, timeout=5)
        except Exception:
            pass

    def _has_running_task(self) -> bool:
        """检查本地任务列表中是否有正在运行的任务（决定能否安全重启 Chrome）。"""
        try:
            ac = getattr(self._engine, "ac", None)
            if ac is None:
                return False
            from centers.tasks.local_engine import iter_all_tasks, is_local_task
            for _plat, _acc_id, _tid, task in iter_all_tasks(ac):
                if not is_local_task(task):
                    continue
                if task.get("run_state") == "running":
                    return True
        except Exception:
            return False
        return False

    def _sync_chrome_status(self) -> None:
        """仅同步 Chrome 状态，不自动启动浏览器。

        多 Chrome 模式: 监控所有启用的 Chrome, 任何一个异常退出都触发 binding break.
        """
        if not _STATE.get("chrome_launched"):
            return
        try:
            # 多 Chrome: 遍历所有启用平台
            any_running = False
            for plat, pcfg in _platform_configs().items():
                if not pcfg.get("enabled"):
                    continue
                port = int(pcfg.get("cdp_port") or 0)
                if not port:
                    continue
                if is_chrome_running_on_port(port):
                    any_running = True
                    if _STATE.get("chrome") not in ("已在运行", "已启动"):
                        _STATE["chrome"] = "已在运行"
            if any_running:
                return
            # 全没了, 触发 binding break
            if _STATE.get("chrome_launched") and _STATE.get("chrome") in ("已在运行", "已启动"):
                self._handle_binding_break("Chrome 意外关闭")
            if _STATE.get("chrome") != "已停止":
                _STATE["chrome"] = "已停止"
                _STATE["chrome_launched"] = False
                if (_TASK_INFO_CACHE.get("data") or {}).get("run_state") == "running":
                    log("Chrome 意外关闭，重新打开后将自动连接采集任务")
                else:
                    log("Chrome 已关闭，请重新点击启动按钮")
        except Exception as e:
            log(f"检测 Chrome 状态出错: {e}")

    def _sync_running_acquisition_logs(self) -> None:
        """同步所有运行中采集任务的实时操作日志。"""
        engine = self._engine
        if engine is None:
            return
        try:
            from centers.tasks.local_engine import iter_all_tasks, is_local_task
            ac = getattr(engine, "ac", None)
            if ac is None:
                return
            seen: set[str] = set()
            for platform, _account_id, _task_id, task in iter_all_tasks(ac):
                if not is_local_task(task):
                    continue
                if task.get("type") not in ("acquisition", "search"):
                    continue
                if task.get("run_state") != "running":
                    continue
                cfg = task.get("config") or {}
                campaign_id = cfg.get("campaign_id") or cfg.get("intent_campaign_id") or ""
                source_id = cfg.get("source_id") or platform
                key = f"{campaign_id}:{source_id}"
                if key in seen:
                    continue
                seen.add(key)
                _sync_acquisition_logs(campaign_id, source_id)
            info = (_TASK_INFO_CACHE.get("data") or {})
            if info.get("has_task") and info.get("run_state") == "running":
                campaign_id = info.get("campaign_id") or ""
                source_id = info.get("source_id") or "xiaohongshu"
                key = f"{campaign_id}:{source_id}"
                if campaign_id and key not in seen:
                    _sync_acquisition_logs(campaign_id, source_id)
        except Exception:
            pass

    def _loop(self) -> None:
        log("开始轮询任务...")
        _last_wait_log = 0.0
        _last_vocab_confirm = 0.0
        while self._running:
            try:
                cfg = load_config()
                if (
                    self.server
                    and _STATE.get("connected")
                    and cfg.get("pending_vocab_id")
                    and not cfg.get("vocab_confirmed")
                    and time.time() - _last_vocab_confirm > 15
                ):
                    _last_vocab_confirm = time.time()
                    if confirm_task_vocab_from_server(self.server):
                        log("词库已自动确认，采集可启动")
                self._send_heartbeat({"tick": True})
                stats = self._engine.poll_once()
                for action in stats.get("actions") or []:
                    label = _action_task_label(action, self._engine)
                    if action.get("started"):
                        msg = action.get("message") or ""
                        if msg == "采集已在后台启动":
                            log(f"任务 {label} 已在后台启动采集")
                        elif action.get("ok"):
                            log(f"任务 {label} 完成")
                        else:
                            err = action.get("error") or action.get("message") or ""
                            log(f"任务 {label} 失败" + (f": {err}" if err else ""))
                    elif action.get("reason"):
                        reason = action.get("reason") or ""
                        if reason in _SILENT_POLL_REASONS:
                            continue
                        if "Chrome 未就绪" in reason:
                            now = time.time()
                            if now - _last_wait_log > 30:
                                log(reason)
                                _last_wait_log = now
                        else:
                            log(f"任务 {label}: {reason}")
                if stats.get("started"):
                    log(f"本轮启动 {stats['started']} 个任务")
                elif stats.get("error"):
                    log(f"轮询异常: {stats['error']}")
                self._sync_running_acquisition_logs()
                self._send_heartbeat(stats)
                _sync_chrome_state_from_ports()
                self._sync_chrome_status()
            except Exception as e:
                log(f"轮询出错: {e}")
            time.sleep(self._poll_interval)
        log("执行器已停止")


def _realtime_data_path(campaign_id: str, source_id: str) -> str:
    ws = _ensure_workspace_path()
    return os.path.join(ws, "centers", "intent", "data", campaign_id, f"实时数据_{source_id}.json")


def _sync_acquisition_logs(campaign_id: str, source_id: str) -> int:
    """从本地实时数据 JSON 增量同步采集操作日志到控制面板。"""
    if not campaign_id:
        return 0
    key = f"{campaign_id}:{source_id}"
    path = _realtime_data_path(campaign_id, source_id)
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        logs = data.get("logs") or []
    except Exception:
        return 0
    cursor = _ACQ_LOG_CURSOR.get(key, 0)
    if cursor >= len(logs):
        return 0
    new_lines = logs[cursor:]
    _ACQ_LOG_CURSOR[key] = len(logs)
    for line in new_lines:
        if line and isinstance(line, str):
            log_line(line)
    return len(new_lines)


def _progress_from_realtime(data: dict[str, Any] | None, *, source: str = "local") -> dict | None:
    if not isinstance(data, dict):
        return None
    p = data.get("progress") or {}
    high = len(data.get("high") or [])
    target = int(p.get("highTarget") or 100)
    return {
        "status": data.get("status") or "unknown",
        "high": high,
        "medium": len(data.get("medium") or []),
        "low": len(data.get("low") or []),
        "high_target": target,
        "progress_pct": min(100, round(high * 100 / target)) if target else 0,
        "feeds_scanned": int(p.get("feedsScanned") or 0),
        "total_comments": int(p.get("totalComments") or 0),
        "round": int(p.get("round") or 0),
        "update_time": data.get("updateTime") or "",
        "source": source,
    }


def _merge_progress(
    local_prog: dict | None,
    server_prog: dict | None,
    *,
    high_target: int = 0,
) -> dict:
    """控制器展示：取本地/服务器中更新、更完整的一方。"""
    if not local_prog:
        base = dict(server_prog or {})
    elif not server_prog:
        base = dict(local_prog)
    else:
        lh = int(local_prog.get("high") or 0)
        sh = int(server_prog.get("high") or 0)
        lt = str(local_prog.get("update_time") or "")
        st = str(server_prog.get("update_time") or "")
        pick_local = lh > sh or (lh == sh and lt >= st)
        base = dict(local_prog if pick_local else server_prog)
        for key in ("high", "medium", "low", "feeds_scanned", "total_comments", "round"):
            base[key] = max(int(local_prog.get(key) or 0), int(server_prog.get(key) or 0))
        if lt >= st:
            base["update_time"] = lt
        else:
            base["update_time"] = st
        base["source"] = "merged"
    target = _resolve_high_target(
        load_config(),
        {"high_target": high_target} if high_target else {},
        base if isinstance(base, dict) else {},
    )
    return _apply_high_target_to_progress(base, target)


def _read_local_progress(campaign_id: str, source_id: str) -> dict | None:
    """优先读 SQLite（与意向明细同源），回退 JSON。"""
    data = None
    try:
        ws = _ensure_workspace_path()
        if ws and campaign_id and source_id:
            if ws not in sys.path:
                sys.path.insert(0, ws)
            os.environ.setdefault("OPENCLAW_WORKSPACE", ws)
            from centers.intent import db as _db

            _db.init_db()
            data = _db.load_realtime(campaign_id, source_id)
    except Exception:
        data = None
    if not data or not (
        data.get("high") or data.get("medium") or (data.get("progress") or {}).get("feedsScanned")
    ):
        path = _realtime_data_path(campaign_id, source_id)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = None
    return _progress_from_realtime(data, source="local")


def fetch_current_task_info(server: str) -> dict[str, Any]:
    """从服务器拉取当前本地任务包 + 词库 + 采集进度。"""
    import urllib.parse

    cfg = load_config()
    preferred = (cfg.get("pending_campaign_id") or "").strip()
    qs = ("?campaign_id=" + urllib.parse.quote(preferred)) if preferred else ""
    try:
        data = api_request(server, f"/api/centers/local/current-task{qs}")
        if isinstance(data, dict) and (data.get("has_task") or data.get("message") or data.get("error")):
            if data.get("has_task"):
                cid = data.get("campaign_id") or ""
                sid = data.get("source_id") or ""
                task_ht = 0
                if data.get("platform") and data.get("account_id") and data.get("task_id"):
                    try:
                        package = api_request(server, "/api/centers/task-package", {
                            "platform": data.get("platform"),
                            "account_id": data.get("account_id"),
                            "task_id": data.get("task_id"),
                        })
                        if package.get("success") is not False:
                            task_cfg = ((package.get("task") or {}).get("config") or {})
                            task_ht = int(task_cfg.get("high_target") or 0)
                            camp = package.get("campaign") or {}
                            vocab = package.get("vocab") or {}
                            keywords = list(vocab.get("search_keywords") or [])
                            if not str(data.get("campaign_name") or "").strip():
                                data["campaign_name"] = camp.get("name") or ""
                            if not str(data.get("project_name") or "").strip():
                                data["project_name"] = data.get("campaign_name") or ""
                            if not str(data.get("vocab_name") or "").strip():
                                data["vocab_name"] = vocab.get("name") or data.get("vocab_id") or ""
                            if not int(data.get("keyword_count") or 0):
                                data["keyword_count"] = len(keywords)
                            if not data.get("keywords_preview") and keywords:
                                data["keywords_preview"] = keywords[:8]
                            if not task_ht:
                                task_ht = int(((camp.get("config") or {}).get("high_target") or 0))
                    except Exception:
                        pass
                preferred_cid = (cfg.get("pending_campaign_id") or "").strip()
                read_cid = preferred_cid or cid
                read_sid = (cfg.get("pending_source_id") or sid or "xiaohongshu").strip()
                local_prog = _read_local_progress(read_cid, read_sid) if read_cid else None
                if local_prog or data.get("progress"):
                    data["progress"] = _merge_progress(
                        local_prog,
                        data.get("progress"),
                        high_target=task_ht or _resolve_high_target(cfg),
                    )
                data = _enrich_task_info_from_config(data)
                if (
                    (not str(data.get("campaign_name") or "").strip()
                     or not str(data.get("vocab_name") or "").strip()
                     or not int(data.get("keyword_count") or 0))
                    and data.get("platform") and data.get("account_id") and data.get("task_id")
                ):
                    try:
                        package = api_request(server, "/api/centers/task-package", {
                            "platform": data.get("platform"),
                            "account_id": data.get("account_id"),
                            "task_id": data.get("task_id"),
                        })
                        if package.get("success") is not False:
                            vocab = package.get("vocab") or {}
                            campaign = package.get("campaign") or {}
                            keywords = list(vocab.get("search_keywords") or [])
                            if not str(data.get("campaign_name") or "").strip():
                                data["campaign_name"] = campaign.get("name") or ""
                            if not str(data.get("project_name") or "").strip():
                                data["project_name"] = data.get("campaign_name") or ""
                            if not str(data.get("vocab_name") or "").strip():
                                data["vocab_name"] = vocab.get("name") or data.get("vocab_id") or ""
                            if not int(data.get("keyword_count") or 0):
                                data["keyword_count"] = len(keywords)
                            if not data.get("keywords_preview") and keywords:
                                data["keywords_preview"] = keywords[:8]
                    except Exception:
                        pass
            return data
    except Exception:
        pass

    out: dict[str, Any] = {"has_task": False}
    try:
        snapshot = api_request(server, "/api/centers/account")
    except Exception as e:
        return {"has_task": False, "error": f"获取任务失败: {e}"}

    candidates: list[tuple[int, str, str, str, dict]] = []
    for platform, block in snapshot.items():
        if platform in ("time",) or not isinstance(block, dict):
            continue
        for account_id, acc in (block.get("accounts") or {}).items():
            if acc.get("status") != "active":
                continue
            for task_id, task in (acc.get("tasks") or {}).items():
                cfg = task.get("config") or {}
                if cfg.get("runtime") != "local":
                    continue
                score = 0
                if task.get("run_state") == "running":
                    score = 3
                elif task.get("run_state") == "paused":
                    score = 2
                elif task.get("run_state") == "discarded":
                    # discarded = 高意向已达成, 任务已终止
                    # 仍然要被选中, 让前端能显示"已达成"banner + 锁定 Chrome 启动按钮
                    score = 1
                elif task.get("enabled"):
                    score = 1
                candidates.append((score, platform, account_id, task_id, task))

    if not candidates:
        return {"has_task": False, "message": "暂无本地采集任务，请先在网页看板点击「启动意向」"}

    candidates.sort(key=lambda x: -x[0])
    _, platform, account_id, task_id, task = candidates[0]
    cfg = task.get("config") or {}

    package: dict[str, Any] = {}
    try:
        package = api_request(server, "/api/centers/task-package", {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
        })
    except Exception as e:
        package = {"success": False, "error": str(e)}

    vocab = package.get("vocab") or {}
    campaign = package.get("campaign") or {}
    campaign_id = cfg.get("campaign_id") or cfg.get("intent_campaign_id") or campaign.get("id") or ""
    source_id = cfg.get("source_id") or platform
    keywords = vocab.get("search_keywords") or []

    progress: dict[str, Any] = {}
    if campaign_id:
        try:
            camp = api_request(server, f"/api/centers/intent/campaign?id={campaign_id}")
            stats = camp.get("sources_stats") or []
            for s in stats:
                if str(s.get("source_id") or s.get("platform") or "") == source_id or not progress:
                    progress = {
                        "status": s.get("status") or "unknown",
                        "high": int(s.get("high") or 0),
                        "medium": int(s.get("medium") or 0),
                        "low": int(s.get("low") or 0),
                        "high_target": int(s.get("high_target") or 100),
                        "progress_pct": int(s.get("progress_pct") or 0),
                        "feeds_scanned": int(s.get("feeds_scanned") or 0),
                        "total_comments": int(s.get("total_comments") or 0),
                        "update_time": s.get("update_time") or "",
                        "source": "server",
                    }
        except Exception:
            pass

    local_prog = _read_local_progress(campaign_id, source_id) if campaign_id else None
    task_ht = int(cfg.get("pending_high_target") or 0)
    if not task_ht:
        task_ht = int(((package.get("task") or {}).get("config") or {}).get("high_target") or 0)
    if not task_ht:
        task_ht = int(((campaign.get("config") or {}).get("high_target") or 0))
    if local_prog or progress:
        progress = _merge_progress(
            local_prog,
            progress or None,
            high_target=task_ht or _resolve_high_target(cfg),
        )

    run_state = task.get("run_state") or "idle"
    state_label = {
        "running": "采集中",
        "paused": "已暂停",
        "idle": "待命",
        "discarded": "已达成",
    }.get(run_state, run_state)

    out = {
        "has_task": True,
        "platform": platform,
        "account_id": account_id,
        "task_id": task_id,
        "task_type": task.get("type") or "",
        "task_name": cfg.get("name") or task.get("type") or task_id,
        "run_state": run_state,
        "run_state_label": state_label,
        "project_id": cfg.get("project_id") or "",
        "project_name": cfg.get("project_name") or campaign.get("name") or "",
        "campaign_id": campaign_id,
        "campaign_name": campaign.get("name") or cfg.get("project_name") or "",
        "source_id": source_id,
        "intent_detail_url": f"/intent-data-detail.html?campaign_id={campaign_id}&source={source_id}" if campaign_id else "",
        "vocab_id": vocab.get("id") or cfg.get("vocab_id") or "",
        "vocab_name": vocab.get("name") or cfg.get("vocab_id") or "",
        "keyword_count": len(keywords),
        "keywords_preview": keywords[:8],
        "progress": progress,
    }
    return _enrich_task_info_from_config(out)


def _schedule_task_info_refresh(server: str, *, force: bool = False) -> None:
    global _TASK_INFO_REFRESHING
    if not server:
        return
    now = time.time()
    if not force and now - float(_TASK_INFO_CACHE.get("ts") or 0) < 2:
        return
    with _LOCK:
        if _TASK_INFO_REFRESHING:
            return
        _TASK_INFO_REFRESHING = True

    def _do() -> None:
        global _TASK_INFO_REFRESHING
        try:
            data = fetch_current_task_info(server)
            with _LOCK:
                _TASK_INFO_CACHE["data"] = data
                _TASK_INFO_CACHE["ts"] = time.time()
        finally:
            with _LOCK:
                _TASK_INFO_REFRESHING = False

    threading.Thread(target=_do, daemon=True).start()


def _schedule_chrome_launch(platform: str = "") -> None:
    def _do() -> None:
        cfg = load_config()
        plat = (platform or _current_task_platform()).strip() or "xiaohongshu"
        start_chrome_for_platform(plat)

    threading.Thread(target=_do, daemon=True).start()


CONTROL_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>OpenClaw 本地控制面板</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f0f2f5;color:#222;padding:20px;max-width:720px;margin:0 auto}
.hdr{background:#2e7d32;color:#fff;padding:16px 20px;border-radius:10px;margin-bottom:16px}
.hdr h1{font-size:20px;margin-bottom:4px}
.hdr p{font-size:13px;opacity:.85}
.card{background:#fff;border-radius:10px;padding:16px 20px;margin-bottom:14px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.card h2{font-size:15px;margin-bottom:12px;color:#333}
.collapsible{cursor:pointer;user-select:none;display:flex;align-items:center;gap:8px;transition:color .15s}
.collapsible:hover{color:#2e7d32}
.collapsible-arrow{font-size:12px;color:#999;transition:transform .2s;display:inline-block;width:14px}
.collapsible.open .collapsible-arrow{transform:rotate(90deg);color:#2e7d32}
.collapsible-meta{font-size:12px;color:#999;font-weight:400;margin-left:auto}
label{display:block;font-size:13px;color:#555;margin-bottom:6px}
input[type=text]{width:100%;padding:10px 12px;font-size:15px;border:1px solid #ccc;border-radius:6px;margin-bottom:8px}
.hint{font-size:12px;color:#999;margin-bottom:12px}
.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.status{font-size:13px;color:#666;flex:1}
.btn{padding:8px 18px;border:none;border-radius:6px;font-size:14px;cursor:pointer;font-weight:600}
.btn-green{background:#2e7d32;color:#fff}
.btn-green:disabled{background:#aaa}
.btn-gray{background:#eee;color:#333}
.btn-blue{background:#1565c0;color:#fff}
.btn-red{background:#c62828;color:#fff}
.btn-red:disabled{background:#aaa}
/* .chrome-actions 已删除 (主"启动 Chrome" 按钮移除) */

/* Chrome 平台独立卡片: 一平台一张, 横向 grid 自适应 */
.chrome-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin-top:14px}
.chrome-card{position:relative;background:linear-gradient(135deg,#fafbfc,#f1f4f7);border:1.5px solid #e3e7ec;border-radius:12px;padding:14px 16px;transition:all .2s ease;overflow:hidden}
.chrome-card:hover{border-color:#a5d6a7;box-shadow:0 4px 12px rgba(0,0,0,.06);transform:translateY(-1px)}
.chrome-card.running{background:linear-gradient(135deg,#f1f8f3,#e8f5e9);border-color:#a5d6a7;box-shadow:0 2px 8px rgba(46,125,50,.08)}
.chrome-card.running::before{content:"";position:absolute;top:0;left:0;right:0;height:3px;background:linear-gradient(90deg,#2e7d32,#66bb6a)}
.chrome-card-head{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.chrome-card-icon{width:36px;height:36px;border-radius:10px;background:#fff;display:flex;align-items:center;justify-content:center;font-size:18px;flex-shrink:0;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.chrome-card.running .chrome-card-icon{background:linear-gradient(135deg,#2e7d32,#66bb6a);color:#fff}
.chrome-card-title{flex:1;min-width:0}
.chrome-card-name{font-size:15px;font-weight:700;color:#222;line-height:1.2;margin-bottom:2px}
.chrome-card-status{font-size:11px;color:#888;display:flex;align-items:center;gap:4px}
.chrome-card.running .chrome-card-status{color:#2e7d32;font-weight:600}
.chrome-card-meta{display:flex;gap:10px;margin-bottom:12px;font-size:12px}
.chrome-meta-item{flex:1;min-width:0;background:rgba(255,255,255,.7);border-radius:6px;padding:6px 8px}
.chrome-meta-item .k{font-size:10px;color:#999;text-transform:uppercase;letter-spacing:.3px;margin-bottom:2px}
.chrome-meta-item .v{font-size:13px;color:#333;font-weight:600;font-family:Menlo,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chrome-card.running .chrome-meta-item{background:rgba(255,255,255,.9)}
.chrome-card-action{width:100%;padding:8px 12px;border:none;border-radius:8px;font-size:13px;cursor:pointer;font-weight:600;transition:all .15s;letter-spacing:.3px}
.chrome-card-action.start{background:linear-gradient(135deg,#1565c0,#1976d2);color:#fff;box-shadow:0 2px 4px rgba(21,101,192,.2)}
.chrome-card-action.start:hover:not(:disabled){background:linear-gradient(135deg,#0d47a1,#1565c0);box-shadow:0 3px 6px rgba(21,101,192,.3)}
.chrome-card-action.close{background:#fff;color:#c62828;border:1.5px solid #ffcdd2}
.chrome-card-action.close:hover:not(:disabled){background:#c62828;color:#fff;border-color:#c62828}
.chrome-card-action:disabled{opacity:.5;cursor:not-allowed}
.chrome-pulse{display:inline-block;width:8px;height:8px;border-radius:50%;background:#2e7d32;box-shadow:0 0 0 0 rgba(46,125,50,.7);animation:pulse 1.8s infinite}
.chrome-pulse.idle{background:#bbb;animation:none;box-shadow:none}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(46,125,50,.7)}70%{box-shadow:0 0 0 8px rgba(46,125,50,0)}100%{box-shadow:0 0 0 0 rgba(46,125,50,0)}}

/* 启动浏览器 - 任务平台单选器 */
.plat-radio{display:inline-flex;align-items:center;gap:6px;padding:8px 14px;background:#f5f7fa;border:1.5px solid #e0e3e7;border-radius:18px;cursor:pointer;font-size:13px;color:#444;transition:all .15s;user-select:none}
.plat-radio:hover{border-color:#a5d6a7;background:#f0f7f0}
.plat-radio input{margin:0;cursor:pointer;accent-color:#2e7d32}
.plat-radio.selected{background:#e8f5e9;border-color:#2e7d32;color:#1b5e20;font-weight:600;box-shadow:0 1px 3px rgba(46,125,50,.15)}
.plat-radio.disabled{opacity:.4;cursor:not-allowed;background:#f5f5f5}
.plat-radio.disabled:hover{border-color:#e0e3e7;background:#f5f5f5}
.task-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px}
.task-item{background:#f8f9fa;border-radius:8px;padding:10px 12px}
.task-item .k{font-size:11px;color:#888;margin-bottom:4px}
.task-item .v{font-size:14px;color:#222;font-weight:600;word-break:break-all}
.task-keywords{font-size:12px;color:#555;line-height:1.5;margin-bottom:12px}
.progress-bar{height:10px;background:#e0e0e0;border-radius:999px;overflow:hidden;margin:8px 0}
.progress-fill{height:100%;background:linear-gradient(90deg,#2e7d32,#66bb6a);transition:width .3s}
.stats{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:#555}
.stats b{color:#222}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600}
.badge-run{background:#e8f5e9;color:#2e7d32}
.badge-pause{background:#fff3e0;color:#e65100}
.badge-idle{background:#eee;color:#666}
.badge-completed{background:#1b5e20;color:#fff}
.empty-task{font-size:13px;color:#888;padding:8px 0}
.task-completed-banner{margin:0 0 12px 0;padding:14px 16px;background:linear-gradient(135deg,#1b5e20,#2e7d32);color:#fff;border-radius:10px;font-size:15px;font-weight:600;text-align:center;letter-spacing:0.5px;box-shadow:0 2px 6px rgba(27,94,32,0.25)}
.task-completed-banner::before{content:"🎉 ";font-size:18px;margin-right:4px}
.task-completed-hint{margin-top:10px;padding:8px 12px;background:#fff8e1;border:1px solid #ffe082;border-radius:8px;font-size:12px;color:#8d6e00;line-height:1.5}
.progress-bar.completed .progress-fill{background:linear-gradient(90deg,#1b5e20,#43a047)}
/* 任务已达成: 隐藏卡片里的"启动"按钮 (主按钮已移除) */
body.task-completed-locked .chrome-card-action.start{display:none!important}

/* 卡片按钮 disabled (未登录) */
.chrome-card-action:disabled{background:#f5f5f5!important;color:#999!important;border:1.5px solid #e0e3e7!important;cursor:not-allowed;opacity:.7;box-shadow:none!important}
.chrome-card-action:disabled:hover{background:#f5f5f5!important;color:#999!important}

/* 卡片锁定提示行 (未登录时显示) */
.chrome-locked-hint{margin-top:8px;text-align:center;font-size:12px;color:#e65100;background:#fff3e0;padding:6px 8px;border-radius:6px;border:1px solid #ffe0b2}
.chrome-locked-hint::before{content:"🔒 ";margin-right:2px}

/* "📤 上传数据" 按钮 (taskCard 右下角) */
.btn-upload-data{padding:5px 12px;border:1px solid #1976d2;background:#fff;color:#1976d2;border-radius:6px;font-size:12px;cursor:pointer;white-space:nowrap;transition:all 0.15s}
.btn-upload-data:hover:not(:disabled){background:#1976d2;color:#fff}
.btn-upload-data:disabled{cursor:default;opacity:0.85}
#logs{background:#1e1e1e;color:#e0e0e0;font-family:Menlo,monospace;font-size:12px;line-height:1.6;padding:12px;border-radius:8px;height:220px;overflow-y:auto;white-space:pre-wrap;word-break:break-all}
.footer{text-align:center;font-size:12px;color:#888;margin-top:12px}
</style>
</head>
<body>
<div class="hdr">
  <h1>🦞 OpenClaw 本地采集</h1>
  <p>v__VERSION__ · __OS_LABEL__ · 本地控制面板</p>
</div>
<div class="card">
  <h2>服务器配置</h2>
  <label for="server">服务器地址</label>
  <input type="text" id="server" placeholder="__DEFAULT_SERVER__">
  <label for="username" style="margin-top:6px">账号</label>
  <input type="text" id="username" placeholder="请输入账号" autocomplete="username">
  <label for="password" style="margin-top:6px">密码</label>
  <input type="password" id="password" placeholder="请输入密码" autocomplete="current-password">
  <div class="hint">账号密码由你自行填写，仅用于连接看板服务器，不会写死在程序里</div>
  <div class="row">
    <span class="status" id="status">未连接</span>
    <button class="btn btn-gray" id="btnDisconnect" disabled>断开</button>
    <button class="btn btn-green" id="btnConnect">连接</button>
  </div>
</div>
<div class="card" id="taskCard">
  <h2 style="display:flex;align-items:center;justify-content:space-between;gap:8px">
    <span>当前采集任务 <span id="taskBadge" class="badge badge-idle">—</span></span>
    <a id="taskDetailLink" class="btn-link" href="#" target="_blank" style="display:none">📊 打开意向客户明细页 →</a>
  </h2>
  <div id="taskBody" class="empty-task">连接服务器后显示任务与进度</div>
</div>
<div class="card">
  <h2>Chrome 浏览器</h2>
  <p style="font-size:13px;color:#666;margin-bottom:10px" id="chromeStatus">未检测</p>
  <p style="font-size:12px;color:#999;margin-bottom:12px" id="chromeHint">连接服务器后，请手动启动 Chrome 并登录对应平台</p>
  <!-- 多 Chrome 状态展示 (每平台一张独立卡片, 卡片自带动按钮, 不再需要外层主按钮) -->
  <div id="chromeList" class="chrome-grid"></div>
</div>
<div class="card">
  <h2 class="collapsible" id="logsHeader" onclick="toggleLogs()">
    <span>运行日志</span>
    <span class="collapsible-arrow" id="logsArrow">▸</span>
    <span class="collapsible-meta" id="logsMeta"></span>
  </h2>
  <div id="logsBox" style="display:none">
    <div id="logs">加载中...</div>
  </div>
</div>
<p class="footer" id="footer">就绪</p>
<script>
const $ = id => document.getElementById(id);
async function apiGet(path) {
  const r = await fetch(path);
  return r.json();
}
async function apiPost(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body || {})});
  return r.json();
}
function renderTask(t) {
  const link = $('taskDetailLink');
  const qs = new URLSearchParams(window.location.search);
  if (t && t.has_task) {
    if (!t.campaign_name) t.campaign_name = qs.get('campaign_name') || '';
    if (!t.project_name) t.project_name = t.campaign_name || qs.get('campaign_name') || '';
    if (!t.vocab_name || t.vocab_name === t.vocab_id) t.vocab_name = qs.get('vocab_name') || t.vocab_name || '';
    if (!t.keyword_count) t.keyword_count = parseInt(qs.get('keyword_count') || '0', 10) || 0;
  }
  if (!t || !t.has_task) {
    $('taskBody').innerHTML = '<div class="empty-task">' + (t && t.message ? t.message : '暂无运行中的本地任务') + '</div>';
    $('taskBadge').className = 'badge badge-idle';
    $('taskBadge').textContent = '无任务';
    if (link) link.style.display = 'none';
    // 任务清空时, 解除对 Chrome 启动按钮的"已达成"锁定
    _taskCompletedBannerOff();
    return;
  }
  const badge = $('taskBadge');
  badge.textContent = t.run_state_label || t.run_state;
  // run_state=discarded 表示"高意向达成, 任务终止" → 用绿色徽章表达"已完成"
  const isDiscarded = t.run_state === 'discarded';
  badge.className = 'badge ' + (
    isDiscarded ? 'badge-completed' :
    t.run_state === 'running' ? 'badge-run' :
    t.run_state === 'paused' ? 'badge-pause' : 'badge-idle'
  );
  const p = t.progress || {};
  const pct = p.progress_pct || 0;
  const kws = (t.keywords_preview || []).map(k => '「' + k + '」').join(' ');
  // discarded 状态: 在卡片顶部加一个 "✅ 任务已达成" 大字提示 + 提示文案
  const completedBanner = isDiscarded
    ? '<div class="task-completed-banner">✅ 任务已达成 · 高意向 ' + (p.high || 0) + '/' + (p.high_target || 0) + ' 浏览器已还原, Chrome 已关闭</div>'
    : '';
  const chromeNote = isDiscarded
    ? '<div class="task-completed-hint">采集任务已完成, 启动 Chrome 按钮已置灰. 如需重新采集, 请在网页看板点击「启动意向」</div>'
    : '';
  $('taskBody').innerHTML = `
    ${completedBanner}
    <div class="task-grid">
      <div class="task-item"><div class="k">项目 / 活动</div><div class="v">${t.campaign_name || t.project_name || '—'}</div></div>
      <div class="task-item"><div class="k">词库</div><div class="v">${t.vocab_name || '—'}</div></div>
      <div class="task-item"><div class="k">平台</div><div class="v">${t.platform || '—'}</div></div>
      <div class="task-item"><div class="k">搜索词</div><div class="v">${t.keyword_count || 0} 个</div></div>
    </div>
    <div class="task-keywords">${kws ? '关键词示例: ' + kws : ''}</div>
    <div style="font-size:13px;color:#333;margin-bottom:4px">高意向进度: <b>${p.high || 0}</b> / ${p.high_target || 100} (${pct}%)</div>
    <div class="progress-bar${isDiscarded ? ' completed' : ''}"><div class="progress-fill" style="width:${pct}%"></div></div>
    <div class="stats">
      <span>中意向 <b>${p.medium || 0}</b></span>
      <span>低意向 <b>${p.low || 0}</b></span>
      <span>已扫帖子 <b>${p.feeds_scanned || 0}</b></span>
      <span>评论数 <b>${p.total_comments || 0}</b></span>
      ${p.round ? '<span>轮次 <b>' + p.round + '</b></span>' : ''}
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;gap:8px;flex-wrap:wrap">
      <div style="font-size:11px;color:#999">更新: ${p.update_time || '—'} · 任务 ${t.task_id || ''}</div>
      <button class="btn-upload-data" id="btnUploadData" onclick="onUploadDataClick()">📤 上传数据</button>
    </div>
    ${chromeNote}`;

  // 任务达成: 锁定 "启动 Chrome" 按钮 (让用户无法再次为该平台启动 Chrome)
  if (isDiscarded) _taskCompletedBannerOn();
  else _taskCompletedBannerOff();
}

// "任务已达成" 锁定: 把 "启动 Chrome" 按钮 + 单平台启动行都置灰
// 不再依赖 chromeRunning 状态 (因为 Chrome 已被收尾动作 kill)
function _taskCompletedBannerOn() {
  document.body.classList.add('task-completed-locked');
}
function _taskCompletedBannerOff() {
  document.body.classList.remove('task-completed-locked');
}

// "📤 上传数据" 按钮: 手动把本机实时数据同步到服务器
// 场景:
//   - 任务自然结束后, 用户想立刻在网页看最新数据
//   - 任务达成后, 收尾动作已自动同步一次, 用户可再同步一次作保险
//   - 网络抖动后, 重新同步丢失的 leads
async function onUploadDataClick() {
  const btn = $('btnUploadData');
  if (!btn) return;
  if (btn.disabled) return;
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '⏳ 上传中…';
  try {
    const r = await apiPost('/api/sync-intent-data', {});
    if (r.ok) {
      btn.textContent = '✅ ' + (r.message || '已上传');
      // 1.5s 后恢复, 让用户看到结果
      setTimeout(function() { btn.textContent = oldText; btn.disabled = false; }, 1500);
    } else {
      btn.textContent = '❌ ' + (r.error || '上传失败');
      setTimeout(function() { btn.textContent = oldText; btn.disabled = false; }, 3000);
    }
  } catch (e) {
    btn.textContent = '❌ 网络错误';
    setTimeout(function() { btn.textContent = oldText; btn.disabled = false; }, 3000);
  }
}
async function refreshTask() {
  try {
    const t = await apiGet('/api/task-info');
    renderTask(t);
  } catch (e) {
    $('taskBody').innerHTML = '<div class="empty-task">无法加载任务信息</div>';
  }
}
function applyPendingFromUrl() {
  const qs = new URLSearchParams(window.location.search);
  const cid = qs.get('campaign_id');
  if (!cid) return;
  const server = qs.get('server') || '';
  if (server && !$('server').value.trim()) $('server').value = server;
  apiPost('/api/pending-task', {
    campaign_id: cid,
    source_id: qs.get('source') || 'main',
    platform: qs.get('platform') || 'xiaohongshu',
    campaign_name: qs.get('campaign_name') || cid,
    vocab_id: qs.get('vocab_id') || '',
    vocab_name: qs.get('vocab_name') || '',
    keyword_count: qs.get('keyword_count') || '',
    high_target: qs.get('high_target') || '',
    server: server || $('server').value.trim(),
  }).catch(function() {});
}
applyPendingFromUrl();
async function refresh() {
  const d = await apiGet('/api/status');
  if (!$('server').value.trim()) $('server').value = d.server || '';
  if (!$('username').value.trim() && d.saved_username) $('username').value = d.saved_username;
  if (d.logged_in_user) $('status').textContent = '已连接 · ' + d.logged_in_user;
  else $('status').textContent = d.connected ? '已连接' : '未连接';
  $('status').style.color = d.connected ? '#2e7d32' : '#666';
  $('chromeStatus').textContent = d.chrome || '未检测';
  if (d.chrome_hint) $('chromeHint').textContent = d.chrome_hint;
  $('footer').textContent = (d.footer || '就绪') + ' · v' + (d.version || '');
  $('btnConnect').disabled = d.connected;
  $('btnDisconnect').disabled = !d.connected;
  // chromeRunning 判定: 不能只信 d.chrome_launched (那是 app 进程内的标志,
  //   如果 Chrome 是用户手动启动的, 或者 app 重启后状态丢了, 这里就会误判)
  // 必须看 chrome_per_platform 实际端口探测结果 (任一平台 running 即认为整体有 Chrome 在跑)
  const perPlat = d.chrome_per_platform || {};
  const anyChromeRunning = Object.values(perPlat).some(p => p && p.running);
  const chromeRunning = anyChromeRunning || (!!d.chrome_launched && d.chrome && /运行|启动/.test(d.chrome) && !/未找|未检|未启动|已停止|关闭失败/.test(d.chrome));
  // btnChrome / btnChromeClose 已被移除 (改用卡片自带动按钮). 这里 no-op 保留兼容.
  const _btnChrome = $('btnChrome');
  const _btnChromeClose = $('btnChromeClose');
  if (_btnChrome) _btnChrome.disabled = !!chromeRunning;
  if (_btnChrome) {
    if (chromeRunning) {
      _btnChrome.textContent = d.chrome_btn_label || 'Chrome 已在运行';
    } else {
      _refreshChromeBtnLabel();
    }
  }
  if (_btnChromeClose) _btnChromeClose.style.display = chromeRunning ? 'inline-block' : 'none';
  if (_btnChromeClose) _btnChromeClose.disabled = !chromeRunning;
  $('logs').textContent = (d.logs || []).join('\\n') || '(暂无日志)';
  $('logs').scrollTop = $('logs').scrollHeight;
  // 更新日志标题 meta (条数 + 最新时间)
  var _logs = d.logs || [];
  var _meta = $('logsMeta');
  if (_meta) {
    if (_logs.length === 0) {
      _meta.textContent = '空';
    } else {
      // 提取最后一条时间戳 "[HH:MM:SS]"
      var _last = _logs[_logs.length - 1] || '';
      var _m = _last.match(/^\[(\d{2}:\d{2}:\d{2})\]/);
      _meta.textContent = _logs.length + ' 条' + (_m ? ' · 最新 ' + _m[1] : '');
    }
  }
  // 渲染多 Chrome 状态
  renderChromeList(d.chrome_per_platform || {}, d.connected);
  // 渲染"启动 Chrome 前先选平台"单选器
  // 数据源: available_task_platforms (任务关联的平台, 不是 all_platforms 平台字典)
  renderPlatformPicker(d.available_task_platforms || []);
  if (d.connected) refreshTask();
  else { renderTask(null); $('taskDetailLink').style.display = 'none'; }
}

function renderChromeList(perPlatform, isConnected) {
  const keys = Object.keys(perPlatform || {});
  if (keys.length === 0) { $('chromeList').innerHTML = ''; return; }
  // 平台图标 (emoji) — 多平台时一眼分辨
  const icons = {
    xiaohongshu: '📕',
    douyin: '🎵',
    gongzhonghao: '📢',
    pengyouquan: '👥',
  };
  const connected = !!isConnected;
  const cards = keys.map(plat => {
    const info = perPlatform[plat] || {};
    const running = !!info.running;
    const portStr = info.port ? String(info.port) : '—';
    const pidStr = info.pid ? String(info.pid) : '—';
    const btnLabel = running ? '关闭浏览器' : '启动浏览器';
    const btnClass = running ? 'close' : 'start';
    const btnAction = running ? 'close' : 'start';
    const stateText = running ? '运行中' : '未启动';
    const pulseHtml = running ? '<span class="chrome-pulse"></span>' : '<span class="chrome-pulse idle"></span>';
    const icon = icons[plat] || '🌐';
    // 未登录时禁用所有按钮 + 提示行
    const disabledAttr = connected ? '' : 'disabled title="请先登录服务器"';
    const lockHint = connected ? '' : '<div class="chrome-locked-hint">请先连接服务器再操作浏览器</div>';
    return `
      <div class="chrome-card ${running ? 'running' : ''}">
        <div class="chrome-card-head">
          <div class="chrome-card-icon">${icon}</div>
          <div class="chrome-card-title">
            <div class="chrome-card-name">${info.label || plat}</div>
            <div class="chrome-card-status">${pulseHtml} ${stateText}</div>
          </div>
        </div>
        <div class="chrome-card-meta">
          <div class="chrome-meta-item">
            <div class="k">CDP 端口</div>
            <div class="v">${portStr}</div>
          </div>
          <div class="chrome-meta-item">
            <div class="k">PID</div>
            <div class="v">${pidStr}</div>
          </div>
        </div>
        <button class="chrome-card-action ${btnClass}" data-plat="${plat}" data-action="${btnAction}" ${disabledAttr} onclick="onRowChromeBtnClick('${plat}', '${btnAction}', this)">${btnLabel}</button>
        ${lockHint}
      </div>`;
  }).join('');
  $('chromeList').innerHTML = cards;
}

function renderPlatformPicker(availablePlats) {
  // availablePlats: 当前用户所有"本地运行时"任务关联的 platform (去重)
  const wrap = $('platformRadioList');
  const empty = $('platformEmptyHint');
  if (!wrap) return;
  if (!availablePlats || availablePlats.length === 0) {
    wrap.innerHTML = '';
    if (empty) empty.style.display = 'block';
    $('platformPicker').style.display = 'block';
    return;
  }
  if (empty) empty.style.display = 'none';
  const labels = {xiaohongshu:'小红书', douyin:'抖音', gongzhonghao:'公众号', pengyouquan:'朋友圈'};
  // 1 个平台 → 自动选中; 多个 → 都不选, 用户必点
  const autoSelect = availablePlats.length === 1 ? availablePlats[0] : '';
  wrap.innerHTML = availablePlats.map(plat => {
    const sel = (plat === autoSelect) ? 'selected' : '';
    const checked = (plat === autoSelect) ? 'checked' : '';
    const label = labels[plat] || plat;
    return `<label class="plat-radio ${sel}" data-plat="${plat}">
      <input type="radio" name="plat-radio" class="plat-radio-input" value="${plat}" ${checked}>
      <span>${label}</span>
    </label>`;
  }).join('');
  // 单选互斥: 点击切换 selected 样式
  wrap.querySelectorAll('.plat-radio').forEach(lab => {
    lab.addEventListener('click', function(e) {
      // 单选 input 自带互斥, 只需刷新 selected class
      setTimeout(function() {
        wrap.querySelectorAll('.plat-radio').forEach(l => l.classList.remove('selected'));
        const checked = wrap.querySelector('input[name="plat-radio"]:checked');
        if (checked) checked.closest('.plat-radio').classList.add('selected');
        // 同步更新启动按钮文案
        _refreshChromeBtnLabel();
      }, 0);
    });
  });
  $('platformPicker').style.display = 'block';
  _refreshChromeBtnLabel();
}

function _selectedPlatform() {
  const r = document.querySelector('input[name="plat-radio"]:checked');
  return r ? r.value : '';
}

function _refreshChromeBtnLabel() {
  const btn = $('btnChrome');
  if (!btn || btn.disabled) return;
  const plat = _selectedPlatform();
  if (!plat) {
    btn.textContent = '请先选择平台';
    btn.disabled = true;
    return;
  }
  btn.disabled = false;
  const labels = {xiaohongshu:'小红书', douyin:'抖音', gongzhonghao:'公众号', pengyouquan:'朋友圈'};
  btn.textContent = '启动 Chrome 并打开' + (labels[plat] || plat);
}
$('btnConnect').onclick = async () => {
  const server = $('server').value.trim();
  const username = $('username').value.trim();
  const password = $('password').value;
  if (!server) { alert('请填写服务器地址'); return; }
  if (!username || !password) { alert('请填写账号和密码'); return; }
  $('btnConnect').disabled = true;
  await apiPost('/api/connect', { server, username, password });
  refresh();
};
$('btnDisconnect').onclick = async () => {
  $('btnDisconnect').disabled = true;
  $('status').textContent = '断开中...';
  $('status').style.color = '#666';
  renderTask(null);
  $('taskDetailLink').style.display = 'none';
  await apiPost('/api/disconnect');
  refresh();
};
// btnChrome / btnChromeClose 在 HTML 中已移除 (改用卡片自带动按钮),
// 这里不再绑定 onclick, 留空占位避免 JS 引用报错
const _legacyBtnChrome = $('btnChrome');
if (_legacyBtnChrome) {
  _legacyBtnChrome.onclick = async () => {
    const plat = _selectedPlatform();
    if (!plat) { alert('请先选择要启动的平台'); return; }
    _legacyBtnChrome.disabled = true;
    try {
      const r = await apiPost('/api/chrome', { platform: plat });
      if (r.error) throw new Error(r.error);
      if (!r.ok && r.message) throw new Error(r.message);
    } catch (e) {
      alert('启动 Chrome 失败: ' + (e.message || e));
    }
    refresh();
    _legacyBtnChrome.disabled = false;
  };
}
const _legacyBtnChromeClose = $('btnChromeClose');
if (_legacyBtnChromeClose) {
  _legacyBtnChromeClose.onclick = async () => {
    if (!confirm('确定关闭 OpenClaw 专用 Chrome？')) return;
    _legacyBtnChromeClose.disabled = true;
    try {
      const plat = _selectedPlatform();
      const body = plat ? { platform: plat } : {};
      const r = await apiPost('/api/chrome/close', body);
      if (r.error) throw new Error(r.error);
      if (r.ok === false) throw new Error(r.message || '关闭失败');
    } catch (e) {
      alert('关闭 Chrome 失败: ' + (e.message || e));
    }
    refresh();
  };
}

// 平台列表行内的"启动/关闭"按钮 (操作单个平台 Chrome, 不依赖上面的统一按钮)
async function onRowChromeBtnClick(plat, action, btn) {
  if (!btn) return;
  if (btn.disabled) {
    // 未登录: 按钮 disabled 时被点, 弹窗提示
    alert('请先连接服务器 (在「服务器配置」里点连接) 再操作浏览器');
    return;
  }
  // 关闭时 confirm
  if (action === 'close') {
    if (!confirm(`确定关闭 [${plat}] Chrome？\n\n采集任务会继续在后台等待，重新打开后会自动连接。`)) return;
  }
  btn.disabled = true;
  const origText = btn.textContent;
  btn.textContent = action === 'close' ? '关闭中...' : '启动中...';
  try {
    const path = action === 'close' ? '/api/chrome/close' : '/api/chrome';
    const r = await apiPost(path, { platform: plat });
    if (r.error) throw new Error(r.error);
    if (r.ok === false && r.message) throw new Error(r.message);
  } catch (e) {
    alert((action === 'close' ? '关闭' : '启动') + ' Chrome 失败: ' + (e.message || e));
    btn.textContent = origText;
  }
  // 立即刷新一次状态, 然后等下次定时刷新
  setTimeout(() => { refresh(); }, 200);
  // 短时间内可能状态还没更新, 让按钮几秒后自动恢复可点
  setTimeout(() => { if (btn) btn.disabled = false; }, 3000);
}
setInterval(refresh, 2000);
refresh();

// 日志折叠切换
function toggleLogs() {
  var box = $('logsBox');
  var header = $('logsHeader');
  if (!box || !header) return;
  var isOpen = box.style.display !== 'none';
  if (isOpen) {
    box.style.display = 'none';
    header.classList.remove('open');
  } else {
    box.style.display = 'block';
    header.classList.add('open');
    // 展开时滚到底部
    var logsEl = $('logs');
    if (logsEl) logsEl.scrollTop = logsEl.scrollHeight;
  }
}
</script>
</body>
</html>
""".replace("__VERSION__", APP_VERSION).replace("__OS_LABEL__", OS_LABEL).replace("__DEFAULT_SERVER__", DEFAULT_SERVER)


class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, code: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        # 关键: API 响应必须带 CORS 头, 否则外站页面 fetch 拿不到响应体
        # (浏览器虽收到 200, 但 CORS 拒绝读取 → r.json() 抛错 → 误判 "未检测到本机 app")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # PNA (Private Network Access) — Chrome 94+ 会从公网 HTTP 页面访问 127.0.0.1
        # 时强制要求此头, 否则预检直接拒, 控制台刷屏报错
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _add_cors_headers(self) -> None:
        """统一给所有响应加 CORS 头, 防止前端 fetch 拿不到响应"""
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # PNA: 允许从公网 HTTP 页面访问本机 loopback
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", 0))
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _handle_connect(self, server: str, username: str = "", password: str = "") -> None:
        global _EXECUTOR
        server = (server or DEFAULT_SERVER).strip()
        username = (username or "").strip()
        password = password or ""
        if not username or not password:
            log("请先填写账号和密码")
            _STATE["footer"] = "缺少账号或密码"
            return
        cfg = load_config()
        cfg["server_url"] = server
        cfg["auth_username"] = username
        save_config(cfg)
        _STATE["server"] = server
        _STATE["footer"] = "连接中..."
        log(f"正在连接 {server}...")

        def _do():
            global _EXECUTOR
            ex = LocalExecutor(server, cfg.get("cdp_port", CDP_PORT), username=username, password=password)
            if ex.start():
                _EXECUTOR = ex
                _STATE["connected"] = True
                _STATE["footer"] = f"运行中 - {server}"
                info = fetch_current_task_info(server)
                if info.get("has_task") and info.get("run_state") == "running":
                    plat = platform_label(str(info.get("platform") or "xiaohongshu"))
                    log(f"已发现运行中任务: {info.get('task_name') or info.get('task_id')}")
                    log(f"请先点击「启动 Chrome 并打开{plat}」，登录后再开始采集")
                elif info.get("has_task"):
                    log(f"已发现采集任务: {info.get('campaign_name') or info.get('task_name') or '—'}")
                    log("请点击「启动 Chrome 并打开平台」后开始采集")
                else:
                    log("连接成功，请先在网页看板启动意向任务，再手动启动 Chrome")
                _schedule_task_info_refresh(server, force=True)
            else:
                _STATE["connected"] = False
                _STATE["footer"] = "连接失败"
                _EXECUTOR = None

        threading.Thread(target=_do, daemon=True).start()

    def _handle_disconnect(self) -> None:
        global _EXECUTOR, _TASK_INFO_REFRESHING
        server = ""
        with _LOCK:
            server = (_STATE.get("server") or load_config().get("server_url") or "").strip()
            if _EXECUTOR:
                _EXECUTOR.stop()
                _EXECUTOR = None
            _STATE["connected"] = False
            _STATE.pop("auth_token", None)
            _STATE.pop("logged_in_user", None)
            _STATE["chrome"] = "未启动"
            _STATE["chrome_launched"] = False
            _STATE["footer"] = "已断开"
            _TASK_INFO_CACHE["data"] = {"has_task": False, "message": "未连接服务器"}
            _TASK_INFO_CACHE["ts"] = time.time()
            _TASK_INFO_REFRESHING = False
        _notify_server_offline(server)
        _clear_local_heartbeat()
        os.environ.pop("OPENCLAW_AUTH_TOKEN", None)
        os.environ.pop("OPENCLAW_SERVER", None)
        log("已断开服务器连接，心跳已停止")

    def _handle_chrome(self, platform: str = "", platforms: list[str] | None = None) -> dict[str, Any]:
        """启动 Chrome.

        - 传 platform (旧接口): 启动单平台 Chrome
        - 传 platforms (新接口): 批量启动多平台 Chrome
        - 都不传: 启动当前任务对应的平台 Chrome (旧行为)
        """
        if platforms:
            results = start_all_chrome(platforms)
            all_ok = all(r["ok"] for r in results.values())
            return {"ok": all_ok, "results": results, "message": f"已启动 {sum(1 for r in results.values() if r['ok'])}/{len(results)} 个 Chrome"}
        plat = (platform or _current_task_platform()).strip() or "xiaohongshu"
        ok, msg = start_chrome_for_platform(plat)
        return {"ok": ok, "message": msg, "platform": plat}

    def _dispatch_action(self, path: str, qs: dict | None = None, payload: dict | None = None) -> dict:
        qs = qs or {}
        payload = payload or {}
        if path == "/api/connect":
            server = payload.get("server") or (qs.get("server") or [DEFAULT_SERVER])[0]
            username = payload.get("username") or (qs.get("username") or [""])[0]
            password = payload.get("password") or (qs.get("password") or [""])[0]
            self._handle_connect(server, username=username, password=password)
            return {"ok": True}
        if path == "/api/disconnect":
            self._handle_disconnect()
            return {"ok": True}
        if path == "/api/chrome":
            plat = payload.get("platform") or (qs.get("platform") or [""])[0]
            # 多平台批量: 接受 platforms 列表 (JSON 数组字符串)
            plats_raw = payload.get("platforms") or (qs.get("platforms") or [None])[0]
            plats: list[str] | None = None
            if plats_raw:
                try:
                    if isinstance(plats_raw, list):
                        plats = [str(p) for p in plats_raw]
                    else:
                        import json as _json
                        parsed = _json.loads(str(plats_raw))
                        if isinstance(parsed, list):
                            plats = [str(p) for p in parsed]
                except Exception:
                    plats = None
            return self._handle_chrome(str(plat or ""), platforms=plats)
        if path == "/api/chrome/close":
            plats_raw = payload.get("platforms") or (qs.get("platforms") or [None])[0]
            plats = None
            if plats_raw:
                try:
                    if isinstance(plats_raw, list):
                        plats = [str(p) for p in plats_raw]
                    else:
                        import json as _json
                        parsed = _json.loads(str(plats_raw))
                        if isinstance(parsed, list):
                            plats = [str(p) for p in parsed]
                except Exception:
                    plats = None
            if plats:
                results = close_all_chrome(plats)
                all_ok = all(r["ok"] for r in results.values())
                return {"ok": all_ok, "results": results, "message": f"已关闭 {sum(1 for r in results.values() if r['ok'])}/{len(results)} 个 Chrome"}
            # 旧接口: 关闭所有启用的 Chrome
            results = close_all_chrome()
            all_ok = all(r["ok"] for r in results.values())
            return {"ok": all_ok, "results": results, "message": f"已关闭 {sum(1 for r in results.values() if r['ok'])} 个 Chrome"}
        return {"error": "not found"}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        # PNA: Chrome 预检会带 Access-Control-Request-Private-Network: true,
        # 必须显式回 true 才能过预检
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)

        if path in ("/", "/index.html"):
            body = CONTROL_HTML.encode("utf-8")
            self.send_response(200)
            self._add_cors_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self._add_cors_headers()
            self.end_headers()
            return

        if path == "/api/status":
            cfg = load_config()
            _sync_chrome_state_from_ports()
            plat = _current_task_platform()
            label = platform_label(plat)
            with _LOCK:
                chrome_launched = bool(_STATE.get("chrome_launched"))
                chrome = _STATE.get("chrome", "未检测")
                payload = {
                    "connected": _STATE.get("connected", False),
                    "server": _STATE.get("server") or cfg.get("server_url", DEFAULT_SERVER),
                    "logged_in_user": _STATE.get("logged_in_user", "") if _STATE.get("connected") else "",
                    "saved_username": cfg.get("auth_username", ""),
                    "chrome": chrome,
                    "chrome_launched": chrome_launched,
                    "task_platform": plat,
                    "chrome_btn_label": (
                        "Chrome 已在运行"
                        if chrome_launched and chrome and "未" not in chrome and "停止" not in chrome
                        else f"启动 Chrome 并打开{label}"
                    ),
                    "chrome_hint": (
                        f"运行中可随时关闭 Chrome；重新打开后会自动连接采集任务"
                        if chrome_launched and chrome and "未" not in chrome and "停止" not in chrome and "关闭" not in chrome
                        else f"请手动启动 OpenClaw 专用 Chrome，并在其中登录{label}"
                    ),
                    "footer": _STATE.get("footer", "就绪"),
                    "logs": list(_LOGS),
                    "version": APP_VERSION,
                    "pending_campaign_id": cfg.get("pending_campaign_id", ""),
                    "pending_campaign_name": cfg.get("pending_campaign_name", ""),
                    # 多 Chrome 状态: 每个平台独立 Chrome
                    "chrome_per_platform": chrome_status_per_platform(),
                    "all_platforms": _all_platforms_for_ui(),
                    "enabled_platforms": _enabled_platforms_for_ui(),
                    # 当前用户所有"本地运行时"任务关联的 platform (去重)
                    # 启动 Chrome 前, 前端用这个列表渲染单选平台选择器
                    "available_task_platforms": _available_task_platforms(),
                }
            self._json(200, payload)
            return

        if path == "/api/task-info":
            cfg = load_config()
            server = _STATE.get("server") or cfg.get("server_url", DEFAULT_SERVER)
            if not _STATE.get("connected"):
                self._json(200, {"has_task": False, "message": "请先连接服务器"})
                return
            with _LOCK:
                cached = dict(_TASK_INFO_CACHE)
            _schedule_task_info_refresh(server)
            data = dict(cached.get("data") or {"has_task": False, "message": "加载中..."})
            self._json(200, _enrich_task_info_from_config(data))
            return

        if path in ("/api/connect", "/api/disconnect", "/api/chrome", "/api/chrome/close"):
            if path == "/api/chrome":
                plat = (qs.get("platform") or [""])[0]
                cfg = load_config()
                p = str(plat or _current_task_platform()).strip() or "xiaohongshu"
                ok, msg = start_chrome_for_platform(p)
                self._json(200, {"ok": ok, "message": msg, "platform": p})
                return
            result = self._dispatch_action(path, qs=qs)
            code = 200 if result.get("ok") else 404
            self._json(code, result)
            return

        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        payload = self._read_json()

        if path in ("/api/connect", "/api/disconnect", "/api/chrome", "/api/chrome/close"):
            result = self._dispatch_action(path, payload=payload)
            code = 200 if result.get("ok", True) and "error" not in result else 400
            if path == "/api/chrome" and not result.get("ok"):
                code = 400
            self._json(code, result)
            return

        if path == "/api/pending-task":
            cfg = save_pending_task(payload)
            self._json(200, {
                "ok": True,
                "pending_campaign_id": cfg.get("pending_campaign_id", ""),
                "pending_campaign_name": cfg.get("pending_campaign_name", ""),
            })
            return

        if path == "/api/sync-intent-data":
            # 把本机当前 task 的实时数据 (DB / JSON 快照) 上传到服务器
            # 等价于任务自然结束时 _run_one_remote 自动做的那次同步,
            # 但用户可以在 taskCard 上点"📤 上传数据"按钮手动触发
            result = self._do_sync_intent_data()
            self._json(200, result)
            return

        self._json(404, {"error": "not found"})


    def _do_sync_intent_data(self) -> dict:
        """
        同步本机当前 task 的本地实时数据到服务器.
        行为: 复用 local_engine._sync_intent_data_to_server(fetch, campaign_id, config).
        该函数已经实现完整: 从 DB + 本地 JSON 取最新快照, POST 到
        /api/centers/intent/campaign/sync-data.
        """
        try:
            from centers.tasks.local_engine import LocalTaskEngine
        except Exception as e:
            return {"ok": False, "error": f"导入失败: {e}"}

        # 从 _TASK_INFO_CACHE 拿到当前 task 的 campaign_id / source_id
        cached = _TASK_INFO_CACHE.get("data") or {}
        cfg = load_config()
        cid = (
            str(cfg.get("pending_campaign_id") or "").strip()
            or cached.get("campaign_id")
            or ""
        )
        sid = (
            str(cfg.get("pending_source_id") or "").strip()
            or cached.get("source_id")
            or "main"
        )
        if not cid:
            return {"ok": False, "error": "当前没有可同步的任务 (campaign_id 为空)"}

        # 取 server 地址 (从 _STATE 或 config), 同步到这个 server
        server = (
            (_STATE.get("server") or "").strip()
            or load_config().get("server_url")
            or DEFAULT_SERVER
        )

        # 构造与 _run_one_remote 内 _sync_intent_data_to_server 一致的 config
        config = {
            "intent_campaign_id": cid,
            "campaign_id": cid,
            "source_id": sid,
            "high_target": int(
                cfg.get("pending_high_target")
                or (cached.get("progress") or {}).get("high_target")
                or 100
            ),
        }

        # fetch 调用: POST/GET server, 把本机实时数据传过去
        def fetch(path: str, body: dict | None = None) -> dict:
            import urllib.request
            url = f"{server}{path}"
            data = json.dumps(body or {}).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            token = (_STATE.get("auth_token") or os.environ.get("OPENCLAW_AUTH_TOKEN") or "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(
                url,
                data=data,
                headers=headers,
                method="POST" if body is not None else "GET",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))

        try:
            engine = LocalTaskEngine(mode="remote")
            engine.server = server
            engine._sync_intent_data_to_server(fetch, cid, config)
        except Exception as e:
            return {"ok": False, "error": f"同步失败: {e}"}
        return {"ok": True, "message": f"已同步 {cid}/{sid} 到服务器", "campaign_id": cid, "source_id": sid}


def _wait_for_control_server(timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _probe_control_server():
            return True
        time.sleep(0.2)
    return False


def run_control_server() -> None:
    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

    server = ThreadingHTTPServer(("127.0.0.1", CONTROL_PORT), ControlHandler)
    log(f"控制面板: http://127.0.0.1:{CONTROL_PORT}")
    server.serve_forever()


def main() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_workspace_path()
    _ensure_control_port()
    cfg = load_config()
    _STATE["server"] = cfg.get("server_url", DEFAULT_SERVER)

    log(f"OpenClaw v{APP_VERSION} 已启动")
    log("步骤1: 在控制面板确认服务器地址，点击「连接」")
    log("步骤2: 连接服务器后，手动点击「启动 Chrome 并打开平台」并登录")
    log("步骤3: 在网页看板点击「下载本地控制器」或「启动意向」")

    # 启动即上报一次心跳 (不依赖用户点连接), 让服务器能识别"本机 OpenClaw vX.Y.Z 已启动"
    # 桌面客户端页面用这个心跳来检测本机是否安装/启动
    _send_startup_heartbeat()

    # 启动 launch-request 轮询线程: 浏览器可在桌面客户端页面"打开控制面板"时
    # 通过 /api/centers/local/launch-request 写一个请求, app 拿到后自动 webbrowser.open 8765
    _start_launch_request_loop()

    threading.Thread(target=run_control_server, daemon=True).start()
    if not _wait_for_control_server():
        log("控制面板启动超时，请稍后手动打开 http://127.0.0.1:8765")
    else:
        webbrowser.open(f"http://127.0.0.1:{CONTROL_PORT}")

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        if _EXECUTOR:
            _EXECUTOR.stop()


def _send_startup_heartbeat() -> None:
    """启动时主动向服务器上报一次本机 OpenClaw 版本/进程信息 (无需登录, 无需 token).

    这样桌面客户端页面一打开就能识别"本机 OpenClaw 已安装 + 是什么版本",
    不需要用户在控制面板点连接, 也不需要本机 8765 端口起来.
    """
    server = _STATE.get("server") or DEFAULT_SERVER
    if not server:
        return
    try:
        # 用环境变量或默认 chrome 端口 (启动时 _first_platform_config 可能不可用, 用 9222 默认)
        try:
            first_pcfg = _first_platform_config()
            cdp_port = first_pcfg.get("cdp_port", 9222) if first_pcfg else 9222
        except Exception:
            cdp_port = 9222
        api_request(server, "/api/centers/local/heartbeat", {
            "mode": "desktop",
            "pid": os.getpid(),
            "launcher_pid": os.getpid(),
            "node_id": node_id(),
            "host_label": host_label(),
            "version": APP_VERSION,
            "cdp_port": cdp_port,
            "chrome_pid": 0,
            "chrome_pids": {},
            "binding_valid": True,
            "tasks": [],
            "poll_stats": {"status": "started", "need_login": True},
        }, timeout=5)
        log(f"已上报本机版本 v{APP_VERSION} 到 {server}")
    except Exception as e:
        log(f"启动心跳上报失败 (非阻塞, 不影响使用): {e}")


def _consume_launch_request() -> None:
    """app 端轮询 (每 5s 一次):
       1. 上报 heartbeat (未登录也持续上报, 让桌面客户端页面识别本机已安装+版本)
       2. 检查 launch-request 队列, 拿到就自动 webbrowser.open 控制面板

    浏览器在桌面客户端页面点击"打开本地控制面板"时, 如果 8765 不通,
    会调 /api/centers/local/launch-request 写一个请求文件.
    app 拿到后, 自动 webbrowser.open 控制面板.
    """
    server = _STATE.get("server") or DEFAULT_SERVER
    if not server:
        log("[launch-poll] server 未设置, 跳过")
        return
    try:
        # 用 launch-consume 端点 (app 专用, GET, 消费语义) 拿请求
        # 这个端点要兼带 heartbeat 上报, 因为是 app 周期活跃的最稳的信号
        try:
            first_pcfg = _first_platform_config()
            cdp_port = first_pcfg.get("cdp_port", 9222) if first_pcfg else 9222
        except Exception:
            cdp_port = 9222
        data = api_request(server, "/api/centers/local/launch-consume", {
            "mode": "desktop",
            "pid": os.getpid(),
            "launcher_pid": os.getpid(),
            "node_id": node_id(),
            "host_label": host_label(),
            "version": APP_VERSION,
            "cdp_port": cdp_port,
            "chrome_pid": 0,
            "chrome_pids": {},
            "binding_valid": True,
            "tasks": [],
            "poll_stats": {"status": "started" if not _STATE.get("auth_token") else "running"},
        }, timeout=5)
        if isinstance(data, dict) and data.get("has_request"):
            req = data.get("request") or {}
            reason = req.get('reason', 'open_control_panel')
            log(f"[launch-poll] 收到启动请求: {reason}")
            # 打开 (或重新聚焦) 控制面板
            webbrowser.open(f"http://127.0.0.1:{CONTROL_PORT}")
            log(f"[launch-poll] 已触发 webbrowser.open(127.0.0.1:{CONTROL_PORT})")
    except urllib.error.HTTPError as e:
        # 404 = endpoint 不存在 (老 server), 静默
        if e.code != 404:
            log(f"[launch-poll] HTTP {e.code}: {e.reason}")
    except Exception as e:
        log(f"[launch-poll] 异常: {e}")


def _start_launch_request_loop() -> None:
    """独立后台线程, 每 5s 轮询 launch 请求."""
    def _loop():
        log("[launch-poll] 启动轮询线程 (5s 间隔)")
        tick = 0
        while True:
            tick += 1
            try:
                log(f"[launch-poll] tick #{tick} 开始")
                _consume_launch_request()
                log(f"[launch-poll] tick #{tick} 完成")
            except Exception as e:
                log(f"[launch-poll] 异常: {e}")
            time.sleep(5)
    t = threading.Thread(target=_loop, daemon=True, name="launch-poll")
    t.start()
    log(f"[launch-poll] 线程已启动, alive={t.is_alive()}")


if __name__ == "__main__":
    main()
