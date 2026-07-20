"""Cron 表达式计算下次执行时间（5 段：分 时 日 月 周）。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable


def _expand_part(part: str, min_v: int, max_v: int) -> set[int]:
    part = (part or "*").strip()
    if part == "*":
        return set(range(min_v, max_v + 1))
    out: set[int] = set()
    for seg in part.split(","):
        seg = seg.strip()
        if not seg:
            continue
        step = 1
        if "/" in seg:
            base, step_s = seg.split("/", 1)
            try:
                step = max(1, int(step_s))
            except ValueError:
                step = 1
        else:
            base = seg
        if base == "*":
            vals = range(min_v, max_v + 1, step)
        elif "-" in base:
            a, b = base.split("-", 1)
            try:
                lo, hi = int(a), int(b)
            except ValueError:
                continue
            lo = max(min_v, lo)
            hi = min(max_v, hi)
            vals = range(lo, hi + 1, step)
        else:
            try:
                n = int(base)
            except ValueError:
                continue
            if min_v <= n <= max_v:
                vals = [n]
            else:
                vals = []
        for v in vals:
            if min_v <= v <= max_v:
                out.add(v)
    return out or set(range(min_v, max_v + 1))


def _dom_matches(dom_set: set[int], dt: datetime) -> bool:
    if not dom_set or len(dom_set) >= 31:
        return True
    return dt.day in dom_set


def _dow_matches(dow_set: set[int], dt: datetime) -> bool:
    """cron 周：0/7=周日 … 6=周六；datetime.weekday() 周一=0。"""
    if not dow_set or len(dow_set) >= 7:
        return True
    cron_dow = (dt.weekday() + 1) % 7  # Mon=1 … Sun=0
    return cron_dow in dow_set


def cron_matches(cron_expr: str, dt: datetime) -> bool:
    parts = cron_expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"需要 5 段 cron 表达式，当前 {len(parts)} 段")
    mins = _expand_part(parts[0], 0, 59)
    hours = _expand_part(parts[1], 0, 23)
    dom = _expand_part(parts[2], 1, 31)
    months = _expand_part(parts[3], 1, 12)
    dow = _expand_part(parts[4], 0, 7)
    if 7 in dow:
        dow.add(0)
    return (
        dt.minute in mins
        and dt.hour in hours
        and dt.month in months
        and _dom_matches(dom, dt)
        and _dow_matches(dow, dt)
    )


def next_cron_run(
    cron_expr: str,
    base: datetime | None = None,
    *,
    max_minutes: int = 366 * 24 * 60,
) -> datetime:
    """返回严格晚于 base 的下一次 cron 触发时刻（本地时间）。"""
    base = base or datetime.now()
    cur = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(max_minutes):
        if cron_matches(cron_expr, cur):
            return cur
        cur += timedelta(minutes=1)
    raise ValueError(f"无法在 {max_minutes} 分钟内匹配 cron: {cron_expr}")


def compute_task_next_run(task: dict, *, base: datetime | None = None) -> str | None:
    """按任务 run_mode 与 schedule 计算 next_run ISO 字符串。"""
    from centers.accounts.task_state import get_run_mode, is_cron_task, is_hook_task

    if is_hook_task(task):
        return None
    schedule = task.get("schedule") or {}
    base = base or datetime.now()
    if is_cron_task(task):
        cron = (schedule.get("cron") or "").strip()
        if not cron:
            return None
        try:
            return next_cron_run(cron, base).isoformat()
        except Exception:
            return None
    every = schedule.get("every")
    if every is None:
        return None
    try:
        sec = max(1, int(every))
    except (TypeError, ValueError):
        sec = 3600
    return (base + timedelta(seconds=sec)).isoformat()


def validate_cron(expr: str) -> tuple[bool, str | None]:
    expr = (expr or "").strip()
    parts = expr.split()
    if len(parts) != 5:
        return False, "请使用 5 段 cron（分 时 日 月 周），例如 0 9 * * *"
    try:
        next_cron_run(expr, datetime.now())
        return True, None
    except Exception as e:
        return False, str(e)
