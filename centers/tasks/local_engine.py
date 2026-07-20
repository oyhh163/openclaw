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

_OPENCLAW_CODE_REV = "20260610-executor2"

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


def _launcher_node_context() -> dict[str, Any]:
    """读取本地控制器的 node_id / Chrome 信息，用于任务租约。"""
    path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    ctx: dict[str, Any] = {
        "node_id": "",
        "launcher_pid": os.getpid(),
        "chrome_pid": 0,
        "cdp_port": 9222,
        "host_label": "",
    }
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        ctx["node_id"] = str(cfg.get("node_id") or "").strip()
        ctx["cdp_port"] = int(cfg.get("cdp_port") or os.environ.get("OPENCLAW_CDP_PORT") or 9222)
        ctx["chrome_pid"] = int(cfg.get("last_chrome_pid") or 0)
    except Exception:
        pass
    try:
        import socket

        ctx["host_label"] = socket.gethostname()
    except Exception:
        pass
    return ctx


def _load_launcher_config() -> dict:
    path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _apply_pending_task_config_overlay(config: dict) -> dict:
    """控制面板 pending 任务与服务器 task 不一致时，以 pending 为准写入采集配置。"""
    cfg = _load_launcher_config()
    pending_cid = str(cfg.get("pending_campaign_id") or "").strip()
    if not pending_cid:
        return config

    server_cid = str(
        config.get("intent_campaign_id") or config.get("campaign_id") or ""
    ).strip()
    if server_cid and server_cid == pending_cid:
        return config

    config["campaign_id"] = pending_cid
    config["intent_campaign_id"] = pending_cid
    pending_sid = str(cfg.get("pending_source_id") or config.get("source_id") or "xiaohongshu").strip()
    if pending_sid:
        config["source_id"] = pending_sid
    pending_vid = str(cfg.get("pending_vocab_id") or "").strip()
    if pending_vid:
        config["vocab_id"] = pending_vid
    try:
        target = int(cfg.get("pending_high_target") or 0)
    except (TypeError, ValueError):
        target = 0
    if target > 0:
        config["high_target"] = target
    cached = _launcher_cached_vocab()
    if cached and cached.get("search_keywords"):
        config["_task_vocab"] = cached
        config["_vocab_keywords"] = list(cached.get("search_keywords") or [])
    if server_cid and server_cid != pending_cid:
        print(
            f"[local_engine] 任务活动已切换: {server_cid} -> {pending_cid} "
            f"(以控制面板 pending 为准)"
        )
    return config


def _effective_campaign_id(config: dict) -> str:
    cfg = _apply_pending_task_config_overlay(dict(config))
    return str(cfg.get("intent_campaign_id") or cfg.get("campaign_id") or "").strip()


def _launcher_cached_vocab() -> dict | None:
    """返回控制面板已确认的词库；8890 网页跳转时由 launcher 自动写入 confirmed_task_vocab。"""
    path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        pending_vid = str(cfg.get("pending_vocab_id") or "").strip()
        vocab = cfg.get("confirmed_task_vocab")
        if isinstance(vocab, dict) and vocab.get("search_keywords"):
            confirmed_vid = str(vocab.get("id") or "").strip()
            if pending_vid and confirmed_vid and pending_vid != confirmed_vid:
                return None
            if cfg.get("vocab_confirmed"):
                return vocab
            return vocab
        if not cfg.get("vocab_confirmed"):
            return None
    except Exception:
        pass
    return None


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
        self._stop_events: dict[tuple[str, str, str], threading.Event] = {}
        self._remote_campaign_ids: dict[tuple[str, str, str], str] = {}
        self._panel_log = None

        from centers.accounts.center import get_account_center
        from centers.tasks.runner import AccountTaskRunner

        self.ac = get_account_center()
        self.runner = AccountTaskRunner(self.ac)

    def reload(self) -> None:
        self.ac.reload_from_disk()
        self.runner.sync_account_center(self.ac)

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

        preferred = os.environ.get("OPENCLAW_PENDING_CAMPAIGN_ID", "").strip()
        if not preferred:
            cfg_path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
            try:
                if os.path.isfile(cfg_path):
                    with open(cfg_path, encoding="utf-8") as f:
                        preferred = (json.load(f).get("pending_campaign_id") or "").strip()
            except Exception:
                pass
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
        if vocab.get("search_keywords") and not config.get("_vocab_keywords"):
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
            import urllib.error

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
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                # 同步/日志类 API 失败时不能因此中断采集
                if (
                    "/account/task/log" in path
                    or "/account/task/mark" in path
                    or "/intent/campaign/sync-" in path
                ):
                    try:
                        payload = json.loads(e.read().decode("utf-8"))
                    except Exception:
                        payload = {"success": False, "error": f"HTTP {e.code}"}
                    print(f"[local_engine] API {path} HTTP {e.code}: {payload.get('error', '')}")
                    return payload if isinstance(payload, dict) else {"success": False}
                raise

        try:
            snapshot = fetch("/api/centers/account")
        except urllib.error.URLError as e:
            stats["error"] = str(e)
            write_heartbeat(mode="remote", poll_stats=stats)
            raise

        for platform, account_id, task_id, task in self._iter_remote_tasks(fetch, snapshot):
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
                if not _launcher_cached_vocab():
                    stats["actions"].append({
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "started": False,
                        "reason": "词库未确认，请在控制面板「获取词库」→「确认使用该词库」",
                    })
                    continue
                if self._is_remote_running(key):
                    tcfg = dict(task.get("config") or {})
                    effective_cid = _effective_campaign_id(tcfg)
                    running_cid = self._remote_campaign_ids.get(key, "")
                    if effective_cid and running_cid and effective_cid != running_cid:
                        self._stop_remote_task(key)
                        self._remote_campaign_ids.pop(key, None)
                        if self._panel_log:
                            self._panel_log(
                                f"🔄 活动已切换 ({running_cid} → {effective_cid})，正在重启采集…"
                            )
                    else:
                        stats["actions"].append({
                            "platform": platform,
                            "account_id": account_id,
                            "task_id": task_id,
                            "started": False,
                            "reason": "采集任务已在运行",
                        })
                        continue
                if not _is_cdp_ready():
                    stats["actions"].append({
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "started": False,
                        "reason": "Chrome 未就绪，请先启动并登录",
                    })
                    continue
                node_ctx = _launcher_node_context()
                if not node_ctx.get("node_id"):
                    stats["actions"].append({
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "started": False,
                        "reason": "未注册执行节点，请重启本地控制器",
                    })
                    continue
                tcfg = task.get("config") or {}
                claim = fetch(
                    "/api/centers/local/task-claim",
                    {
                        "node_id": node_ctx["node_id"],
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "campaign_id": tcfg.get("campaign_id") or tcfg.get("intent_campaign_id") or "",
                        "launcher_pid": node_ctx["launcher_pid"],
                        "chrome_pid": node_ctx["chrome_pid"],
                        "cdp_port": node_ctx["cdp_port"],
                        "host_label": node_ctx["host_label"],
                    },
                )
                if not claim.get("success"):
                    holder = claim.get("holder") or {}
                    label = holder.get("host_label") or holder.get("node_id") or "其他电脑"
                    ip = holder.get("client_ip") or ""
                    reason = claim.get("error") or f"任务已由 {label} 执行"
                    if ip:
                        reason = f"{reason} ({ip})"
                    stats["actions"].append({
                        "platform": platform,
                        "account_id": account_id,
                        "task_id": task_id,
                        "started": False,
                        "reason": reason,
                    })
                    continue
                action = self._schedule_remote_run(fetch, platform, account_id, task_id, task)
                stats["actions"].append(action)
                if action.get("started"):
                    stats["started"] += 1
                else:
                    stats["skipped"] += 1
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

    def set_panel_log(self, fn) -> None:
        self._panel_log = fn if callable(fn) else None

    def restart_all_acquisition_threads(self) -> int:
        """停止所有后台采集线程，下一轮 poll 会用最新代码/词库重启。"""
        import threading

        with self._remote_lock:
            keys = list(self._remote_threads.keys())
        for key in keys:
            self._stop_remote_task(key)
        return len(keys)

    def stop_remote_workers(self) -> None:
        """与 launcher.stop / binding break 对接。"""
        self.restart_all_acquisition_threads()

    def _stop_remote_task(self, key: tuple[str, str, str]) -> None:
        ev = self._stop_events.get(key)
        if ev:
            ev.set()
        with self._remote_lock:
            thread = self._remote_threads.get(key)
        if thread and thread.is_alive():
            thread.join(timeout=12)

    def _is_remote_running(self, key: tuple[str, str, str]) -> bool:
        with self._remote_lock:
            thread = self._remote_threads.get(key)
            return bool(thread and thread.is_alive())

    def _schedule_remote_run(
        self,
        fetch,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
    ) -> dict[str, Any]:
        import threading

        key = (platform, account_id, task_id)
        if self._is_remote_running(key):
            return {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
                "task_name": task.get("name") or task.get("type") or task_id,
                "started": False,
                "reason": "采集任务已在运行",
            }

        stop_event = threading.Event()
        self._stop_events[key] = stop_event
        tcfg = dict(task.get("config") or {})
        self._remote_campaign_ids[key] = _effective_campaign_id(tcfg)

        def _worker() -> None:
            node_ctx = _launcher_node_context()
            try:
                self._run_one_remote(
                    fetch, platform, account_id, task_id, task, stop_event=stop_event
                )
            except Exception as e:
                err = f"采集线程异常: {e}"
                print(f"[local_engine] {err}")
                if self._panel_log:
                    self._panel_log(f"❌ {err}")
            finally:
                if node_ctx.get("node_id"):
                    try:
                        fetch(
                            "/api/centers/local/task-release",
                            {
                                "node_id": node_ctx["node_id"],
                                "platform": platform,
                                "account_id": account_id,
                                "task_id": task_id,
                            },
                        )
                    except Exception:
                        pass
                with self._remote_lock:
                    self._remote_threads.pop(key, None)
                    self._stop_events.pop(key, None)
                    self._remote_campaign_ids.pop(key, None)

        thread = threading.Thread(
            target=_worker,
            daemon=True,
            name=f"remote-{task_id}",
        )
        with self._remote_lock:
            self._remote_threads[key] = thread
        thread.start()
        return {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "started": True,
            "ok": True,
            "message": "采集已在后台启动",
        }

    @staticmethod
    def _is_due(task: dict) -> bool:
        nxt = task.get("next_run")
        if not nxt:
            return True
        try:
            return datetime.now() >= datetime.fromisoformat(nxt)
        except Exception:
            return False

    def _run_one_remote(
        self,
        fetch,
        platform: str,
        account_id: str,
        task_id: str,
        task: dict,
        *,
        stop_event=None,
    ) -> dict:
        import importlib
        import urllib.parse

        from centers.tasks.center import TaskCenter

        config = dict(task.get("config") or {})
        _apply_pending_task_config_overlay(config)
        config.setdefault("runtime", "local")
        config.setdefault("task_id", task_id)
        cached_vocab = _launcher_cached_vocab()
        if cached_vocab and not config.get("_task_vocab"):
            config["_task_vocab"] = cached_vocab
            config["_vocab_keywords"] = list(cached_vocab.get("search_keywords") or [])
            config.setdefault("vocab_id", cached_vocab.get("id") or "")
        if stop_event is not None:
            config["_acq_stop_event"] = stop_event
        if self._panel_log:
            config["_panel_log"] = self._panel_log
        task_type = str(task.get("type") or "acquisition").strip().lower()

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
            source_id = str(config.get("source_id") or "xiaohongshu").strip() or "xiaohongshu"

            def _sync_now() -> None:
                self._sync_intent_data_to_server(fetch, intent_campaign_id, config)

            def _sync_lead(level: str, item: dict) -> None:
                try:
                    resp = fetch(
                        "/api/centers/intent/campaign/sync-lead",
                        {
                            "campaign_id": intent_campaign_id,
                            "source_id": source_id,
                            "level": level,
                            "lead": item,
                        },
                    )
                    if isinstance(resp, dict) and resp.get("success") is False:
                        err = resp.get("error") or "unknown"
                        print(f"[local_engine] 逐条同步失败 ({level}): {err}")
                        if self._panel_log and level in ("high", "medium", "low"):
                            self._panel_log(f"⚠️ 服务器同步失败 ({level}): {err}")
                except Exception as e:
                    print(f"[local_engine] 逐条同步失败 ({level}): {e}")

            config["_sync_callback"] = _sync_now
            config["_sync_lead_callback"] = _sync_lead
            os.environ.setdefault("OPENCLAW_SERVER", self.server)
        nickname = task.get("_nickname") or account_id

        try:
            acc = fetch("/api/centers/account")
            nickname = (
                (acc.get(platform, {}).get("accounts") or {}).get(account_id, {}).get("nickname")
                or account_id
            )
        except Exception:
            pass

        try:
            pkg = fetch(
                "/api/centers/task-package",
                {"platform": platform, "account_id": account_id, "task_id": task_id},
            )
            if isinstance(pkg, dict) and pkg.get("success"):
                vocab = pkg.get("vocab") or {}
                if isinstance(vocab, dict) and vocab:
                    config["_task_vocab"] = vocab
                    sk = vocab.get("search_keywords") or []
                    if sk:
                        config["_vocab_keywords"] = list(sk)
                task_cfg = (pkg.get("task") or {}).get("config") or {}
                for key in (
                    "vocab_id", "campaign_id", "intent_campaign_id",
                    "source_id", "high_target", "platform",
                ):
                    val = task_cfg.get(key)
                    if val is not None and str(val).strip() != "" and not config.get(key):
                        config[key] = val
                if not config.get("vocab_id"):
                    camp = pkg.get("campaign") or {}
                    vid = (camp.get("vocab_id") or "").strip()
                    if vid:
                        config["vocab_id"] = vid
                if not config.get("_vocab_keywords") and config.get("vocab_id"):
                    try:
                        vdoc = fetch(
                            "/api/centers/vocab?name="
                            + urllib.parse.quote(str(config["vocab_id"]))
                        )
                        if isinstance(vdoc, dict) and not vdoc.get("error"):
                            sk = vdoc.get("search_keywords") or []
                            if sk:
                                config["_vocab_keywords"] = list(sk)
                                config["_task_vocab"] = {
                                    "id": config["vocab_id"],
                                    "name": vdoc.get("name") or config["vocab_id"],
                                    "search_keywords": sk,
                                    "keywords": vdoc.get("keywords") or {},
                                    "ban_keywords": vdoc.get("ban_keywords") or [],
                                    "title_filters": vdoc.get("title_filters") or [],
                                }
                    except Exception as e:
                        print(f"[local_engine] 词库 API 补拉失败: {e}")
                print(
                    f"[local_engine] 任务包词库: {config.get('vocab_id') or '-'} "
                    f"({len(config.get('_vocab_keywords') or [])} 个搜索词)"
                )
        except Exception as e:
            print(f"[local_engine] 任务包预拉取失败: {e}")

        _apply_pending_task_config_overlay(config)

        config.setdefault("task_id", task_id)
        config.setdefault("account_id", account_id)
        config.setdefault("platform", platform)

        # 强制加载最新 acquisition 模块并校验词库，禁止中央空调默认词
        try:
            import platforms.xiaohongshu.tasks.acquisition as acq_mod

            acq_mod = importlib.reload(acq_mod)
            if self._panel_log:
                acq_mod._PANEL_LOG_HOOK = self._panel_log
            test_cfg = dict(config)
            ok_vocab, src = acq_mod._load_vocab_from_task_config(
                test_cfg,
                {"task_id": task_id, "account_id": account_id, "platform": platform},
            )
            has_ctx = bool(
                test_cfg.get("task_id")
                or test_cfg.get("campaign_id")
                or test_cfg.get("vocab_id")
            )
            if not ok_vocab and has_ctx:
                raise RuntimeError(
                    f"未获取到有效词库 (task={task_id}, vocab={test_cfg.get('vocab_id') or '-'})。"
                    "请在控制面板点击「获取词库」。"
                )
            if acq_mod._is_platform_default_keywords(acq_mod.SEARCH_KEYWORDS) and has_ctx:
                raise RuntimeError("禁止使用中央空调默认词库，请在控制面板重新「获取词库」")
            preview = "、".join(acq_mod.SEARCH_KEYWORDS[:3])
            msg = f"词库就绪 ({src}): {len(acq_mod.SEARCH_KEYWORDS)} 词 · {preview}"
            print(f"[local_engine] {msg}")
            if self._panel_log:
                self._panel_log(msg)
            fetch(
                "/api/centers/account/task/log",
                {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "level": "info",
                    "phase": "vocab",
                    "message": msg,
                },
            )
        except Exception as e:
            err = str(e)
            print(f"[local_engine] 词库校验失败: {err}")
            if self._panel_log:
                self._panel_log(f"❌ 词库校验失败: {err}")
            fetch(
                "/api/centers/account/task/log",
                {
                    "platform": platform,
                    "account_id": account_id,
                    "task_id": task_id,
                    "level": "error",
                    "phase": "vocab",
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
        intent_campaign_id = config.get("intent_campaign_id") or config.get("campaign_id")
        if intent_campaign_id:
            try:
                self._sync_intent_data_to_server(fetch, intent_campaign_id, config)
            except Exception as e:
                print(f"[local_engine] 启动前全量同步失败: {e}")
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
        """把本地 DB/JSON 实时快照同步到服务器（JSON 与 DB 取 leads 更多的一方）。"""
        import json as _json
        import os as _os

        def _lead_total(d: dict | None) -> int:
            if not isinstance(d, dict):
                return 0
            return sum(len(d.get(k) or []) for k in ("high", "medium", "low", "possible", "scanned"))

        try:
            from centers.intent.center import IntentCenter, _resolve_data_path
            from centers.intent import db as _db

            source_id = str(config.get("source_id") or "main").strip() or "main"
            high_target = int(config.get("high_target") or 100)
            ic = IntentCenter()
            camp = ic.get_campaign(campaign_id)
            if camp:
                sources = ic._campaign_sources(camp)
                if source_id and source_id != "main":
                    sources = [s for s in sources if str(s.get("id") or "main") == source_id]
            else:
                # remote 模式: 本地 IntentCenter 常无 campaign 元数据, 仍应从 JSON 同步
                data_dir = _os.path.join(WORKSPACE, "centers", "intent", "data", campaign_id)
                sources = [{"id": source_id, "data_url": ""}]
                print(
                    f"[local_engine] 本地无 campaign 元数据, 直接同步 JSON: {campaign_id}/{source_id}"
                )

            for src in sources:
                sid = str(src.get("id") or source_id or "main")
                json_rt = None
                path = _resolve_data_path(src.get("data_url", ""), campaign_id)
                if not path:
                    path = _os.path.join(
                        WORKSPACE,
                        "centers",
                        "intent",
                        "data",
                        campaign_id,
                        f"实时数据_{sid}.json",
                    )
                if path and _os.path.isfile(path):
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            json_rt = _json.load(f)
                    except Exception:
                        json_rt = None
                db_rt = None
                try:
                    _db.init_db()
                    db_rt = _db.load_realtime(campaign_id, sid, high_target=high_target)
                except Exception:
                    db_rt = None
                if _lead_total(json_rt) >= _lead_total(db_rt) and isinstance(json_rt, dict):
                    realtime = json_rt
                    try:
                        _db.sync_realtime_snapshot(campaign_id, sid, json_rt)
                    except Exception:
                        pass
                else:
                    realtime = db_rt or json_rt
                if not isinstance(realtime, dict):
                    continue
                resp = fetch(
                    "/api/centers/intent/campaign/sync-data",
                    {
                        "campaign_id": campaign_id,
                        "source_id": sid,
                        "realtime": realtime,
                    },
                )
                if isinstance(resp, dict) and resp.get("success") is False:
                    print(f"[local_engine] 同步失败: {resp.get('error')}")
                else:
                    print(f"[local_engine] 已同步实时数据到服务器: {campaign_id}/{sid} ({_lead_total(realtime)} leads)")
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
        return {
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "started": bool(ok),
            "reason": reason,
        }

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
