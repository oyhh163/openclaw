"""账号任务运行状态：idle / running / paused / scheduled。"""

from __future__ import annotations

from datetime import datetime

PASSIVE_POLL_TASK_TYPES = frozenset({"reply_comment", "reply_dm"})
REPLY_TASK_TYPES = frozenset({"reply", "reply_comment", "reply_dm"})

# 全平台账号中心不再提供「搜索」「拉取通知」任务
DISALLOWED_ACCOUNT_TASK_TYPES = frozenset({"search", "reply"})


def is_task_type_allowed(platform: str, task_type: str) -> bool:
    del platform  # 全平台统一规则
    return task_type not in DISALLOWED_ACCOUNT_TASK_TYPES

# 任务运行方式：manual=手动/间隔（原逻辑）；cron=Cron 定时；hook=Skill 钩子
TASK_RUN_MODES = frozenset({"manual", "cron", "hook"})

TASK_RUN_MODE_LABELS = {
    "manual": "手动执行",
    "cron": "Cron 定时",
    "hook": "Skill 钩子",
}

# 兼容旧数据
_RUN_MODE_ALIASES = {
    "scheduled": "manual",
    "interval": "manual",
}

# idle: 空闲；running: 运行中；paused: 已暂停；scheduled: 定时待命（预留）
TASK_RUN_STATES = frozenset({"idle", "running", "paused", "scheduled"})

TASK_RUN_STATE_LABELS = {
    "idle": "空闲",
    "running": "运行中",
    "paused": "已暂停",
    "scheduled": "定时待命",
}


def is_passive_poll_task(task_type: str) -> bool:
    return task_type in PASSIVE_POLL_TASK_TYPES


def is_reply_task(task_type: str) -> bool:
    return task_type in REPLY_TASK_TYPES


def _parse_hhmm(value: str) -> tuple[int, int]:
    parts = str(value or "00:00").strip().split(":")
    try:
        hour = int(parts[0]) % 24
    except (TypeError, ValueError):
        hour = 0
    try:
        minute = int(parts[1]) if len(parts) > 1 else 0
    except (TypeError, ValueError):
        minute = 0
    return hour, min(59, max(0, minute))


def get_active_hours(task: dict) -> dict:
    hours = (task.get("config") or {}).get("active_hours") or {}
    return {
        "start": hours.get("start") or "09:00",
        "end": hours.get("end") or "22:00",
        "tz": hours.get("tz") or "Asia/Shanghai",
    }


def active_hours_label(task: dict) -> str:
    hours = get_active_hours(task)
    return f"{hours['start']}–{hours['end']}"


def is_within_active_hours(task: dict, now: datetime | None = None) -> bool:
    """回复类任务是否在生效时间段内。未配置 active_hours 时视为全天有效。"""
    config = task.get("config") or {}
    hours = config.get("active_hours")
    if not hours:
        return True

    start = hours.get("start")
    end = hours.get("end")
    if not start or not end:
        return True

    now = now or datetime.now()
    cur = now.hour * 60 + now.minute
    sh, sm = _parse_hhmm(start)
    eh, em = _parse_hhmm(end)
    start_mins = sh * 60 + sm
    end_mins = eh * 60 + em

    if start_mins <= end_mins:
        return start_mins <= cur <= end_mins
    return cur >= start_mins or cur <= end_mins


def normalize_task_run_state(task: dict) -> dict:
    """补齐 run_state，并与 enabled 对齐（被动回复任务以 run_state 为准）。"""
    task_type = task.get("type", "")
    state = task.get("run_state")

    if state not in TASK_RUN_STATES:
        if is_passive_poll_task(task_type):
            state = "running" if task.get("enabled") else "idle"
        else:
            state = "running" if task.get("enabled") else "idle"
        task["run_state"] = state

    if is_passive_poll_task(task_type):
        task["enabled"] = state in ("running", "scheduled")
    elif "enabled" not in task:
        task["enabled"] = state == "running"

    return task


def task_is_actively_running(task: dict) -> bool:
    return normalize_task_run_state(dict(task)).get("run_state") == "running"


def get_run_mode(task: dict) -> str:
    """manual | cron | hook，默认 manual（兼容旧 scheduled）。"""
    mode = task.get("run_mode") or (task.get("config") or {}).get("run_mode") or "manual"
    mode = str(mode).strip()
    mode = _RUN_MODE_ALIASES.get(mode, mode)
    return mode if mode in TASK_RUN_MODES else "manual"


def is_manual_task(task: dict) -> bool:
    return get_run_mode(task) == "manual"


def is_cron_task(task: dict) -> bool:
    return get_run_mode(task) == "cron"


def is_hook_task(task: dict) -> bool:
    return get_run_mode(task) == "hook"


def is_scheduled_task(task: dict) -> bool:
    """兼容旧名：指 cron 定时任务。"""
    return is_cron_task(task)


def get_task_hook_id(task: dict) -> str:
    return str((task.get("config") or {}).get("hook_id") or "")


def ensure_task_hook_id(task: dict) -> str:
    """为钩子模式任务生成稳定的 hook_id。"""
    import secrets

    config = task.setdefault("config", {})
    hook_id = config.get("hook_id")
    if not hook_id:
        hook_id = f"hook_{secrets.token_hex(8)}"
        config["hook_id"] = hook_id
    task["run_mode"] = "hook"
    return hook_id
