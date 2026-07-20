"""任务级浏览器 Tab 限制（默认最多 4 个）与实时计数。"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

DEFAULT_MAX_TABS = 4

_lock = threading.Lock()
_task_ctx = threading.local()
_stats: dict[str, dict[str, Any]] = {}
_hooks_installed = False


def _task_key(platform: str, account_id: str, task_id: str) -> str:
    return f"{platform}|{account_id}|{task_id}"


@dataclass
class TaskTabContext:
    platform: str = ""
    account_id: str = ""
    task_id: str = ""
    port: int = 9222
    max_tabs: int = DEFAULT_MAX_TABS


def resolve_max_tabs(platform: str | None = None) -> int:
    ctx = get_context()
    if ctx:
        return ctx.max_tabs
    plat = platform or (ctx.platform if ctx else "")
    if plat == "xiaohongshu":
        try:
            from centers.accounts.platforms.xiaohongshu import BROWSER

            return int(BROWSER.get("navigation_rules", {}).get("max_temp_tabs", DEFAULT_MAX_TABS))
        except Exception:
            pass
    return DEFAULT_MAX_TABS


def set_task_context(
    *,
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
    port: int = 9222,
    max_tabs: int | None = None,
) -> None:
    max_n = int(max_tabs if max_tabs is not None else resolve_max_tabs(platform))
    ctx = TaskTabContext(
        platform=platform,
        account_id=account_id,
        task_id=task_id,
        port=int(port),
        max_tabs=max_n,
    )
    _task_ctx.ctx = ctx
    key = _task_key(platform, account_id, task_id)
    with _lock:
        _stats[key] = {
            "count": count_page_tabs(ctx.port),
            "max": max_n,
            "port": ctx.port,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }


def clear_task_context(
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
) -> None:
    _task_ctx.ctx = None
    if platform and account_id and task_id:
        with _lock:
            _stats.pop(_task_key(platform, account_id, task_id), None)


def get_context() -> TaskTabContext | None:
    return getattr(_task_ctx, "ctx", None)


def resolve_port(port: int | None = None) -> int:
    if port is not None:
        return int(port)
    ctx = get_context()
    if ctx:
        return ctx.port
    return 9222


def list_page_tabs(port: int | None = None) -> list[dict[str, Any]]:
    p = resolve_port(port)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{p}/json", timeout=5) as resp:
            raw = json.loads(resp.read())
        return [
            t
            for t in raw
            if t.get("type") == "page" and "sw.js" not in t.get("url", "")
        ]
    except Exception:
        return []


def count_page_tabs(port: int | None = None) -> int:
    return len(list_page_tabs(port))


def close_tab(port: int | None, tab_id: str) -> bool:
    p = resolve_port(port)
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{p}/json/close/{tab_id}",
            method="PUT",
        )
        urllib.request.urlopen(req, timeout=5)
        _refresh_stats()
        return True
    except Exception:
        return False


def _pick_tab_to_close(tabs: list[dict[str, Any]]) -> str | None:
    for t in tabs:
        url = t.get("url", "")
        if url in ("about:blank", "") or url.startswith("chrome://"):
            return t.get("id")
    for t in tabs:
        if "xiaohongshu.com" not in t.get("url", ""):
            return t.get("id")
    return tabs[0].get("id") if tabs else None


def ensure_room(port: int | None, max_tabs: int) -> None:
    p = resolve_port(port)
    tabs = list_page_tabs(p)
    while len(tabs) >= max_tabs:
        tid = _pick_tab_to_close(tabs)
        if not tid:
            break
        close_tab(p, tid)
        tabs = [t for t in tabs if t.get("id") != tid]


def create_tab(
    port: int | None = None,
    url: str = "about:blank",
    max_tabs: int | None = None,
) -> tuple[str, dict[str, Any]]:
    ctx = get_context()
    p = resolve_port(port)
    limit = max_tabs
    if limit is None:
        limit = ctx.max_tabs if ctx else resolve_max_tabs(ctx.platform if ctx else None)
    ensure_room(p, int(limit))
    req_url = f"http://127.0.0.1:{p}/json/new"
    if url and url != "about:blank":
        req_url += f"?{urllib.parse.quote(url, safe='')}"
    req = urllib.request.Request(req_url, method="PUT")
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read())
    tab_id = data["id"]
    _refresh_stats(ctx)
    return tab_id, data


def _refresh_stats(ctx: TaskTabContext | None = None) -> int:
    ctx = ctx or get_context()
    if not ctx or not ctx.task_id:
        return count_page_tabs(ctx.port if ctx else None)
    count = count_page_tabs(ctx.port)
    key = _task_key(ctx.platform, ctx.account_id, ctx.task_id)
    with _lock:
        row = dict(_stats.get(key, {}))
        row.update(
            {
                "count": count,
                "max": ctx.max_tabs,
                "port": ctx.port,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        _stats[key] = row
    return count


def get_task_tab_info(platform: str, account_id: str, task_id: str) -> dict[str, Any]:
    key = _task_key(platform, account_id, task_id)
    with _lock:
        row = dict(_stats.get(key, {}))
    port = row.get("port")
    if not port:
        try:
            from skills.account_ops.browser_registry import status as browser_status

            for lease in browser_status().get("leases", []):
                if (
                    lease.get("platform") == platform
                    and lease.get("account_id") == account_id
                    and lease.get("task_id") == task_id
                ):
                    port = int(lease.get("port") or 9222)
                    break
        except Exception:
            port = None
    max_t = int(row.get("max") or resolve_max_tabs(platform))
    count = 0
    if port:
        try:
            count = count_page_tabs(int(port))
            row["count"] = count
            row["max"] = max_t
            row["port"] = port
            row["updated_at"] = datetime.now().isoformat(timespec="seconds")
            with _lock:
                _stats[key] = row
        except Exception:
            count = int(row.get("count") or 0)
    else:
        count = int(row.get("count") or 0)
    return {"count": count, "max": max_t, "port": port}


def install_hooks() -> None:
    global _hooks_installed
    if _hooks_installed:
        return
    _patch_cdp_publish()
    _patch_xhs_operator()
    _hooks_installed = True


def _patch_cdp_publish() -> None:
    try:
        from cdp_publish import XiaohongshuPublisher
    except ImportError:
        return
    if getattr(XiaohongshuPublisher._find_or_create_tab, "_tab_manager_patched", False):
        return

    orig = XiaohongshuPublisher._find_or_create_tab

    def _find_or_create_tab(
        self,
        target_url_prefix: str = "",
        reuse_existing_tab: bool = False,
    ) -> str:
        ctx = get_context()
        max_tabs = ctx.max_tabs if ctx else resolve_max_tabs()
        tabs = list_page_tabs(self.port)
        if not reuse_existing_tab and len(tabs) >= max_tabs:
            reuse_existing_tab = True
        ws_url = orig(self, target_url_prefix, reuse_existing_tab=reuse_existing_tab)
        _refresh_stats(ctx)
        return ws_url

    _find_or_create_tab._tab_manager_patched = True
    XiaohongshuPublisher._find_or_create_tab = _find_or_create_tab


def _patch_xhs_operator() -> None:
    try:
        import xhs_operator
    except ImportError:
        return
    if getattr(xhs_operator, "_tab_manager_patched", False):
        return

    def cdp_port() -> int:
        return resolve_port()

    def get_tab_list() -> list[dict[str, Any]]:
        return list_page_tabs(cdp_port())

    def create_temp_tab() -> tuple[str, dict[str, Any]]:
        return create_tab(cdp_port())

    def close_tab_by_id(tab_id: str) -> bool:
        ok = close_tab(cdp_port(), tab_id)
        _refresh_stats(get_context())
        return ok

    xhs_operator.cdp_port = cdp_port
    xhs_operator.get_tab_list = get_tab_list
    xhs_operator.create_temp_tab = create_temp_tab
    xhs_operator.close_tab_by_id = close_tab_by_id
    xhs_operator._tab_manager_patched = True
