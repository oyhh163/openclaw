"""Skill 统一前置：打开浏览器 → 登录账号 → 返回可操作的 Publisher 会话。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator, Optional

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SKILL_SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
XVFB_DISPLAY = os.environ.get("OPENCLAW_XVFB_DISPLAY", ":99")


def _ensure_paths() -> None:
    for p in [WORKSPACE, os.path.join(WORKSPACE, "xhs_ops"), SKILL_SCRIPTS]:
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def _stopped(stop_event: threading.Event | None) -> bool:
    return bool(stop_event and stop_event.is_set())


def resolve_cdp_port(account_key: str | None = None) -> int:
    return resolve_cdp_port_for_task(account_key)


def resolve_cdp_port_for_task(
    account_key: str | None = None,
    *,
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
) -> int:
    base_raw = os.environ.get("OPENCLAW_CDP_BASE_PORT") or os.environ.get("OPENCLAW_CDP_PORT")
    base = 9222
    if base_raw:
        try:
            base = int(base_raw)
        except ValueError:
            pass
    span = max(1, int(os.environ.get("OPENCLAW_CDP_PORT_SPAN", "50")))

    per_task = os.environ.get("OPENCLAW_CDP_PER_TASK", "1") != "0"
    if per_task and task_id:
        seed = f"{platform}|{account_id}|{task_id}"
    elif account_key and os.environ.get("OPENCLAW_CDP_PER_ACCOUNT", "1") != "0":
        seed = account_key
    else:
        return base

    offset = sum(ord(c) for c in seed) % span
    return base + offset


def _cdp_port_range() -> tuple[int, int]:
    base = resolve_cdp_port_for_task(None, task_id="")
    span = max(1, int(os.environ.get("OPENCLAW_CDP_PORT_SPAN", "50")))
    return base, span


def _chrome_launcher_for(platform: str = ""):
    """按平台加载对应的 Chrome Profile 启动器。"""
    if platform == "douyin":
        from skills.account_ops import douyin_chrome_launcher
        return douyin_chrome_launcher
    _ensure_paths()
    import chrome_launcher
    return chrome_launcher


def find_cdp_port_for_account(account_key: str, platform: str = "") -> int | None:
    """
    查找该账号 Profile 已在监听的 Chrome 端口（仅扫描 lsof 报告的存活端口，避免逐端口 socket 阻塞）。
    同一 user-data-dir 不能同时开两个 Chrome，任务需复用已有实例。
    """
    launcher = _chrome_launcher_for(platform)

    try:
        from skills.account_ops.browser_registry import _list_alive_cdp_ports

        ports = _list_alive_cdp_ports()
    except Exception:
        ports = []

    for port in ports:
        try:
            if launcher.port_matches_account(port, account_key):
                return port
        except Exception:
            continue
    return None


def _ensure_linux_display() -> None:
    if os.environ.get("DISPLAY"):
        return
    if sys.platform not in ("linux", "linux2"):
        return

    display = XVFB_DISPLAY
    os.environ["DISPLAY"] = display
    lock_path = f"/tmp/.X{display.lstrip(':')}-lock"
    if os.path.exists(lock_path):
        return

    xvfb = shutil.which("Xvfb")
    if not xvfb:
        return

    subprocess.Popen(
        [xvfb, display, "-screen", "0", "1280x720x24", "-ac"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.5)


def _effective_headless(headless: bool, *, need_gui: bool = False) -> bool:
    if headless:
        return True
    _ensure_linux_display()
    if os.environ.get("DISPLAY"):
        return False
    return bool(need_gui)


def create_xhs_publisher(account_key: str, port: int | None = None) -> Any:
    _ensure_paths()
    from cdp_publish import XiaohongshuPublisher

    use_port = port if port is not None else resolve_cdp_port(account_key)
    return XiaohongshuPublisher(port=use_port, account_name=account_key)


def reload_skill_modules() -> None:
    import importlib

    _ensure_paths()
    names = [
        "chrome_launcher",
        "cdp_publish",
        "skills.account_ops.browser_session",
        "skills.account_ops.browser_login",
        "skills.account_ops.login_qr",
        "skills.account_ops.browser_registry",
        "skills.account_ops.tab_manager",
        "skills.account_ops.dispatch",
    ]
    for name in names:
        mod = sys.modules.get(name)
        if mod is not None:
            importlib.reload(mod)


def resolve_account_key(ctx: dict) -> str:
    config = ctx.get("config") or {}
    if config.get("chrome_account"):
        return str(config["chrome_account"])
    nick = ctx.get("account_nickname") or ctx.get("account_id") or "default"
    key = re.sub(r"[^\w\-]", "_", str(nick).strip().lower())
    return (key[:48] or "default").strip("_") or "default"


def resolve_cdp_port_from_ctx(ctx: dict, account_key: str | None = None) -> int:
    cfg = ctx.get("config") or {}
    return resolve_cdp_port_for_task(
        account_key or resolve_account_key(ctx),
        platform=ctx.get("platform", ""),
        account_id=ctx.get("account_id", ""),
        task_id=ctx.get("task_id") or cfg.get("task_id", ""),
    )


def ensure_chrome_account(
    account_key: str,
    alias: str = "",
    headless: bool = False,
    *,
    need_gui: bool = False,
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
) -> int:
    _ensure_linux_display()
    _ensure_paths()
    from account_manager import account_exists, add_account
    launcher = _chrome_launcher_for(platform)
    ensure_chrome = launcher.ensure_chrome
    is_port_open = launcher.is_port_open

    task_port = resolve_cdp_port_for_task(
        account_key,
        platform=platform,
        account_id=account_id,
        task_id=task_id,
    )
    port = task_port
    effective = _effective_headless(headless, need_gui=need_gui)

    if not account_exists(account_key):
        add_account(account_key, alias or account_key)

    get_current_account = launcher.get_current_account
    port_matches_account = launcher.port_matches_account
    restart_chrome = launcher.restart_chrome

    existing = find_cdp_port_for_account(account_key, platform)
    if existing and is_port_open(existing) and port_matches_account(existing, account_key):
        if port != existing:
            print(
                f"[browser_session] 复用账号「{account_key}」已运行的 Chrome："
                f"端口 {existing}（本任务分配 {task_port}，同一 Profile 不可多开）",
                flush=True,
            )
            port = existing
            return port

    current = get_current_account()
    if is_port_open(port) and (
        (current and current != account_key) or not port_matches_account(port, account_key)
    ):
        restart_chrome(port=port, headless=effective, account=account_key)
    elif not is_port_open(port) and not ensure_chrome(
        port=port, headless=effective, account=account_key
    ):
        # Chrome 冷启动可能超过 chrome_launcher 默认 15s，再等一轮
        for _ in range(20):
            if is_port_open(port):
                break
            time.sleep(0.5)
        existing = find_cdp_port_for_account(account_key, platform)
        if existing and is_port_open(existing):
            print(
                f"[browser_session] 任务端口 {task_port} 启动失败，改用已运行端口 {existing}",
                flush=True,
            )
            port = existing
        else:
            display_hint = ""
            if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
                display_hint = " 请确认 Xvfb 已启动并设置 DISPLAY=:99。"
            raise RuntimeError(
                f"Chrome 未能在端口 {task_port} 启动。"
                f"请确认已安装 google-chrome；Linux 服务器需 Xvfb（DISPLAY=:99）。"
                f"{display_hint}"
                f"若同账号已有其它任务占用浏览器，请先停止该任务或复用扫码登录。"
            )

    if not is_port_open(port):
        raise RuntimeError(
            f"无法连接 Chrome CDP（127.0.0.1:{port}）。"
            f"任务分配端口 {task_port}，当前尝试 {port}。"
        )
    return port


def register_task_browser(ctx: dict, account_key: str, port: int, *, source: str = "task") -> None:
    from skills.account_ops.browser_registry import acquire
    from skills.account_ops.tab_manager import install_hooks, resolve_max_tabs, set_task_context

    platform = ctx.get("platform", "")
    account_id = ctx.get("account_id", "")
    task_id = ctx.get("task_id") or (ctx.get("config") or {}).get("task_id", "")
    set_task_context(
        platform=platform,
        account_id=account_id,
        task_id=task_id,
        port=port,
        max_tabs=resolve_max_tabs(platform),
    )
    if platform == "xiaohongshu":
        install_hooks()

    expected_port = resolve_cdp_port_from_ctx(ctx, account_key)
    lease = acquire(
        account_key,
        port,
        platform=ctx.get("platform", ""),
        account_id=ctx.get("account_id", ""),
        task_id=ctx.get("task_id") or (ctx.get("config") or {}).get("task_id", ""),
        source=source,
    )
    try:
        from centers.tasks.task_log import append

        cfg = ctx.get("config") or {}
        msg = f"已关联 Chrome 进程（账号 {account_key}，端口 {port}，PID {lease.pid or '未知'}）"
        extra: dict[str, Any] = {
            "account_key": account_key,
            "port": port,
            "pid": lease.pid,
            "source": source,
        }
        if port != expected_port:
            msg = (
                f"复用账号已运行的 Chrome（端口 {port}，本任务分配 {expected_port}；"
                f"同一 Profile 不可多开）"
            )
            extra["task_port"] = expected_port
            extra["reused_chrome"] = True
        append(
            ctx.get("platform", ""),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            "info",
            "browser",
            msg,
            extra,
        )
    except Exception:
        pass


def close_task_browser(ctx: dict, account_key: str, *, source: str | None = "task") -> None:
    from skills.account_ops.browser_registry import release
    from skills.account_ops.tab_manager import clear_task_context

    platform = ctx.get("platform", "")
    account_id = ctx.get("account_id", "")
    task_id = ctx.get("task_id") or (ctx.get("config") or {}).get("task_id", "")
    clear_task_context(platform, account_id, task_id)

    release(
        account_key,
        platform=ctx.get("platform"),
        account_id=ctx.get("account_id"),
        task_id=ctx.get("task_id") or (ctx.get("config") or {}).get("task_id"),
        source=source,
        close_browser=True,
        log_ctx=ctx,
    )


@dataclass
class BrowserSession:
    platform: str
    account_key: str
    account_nickname: str
    publisher: Any = None
    business: dict | None = None
    stop_event: threading.Event | None = None
    meta: dict | None = None

    def check_stop(self) -> bool:
        return _stopped(self.stop_event)


@contextmanager
def open_session(ctx: dict, business: dict) -> Iterator[BrowserSession]:
    """兼容入口：委托给 browser_login 前置 Skill。"""
    from skills.account_ops.browser_login import browser_login_session

    with browser_login_session(ctx, business) as session:
        yield session
