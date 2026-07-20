"""远程采集任务 · 执行节点租约（多电脑隔离）

运行期间三重绑定：client_ip + launcher_pid/chrome_pid + 服务端心跳。
任一失效（任务结束、进程退出、心跳超时）即解除租约。
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
LEASE_FILE = os.path.join(WORKSPACE, "centers", "tasks", "executor_leases.json")
LEASE_TTL_SEC = 45.0

_lock = threading.Lock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def task_key(platform: str, account_id: str, task_id: str) -> str:
    return f"{platform}|{account_id}|{task_id}"


def binding_fingerprint(
    *,
    client_ip: str = "",
    launcher_pid: int = 0,
    chrome_pid: int = 0,
) -> str:
    return f"{client_ip}|{int(launcher_pid or 0)}|{int(chrome_pid or 0)}"


def _load() -> dict[str, Any]:
    try:
        with open(LEASE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"leases": {}}


def _save(data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(LEASE_FILE), exist_ok=True)
    data["updated_at"] = _now()
    with open(LEASE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _parse_ts(s: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(str(s).split(".")[0], fmt)
        except Exception:
            continue
    return None


def _is_stale(lease: dict[str, Any]) -> bool:
    hb = _parse_ts(str(lease.get("heartbeat_at") or lease.get("claimed_at") or ""))
    if not hb:
        return True
    return (datetime.now() - hb).total_seconds() > LEASE_TTL_SEC


def validate_binding(
    lease: dict[str, Any],
    *,
    client_ip: str,
    launcher_pid: int,
    chrome_pid: int,
    allow_chrome_restart: bool = True,
) -> tuple[bool, str]:
    """校验运行期三重绑定：IP + launcher 进程 + Chrome 进程。"""
    bound_ip = str(lease.get("bind_ip") or lease.get("client_ip") or "").strip()
    bound_launcher = int(lease.get("bind_launcher_pid") or lease.get("launcher_pid") or 0)
    bound_chrome = int(lease.get("bind_chrome_pid") or lease.get("chrome_pid") or 0)

    ip = str(client_ip or "").strip()
    lp = int(launcher_pid or 0)
    cp = int(chrome_pid or 0)

    if bound_ip and ip and bound_ip != ip:
        return False, f"IP 变更 ({bound_ip} → {ip})"
    if bound_launcher and lp and bound_launcher != lp:
        return False, f"控制器进程变更 ({bound_launcher} → {lp})"
    if bound_chrome and cp and bound_chrome != cp:
        if allow_chrome_restart and bound_launcher and lp and bound_launcher == lp:
            return True, "chrome_restarted"
        return False, f"浏览器进程变更 ({bound_chrome} → {cp})"
    if bound_chrome and not cp:
        return False, "浏览器进程已退出"
    return True, "ok"


def _apply_binding_fields(
    lease: dict[str, Any],
    *,
    client_ip: str,
    launcher_pid: int,
    chrome_pid: int,
    refresh_bind: bool = False,
) -> None:
    lease["client_ip"] = client_ip
    lease["launcher_pid"] = int(launcher_pid or 0)
    lease["chrome_pid"] = int(chrome_pid or 0)
    lease["binding"] = binding_fingerprint(
        client_ip=client_ip,
        launcher_pid=launcher_pid,
        chrome_pid=chrome_pid,
    )
    if refresh_bind or not lease.get("bind_ip"):
        lease["bind_ip"] = client_ip
        lease["bind_launcher_pid"] = int(launcher_pid or 0)
        lease["bind_chrome_pid"] = int(chrome_pid or 0)


def prune_expired() -> int:
    with _lock:
        data = _load()
        leases = data.get("leases") or {}
        if not isinstance(leases, dict):
            leases = {}
        removed = 0
        for k in list(leases.keys()):
            if _is_stale(leases.get(k) or {}):
                leases.pop(k, None)
                removed += 1
        data["leases"] = leases
        if removed:
            _save(data)
        return removed


def list_leases(*, active_only: bool = True) -> list[dict[str, Any]]:
    prune_expired()
    with _lock:
        leases = (_load().get("leases") or {})
    out = []
    for key, lease in leases.items():
        if not isinstance(lease, dict):
            continue
        if active_only and _is_stale(lease):
            continue
        row = dict(lease)
        row["task_key"] = key
        out.append(row)
    return out


def get_lease(platform: str, account_id: str, task_id: str) -> dict[str, Any] | None:
    prune_expired()
    key = task_key(platform, account_id, task_id)
    with _lock:
        lease = (_load().get("leases") or {}).get(key)
    if not lease or _is_stale(lease):
        return None
    return dict(lease)


def claim_task(
    *,
    platform: str,
    account_id: str,
    task_id: str,
    node_id: str,
    client_ip: str = "",
    host_label: str = "",
    campaign_id: str = "",
    launcher_pid: int = 0,
    chrome_pid: int = 0,
    cdp_port: int = 0,
) -> dict[str, Any]:
    """认领任务；已被其它 node 占用则拒绝。"""
    if not node_id or not task_id or not platform:
        return {"success": False, "error": "缺少 node_id / platform / task_id"}

    prune_expired()
    key = task_key(platform, account_id, task_id)
    now = _now()

    with _lock:
        data = _load()
        leases = data.setdefault("leases", {})
        if not isinstance(leases, dict):
            leases = {}
            data["leases"] = leases

        existing = leases.get(key)
        if existing and not _is_stale(existing):
            holder = str(existing.get("node_id") or "")
            if holder and holder != node_id:
                return {
                    "success": False,
                    "claimed": False,
                    "error": "任务已被其他电脑占用",
                    "holder": {
                        "node_id": holder,
                        "client_ip": existing.get("bind_ip") or existing.get("client_ip") or "",
                        "host_label": existing.get("host_label") or "",
                        "task_id": task_id,
                        "launcher_pid": existing.get("bind_launcher_pid") or existing.get("launcher_pid") or 0,
                        "chrome_pid": existing.get("bind_chrome_pid") or existing.get("chrome_pid") or 0,
                        "binding": existing.get("binding") or "",
                        "heartbeat_at": existing.get("heartbeat_at") or "",
                    },
                }
            ok, reason = validate_binding(
                existing,
                client_ip=client_ip,
                launcher_pid=launcher_pid,
                chrome_pid=chrome_pid,
            )
            if not ok:
                return {
                    "success": False,
                    "claimed": False,
                    "error": f"占用绑定冲突: {reason}",
                    "holder": {
                        "node_id": holder,
                        "client_ip": existing.get("bind_ip") or existing.get("client_ip") or "",
                        "binding": existing.get("binding") or "",
                    },
                }

        lease = {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "campaign_id": campaign_id,
            "node_id": node_id,
            "host_label": host_label,
            "cdp_port": int(cdp_port or 0),
            "claimed_at": existing.get("claimed_at") if existing and existing.get("node_id") == node_id else now,
            "heartbeat_at": now,
            "client_ip": client_ip,
            "launcher_pid": int(launcher_pid or 0),
            "chrome_pid": int(chrome_pid or 0),
        }
        _apply_binding_fields(
            lease,
            client_ip=client_ip,
            launcher_pid=launcher_pid,
            chrome_pid=chrome_pid,
            refresh_bind=not existing or str(existing.get("node_id") or "") != node_id,
        )
        leases[key] = lease
        _save(data)

    return {"success": True, "claimed": True, "task_key": key, "lease": lease, "binding": lease.get("binding")}


def renew_node(
    *,
    node_id: str,
    client_ip: str = "",
    host_label: str = "",
    launcher_pid: int = 0,
    chrome_pid: int = 0,
    cdp_port: int = 0,
    tasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """心跳续租：仅当 IP + 进程绑定仍有效时续租，否则释放。"""
    if not node_id:
        return {"success": False, "error": "缺少 node_id"}

    prune_expired()
    now = _now()
    updated = 0
    released = 0
    release_reasons: list[str] = []

    with _lock:
        data = _load()
        leases = data.setdefault("leases", {})
        if not isinstance(leases, dict):
            leases = {}
            data["leases"] = leases

        task_keys = set()
        for t in tasks or []:
            if not isinstance(t, dict):
                continue
            p = str(t.get("platform") or "").strip()
            a = str(t.get("account_id") or "").strip()
            tid = str(t.get("task_id") or "").strip()
            if p and tid:
                task_keys.add(task_key(p, a, tid))

        for key, lease in list(leases.items()):
            if not isinstance(lease, dict):
                continue
            if str(lease.get("node_id") or "") != node_id:
                continue

            ok, reason = validate_binding(
                lease,
                client_ip=client_ip,
                launcher_pid=launcher_pid,
                chrome_pid=chrome_pid,
            )
            if not ok:
                leases.pop(key, None)
                released += 1
                release_reasons.append(f"{key}: {reason}")
                continue

            lease["heartbeat_at"] = now
            if host_label:
                lease["host_label"] = host_label
            if cdp_port:
                lease["cdp_port"] = int(cdp_port)
            _apply_binding_fields(
                lease,
                client_ip=client_ip,
                launcher_pid=launcher_pid,
                chrome_pid=chrome_pid,
                refresh_bind=False,
            )
            if reason == "chrome_restarted":
                lease["bind_chrome_pid"] = int(chrome_pid or 0)
                lease["binding"] = binding_fingerprint(
                    client_ip=client_ip,
                    launcher_pid=launcher_pid,
                    chrome_pid=chrome_pid,
                )
            for t in tasks or []:
                if task_key(
                    str(t.get("platform") or ""),
                    str(t.get("account_id") or ""),
                    str(t.get("task_id") or ""),
                ) == key:
                    if t.get("campaign_id"):
                        lease["campaign_id"] = t["campaign_id"]
            leases[key] = lease
            updated += 1

        _save(data)

    return {
        "success": True,
        "renewed": updated,
        "released": released,
        "release_reasons": release_reasons,
        "node_id": node_id,
        "binding": binding_fingerprint(
            client_ip=client_ip,
            launcher_pid=launcher_pid,
            chrome_pid=chrome_pid,
        ),
    }


def release_task(
    *,
    node_id: str,
    platform: str = "",
    account_id: str = "",
    task_id: str = "",
    release_all: bool = False,
) -> dict[str, Any]:
    if not node_id:
        return {"success": False, "error": "缺少 node_id"}

    removed = 0
    with _lock:
        data = _load()
        leases = data.get("leases") or {}
        if not isinstance(leases, dict):
            return {"success": True, "removed": 0}

        for key in list(leases.keys()):
            lease = leases.get(key) or {}
            if str(lease.get("node_id") or "") != node_id:
                continue
            if release_all:
                leases.pop(key, None)
                removed += 1
                continue
            if task_id and key == task_key(platform, account_id, task_id):
                leases.pop(key, None)
                removed += 1
                break

        data["leases"] = leases
        if removed:
            _save(data)

    return {"success": True, "removed": removed}


def can_run_task(
    platform: str,
    account_id: str,
    task_id: str,
    node_id: str,
) -> tuple[bool, str, dict | None]:
    """本节点是否允许执行该任务。"""
    if not node_id:
        return False, "未注册执行节点 node_id", None
    lease = get_lease(platform, account_id, task_id)
    if not lease:
        return True, "", None
    holder = str(lease.get("node_id") or "")
    if holder == node_id:
        return True, "", lease
    ip = lease.get("client_ip") or "未知IP"
    label = lease.get("host_label") or holder[:8]
    return False, f"任务已由其他电脑执行 ({label} · {ip})", lease
