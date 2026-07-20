"""
本地任务引擎
============
在 Mac 上执行 runtime=local 的任务，与云端 server 调度器互不干扰。

模式:
  standalone — 直接读写 account_states.json（推荐：本机同时开 8898 看板 + 本地执行器）
  remote     — 通过 OPENCLAW_SERVER API 读写（适合仅 SSH 隧道连远程看板时执行）

用法见 local_runner.py、ops/run-local-tasks.sh
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime
from typing import Any, Iterator


def _is_cdp_ready() -> bool:
    """检测 OpenClaw CDP Chrome 是否可用。"""
    port_raw = os.environ.get("OPENCLAW_CDP_PORT", "9222").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 9222
    try:
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3) as resp:
            tabs = json.loads(resp.read().decode("utf-8"))
        return any(isinstance(t, dict) and t.get("type") == "page" for t in tabs)
    except Exception:
        return False

def _detect_workspace() -> str:
    env = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    if env:
        return os.path.expanduser(env)
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", ".."))


WORKSPACE = _detect_workspace()
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

os.environ.setdefault("OPENCLAW_NODE", "local")

HEARTBEAT_FILE = os.path.join(WORKSPACE, "centers", "tasks", ".local_runner_heartbeat.json")

from centers.accounts.task_state import is_passive_poll_task  # noqa: E402


def workspace_root() -> str:
    return WORKSPACE


def is_local_task(task: dict) -> bool:
    return (task.get("config") or {}).get("runtime", "server") == "local"


def _task_display_name(task: dict, task_id: str) -> str:
    cfg = task.get("config") or {}
    for key in ("project_name", "campaign_name", "pending_campaign_name", "name"):
        val = str(cfg.get(key) or "").strip()
        if val:
            return val
    return str(task.get("type") or task_id).strip() or task_id


def _preferred_campaign_id() -> str:
    preferred = os.environ.get("OPENCLAW_PENDING_CAMPAIGN_ID", "").strip()
    if preferred:
        return preferred
    cfg_path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    try:
        if os.path.isfile(cfg_path):
            with open(cfg_path, encoding="utf-8") as f:
                return (json.load(f).get("pending_campaign_id") or "").strip()
    except Exception:
        pass
    return ""


def _task_campaign_id(task: dict) -> str:
    cfg = task.get("config") or {}
    return (cfg.get("campaign_id") or cfg.get("intent_campaign_id") or "").strip()


def _acquisition_task_score(task: dict, preferred: str = "") -> int:
    cid = _task_campaign_id(task)
    if preferred and cid == preferred:
        return 5
    if task.get("run_state") == "running":
        return 3
    if task.get("run_state") == "paused":
        return 2
    if task.get("enabled"):
        return 1
    return 0


def _poll_action(
    platform: str,
    account_id: str,
    task_id: str,
    task: dict,
    **fields: Any,
) -> dict[str, Any]:
    return {
        "platform": platform,
        "account_id": account_id,
        "task_id": task_id,
        "task_name": _task_display_name(task, task_id),
        **fields,
    }


def iter_all_tasks(ac: Any) -> Iterator[tuple[str, str, str, dict]]:
    """遍历所有平台账号任务 (platform, account_id, task_id, task)。"""
    for platform, block in (ac.to_dict() if hasattr(ac, "to_dict") else {}).items():
        if platform in ("time",) or not isinstance(block, dict):
            continue
        for account_id, acc in (block.get("accounts") or {}).items():
            if not isinstance(acc, dict):
                continue
            for task_id, task in (acc.get("tasks") or {}).items():
                if isinstance(task, dict):
                    yield platform, account_id, task_id, task


def count_local_tasks(ac: Any | None = None) -> dict[str, int]:
    if ac is None:
        from centers.accounts.center import get_account_center

        ac = get_account_center()
        ac.reload_from_disk()
    total = running = paused = 0
    for _p, _a, _t, task in iter_all_tasks(ac):
        if not is_local_task(task):
            continue
        total += 1
        if task.get("run_state") == "running" or task.get("enabled"):
            running += 1
        if task.get("run_state") == "paused":
            paused += 1
    return {"total": total, "active": running, "paused": paused}


def clear_heartbeat() -> None:
    """清除本地执行器心跳文件（断开连接时调用）。"""
    try:
        if os.path.isfile(HEARTBEAT_FILE):
            os.remove(HEARTBEAT_FILE)
    except OSError:
        pass


def write_heartbeat(
    *,
    mode: str,
    poll_stats: dict | None = None,
    pid: int | None = None,
) -> None:
    payload = {
        "pid": pid or os.getpid(),
        "mode": mode,
        "node": "local",
        "at": datetime.now().isoformat(),
        "workspace": WORKSPACE,
        "poll": poll_stats or {},
    }
    try:
        os.makedirs(os.path.dirname(HEARTBEAT_FILE), exist_ok=True)
        with open(HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def read_heartbeat(max_age_sec: float = 30.0) -> dict[str, Any]:
    """读取本地执行器心跳；超过 max_age_sec 视为离线。"""
    out: dict[str, Any] = {"online": False, "file": HEARTBEAT_FILE}
    try:
        with open(HEARTBEAT_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return out
    out.update(data)
    try:
        at = datetime.fromisoformat(str(data.get("at", "")))
        age = (datetime.now() - at).total_seconds()
        out["age_sec"] = round(age, 1)
        out["online"] = age <= max_age_sec
    except Exception:
        out["online"] = False
    return out


class LocalTaskEngine:
    """本地任务调度：复用 AccountTaskRunner，仅处理 runtime=local。"""

    def __init__(self, mode: str = "auto") -> None:
        if mode == "auto":
            mode = (
                "standalone"
                if os.environ.get("OPENCLAW_LOCAL_STANDALONE", "1") not in ("0", "false", "no")
                else "remote"
            )
        self.mode = mode
        self._remote = mode == "remote"
        self.server = os.environ.get("OPENCLAW_SERVER", "http://127.0.0.1:8898").rstrip("/")
        self._remote_threads: dict[tuple[str, str, str], threading.Thread] = {}
        self._remote_lock = threading.Lock()

        from centers.accounts.center import get_account_center
        from centers.tasks.runner import AccountTaskRunner

        self.ac = get_account_center()
        self.runner = AccountTaskRunner(self.ac)

    def reload(self) -> None:
        self.ac.reload_from_disk()
        self.runner.sync_account_center(self.ac)

    def stop_remote_workers(self, timeout: float = 8.0) -> None:
        """停止后台采集线程（断开连接或重启前调用）。"""
        try:
            from platforms.xiaohongshu.tasks.acquisition import request_acquisition_stop

            request_acquisition_stop()
        except Exception:
            pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._remote_lock:
                alive = [t for t in self._remote_threads.values() if t.is_alive()]
            if not alive:
                break
            time.sleep(0.3)
        with self._remote_lock:
            self._remote_threads.clear()

    def poll_once(self) -> dict[str, Any]:
        if self._remote:
            return self._poll_once_remote()
        self.reload()
        stats: dict[str, Any] = {
            "started": 0,
            "skipped": 0,
            "actions": [],
        }

        for platform, account_id, task_id, task in self.ac.get_due_tasks():
            if not is_local_task(task):
                continue
            action = self._start_task(platform, account_id, task_id, task, from_due=True)
            stats["actions"].append(action)
            if action.get("started"):
                stats["started"] += 1
            else:
                stats["skipped"] += 1

        for platform, account_id, task_id, task in iter_all_tasks(self.ac):
            if not is_local_task(task):
                continue
            if not is_passive_poll_task(task.get("type", "")):
                continue
            if task.get("run_state") != "running":
                continue
            action = self._start_task(platform, account_id, task_id, task, from_due=False)
            stats["actions"].append(action)
            if action.get("started"):
                stats["started"] += 1

        write_heartbeat(mode=self.mode, poll_stats=stats)
        return stats

    def _remote_tasks_from_current_task(
        self, fetch, seen: set[tuple[str, str, str]]
    ) -> list[tuple[str, str, str, dict]]:
        """账号 API 因数据隔离为空时，从 local/current-task 拉取本地采集任务。"""
        import urllib.parse

        preferred = _preferred_campaign_id()
        qs = ("?campaign_id=" + urllib.parse.quote(preferred)) if preferred else ""
        try:
            ct = fetch(f"/api/centers/local/current-task{qs}")
        except Exception:
            return []
        if not isinstance(ct, dict) or not ct.get("has_task"):
            return []

        platform = str(ct.get("platform") or "").strip()
        account_id = str(ct.get("account_id") or "").strip()
        task_id = str(ct.get("task_id") or "").strip()
        if not platform or not task_id:
            return []
        key = (platform, account_id, task_id)
        if key in seen:
            return []

        try:
            pkg = fetch(
                "/api/centers/task-package",
                {"platform": platform, "account_id": account_id, "task_id": task_id},
            )
        except Exception:
            return []
        if not pkg.get("success"):
            return []

        task_body = pkg.get("task") or {}
        config = dict(task_body.get("config") or {})
        config.setdefault("runtime", "local")
        config.setdefault("task_id", task_id)
        if ct.get("campaign_id"):
            config.setdefault("campaign_id", ct["campaign_id"])
        if ct.get("source_id"):
            config.setdefault("source_id", ct["source_id"])
        if ct.get("vocab_id"):
            config.setdefault("vocab_id", ct["vocab_id"])
        vocab = pkg.get("vocab") or {}
        if vocab.get("search_keywords"):
            config["_vocab_snapshot"] = vocab
            if not config.get("_vocab_keywords"):
                config["_vocab_keywords"] = vocab["search_keywords"]

        task = {
            "type": task_body.get("type") or ct.get("task_type") or "acquisition",
            "run_state": ct.get("run_state") or task_body.get("run_state") or "idle",
            "enabled": True,
            "config": config,
        }
        skills = pkg.get("skills") or {}
        if skills.get("paths"):
            config["_skill_paths"] = skills["paths"]
        return [(platform, account_id, task_id, task)]

    def _iter_remote_tasks(
        self, fetch, snapshot: dict
    ) -> Iterator[tuple[str, str, str, dict]]:
        seen: set[tuple[str, str, str]] = set()
        for platform, block in snapshot.items():
            if platform in ("time",) or not isinstance(block, dict):
                continue
            for account_id, acc in (block.get("accounts") or {}).items():
                if acc.get("status") != "active":
                    continue
                for task_id, task in (acc.get("tasks") or {}).items():
                    if not is_local_task(task):
                        continue
                    key = (platform, account_id, task_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    yield platform, account_id, task_id, task
        for row in self._remote_tasks_from_current_task(fetch, seen):
            yield row

    def _poll_once_remote(self) -> dict[str, Any]:
        """通过 API 拉取远程看板上的任务状态，在本机执行后回写 mark/log。"""
        import urllib.error
        import urllib.request

        stats: dict[str, Any] = {"started": 0, "skipped": 0, "actions": [], "mode": "remote"}

        def fetch(path: str, body: dict | None = None) -> dict:
            url = f"{self.server}{path}"
            data = json.dumps(body or {}).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            token = os.environ.get("OPENCLAW_AUTH_TOKEN", "").strip()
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
            snapshot = fetch("/api/centers/account")
        except urllib.error.URLError as e:
            stats["error"] = str(e)
            write_heartbeat(mode="remote", poll_stats=stats)
            raise

        preferred = _preferred_campaign_id()
        all_rows = list(self._iter_remote_tasks(fetch, snapshot))
        if preferred:
            matched = [r for r in all_rows if _task_campaign_id(r[3]) == preferred]
            if matched:
                all_rows = matched

        acq_rows = [
            r for r in all_rows
            if r[3].get("type") in ("acquisition", "search")
        ]
        other_rows = [r for r in all_rows if r not in acq_rows]
        if len(acq_rows) > 1:
            best = max(acq_rows, key=lambda r: _acquisition_task_score(r[3], preferred))
            acq_rows = [best]

        for platform, account_id, task_id, task in other_rows + acq_rows:
            if is_passive_poll_task(task.get("type", "")):
                if task.get("run_state") != "running":
                    if task.get("run_state") == "scheduled" and self._is_due(task):
                        fetch(
                            "/api/centers/account/task/run-state",
                            {
                                "platform": platform,
                                "account_id": account_id,
                                "task_id": task_id,
                                "run_state": "running",
                            },
                        )
                    else:
                        continue
            elif task.get("run_state") == "running" and task.get("type") in ("acquisition", "search"):
                key = (platform, account_id, task_id)
                if self._is_remote_running(key):
                    stats["actions"].append(_poll_action(
                        platform, account_id, task_id, task,
                        started=False,
                        reason="采集任务已在运行",
                    ))
                    continue
                if self._any_remote_acquisition_running():
                    stats["actions"].append(_poll_action(
                        platform, account_id, task_id, task,
                        started=False,
                        reason="已有其他采集任务在运行，请等待完成",
                    ))
                    continue
                if not _is_cdp_ready():
                    stats["actions"].append(_poll_action(
                        platform, account_id, task_id, task,
                        started=False,
                        reason="Chrome 未就绪，请先启动并登录",
                    ))
                    continue
            elif not self._is_due(task) and not task.get("enabled"):
                continue
            elif not self._is_due(task):
                continue

            action = self._schedule_remote_run(fetch, platform, account_id, task_id, task)
            stats["actions"].append(action)
            if action.get("started"):
                stats["started"] += 1
            else:
                stats["skipped"] += 1

        write_heartbeat(mode="remote", poll_stats=stats)
        return stats

    def _is_remote_running(self, key: tuple[str, str, str]) -> bool:
        with self._remote_lock:
            thread = self._remote_threads.get(key)
            return bool(thread and thread.is_alive())

    def _any_remote_acquisition_running(self) -> bool:
        with self._remote_lock:
            return any(t.is_alive() for t in self._remote_threads.values())

    def _schedule_remote_run(
        self,
        fetch,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
    ) -> dict[str, Any]:
        key = (platform, account_id, task_id)

        def _worker() -> None:
            try:
                self._run_one_remote(fetch, platform, account_id, task_id, task)
            finally:
                with self._remote_lock:
                    self._remote_threads.pop(key, None)

        with self._remote_lock:
            existing = self._remote_threads.get(key)
            if existing and existing.is_alive():
                return _poll_action(
                    platform, account_id, task_id, task,
                    started=False,
                    reason="任务已在执行中",
                )
            thread = threading.Thread(
                target=_worker,
                daemon=True,
                name=f"remote-{task_id}",
            )
            self._remote_threads[key] = thread
            thread.start()
        return _poll_action(
            platform, account_id, task_id, task,
            started=True,
            ok=True,
            message="采集已在后台启动",
        )

    @staticmethod
    def _is_due(task: dict) -> bool:
        nxt = task.get("next_run")
        if not nxt:
            return True
        try:
            return datetime.now() >= datetime.fromisoformat(nxt)
        except Exception:
            return False

    def _run_one_remote(self, fetch, platform: str, account_id: str, task_id: str, task: dict) -> dict:
        from centers.tasks.center import TaskCenter

        config = dict(task.get("config") or {})
        config.setdefault("runtime", "local")
        config.setdefault("task_id", task_id)
        task_type = str(task.get("type") or "acquisition").strip().lower()

        if not config.get("_vocab_snapshot"):
            try:
                pkg = fetch(
                    "/api/centers/task-package",
                    {"platform": platform, "account_id": account_id, "task_id": task_id},
                )
                if pkg.get("success"):
                    vocab = pkg.get("vocab") or {}
                    if vocab.get("search_keywords"):
                        config["_vocab_snapshot"] = vocab
                        cid = (
                            config.get("campaign_id")
                            or config.get("intent_campaign_id")
                            or vocab.get("campaign_id")
                            or ""
                        )
                        if cid:
                            from centers.intent.vocab_snapshot import persist_vocab_snapshot

                            persist_vocab_snapshot(cid, vocab)
            except Exception:
                pass

        try:
            from skills.library.loader import prepare_local_acquisition

            prep = prepare_local_acquisition(platform, task_type, config)
            if not prep.get("ok"):
                err = prep.get("error") or "Skill 流程未就绪"
                fetch(
                    "/api/centers/account/task/log",
                    {
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "level": "error",
                        "phase": "skill",
                        "message": err,
                    },
                )
                return {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "started": True,
                    "ok": False,
                    "message": err,
                    "error": err,
                }
            config = prep.get("config") or config
            for line in prep.get("log_lines") or []:
                fetch(
                    "/api/centers/account/task/log",
                    {
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "level": "info",
                        "phase": "skill",
                        "message": line,
                    },
                )
        except Exception as e:
            err = f"Skill 加载异常: {e}"
            fetch(
                "/api/centers/account/task/log",
                {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "level": "error",
                    "phase": "skill",
                    "message": err,
                },
            )
            return {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "started": True,
                "ok": False,
                "message": err,
                "error": err,
            }

        intent_campaign_id = config.get("intent_campaign_id") or config.get("campaign_id")
        if intent_campaign_id:
            def _sync_now() -> None:
                self._sync_intent_data_to_server(fetch, intent_campaign_id, config)

            config["_sync_callback"] = _sync_now
        nickname = task.get("_nickname") or account_id

        try:
            acc = fetch("/api/centers/account")
            nickname = (
                (acc.get(platform, {}).get("accounts") or {}).get(account_id, {}).get("nickname")
                or account_id
            )
        except Exception:
            pass

        fetch(
            "/api/centers/account/task/log",
            {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "level": "info",
                "phase": "start",
                "message": f"本地 Mac 开始执行（{nickname}）",
            },
        )
        tc = TaskCenter(account_center=None)
        ok, result = tc.run(
            platform,
            task_type,
            account_id=account_id,
            account_nickname=nickname,
            task_id=task_id,
            config=config,
        )

        # 如果是意向采集任务，任务结束后再次全量同步
        intent_campaign_id = config.get("intent_campaign_id") or config.get("campaign_id")
        if intent_campaign_id and ok:
            self._sync_intent_data_to_server(fetch, intent_campaign_id, config)

        details = {"task_id": task_id, "status": "ok" if ok else "failed", "runtime": "local"}
        if isinstance(result, dict):
            details["message"] = result.get("message") or result.get("error")
        elif result:
            details["message"] = str(result)[:500]
        err_msg = details.get("message") or ("执行成功" if ok else "执行失败")
        fetch(
            "/api/centers/account/task/mark",
            {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "success": ok,
                "details": details,
            },
        )
        fetch(
            "/api/centers/account/task/log",
            {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "level": "info" if ok else "error",
                "phase": "done" if ok else "failed",
                "message": err_msg,
            },
        )
        return {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "started": True,
            "ok": ok,
            "message": err_msg,
            "error": None if ok else err_msg,
        }

    def _sync_intent_data_to_server(self, fetch, campaign_id: str, config: dict) -> None:
        """把本地 DB/JSON 实时快照同步到服务器。"""
        import json as _json
        import os as _os
        try:
            from centers.intent.center import IntentCenter, _resolve_data_path
            from centers.intent import db as _db

            ic = IntentCenter()
            camp = ic.get_campaign(campaign_id)
            if not camp:
                return
            sources = ic._campaign_sources(camp)
            source_id = str(config.get("source_id") or "main").strip() or "main"
            if source_id and source_id != "main":
                sources = [s for s in sources if str(s.get("id") or "main") == source_id]
            high_target = int(config.get("high_target") or 100)
            for src in sources:
                sid = str(src.get("id") or source_id or "main")
                realtime = None
                json_realtime = None
                path = _resolve_data_path(src.get("data_url", ""), campaign_id)
                if path and _os.path.isfile(path):
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            json_realtime = _json.load(f)
                    except Exception:
                        json_realtime = None
                try:
                    _db.init_db()
                    realtime = _db.load_realtime(campaign_id, sid, high_target=high_target)
                except Exception:
                    realtime = None
                # 本地采集以 JSON 为准：DB 为空或落后时用 JSON，避免同步空数据覆盖服务器
                if isinstance(json_realtime, dict):
                    jh = len(json_realtime.get("high") or [])
                    dh = len((realtime or {}).get("high") or [])
                    if not realtime or jh > dh:
                        realtime = json_realtime
                elif not realtime:
                    realtime = json_realtime
                if not isinstance(realtime, dict):
                    continue
                fetch(
                    "/api/centers/intent/campaign/sync-data",
                    {
                        "campaign_id": campaign_id,
                        "source_id": sid,
                        "realtime": realtime,
                    },
                )
                print(f"[local_engine] 已同步实时数据到服务器: {campaign_id}/{sid}")
        except Exception as e:
            print(f"[local_engine] 同步实时数据失败: {e}")

    def _start_task(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
        *,
        from_due: bool,
    ) -> dict[str, Any]:
        ttype = task.get("type", "comment")
        if from_due and is_passive_poll_task(ttype) and task.get("run_state") == "scheduled":
            ok, reason = self.runner.on_run_state(platform, account_id, task_id, "running")
        else:
            ok, reason = self.runner.try_run(platform, account_id, task_id, task)
        return _poll_action(
            platform, account_id, task_id, task,
            started=bool(ok),
            reason=reason,
        )

    def run_task(
        self,
        platform: str,
        account_id: str,
        task_id: str,
        *,
        wait: bool = False,
        wait_timeout: float = 3600.0,
    ) -> tuple[bool, str | None]:
        self.reload()
        acc = self.ac.get_account(platform, account_id)
        if not acc:
            return False, f"账号不存在: {platform}/{account_id}"
        task = (acc.get("tasks") or {}).get(task_id)
        if not task:
            return False, f"任务不存在: {task_id}"
        if not is_local_task(task):
            return False, "该任务不是「本地 Mac」运行环境，请在添加任务时选择本地"

        ttype = task.get("type", "comment")
        if is_passive_poll_task(ttype) and task.get("run_state") != "running":
            self.ac.set_task_run_state(platform, account_id, task_id, "running")
            self.reload()
            task = (self.ac.get_account(platform, account_id) or {}).get("tasks", {}).get(task_id) or task

        ok, reason = self.runner.try_run(platform, account_id, task_id, task)
        if wait and ok:
            self._wait_until_done(platform, account_id, task_id, wait_timeout)
        return ok, reason

    def _wait_until_done(
        self, platform: str, account_id: str, task_id: str, timeout: float
    ) -> None:
        key = (platform, account_id, task_id)
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.runner._lock:
                if key not in self.runner._running:
                    return
            time.sleep(0.5)

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "workspace": WORKSPACE,
            "heartbeat": read_heartbeat(),
            "local_tasks": count_local_tasks(self.ac),
            "runner": self.runner.status(),
        }
