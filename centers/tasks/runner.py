"""
账号任务执行器
==============
轮询到期任务，调用 account_ops Skill，支持启动/停止。
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from typing import Any

from centers.tasks.center import TaskCenter
from centers.tasks import task_log
from centers.accounts.task_state import (
    active_hours_label,
    get_active_hours,
    is_hook_task,
    is_passive_poll_task,
    is_reply_task,
    is_within_active_hours,
    TASK_RUN_STATE_LABELS,
    get_task_hook_id,
)


def task_runtime(task: dict) -> str:
    return (task.get("config") or {}).get("runtime", "server")


def current_node() -> str:
    return os.environ.get("OPENCLAW_NODE", "server")


def runtime_matches(task: dict) -> bool:
    return task_runtime(task) == current_node()


DEFAULT_PASSIVE_POLL_INTERVAL = 60

# 全平台无运行任务且超过该秒数后，关闭所有 Chrome（默认 5 分钟）
IDLE_BROWSER_CLEANUP_SEC = float(os.environ.get("OPENCLAW_IDLE_BROWSER_CLEANUP_SEC", "300"))


def passive_poll_interval(task: dict) -> int:
    """被动回复任务轮询间隔（秒），默认 60，范围 15–3600。"""
    config = task.get("config") or {}
    schedule = task.get("schedule") or {}
    raw = config.get("poll_interval_seconds") or schedule.get("every") or DEFAULT_PASSIVE_POLL_INTERVAL
    try:
        val = int(raw)
    except (TypeError, ValueError):
        val = DEFAULT_PASSIVE_POLL_INTERVAL
    return max(15, min(val, 3600))


class AccountTaskRunner:
    def __init__(self, account_center):
        self.ac = account_center
        self.tc = TaskCenter(account_center=account_center)
        self._running: dict[tuple, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        # 自上次有任务/扫码活动起连续空闲计时（monotonic）；有活动时置 None
        self._global_idle_since: float | None = None

    def sync_account_center(self, account_center=None) -> None:
        """与 API 层共用同一 AccountCenter 实例，避免状态不同步。"""
        if account_center is not None:
            self.ac = account_center
            self.tc = TaskCenter(account_center=account_center)
        else:
            self.ac.reload_from_disk()

    def start_scheduler(self, interval_sec: float = 8.0) -> None:
        if self._scheduler_thread and self._scheduler_thread.is_alive():
            return
        self._scheduler_stop.clear()
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop,
            args=(interval_sec,),
            daemon=True,
            name="account-task-scheduler",
        )
        self._scheduler_thread.start()

    def stop_scheduler(self) -> None:
        self._scheduler_stop.set()

    def _touch_global_activity(self) -> None:
        """有任务执行、状态变更或扫码登录时重置全局空闲计时。"""
        self._global_idle_since = None

    def _any_task_marked_running(self) -> bool:
        self.ac.reload_from_disk()
        for platform, pdata in (getattr(self.ac, "_states", None) or {}).items():
            if not isinstance(pdata, dict):
                continue
            for acc in (pdata.get("accounts") or {}).values():
                if not isinstance(acc, dict):
                    continue
                for task in (acc.get("tasks") or {}).values():
                    if isinstance(task, dict) and task.get("run_state") == "running":
                        return True
        return False

    def _has_active_work(self) -> bool:
        with self._lock:
            for rec in self._running.values():
                thread = rec.get("thread")
                if thread and thread.is_alive():
                    return True
        if self._any_task_marked_running():
            return True
        try:
            from skills.account_ops.browser_registry import has_qr_scan_lease

            if has_qr_scan_lease():
                return True
        except Exception:
            pass
        return False

    def _maybe_idle_browser_cleanup(self) -> None:
        """
        所有平台任务均不在运行（无线程、无 run_state=running、无扫码租约）且连续空闲超过
        IDLE_BROWSER_CLEANUP_SEC 时，关闭全部 Chrome。再次启动任务会走 browser-login 前置 Skill。
        """
        if self._has_active_work():
            self._global_idle_since = None
            return

        now = time.monotonic()
        if self._global_idle_since is None:
            self._global_idle_since = now
            return
        if now - self._global_idle_since < IDLE_BROWSER_CLEANUP_SEC:
            return

        try:
            from skills.account_ops.browser_registry import shutdown_all_browsers_on_global_idle

            rec = shutdown_all_browsers_on_global_idle(reason="global_idle_5m")
            print(
                f"[AccountTaskRunner] 全局空闲 {int(IDLE_BROWSER_CLEANUP_SEC)}s，"
                f"已关闭 {rec.get('closed_count', 0)} 个 Chrome 进程",
                flush=True,
            )
        except Exception as e:
            print(f"[AccountTaskRunner] global idle chrome cleanup failed: {e}", flush=True)
        # 避免每轮调度重复杀进程；直到再次出现活动才重新计时
        self._global_idle_since = now

    def _revive_passive_zombies(self) -> None:
        """run_state=running 但执行线程已退出时自动重新拉起（避免扫码后日志卡死）。"""
        self.ac.reload_from_disk()
        for platform, pdata in (getattr(self.ac, "_states", None) or {}).items():
            if not isinstance(pdata, dict):
                continue
            for account_id, acc in (pdata.get("accounts") or {}).items():
                if not isinstance(acc, dict):
                    continue
                for task_id, task in (acc.get("tasks") or {}).items():
                    if not isinstance(task, dict):
                        continue
                    if task.get("run_state") != "running":
                        continue
                    if not is_passive_poll_task(task.get("type", "")):
                        continue
                    if not runtime_matches(task):
                        continue
                    key = (platform, account_id, task_id)
                    with self._lock:
                        if key in self._running:
                            continue
                    started, reason = self.try_run(platform, account_id, task_id, task)
                    if started:
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "warn",
                            "revive",
                            "检测到任务线程已退出但状态仍为运行中，已自动重新拉起",
                        )
                    elif reason:
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "warn",
                            "revive",
                            f"尝试重新拉起失败: {reason}",
                        )

    def _scheduler_loop(self, interval_sec: float) -> None:
        while not self._scheduler_stop.is_set():
            try:
                self.ac.reload_from_disk()
                self._revive_passive_zombies()
                for platform, account_id, task_id, task in self.ac.get_due_tasks():
                    if (
                        is_passive_poll_task(task.get("type", ""))
                        and task.get("run_state") == "scheduled"
                    ):
                        started, reason = self.on_run_state(
                            platform, account_id, task_id, "running"
                        )
                    else:
                        started, reason = self.try_run(
                            platform, account_id, task_id, task
                        )
                    if not started and reason:
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "warn",
                            "skip",
                            reason,
                        )
                try:
                    from centers.batch_engagement.runner import get_batch_runner

                    batch_runner = get_batch_runner(self.ac)
                    for job in batch_runner.get_due_scheduled_jobs():
                        batch_runner.start_job(job["job_id"], from_schedule=True)
                except Exception as e:
                    print(f"[AccountTaskRunner] batch scheduler error: {e}", flush=True)
            except Exception as e:
                print(f"[AccountTaskRunner] scheduler error: {e}", flush=True)
            try:
                self._maybe_idle_browser_cleanup()
            except Exception as e:
                print(f"[AccountTaskRunner] idle browser cleanup: {e}", flush=True)
            self._scheduler_stop.wait(interval_sec)

    def status(self) -> dict:
        with self._lock:
            snapshot = [
                (platform, account_id, task_id, dict(rec))
                for (platform, account_id, task_id), rec in self._running.items()
            ]
        items = []
        for platform, account_id, task_id, rec in snapshot:
            item = {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "state": rec.get("state", "running"),
                "started_at": rec.get("started_at"),
                "task_type": rec.get("task_type"),
            }
            try:
                from skills.account_ops.tab_manager import get_task_tab_info

                tabs = get_task_tab_info(platform, account_id, task_id)
                item["tab_count"] = tabs.get("count", 0)
                item["tab_max"] = tabs.get("max", 4)
            except Exception:
                item["tab_count"] = 0
                item["tab_max"] = 4
            items.append(item)
        out = {"running": items, "count": len(items)}
        try:
            from skills.account_ops.browser_registry import status as browser_status

            out["browsers"] = browser_status()
        except Exception:
            out["browsers"] = {"count": 0, "leases": []}
        return out

    def on_toggle(
        self, platform: str, account_id: str, task_id: str, enabled: bool
    ) -> tuple[bool, str | None]:
        acc = self.ac.get_account(platform, account_id)
        task = (acc.get("tasks") or {}).get(task_id) if acc else None
        if task and is_passive_poll_task(task.get("type", "")):
            return self.on_run_state(
                platform, account_id, task_id, "running" if enabled else "paused"
            )

        if enabled:
            task_log.append(
                platform,
                account_id,
                task_id,
                "info",
                "toggle",
                "任务已开启，准备执行",
            )
            acc = self.ac.get_account(platform, account_id)
            if not acc:
                msg = f"账号不存在: {platform}/{account_id}"
                task_log.append(platform, account_id, task_id, "error", "toggle", msg)
                return False, msg
            task = (acc.get("tasks") or {}).get(task_id)
            if not task:
                msg = f"任务不存在: {task_id}"
                task_log.append(platform, account_id, task_id, "error", "toggle", msg)
                return False, msg
            return self.try_run(platform, account_id, task_id, task)
        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "toggle",
            "任务已关闭",
        )
        stopped = self.stop_task(platform, account_id, task_id)
        return stopped, "已发送停止信号" if stopped else "任务未在运行"

    def on_run_state(
        self, platform: str, account_id: str, task_id: str, run_state: str
    ) -> tuple[bool, str | None]:
        """设置 run_state；running 时启动执行，paused/idle 时停止。"""
        from centers.accounts.task_state import TASK_RUN_STATES

        if run_state not in TASK_RUN_STATES:
            return False, f"无效运行状态: {run_state}"

        acc = self.ac.get_account(platform, account_id)
        task = (acc.get("tasks") or {}).get(task_id) if acc else None
        if not task:
            return False, f"任务不存在: {task_id}"

        label = TASK_RUN_STATE_LABELS.get(run_state, run_state)
        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "run_state",
            f"运行状态 → {label}",
            extra={"run_state": run_state},
        )

        self.ac.set_task_run_state(platform, account_id, task_id, run_state)
        self._touch_global_activity()

        cfg = task.get("config") or {}
        try:
            self.ac.record_operation(
                platform,
                "task_run_state",
                account_id=account_id,
                details={
                    "task_id": task_id,
                    "event": "run_state",
                    "run_state": run_state,
                    "task_type": task.get("type", "task"),
                    "task_name": cfg.get("name") or cfg.get("desc") or task_id,
                    "status": "ok",
                },
            )
        except Exception:
            pass

        if run_state == "running":
            acc = self.ac.get_account(platform, account_id) or {}
            task = (acc.get("tasks") or {}).get(task_id) or task
            started, reason = self.try_run(platform, account_id, task_id, task)
            if not started:
                task_log.append(
                    platform,
                    account_id,
                    task_id,
                    "warn",
                    "start",
                    f"任务未能启动执行线程：{reason or '未知原因'}",
                    extra={"run_state": run_state, "reason": reason},
                )
            return started, reason
        if run_state in ("paused", "idle"):
            self.stop_task(platform, account_id, task_id)
            return True, None
        if run_state == "scheduled":
            return True, "已设为定时待命（到点自动开始）"
        return True, None

    def trigger_task_hook(
        self,
        platform: str | None = None,
        account_id: str | None = None,
        task_id: str | None = None,
        *,
        hook_id: str | None = None,
        payload: dict | None = None,
    ) -> tuple[bool, str | None]:
        """通过 Skill 钩子触发任务（仅 run_mode=hook）。"""
        payload = payload or {}
        task: dict | None = None

        if hook_id and not (platform and account_id and task_id):
            found = self.ac.find_task_by_hook_id(hook_id)
            if not found:
                return False, f"未找到 hook_id: {hook_id}"
            platform, account_id, task_id, task = found
        else:
            if not platform or not account_id or not task_id:
                return False, "请提供 hook_id，或 platform + account_id + task_id"
            acc = self.ac.get_account(platform, account_id)
            task = (acc.get("tasks") or {}).get(task_id) if acc else None

        if not task:
            return False, "任务不存在"

        if not is_hook_task(task):
            return False, "该任务非钩子模式，请用手动开启、Cron 定时或 task/run"

        expected = get_task_hook_id(task)
        if hook_id and expected and hook_id != expected:
            return False, "hook_id 不匹配"

        task = dict(task)
        cfg = dict(task.get("config") or {})
        extra_cfg = payload.get("config")
        if isinstance(extra_cfg, dict):
            cfg.update(extra_cfg)
        for key in (
            "feed_id",
            "xsec_token",
            "target_user_id",
            "execution_count",
            "context",
            "project_id",
            "sub_task_id",
        ):
            if key in payload:
                cfg[key] = payload[key]
        cfg["hook_payload"] = payload
        cfg["hook_triggered_at"] = datetime.now().isoformat()
        task["config"] = cfg

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "hook",
            "收到 Skill 钩子触发",
            extra={"hook_id": expected or hook_id, "action": payload.get("action", "run")},
        )

        action = str(payload.get("action") or "run").strip().lower()
        task_type = task.get("type", "")

        if is_passive_poll_task(task_type):
            if action in ("start", "running"):
                return self.on_run_state(platform, account_id, task_id, "running")
            if action in ("stop", "paused", "pause"):
                return self.on_run_state(platform, account_id, task_id, "paused")

        return self.try_run(
            platform,
            account_id,
            task_id,
            task,
            from_hook=True,
        )

    def stop_task(self, platform: str, account_id: str, task_id: str) -> bool:
        key = (platform, account_id, task_id)
        with self._lock:
            rec = self._running.get(key)
            if not rec:
                return False
            rec["stop_event"].set()
            rec["state"] = "stopping"
            self._touch_global_activity()
            task_log.append(
                platform,
                account_id,
                task_id,
                "info",
                "stop",
                "正在停止任务",
            )
            return True

    def force_clear_task(self, platform: str, account_id: str, task_id: str) -> bool:
        """删除任务时强制清掉内存中的 running 记录（避免 UI 一直显示执行中）。"""
        key = (platform, account_id, task_id)
        with self._lock:
            if key not in self._running:
                return False
            self._running.pop(key, None)
            return True

    def _protected_browser_ports(
        self, platform: str, account_id: str, *, exclude_task_id: str | None = None
    ) -> set[int]:
        """同账号其他仍在运行中的任务所占用的 CDP 端口（删除任务时勿关闭）。"""
        ports: set[int] = set()
        try:
            from skills.account_ops.browser_registry import status as browser_status

            for lease in browser_status().get("leases", []):
                if lease.get("platform") != platform or lease.get("account_id") != account_id:
                    continue
                if exclude_task_id and lease.get("task_id") == exclude_task_id:
                    continue
                p = int(lease.get("port") or 0)
                if p:
                    ports.add(p)
        except Exception:
            pass

        with self._lock:
            running_keys = list(self._running.keys())
        for p, a, tid in running_keys:
            if p != platform or a != account_id:
                continue
            if exclude_task_id and tid == exclude_task_id:
                continue
            try:
                from skills.account_ops.browser_session import (
                    find_cdp_port_for_account,
                    resolve_account_key,
                    resolve_cdp_port_from_ctx,
                )

                acc = self.ac.get_account(p, a) or {}
                ctx = {
                    "platform": p,
                    "account_id": a,
                    "task_id": tid,
                    "account_nickname": acc.get("nickname") or a,
                }
                ak = resolve_account_key(ctx)
                ports.add(resolve_cdp_port_from_ctx(ctx, ak))
                live = find_cdp_port_for_account(ak)
                if live:
                    ports.add(int(live))
            except Exception:
                pass
        return {x for x in ports if x}

    def dispose_task_resources(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        *,
        wait_thread_sec: float = 4.0,
    ) -> dict[str, Any]:
        """
        删除任务前：停止执行线程、清理 _running、关闭该任务关联 Chrome。
        不删除 account_states 中的任务记录（由 remove_task 负责）。
        """
        key = (platform, account_id, task_id)
        acc = self.ac.get_account(platform, account_id) or {}
        task = (acc.get("tasks") or {}).get(task_id) or {}
        nickname = acc.get("nickname") or account_id

        self._touch_global_activity()
        had_running = self.stop_task(platform, account_id, task_id)
        thread = None
        with self._lock:
            rec = self._running.get(key)
            if rec:
                thread = rec.get("thread")
        if thread and thread.is_alive():
            thread.join(timeout=max(0.5, float(wait_thread_sec)))

        self.force_clear_task(platform, account_id, task_id)

        browser_ctx: dict[str, Any] = {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "account_nickname": nickname,
            "config": dict(task.get("config") or {}),
        }
        chrome_result: dict[str, Any] = {
            "closed_ports": [],
            "expected_port": None,
            "protected_ports": [],
        }
        try:
            from skills.account_ops.browser_session import (
                resolve_account_key,
                resolve_cdp_port_from_ctx,
            )
            from skills.account_ops.browser_registry import dispose_for_task

            account_key = resolve_account_key(browser_ctx)
            expected_port = resolve_cdp_port_from_ctx(browser_ctx, account_key)
            protected = self._protected_browser_ports(
                platform, account_id, exclude_task_id=task_id
            )
            chrome_result = dispose_for_task(
                platform,
                account_id,
                task_id,
                account_key,
                expected_port=expected_port,
                protected_ports=protected,
                log_ctx=browser_ctx,
            )
            closed = chrome_result.get("closed_ports") or []
            if closed:
                task_log.append(
                    platform,
                    account_id,
                    task_id,
                    "info",
                    "browser",
                    f"任务已删除，已关闭 Chrome 端口 {closed}",
                    extra={"closed_ports": closed, "expected_port": expected_port},
                )
            else:
                task_log.append(
                    platform,
                    account_id,
                    task_id,
                    "info",
                    "browser",
                    "任务已删除，已释放浏览器租约（无额外 Chrome 需关闭）",
                    extra={"expected_port": expected_port, "protected_ports": sorted(protected)},
                )
        except Exception as e:
            task_log.append(
                platform,
                account_id,
                task_id,
                "warn",
                "browser",
                f"删除任务时清理浏览器异常: {e}",
            )
            chrome_result["error"] = str(e)

        return {
            "had_running": had_running,
            "thread_joined": not (thread and thread.is_alive()),
            "chrome": chrome_result,
        }

    def _clear_stale_running(self, key: tuple) -> bool:
        """执行线程已退出但 _running 未清理时移除僵尸记录。"""
        with self._lock:
            rec = self._running.get(key)
            if not rec:
                return False
            thread = rec.get("thread")
            if thread and thread.is_alive():
                return False
            self._running.pop(key, None)
            return True

    def try_run(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict | None = None,
        *,
        from_hook: bool = False,
    ) -> tuple[bool, str | None]:
        key = (platform, account_id, task_id)

        with self._lock:
            rec = self._running.get(key)
            if rec:
                thread = rec.get("thread")
                if thread and thread.is_alive():
                    return False, "任务已在执行中"
                self._running.pop(key, None)

        if task is None:
            acc = self.ac.get_account(platform, account_id)
            if not acc:
                return False, f"账号不存在: {platform}/{account_id}"
            task = (acc.get("tasks") or {}).get(task_id)
        if not task:
            return False, f"任务不存在: {task_id}"
        if from_hook and not is_hook_task(task):
            return False, "该任务不是钩子模式"
        if not from_hook and not task.get("enabled") and task.get("run_state") not in (
            "running",
            "scheduled",
        ):
            return False, "任务未启用"

        task_type = task.get("type", "comment")
        if is_passive_poll_task(task_type) and task.get("run_state") != "running":
            if not from_hook:
                return False, "任务未处于运行状态（请先点击「开始运行」）"

        if not runtime_matches(task):
            rt = task_runtime(task)
            node = current_node()
            if rt == "local":
                msg = (
                    "此任务标记为「本地 Mac」运行。"
                    "请在 Mac 上执行: OPENCLAW_SERVER=http://127.0.0.1:8898 "
                    "python3 centers/tasks/local_runner.py"
                )
            else:
                msg = f"此任务标记为「云服务器」运行，当前节点为 {node}，无法在此执行"
            task_log.append(
                platform,
                account_id,
                task_id,
                "warn",
                "skip",
                msg,
                extra={"runtime": rt, "node": node},
            )
            return False, msg

        if self.ac.is_cooldown(platform, account_id):
            acc = self.ac.get_account(platform, account_id) or {}
            until = acc.get("cooldown_until") or "未知"
            return False, f"账号冷却中，截止: {until}"

        config = task.get("config") or {}
        task_type = task.get("type", "comment")
        if not is_passive_poll_task(task_type):
            max_runs = config.get("execution_count")
            if max_runs is not None:
                try:
                    if int(task.get("run_count", 0)) >= int(max_runs):
                        self.ac.toggle_task(platform, account_id, task_id, False)
                        return False, f"已达执行次数上限 ({max_runs})，任务已自动关闭"
                except (TypeError, ValueError):
                    pass

        stop_event = threading.Event()
        with self._lock:
            rec = self._running.get(key)
            if rec:
                thread = rec.get("thread")
                if thread and thread.is_alive():
                    return False, "任务已在执行中"
                self._running.pop(key, None)
            self._running[key] = {
                "stop_event": stop_event,
                "state": "running",
                "started_at": datetime.now().isoformat(),
                "task_type": task.get("type"),
            }

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "queued",
            f"任务已加入执行队列，类型: {task.get('type', 'comment')}",
            extra={
                "project_id": config.get("project_id"),
                "sub_task_id": config.get("sub_task_id"),
                "runtime": config.get("runtime", "server"),
            },
        )

        thread = threading.Thread(
            target=self._execute,
            args=(platform, account_id, task_id, task, stop_event),
            daemon=True,
            name=f"task-{task_id}",
        )
        with self._lock:
            self._running[key]["thread"] = thread
        self._touch_global_activity()
        thread.start()
        return True, None

    def _execute(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
        stop_event: threading.Event,
    ) -> None:
        key = (platform, account_id, task_id)
        task_type = task.get("type", "comment")
        config = dict(task.get("config") or {})
        config.setdefault("task_id", task_id)

        acc = self.ac.get_account(platform, account_id) or {}
        account_nickname = acc.get("nickname") or account_id

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "start",
            f"任务线程已启动，准备打开浏览器（{task_type}）",
            extra={"task_type": task_type},
        )

        # 被动回复长驻 Chrome：跳过 reconcile，避免误杀正在登录/轮询的浏览器
        if not is_passive_poll_task(task_type):
            try:
                from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
                from skills.account_ops.browser_registry import reconcile_browsers

                pool = ThreadPoolExecutor(max_workers=1)
                try:
                    fut = pool.submit(reconcile_browsers, log_orphans=True)
                    try:
                        rec = fut.result(timeout=8.0)
                    except FuturesTimeout:
                        rec = {}
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "warn",
                            "browser",
                            "Chrome 进程对齐超时（8s），已跳过，继续执行任务",
                        )
                finally:
                    pool.shutdown(wait=False)
                if rec.get("closed_orphan_count"):
                    task_log.append(
                        platform,
                        account_id,
                        task_id,
                        "info",
                        "browser",
                        f"已关闭 {rec['closed_orphan_count']} 个多余 Chrome 进程，当前运行任务 {rec['running_tasks']} 个",
                        extra=rec,
                    )
            except Exception as e:
                print(f"[AccountTaskRunner] reconcile before run: {e}", flush=True)
        else:
            task_log.append(
                platform,
                account_id,
                task_id,
                "info",
                "browser",
                "被动回复任务跳过 Chrome 对齐，保留已有浏览器会话",
            )

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "start",
            f"开始执行 Skill，账号: {account_nickname}",
        )

        ok, result = False, {}
        details: dict[str, Any] = {
            "task_id": task_id,
            "status": "failed",
            "project_id": config.get("project_id"),
            "project_name": config.get("project_name"),
            "sub_task_id": config.get("sub_task_id"),
            "sub_task_name": config.get("sub_task_name"),
            "account_nickname": account_nickname,
        }
        try:
            if is_passive_poll_task(task_type):
                ok, result = self._execute_passive_poll(
                    platform,
                    account_id,
                    task_id,
                    task,
                    task_type,
                    config,
                    account_nickname,
                    stop_event,
                )
            else:
                ok, result = self.tc.run(
                    platform,
                    task_type,
                    account_id=account_id,
                    account_nickname=account_nickname,
                    task_id=task_id,
                    config=config,
                    stop_event=stop_event,
                )
            details["status"] = "ok" if ok else "failed"
            if isinstance(result, dict):
                details["message"] = result.get("message") or result.get("error")
            elif result:
                details["message"] = str(result)[:500]

            level = "info" if ok else "error"
            phase = "done" if ok else "failed"
            msg = details.get("message") or ("执行成功" if ok else "执行失败")
            if not is_passive_poll_task(task_type):
                task_log.append(
                    platform,
                    account_id,
                    task_id,
                    level,
                    phase,
                    msg,
                    extra={"result": result if isinstance(result, dict) else None},
                )
                self.ac.record_operation(
                    platform, task_type, account_id=account_id, details=details
                )
        except Exception as e:
            ok = False
            details = {
                "task_id": task_id,
                "status": "failed",
                "error": str(e),
                "account_nickname": account_nickname,
            }
            task_log.append(
                platform,
                account_id,
                task_id,
                "error",
                "failed",
                f"执行异常: {e}",
            )
            if not is_passive_poll_task(task_type):
                self.ac.record_operation(
                    platform, task_type, account_id=account_id, details=details
                )
            print(f"[AccountTaskRunner] execute error {key}: {e}", flush=True)
        finally:
            self.ac.reload_from_disk()
            self.ac.mark_task_run(platform, account_id, task_id, success=ok)
            try:
                from skills.account_ops.browser_session import close_task_browser, resolve_account_key

                browser_ctx = {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "account_nickname": account_nickname,
                    "config": config,
                }
                close_task_browser(
                    browser_ctx,
                    resolve_account_key(browser_ctx),
                    source="task",
                )
            except Exception as e:
                print(f"[AccountTaskRunner] browser cleanup {key}: {e}", flush=True)
            acc = self.ac.get_account(platform, account_id)
            if acc and not is_passive_poll_task(task_type):
                updated = (acc.get("tasks") or {}).get(task_id) or {}
                max_runs = (updated.get("config") or {}).get("execution_count")
                if max_runs is not None:
                    try:
                        if int(updated.get("run_count", 0)) >= int(max_runs):
                            self.ac.toggle_task(platform, account_id, task_id, False)
                            task_log.append(
                                platform,
                                account_id,
                                task_id,
                                "info",
                                "done",
                                f"已达执行次数 {max_runs}，任务已自动关闭",
                            )
                    except (TypeError, ValueError):
                        pass
            with self._lock:
                self._running.pop(key, None)
            self._touch_global_activity()
            # 被动回复线程结束时，若仍为 running 则落为 paused
            if is_passive_poll_task(task_type):
                acc = self.ac.get_account(platform, account_id)
                t = (acc.get("tasks") or {}).get(task_id) if acc else None
                if t and t.get("run_state") == "running":
                    self.ac.set_task_run_state(platform, account_id, task_id, "paused")
            try:
                from skills.account_ops.browser_registry import reconcile_browsers

                reconcile_browsers(log_orphans=True)
            except Exception as e:
                print(f"[AccountTaskRunner] reconcile after run: {e}", flush=True)

    def _run_passive_cycle(
        self,
        executor: Any,
        ctx: dict[str, Any],
        session: Any,
        business: dict,
        platform: str,
        account_id: str,
        task_id: str,
    ) -> Any:
        """执行一轮被动回复；CDP 断线时自动重连并重试一次。"""
        from skills.account_ops.browser_verify import is_cdp_connection_error, reconnect_xhs_session_publisher

        try:
            return executor(ctx, session, business)
        except Exception as exc:
            if not is_cdp_connection_error(exc):
                raise
            task_log.append(
                platform,
                account_id,
                task_id,
                "warn",
                "browser",
                f"CDP 连接异常，正在自动重连: {exc}",
            )
            if not reconnect_xhs_session_publisher(session, ctx):
                raise
            task_log.append(
                platform,
                account_id,
                task_id,
                "info",
                "browser",
                "CDP 已重连，重试本轮扫描",
            )
            return executor(ctx, session, business)

    def _execute_passive_poll(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
        task_type: str,
        config: dict,
        account_nickname: str,
        stop_event: threading.Event,
    ) -> tuple[bool, dict[str, Any]]:
        """被动回复任务：保持 Chrome 会话，按间隔轮询直到任务关闭。"""
        from skills.account_ops.business import load_business
        from skills.account_ops.browser_session import open_session
        from skills.account_ops.ops import EXECUTORS

        executor = EXECUTORS.get(task_type)
        if not executor:
            return False, {"error": f"未知被动回复任务: {task_type}"}

        poll_interval = passive_poll_interval(task)
        ctx: dict[str, Any] = {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "task_type": task_type,
            "account_nickname": account_nickname,
            "config": config,
            "stop_event": stop_event,
        }
        business = load_business(ctx)

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "start",
            f"被动回复已启动，每 {poll_interval} 秒轮询一次，生效时段 {active_hours_label(task)}",
            extra={"poll_interval_seconds": poll_interval, "active_hours": get_active_hours(task)},
        )

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "browser",
            "正在执行前置 Skill「浏览器登录」，请稍候…",
            extra={"skill": "browser-login"},
        )

        cycle = 0
        ok = True
        last_result: dict[str, Any] = {}
        try:
            with open_session(ctx, business) as session:
                task_log.append(
                    platform,
                    account_id,
                    task_id,
                    "info",
                    "login",
                    f"浏览器已就绪，账号 {session.account_nickname}，开始轮询",
                    extra={"port": (session.meta or {}).get("cdp_port")},
                )
                while not stop_event.is_set():
                    self.ac.reload_from_disk()
                    acc = self.ac.get_account(platform, account_id)
                    current = (acc.get("tasks") or {}).get(task_id) if acc else None
                    if not current or current.get("run_state") != "running":
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "info",
                            "stop",
                            "任务已停止运行，结束轮询",
                        )
                        break

                    if not is_within_active_hours(current):
                        window = active_hours_label(current)
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "info",
                            "wait",
                            f"当前不在生效时间段 {window}，{poll_interval}s 后再检查",
                            extra={"active_hours": get_active_hours(current)},
                        )
                        if stop_event.wait(poll_interval):
                            break
                        continue

                    cycle += 1
                    task_log.append(
                        platform,
                        account_id,
                        task_id,
                        "info",
                        "poll",
                        f"第 {cycle} 轮扫描未读…",
                    )

                    try:
                        result = self._run_passive_cycle(
                            executor, ctx, session, business, platform, account_id, task_id
                        )
                        last_result = result if isinstance(result, dict) else {"message": str(result)}
                        cycle_ok = bool(last_result.get("success"))
                        ok = ok and cycle_ok
                        msg = last_result.get("message") or (
                            "本轮扫描完成" if cycle_ok else last_result.get("error") or "本轮失败"
                        )
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "info" if cycle_ok else "warn",
                            "scan",
                            msg,
                            extra={"cycle": cycle, "result": last_result},
                        )
                        replied = 0
                        try:
                            replied = int(last_result.get("replied") or 0)
                        except (TypeError, ValueError):
                            replied = 0
                        if cycle_ok and replied > 0 and task_type in ("reply_comment", "reply_dm"):
                            self.ac.record_operation(
                                platform,
                                task_type,
                                count=replied,
                                account_id=account_id,
                                details={
                                    "task_id": task_id,
                                    "status": "ok",
                                    "replied": replied,
                                    "cycle": cycle,
                                    "account_nickname": account_nickname,
                                },
                            )
                    except Exception as e:
                        ok = False
                        task_log.append(
                            platform,
                            account_id,
                            task_id,
                            "error",
                            "scan",
                            f"第 {cycle} 轮异常: {e}",
                        )

                    if stop_event.wait(poll_interval):
                        break
        except Exception as e:
            ok = False
            last_result = {"error": str(e)}
            task_log.append(
                platform,
                account_id,
                task_id,
                "error",
                "failed",
                f"被动回复任务异常: {e}",
            )

        task_log.append(
            platform,
            account_id,
            task_id,
            "info",
            "done",
            f"被动回复已停止，共轮询 {cycle} 轮",
            extra={"cycles": cycle, "poll_interval_seconds": poll_interval},
        )
        return ok, {
            "success": ok,
            "message": f"被动回复已停止，共轮询 {cycle} 轮",
            "cycles": cycle,
            "last_result": last_result,
        }


_RUNNER: AccountTaskRunner | None = None


def get_task_runner(account_center=None) -> AccountTaskRunner:
    global _RUNNER
    if account_center is None:
        from centers.accounts.center import get_account_center

        account_center = get_account_center()

    if _RUNNER is None:
        _RUNNER = AccountTaskRunner(account_center)
        _RUNNER.start_scheduler()
    else:
        _RUNNER.sync_account_center(account_center)
    return _RUNNER
