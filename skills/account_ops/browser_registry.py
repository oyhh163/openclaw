"""任务 ↔ Chrome 进程 1:1：几个运行中任务几个 Chrome，多余进程自动关闭。"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
STATE_FILE = os.path.join(WORKSPACE, "centers", "tasks", "browser_registry.json")

_lock = threading.Lock()
# task_key -> lease dict；每个运行中任务最多一条租约
_leases: dict[str, dict[str, Any]] = {}


@dataclass
class BrowserLease:
    account_key: str
    port: int
    platform: str = ""
    account_id: str = ""
    task_id: str = ""
    source: str = "task"
    pid: int | None = None
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def task_lease_key(platform: str, account_id: str, task_id: str) -> str:
    return f"{platform}|{account_id}|{task_id}"


def _ensure_state_dir() -> None:
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)


def _cdp_port_range() -> tuple[int, int]:
    from skills.account_ops.browser_session import resolve_cdp_port

    base = resolve_cdp_port(None)
    span = max(1, int(os.environ.get("OPENCLAW_CDP_PORT_SPAN", "50")))
    return base, span


def _pid_on_port(port: int) -> int | None:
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


def _is_port_alive(port: int) -> bool:
    """快速判断端口是否有 Chrome 监听（lsof，避免逐个 HTTP 探测卡住）。"""
    return _pid_on_port(port) is not None


def _persist_locked() -> None:
    _ensure_state_dir()
    flat = list(_leases.values())
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {"updated_at": datetime.now().isoformat(timespec="seconds"), "leases": flat},
                f,
                ensure_ascii=False,
                indent=2,
            )
    except Exception:
        pass


def _close_chrome(port: int, label: str, *, wait: bool = True) -> bool:
    skill_scripts = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
    if skill_scripts not in __import__("sys").path:
        __import__("sys").path.insert(0, skill_scripts)
    try:
        from chrome_launcher import is_port_open, kill_chrome

        if not is_port_open(port):
            return False
        kill_chrome(port=port)
        deadline = time.time() + (6 if wait else 1.5)
        while time.time() < deadline:
            if not is_port_open(port):
                print(f"[browser_registry] Chrome closed {label} port={port}", flush=True)
                return True
            time.sleep(0.2)
    except Exception as e:
        print(f"[browser_registry] kill chrome failed {label} port={port}: {e}", flush=True)
    if os.name == "posix":
        try:
            from chrome_launcher import is_port_open

            subprocess.run(["fuser", "-k", f"{port}/tcp"], capture_output=True, timeout=3)
            return not is_port_open(port)
        except Exception:
            pass
    return False


def _list_alive_cdp_ports() -> list[int]:
    """一次 lsof 扫描端口范围，避免逐个端口探测超时。"""
    import re

    base, span = _cdp_port_range()
    end = base + span - 1
    alive: list[int] = []

    def _add(port: int) -> None:
        if base <= port < base + span and port not in alive:
            alive.append(port)

    try:
        if os.name == "posix":
            r = subprocess.run(
                ["lsof", f"-iTCP:{base}-{end}", "-sTCP:LISTEN", "-P", "-n"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    for m in re.finditer(r":(\d+)\s+\(LISTEN\)", line):
                        _add(int(m.group(1)))
    except Exception:
        pass

    if not alive:
        try:
            ps = subprocess.check_output(["ps", "aux"], text=True, errors="replace", timeout=4)
            for m in re.finditer(r"--remote-debugging-port=(\d+)", ps):
                _add(int(m.group(1)))
        except Exception:
            pass

    # Skip per-port fallback scan (50 ports * 3s lsof = 150s timeout causes API hangs)
    # lsof or ps should be sufficient to find alive Chrome processes
    return sorted(alive)


def _persistent_platform_ports() -> set[int]:
    """平台配置中的固定 CDP 端口由守护进程长期复用，任务不得关闭。"""
    try:
        from centers.tasks.platform_config import get_enabled_platforms
        return {
            int(config.get("cdp_port") or 0)
            for config in get_enabled_platforms().values()
            if config.get("enabled") and int(config.get("cdp_port") or 0) > 0
        }
    except Exception:
        return set()


def _runner_instance():
    try:
        from centers.tasks import runner as runner_mod

        return runner_mod._RUNNER
    except Exception:
        return None


def has_qr_scan_lease() -> bool:
    """账号中心扫码登录进行中时，禁止全局空闲清理误关 Chrome。"""
    with _lock:
        return any(item.get("source") == "qr_scan" for item in _leases.values())


def shutdown_all_browsers_on_global_idle(*, reason: str = "global_idle") -> dict[str, Any]:
    """
    全平台无任何运行中任务且空闲超过阈值时：关闭 CDP 端口范围内全部 Chrome，并清空租约。
    任务再次启动时会经 open_session → browser-login 重新打开浏览器并登录；业务进度文件不受影响。
    """
    closed_ports: list[int] = []
    persistent = _persistent_platform_ports()
    for port in _list_alive_cdp_ports():
        if port in persistent:
            continue
        if _close_chrome(port, reason, wait=False):
            closed_ports.append(port)

    with _lock:
        _leases.clear()
        _persist_locked()

    result = {
        "reason": reason,
        "closed_ports": closed_ports,
        "closed_count": len(closed_ports),
        "leases_cleared": True,
    }
    if closed_ports:
        print(
            f"[browser_registry] global idle cleanup: closed Chrome on ports {closed_ports}",
            flush=True,
        )
    return result


def _running_task_keys() -> set[str]:
    keys: set[str] = set()
    inst = _runner_instance()
    if not inst:
        return keys
    try:
        with inst._lock:
            for platform, account_id, task_id in inst._running:
                keys.add(task_lease_key(platform, account_id, task_id))
    except Exception:
        pass
    return keys


def _allowed_ports_from_running_tasks() -> set[int]:
    ports: set[int] = set()
    inst = _runner_instance()
    if not inst:
        return ports
    try:
        from skills.account_ops.browser_session import (
            find_cdp_port_for_account,
            resolve_account_key,
            resolve_cdp_port_for_task,
        )

        with inst._lock:
            running = list(inst._running.keys())
        for platform, account_id, task_id in running:
            acc = inst.ac.get_account(platform, account_id) or {}
            ctx = {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "account_nickname": acc.get("nickname") or account_id,
            }
            account_key = resolve_account_key(ctx)
            ports.add(
                resolve_cdp_port_for_task(
                    account_key,
                    platform=platform,
                    account_id=account_id,
                    task_id=task_id,
                )
            )
            live = find_cdp_port_for_account(account_key, platform)
            if live:
                ports.add(live)
    except Exception as e:
        print(f"[browser_registry] allowed ports resolve error: {e}", flush=True)
    return ports


def reconcile_browsers(*, log_orphans: bool = True) -> dict[str, Any]:
    """
    对齐「运行中任务数」与「Chrome 进程数」：
    - 每个运行中任务允许一个 CDP 端口
    - 扫描端口范围内多出来的 Chrome 一律关闭
    - 清理非运行中任务残留的租约记录
    """
    running_keys = _running_task_keys()
    allowed = _allowed_ports_from_running_tasks()
    allowed.update(_persistent_platform_ports())
    stale: list[tuple[str, int]] = []

    with _lock:
        for key, lease in list(_leases.items()):
            port = int(lease.get("port") or 0)
            if key in running_keys or lease.get("source") == "qr_scan":
                if port:
                    allowed.add(port)
            else:
                if port:
                    stale.append((key, port))
                _leases.pop(key, None)
        if stale:
            _persist_locked()

    # 保护：运行中任务账号已占用的 Chrome 端口绝不关闭
    protected: set[int] = set(allowed)
    try:
        from skills.account_ops.browser_session import find_cdp_port_for_account, resolve_account_key

        inst = _runner_instance()
        if inst:
            with inst._lock:
                running = list(inst._running.keys())
            for platform, account_id, task_id in running:
                acc = inst.ac.get_account(platform, account_id) or {}
                ctx = {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "account_nickname": acc.get("nickname") or account_id,
                }
                live = find_cdp_port_for_account(resolve_account_key(ctx), platform)
                if live:
                    protected.add(live)
    except Exception:
        pass

    for key, port in stale:
        if port in protected:
            continue
        _close_chrome(port, f"stale-lease:{key}", wait=False)

    alive_ports = _list_alive_cdp_ports()
    alive_before = len(alive_ports)
    closed_ports: list[int] = []
    for port in alive_ports:
        if port not in protected:
            if _close_chrome(port, "orphan", wait=False):
                closed_ports.append(port)

    result = {
        "running_tasks": len(running_keys),
        "allowed_ports": sorted(allowed),
        "allowed_count": len(allowed),
        "alive_before": alive_before,
        "alive_after": alive_before - len(closed_ports),
        "closed_orphan_ports": closed_ports,
        "closed_orphan_count": len(closed_ports),
        "leases": len(_leases),
    }
    if log_orphans and closed_ports:
        print(
            f"[browser_registry] reconcile: tasks={len(running_keys)} "
            f"closed orphan Chrome on ports {closed_ports}",
            flush=True,
        )
    return result


def acquire(
    account_key: str,
    port: int,
    *,
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
    source: str = "task",
) -> BrowserLease:
    """任务开始时登记；同一任务仅保留一个 Chrome 租约。"""
    if not task_id:
        task_id = "default"
    key = task_lease_key(platform, account_id, task_id)
    lease = BrowserLease(
        account_key=account_key,
        port=port,
        platform=platform,
        account_id=account_id,
        task_id=task_id,
        source=source,
        pid=_pid_on_port(port),
    )
    if _lock.acquire(timeout=10):
        try:
            old = _leases.get(key)
            if old and int(old.get("port") or 0) != port:
                _close_chrome(int(old["port"]), f"replaced:{key}")
            row = asdict(lease)
            row["task_key"] = key
            _leases[key] = row
            _persist_locked()
        finally:
            _lock.release()
    else:
        print(f"[browser_registry] acquire lock timeout for {key}, skipping registry update", flush=True)

    # 任务进行中不再 reconcile，避免关闭刚启动/正在登录的 Chrome
    return lease



def release(
    account_key: str,
    *,
    platform: str | None = None,
    account_id: str | None = None,
    task_id: str | None = None,
    source: str | None = None,
    close_browser: bool = True,
    log_ctx: dict | None = None,
) -> bool:
    """释放任务租约并关闭对应 Chrome。"""
    closed = False
    port = None
    keys_to_remove: list[str] = []

    with _lock:
        if task_id and platform is not None and account_id is not None:
            keys_to_remove.append(task_lease_key(platform, account_id, task_id))
        else:
            for key, item in _leases.items():
                if account_key and item.get("account_key") != account_key:
                    continue
                if platform is not None and item.get("platform") != platform:
                    continue
                if account_id is not None and item.get("account_id") != account_id:
                    continue
                if task_id is not None and item.get("task_id") != task_id:
                    continue
                if source is not None and item.get("source") != source:
                    continue
                keys_to_remove.append(key)

        for key in keys_to_remove:
            item = _leases.pop(key, None)
            if item and port is None:
                port = int(item.get("port") or 0)
        if keys_to_remove:
            _persist_locked()

    if close_browser and port:
        # 同账号多任务可能复用同一 CDP 端口，仅当无其他租约占用时才关闭
        with _lock:
            port_still_leased = any(
                int(item.get("port") or 0) == port for item in _leases.values()
            )
        if not port_still_leased and port not in _persistent_platform_ports():
            closed = _close_chrome(port, account_key)
            if log_ctx:
                _log_browser_closed(log_ctx, account_key, port, closed)

    reconcile_browsers(log_orphans=True)
    return closed


def dispose_for_task(
    platform: str,
    account_id: str,
    task_id: str,
    account_key: str,
    *,
    expected_port: int | None = None,
    protected_ports: set[int] | None = None,
    log_ctx: dict | None = None,
) -> dict[str, Any]:
    """
    删除/卸载任务时释放租约并关闭 Chrome。
    protected_ports：同账号其他仍在运行的任务占用的端口，避免误关。
    expected_port：该任务分配的 CDP 端口（租约未登记时仍尝试清理）。
    """
    protected = {int(p) for p in (protected_ports or set()) if p}

    closed_ports: list[int] = []

    release(
        account_key,
        platform=platform,
        account_id=account_id,
        task_id=task_id,
        close_browser=True,
        log_ctx=log_ctx,
    )

    # release 已处理租约端口；再清理任务独占端口（无租约记录但进程仍在）
    candidates: list[int] = []
    if expected_port:
        candidates.append(int(expected_port))
    for port in candidates:
        if port in protected or port in _persistent_platform_ports():
            continue
        with _lock:
            if any(int(item.get("port") or 0) == port for item in _leases.values()):
                continue
        if _is_port_alive(port):
            if _close_chrome(port, f"dispose-task:{task_id}", wait=True):
                closed_ports.append(port)
                if log_ctx:
                    _log_browser_closed(log_ctx, account_key, port, True)

    reconcile_browsers(log_orphans=True)
    return {
        "closed_ports": closed_ports,
        "expected_port": expected_port,
        "protected_ports": sorted(protected),
    }


def release_for_task(
    platform: str,
    account_id: str,
    task_id: str,
    account_key: str,
    *,
    log_ctx: dict | None = None,
) -> bool:
    return release(
        account_key,
        platform=platform,
        account_id=account_id,
        task_id=task_id,
        source=None,
        close_browser=True,
        log_ctx=log_ctx,
    )


def release_qr_scan(account_key: str, task_id: str, *, log_ctx: dict | None = None) -> bool:
    """兼容旧调用：按 task_id 释放（不再单独区分 qr_scan 进程）。"""
    with _lock:
        for key, item in list(_leases.items()):
            if item.get("task_id") == task_id and item.get("account_key") == account_key:
                return release(
                    account_key,
                    platform=item.get("platform"),
                    account_id=item.get("account_id"),
                    task_id=task_id,
                    close_browser=True,
                    log_ctx=log_ctx,
                )
    return False


def status() -> dict[str, Any]:
    if not _lock.acquire(timeout=5):
        return {"count": 0, "leases": [], "running_tasks": 0,
                "alive_chrome_in_range": 0, "policy": "one_chrome_per_running_task",
                "_locked": True}
    try:
        items = []
        for key, item in _leases.items():
            row = dict(item)
            row["task_key"] = key
            port = int(row.get("port") or 0)
            items.append(row)
        inst = _runner_instance()
        running_count = len(inst._running) if inst else 0
    finally:
        _lock.release()
    # Resolve PIDs outside lock (lsof may be slow)
    for row in items:
        port = int(row.get("port") or 0)
        if port:
            row["pid"] = _pid_on_port(port)
    # Skip full port scan in status() - too slow (50 ports * 3s lsof each)
    # Use cached/snapshot data instead
    try:
        alive = len(_list_alive_cdp_ports())
    except Exception:
        alive = 0
    return {
        "count": len(items),
        "leases": items,
        "running_tasks": running_count,
        "alive_chrome_in_range": alive,
        "policy": "one_chrome_per_running_task",
    }


def _log_browser_closed(ctx: dict, account_key: str, port: int, closed: bool) -> None:
    try:
        from centers.tasks.task_log import append

        cfg = ctx.get("config") or {}
        append(
            ctx.get("platform", ""),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            "info" if closed else "warn",
            "browser",
            f"任务结束，已关闭 Chrome（账号 {account_key}，端口 {port}）" if closed else (
                f"任务结束，Chrome 端口 {port} 可能仍占用"
            ),
            {"account_key": account_key, "port": port, "closed": closed},
        )
    except Exception:
        pass
