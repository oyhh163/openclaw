"""确认任务关联的 Chrome 进程（端口/PID），并在该浏览器内检测登录状态。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SKILL_SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")

_LOGIN_EVAL_JS = r"""
(() => {
  const url = window.location.href || '';
  const hasA1 = document.cookie.indexOf('a1=') >= 0;
  const onLogin = /\/login/i.test(url) || /signin/i.test(url);
  const onXhs = /xiaohongshu\.com/i.test(url);
  if (onLogin) return { logged_in: false, reason: 'on_login_page', url };
  if (hasA1 && !onLogin) return { logged_in: true, reason: 'cookie_ok', url };
  if (hasA1 && onXhs) return { logged_in: true, reason: 'cookie_xhs', url };
  return { logged_in: false, reason: 'no_session', url };
})()
"""


def _ensure_paths() -> None:
    for p in [WORKSPACE, SKILL_SCRIPTS]:
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def pid_on_port(port: int) -> int | None:
    try:
        if os.name == "posix":
            r = subprocess.run(
                ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if r.returncode == 0 and r.stdout.strip():
                return int(r.stdout.strip().split()[0])
    except Exception:
        pass
    return None


def list_cdp_pages(port: int) -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as resp:
            raw = json.loads(resp.read())
        return [
            t
            for t in raw
            if t.get("type") == "page"
            and t.get("webSocketDebuggerUrl")
            and "sw.js" not in t.get("url", "")
        ]
    except Exception:
        return []


def is_port_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3):
            return True
    except Exception:
        return False


def resolve_task_browser(ctx: dict, account_key: str) -> dict[str, Any]:
    """解析本任务应使用的 CDP 端口，并对照 browser_registry 租约。"""
    from skills.account_ops.browser_session import (
        find_cdp_port_for_account,
        resolve_cdp_port_from_ctx,
    )

    cfg = ctx.get("config") or {}
    expected_port = resolve_cdp_port_from_ctx(ctx, account_key)
    lease_port = None
    lease_pid = None
    lease_source = None
    try:
        from skills.account_ops.browser_registry import status as browser_status

        platform = ctx.get("platform", "")
        account_id = ctx.get("account_id", "")
        task_id = ctx.get("task_id") or (ctx.get("config") or {}).get("task_id", "")
        for lease in browser_status().get("leases", []):
            if lease.get("account_key") != account_key:
                continue
            if platform and lease.get("platform") != platform:
                continue
            if account_id and lease.get("account_id") != account_id:
                continue
            if task_id and lease.get("task_id") not in (task_id, ""):
                continue
            lease_port = int(lease.get("port") or 0) or None
            lease_pid = lease.get("pid")
            lease_source = lease.get("source")
            break
    except Exception:
        pass

    port = lease_port or expected_port
    if not is_port_alive(port):
        live = find_cdp_port_for_account(account_key, ctx.get("platform", ""))
        if live:
            port = live
    pid = pid_on_port(port) or lease_pid
    alive = is_port_alive(port)
    pages = list_cdp_pages(port) if alive else []
    return {
        "account_key": account_key,
        "expected_port": expected_port,
        "port": port,
        "pid": pid,
        "alive": alive,
        "lease_port": lease_port,
        "lease_pid": lease_pid,
        "lease_source": lease_source,
        "tab_count": len(pages),
        "tabs": [{"id": t.get("id", ""), "url": (t.get("url") or "")[:120]} for t in pages],
    }


def scan_tabs_for_login(port: int) -> dict[str, Any]:
    """在指定端口的 Chrome 内逐个标签页检测是否已登录。"""
    _ensure_paths()
    from websockets.sync import client as ws_client

    from cdp_publish import XiaohongshuPublisher

    pages = list_cdp_pages(port)
    checked: list[dict[str, Any]] = []
    if not pages:
        return {
            "logged_in": False,
            "port": port,
            "pid": pid_on_port(port),
            "reason": "no_tabs",
            "checked_tabs": checked,
        }

    for tab in pages:
        tab_id = tab.get("id", "")
        ws_url = tab.get("webSocketDebuggerUrl", "")
        url = tab.get("url", "")
        row: dict[str, Any] = {"tab_id": tab_id, "url": url[:120]}
        if not ws_url:
            row["error"] = "no_websocket"
            checked.append(row)
            continue
        pub = None
        try:
            pub = XiaohongshuPublisher(port=port)
            pub.ws = ws_client.connect(ws_url, open_timeout=8)
            pub._msg_id = 0
            pub._send("Runtime.enable")
            info = pub._evaluate(_LOGIN_EVAL_JS)
            if isinstance(info, dict) and info.get("logged_in"):
                return {
                    "logged_in": True,
                    "port": port,
                    "pid": pid_on_port(port),
                    "tab_id": tab_id,
                    "url": info.get("url") or url,
                    "reason": info.get("reason", "tab_scan"),
                    "checked_tabs": checked + [row],
                }
            row["eval"] = info
        except Exception as e:
            row["error"] = str(e)[:200]
        finally:
            if pub:
                try:
                    pub.disconnect()
                except Exception:
                    pass
        checked.append(row)

    return {
        "logged_in": False,
        "port": port,
        "pid": pid_on_port(port),
        "reason": "all_tabs_not_logged_in",
        "checked_tabs": checked,
    }


def ensure_publisher_port(pub: Any, port: int) -> None:
    if getattr(pub, "port", None) != port:
        pub.port = port


_CDP_ERROR_NEEDLES = (
    "keepalive ping timeout",
    "1011",
    "no close frame",
    "no data found for resource",
    "connection closed",
    "connection reset",
    "websocket",
    "invalid session",
    "target closed",
    "session closed",
    "broken pipe",
)


def is_cdp_connection_error(exc: BaseException) -> bool:
    """CDP WebSocket 断线、标签失效等可重连错误。"""
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        msg = str(current).lower()
        if any(needle in msg for needle in _CDP_ERROR_NEEDLES):
            return True
        current = current.__cause__ or current.__context__
    return False


def reconnect_xhs_session_publisher(session: Any, ctx: dict) -> bool:
    """
    被动回复长轮询：断开旧 WebSocket，扫描登录标签并重新 attach。
    成功时更新 session.meta['cdp_port']。
    """
    if getattr(session, "platform", "") != "xiaohongshu":
        return False
    pub = getattr(session, "publisher", None)
    if not pub:
        return False

    from skills.account_ops.browser_session import ensure_chrome_account, find_cdp_port_for_account

    account_key = getattr(session, "account_key", "") or ""
    meta = getattr(session, "meta", None) or {}
    port = int(meta.get("cdp_port") or 0)
    if not port or not is_port_alive(port):
        live = find_cdp_port_for_account(account_key) if account_key else None
        if live and is_port_alive(live):
            port = live
        else:
            cfg = ctx.get("config") or {}
            try:
                port = ensure_chrome_account(
                    account_key,
                    alias=getattr(session, "account_nickname", None) or account_key,
                    headless=bool(cfg.get("headless", False)),
                    need_gui=(cfg.get("runtime", "server") == "server"),
                    platform=ctx.get("platform", ""),
                    account_id=ctx.get("account_id", ""),
                    task_id=ctx.get("task_id") or cfg.get("task_id", ""),
                )
            except Exception:
                return False

    try:
        pub.disconnect()
    except Exception:
        pass

    ensure_publisher_port(pub, port)
    ok = False
    scan = scan_tabs_for_login(port)
    if scan.get("logged_in") and scan.get("tab_id"):
        ok = reconnect_publisher_to_tab(pub, port, str(scan["tab_id"]))
    if not ok:
        try:
            pub.connect(reuse_existing_tab=True)
            ok = bool(pub.check_home_login(wait_seconds=1.0) or pub.check_login())
        except Exception:
            ok = False

    if ok:
        session.meta = {**meta, "cdp_port": port}
    return ok


def reconnect_publisher_to_tab(pub: Any, port: int, tab_id: str) -> bool:
    """将 Publisher 重连到指定标签页（登录成功后继续任务）。"""
    _ensure_paths()
    from websockets.sync import client as ws_client

    pages = list_cdp_pages(port)
    target = next((t for t in pages if t.get("id") == tab_id), None)
    if not target:
        return False
    ws_url = target.get("webSocketDebuggerUrl")
    if not ws_url:
        return False
    try:
        if getattr(pub, "ws", None):
            pub.disconnect()
    except Exception:
        pass
    pub.port = port
    pub.ws = ws_client.connect(ws_url, open_timeout=8)
    pub._msg_id = 0
    pub._send("Runtime.enable")
    pub._send("Page.enable")
    return True


def format_browser_hint(probe: dict[str, Any]) -> str:
    port = probe.get("port")
    pid = probe.get("pid") or "未知"
    tabs = probe.get("tab_count", 0)
    src = probe.get("lease_source") or "task"
    return f"Chrome 端口 {port}，PID {pid}，{tabs} 个标签页（来源 {src}）"
