"""批量任务执行器：按账号顺序打开浏览器 → 登录 → 执行业务 Skill。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any

from centers.batch_engagement import store
from centers.batch_engagement.types import BATCH_ENGAGEMENT_TYPES
from centers.accounts.cron_schedule import compute_task_next_run
from centers.accounts.task_state import get_run_mode, is_cron_task, is_hook_task


class BatchEngagementRunner:
    def __init__(self, account_center):
        self.ac = account_center
        self._running: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running_jobs": [
                    {"job_id": jid, "started_at": rec.get("started_at")}
                    for jid, rec in self._running.items()
                ],
                "count": len(self._running),
            }

    def stop_job(self, job_id: str) -> bool:
        with self._lock:
            rec = self._running.get(job_id)
            if not rec:
                return False
            rec["stop_event"].set()
            return True

    def get_due_scheduled_jobs(self) -> list[dict[str, Any]]:
        store.load()
        return store.get_due_jobs()

    def trigger_job_hook(
        self,
        *,
        job_id: str | None = None,
        hook_id: str | None = None,
        payload: dict | None = None,
    ) -> tuple[bool, str | None]:
        del payload
        store.load()
        job = None
        if hook_id and not job_id:
            job = store.find_job_by_hook_id(hook_id)
            job_id = job.get("job_id") if job else None
        elif job_id:
            job = store.get_job(job_id)
        if not job or not job_id:
            return False, "任务不存在"
        if not is_hook_task(job):
            return False, "该批量任务为定时模式，请使用 batch/run"
        expected = str((job.get("config") or {}).get("hook_id") or "")
        if hook_id and expected and hook_id != expected:
            return False, "hook_id 不匹配"
        return self.start_job(job_id, from_hook=True)

    def start_job(
        self,
        job_id: str,
        *,
        from_hook: bool = False,
        from_schedule: bool = False,
    ) -> tuple[bool, str | None]:
        job = store.get_job(job_id)
        if not job:
            return False, "任务不存在"
        if from_hook and not is_hook_task(job):
            return False, "该批量任务不是钩子模式"
        if from_schedule and not is_cron_task(job):
            return False, "非 Cron 定时批量任务"
        if job.get("type") not in BATCH_ENGAGEMENT_TYPES:
            return False, f"不支持的任务类型: {job.get('type')}"

        with self._lock:
            if job_id in self._running:
                t = self._running[job_id].get("thread")
                if t and t.is_alive():
                    return False, "任务已在执行中"
                self._running.pop(job_id, None)

        store.update_job(
            job_id,
            {
                "run_state": "running",
                "enabled": True,
                "last_run_at": datetime.now().isoformat(timespec="seconds"),
                "progress": {aid: {"state": "pending", "message": ""} for aid in job["account_ids"]},
                "summary": {"ok": 0, "failed": 0, "skipped": 0},
            },
        )

        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._run_job,
            args=(job_id, stop_event),
            daemon=True,
            name=f"batch-{job_id}",
        )
        with self._lock:
            self._running[job_id] = {
                "thread": thread,
                "stop_event": stop_event,
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }
        thread.start()
        return True, None

    def _log(
        self,
        job: dict,
        account_id: str,
        level: str,
        phase: str,
        message: str,
        extra: dict | None = None,
    ) -> None:
        try:
            from centers.tasks import task_log

            task_log.append(
                job.get("platform", ""),
                account_id,
                job.get("job_id", ""),
                level,
                phase,
                f"[批量任务] {message}",
                extra=extra,
            )
        except Exception:
            pass

    def _run_job(self, job_id: str, stop_event: threading.Event) -> None:
        from skills.account_ops.dispatch import run_account_task

        self.ac.reload_from_disk()
        job = store.get_job(job_id) or {}
        platform = job.get("platform", "xiaohongshu")
        task_type = job.get("type", "like")
        interval = max(5, int(job.get("account_interval_seconds") or 30))
        base_config = dict(job.get("config") or {})
        base_config.setdefault("batch_job", True)
        base_config.setdefault("task_id", job_id)
        if task_type == "comment":
            base_config.setdefault("project_id", "comment-ops")
            base_config.setdefault("sub_task_id", "comment_ops")
            base_config.setdefault("project_name", "小红书评论获客")

        summary = {"ok": 0, "failed": 0, "skipped": 0}

        self._log(job, "_batch", "info", "start", f"批量任务开始，共 {len(job.get('account_ids', []))} 个账号")

        for account_id in job.get("account_ids") or []:
            if stop_event.is_set():
                store.update_job(job_id, {"progress": {account_id: {"state": "skipped", "message": "已停止"}}})
                summary["skipped"] += 1
                continue

            acc = self.ac.get_account(platform, account_id)
            if not acc:
                store.update_job(
                    job_id,
                    {
                        "progress": {account_id: {"state": "failed", "message": "账号不存在"}},
                        "summary": {"failed": summary["failed"] + 1},
                    },
                )
                summary["failed"] += 1
                continue
            if acc.get("status") != "active":
                store.update_job(
                    job_id,
                    {
                        "progress": {account_id: {"state": "skipped", "message": "账号已停用"}},
                        "summary": {"skipped": summary["skipped"] + 1},
                    },
                )
                summary["skipped"] += 1
                continue

            store.update_job(
                job_id,
                {"progress": {account_id: {"state": "running", "message": "正在执行…"}}},
            )
            self._log(job, account_id, "info", "start", f"账号 {acc.get('nickname') or account_id} 开始")

            ctx = {
                "platform": platform,
                "account_id": account_id,
                "task_id": job_id,
                "task_type": task_type,
                "account_nickname": acc.get("nickname") or account_id,
                "config": {**base_config, "execution_count": base_config.get("execution_count", 1)},
                "stop_event": stop_event,
            }

            try:
                result = run_account_task(ctx)
                success = bool(result.get("success"))
                msg = result.get("message") or result.get("error") or ("成功" if success else "失败")
                state = "ok" if success else "failed"
                if success:
                    summary["ok"] += 1
                    self.ac.record_operation(
                        platform,
                        task_type,
                        account_id=account_id,
                        details={"task_id": job_id, "status": "ok", "batch": True, "message": msg},
                    )
                else:
                    summary["failed"] += 1
                store.update_job(
                    job_id,
                    {
                        "progress": {account_id: {"state": state, "message": str(msg)[:300]}},
                        "summary": dict(summary),
                    },
                )
                self._log(
                    job,
                    account_id,
                    "info" if success else "error",
                    "done" if success else "failed",
                    str(msg)[:500],
                )
            except Exception as exc:
                summary["failed"] += 1
                store.update_job(
                    job_id,
                    {
                        "progress": {account_id: {"state": "failed", "message": str(exc)[:300]}},
                        "summary": dict(summary),
                    },
                )
                self._log(job, account_id, "error", "failed", str(exc))

            if stop_event.is_set():
                break
            if account_id != (job.get("account_ids") or [])[-1]:
                stop_event.wait(interval)

        job = store.get_job(job_id) or {}
        final_state = "done" if not stop_event.is_set() else "paused"
        patch: dict[str, Any] = {"run_state": final_state, "summary": dict(summary)}
        if is_cron_task(job) and job.get("enabled") and not stop_event.is_set():
            patch["run_state"] = "scheduled"
            nxt = compute_task_next_run(job)
            if nxt:
                patch["next_run"] = nxt[:19] if "T" in nxt else nxt
        else:
            patch["enabled"] = False
        store.update_job(job_id, patch)
        self._log(
            job,
            "_batch",
            "info",
            "done",
            f"批量结束：成功 {summary['ok']}，失败 {summary['failed']}，跳过 {summary['skipped']}",
        )

        with self._lock:
            self._running.pop(job_id, None)


_RUNNER: BatchEngagementRunner | None = None


def get_batch_runner(account_center=None):
    global _RUNNER
    from centers.accounts.center import get_account_center

    ac = account_center or get_account_center()
    if _RUNNER is None:
        _RUNNER = BatchEngagementRunner(ac)
    return _RUNNER
