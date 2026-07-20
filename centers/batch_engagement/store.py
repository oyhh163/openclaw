"""批量任务持久化。"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta
from typing import Any

from centers.accounts.cron_schedule import compute_task_next_run, validate_cron
from centers.accounts.task_state import (
    ensure_task_hook_id,
    get_run_mode,
    is_cron_task,
    is_hook_task,
)
from centers.batch_engagement.types import BATCH_TYPE_LABELS

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
JOBS_FILE = os.path.join(WORKSPACE, "centers", "tasks", "batch_engagement_jobs.json")

_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}


def _ensure_dir() -> None:
    os.makedirs(os.path.dirname(JOBS_FILE), exist_ok=True)


def _generate_id(prefix: str = "batch") -> str:
    import secrets

    return f"{prefix}_{secrets.token_hex(4)}"


def _persist_locked() -> None:
    _ensure_dir()
    with open(JOBS_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "jobs": list(_jobs.values()),
            },
            f,
            ensure_ascii=False,
            indent=2,
        )


def load() -> None:
    global _jobs
    if not os.path.isfile(JOBS_FILE):
        _jobs = {}
        return
    try:
        with open(JOBS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        rows = data.get("jobs") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            _jobs = {}
            return
        _jobs = {j["job_id"]: j for j in rows if isinstance(j, dict) and j.get("job_id")}
    except Exception:
        _jobs = {}


def list_jobs(*, platform: str | None = None) -> list[dict[str, Any]]:
    with _lock:
        rows = list(_jobs.values())
    if platform:
        rows = [j for j in rows if j.get("platform") == platform]
    rows.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return rows


def get_job(job_id: str) -> dict[str, Any] | None:
    with _lock:
        row = _jobs.get(job_id)
        return dict(row) if row else None


def get_due_jobs() -> list[dict[str, Any]]:
    """返回到期的定时批量任务。"""
    now = datetime.now()
    due: list[dict[str, Any]] = []
    with _lock:
        rows = list(_jobs.values())
    for job in rows:
        if not is_cron_task(job):
            continue
        if not job.get("enabled"):
            continue
        if job.get("run_state") == "running":
            continue
        nxt = job.get("next_run")
        if not nxt:
            continue
        try:
            if now >= datetime.fromisoformat(nxt):
                due.append(dict(job))
        except Exception:
            pass
    return due


def find_job_by_hook_id(hook_id: str) -> dict[str, Any] | None:
    if not hook_id:
        return None
    with _lock:
        for job in _jobs.values():
            if str((job.get("config") or {}).get("hook_id") or "") == hook_id:
                return dict(job)
    return None


def get_job_hook_info(job_id: str) -> dict[str, Any] | None:
    job = get_job(job_id)
    if not job:
        return None
    if not is_hook_task(job):
        return {
            "run_mode": get_run_mode(job),
            "hook_id": None,
            "endpoint": "/api/centers/batch/hook",
        }
    hook_id = ensure_task_hook_id(job)
    with _lock:
        if job_id in _jobs:
            _jobs[job_id]["config"] = job["config"]
            _jobs[job_id]["run_mode"] = "hook"
            _persist_locked()
    return {
        "run_mode": "hook",
        "job_id": job_id,
        "hook_id": hook_id,
        "endpoint": "/api/centers/batch/hook",
        "example": {"hook_id": hook_id},
    }


def add_job(job_def: dict[str, Any]) -> str:
    from centers.batch_engagement.types import BATCH_ENGAGEMENT_TYPES

    job_id = _generate_id()
    now = datetime.now().isoformat(timespec="seconds")
    task_type = job_def.get("type", "like")
    if task_type not in BATCH_ENGAGEMENT_TYPES:
        raise ValueError(f"不支持的批量任务类型: {task_type}")

    account_ids = [str(x) for x in (job_def.get("account_ids") or []) if x]
    if not account_ids:
        raise ValueError("请至少选择一个执行账号")

    run_mode = get_run_mode(job_def)
    schedule = dict(job_def.get("schedule") or {})
    if is_cron_task({"run_mode": run_mode}):
        if not (schedule.get("cron") or "").strip():
            schedule["cron"] = "0 9 * * *"
        ok, err = validate_cron(schedule["cron"])
        if not ok:
            raise ValueError(err or "无效的 cron 表达式")
        schedule.setdefault("tz", "Asia/Shanghai")
    else:
        schedule.setdefault("every", 86400)

    job = {
        "job_id": job_id,
        "name": job_def.get("name") or BATCH_TYPE_LABELS.get(task_type, task_type),
        "platform": job_def.get("platform", "xiaohongshu"),
        "type": task_type,
        "run_mode": run_mode,
        "schedule": schedule,
        "account_ids": account_ids,
        "config": dict(job_def.get("config") or {}),
        "desc": job_def.get("desc", ""),
        "run_state": "idle",
        "enabled": bool(job_def.get("enabled", is_cron_task({"run_mode": run_mode}))),
        "next_run": None,
        "progress": {aid: {"state": "pending", "message": ""} for aid in account_ids},
        "summary": {"ok": 0, "failed": 0, "skipped": 0},
        "created_at": now,
        "updated_at": now,
        "last_run_at": None,
        "account_interval_seconds": int(job_def.get("account_interval_seconds") or 30),
    }
    if is_hook_task(job):
        ensure_task_hook_id(job)
        job["enabled"] = False
        job["next_run"] = None
    elif is_cron_task(job) and job.get("enabled"):
        job["next_run"] = compute_task_next_run(job)
        if job["next_run"] and "T" in job["next_run"]:
            job["next_run"] = job["next_run"][:19]
    with _lock:
        _jobs[job_id] = job
        _persist_locked()
    return job_id


def update_job(job_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        for k, v in patch.items():
            if k == "progress" and isinstance(v, dict):
                job.setdefault("progress", {}).update(v)
            elif k == "summary" and isinstance(v, dict):
                job.setdefault("summary", {}).update(v)
            else:
                job[k] = v
        job["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _persist_locked()
        return dict(job)


def remove_job(job_id: str) -> bool:
    with _lock:
        if job_id not in _jobs:
            return False
        del _jobs[job_id]
        _persist_locked()
        return True


load()
