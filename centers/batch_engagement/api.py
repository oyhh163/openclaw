"""批量任务 HTTP API 处理。"""

from __future__ import annotations

from typing import Any

from centers.batch_engagement import store
from centers.batch_engagement.runner import get_batch_runner
from centers.batch_engagement.types import BATCH_ENGAGEMENT_TYPES, BATCH_TYPE_LABELS
from centers.accounts.cron_schedule import compute_task_next_run
from centers.accounts.task_state import get_run_mode, is_cron_task


def handle_batch_api(sub_path: str, payload: dict, account_center) -> dict[str, Any]:
    runner = get_batch_runner(account_center)
    store.load()

    if sub_path == "types":
        return {
            "types": list(BATCH_ENGAGEMENT_TYPES),
            "labels": BATCH_TYPE_LABELS,
        }

    if sub_path == "list":
        platform = payload.get("platform") or ""
        jobs = store.list_jobs(platform=platform or None)
        return {"jobs": jobs, "runner": runner.status()}

    if sub_path == "add":
        job_id = store.add_job(payload)
        hook = store.get_job_hook_info(job_id)
        return {"success": True, "job_id": job_id, "hook": hook}

    if sub_path == "hook/info":
        job_id = payload.get("job_id", "")
        info = store.get_job_hook_info(job_id) if job_id else None
        if not info:
            return {"success": False, "error": "任务不存在"}
        return {"success": True, **info}

    if sub_path == "hook":
        hook_id = payload.get("hook_id", "")
        job_id = payload.get("job_id", "")
        started, reason = runner.trigger_job_hook(job_id=job_id or None, hook_id=hook_id or None, payload=payload.get("payload") if isinstance(payload.get("payload"), dict) else payload)
        return {"success": started, "started": started, "reason": reason, "job": store.get_job(job_id) if job_id else None}

    if sub_path == "enable":
        job_id = payload.get("job_id", "")
        enabled = bool(payload.get("enabled", True))
        job = store.get_job(job_id)
        if not job:
            return {"success": False, "error": "任务不存在"}
        patch: dict[str, Any] = {"enabled": enabled}
        if enabled and is_cron_task(job):
            nxt = compute_task_next_run(job)
            if nxt:
                patch["next_run"] = nxt[:19] if "T" in nxt else nxt
            patch["run_state"] = "scheduled"
        elif not enabled:
            patch["next_run"] = None
        store.update_job(job_id, patch)
        return {"success": True, "job": store.get_job(job_id)}

    if sub_path == "remove":
        job_id = payload.get("job_id", "")
        stopped = runner.stop_job(job_id) if job_id else False
        removed = store.remove_job(job_id) if job_id else False
        return {"success": removed, "stopped": stopped}

    if sub_path == "run":
        job_id = payload.get("job_id", "")
        started, reason = runner.start_job(job_id)
        return {"success": started, "reason": reason, "job": store.get_job(job_id)}

    if sub_path == "stop":
        job_id = payload.get("job_id", "")
        ok = runner.stop_job(job_id)
        if ok:
            store.update_job(job_id, {"run_state": "paused", "enabled": False})
        return {"success": ok, "job": store.get_job(job_id)}

    if sub_path == "get":
        job_id = payload.get("job_id", "")
        job = store.get_job(job_id)
        if not job:
            return {"success": False, "error": "任务不存在"}
        return {"success": True, "job": job, "runner": runner.status()}

    if sub_path == "status":
        return {"runner": runner.status(), "jobs": store.list_jobs()}

    return {"success": False, "error": f"未知批量操作: {sub_path}"}
