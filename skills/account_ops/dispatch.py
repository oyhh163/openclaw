"""
账号任务 Skill 调度器
=====================
流程：加载业务 → **前置 browser-login** → 执行业务 Skill
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

from skills.account_ops.browser_login import browser_login_session
from skills.account_ops.business import load_business
from skills.account_ops.ops import EXECUTORS


def _log_step(ctx: dict, level: str, phase: str, message: str, extra: dict | None = None) -> None:
    try:
        from centers.tasks.task_log import append

        cfg = ctx.get("config") or {}
        append(
            ctx.get("platform", ""),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            level,
            phase,
            message,
            extra,
        )
    except Exception:
        pass


def _fail(error: str, **extra: Any) -> dict:
    return {"success": False, "error": error, **extra}


def _validate_task_business(
    task_type: str,
    platform: str,
    business: dict,
    config: dict,
) -> str | None:
    """任务类型与关联项目不匹配时提前返回错误，避免白开浏览器。"""
    pid = business.get("project_id") or ""
    sub = business.get("sub_task_id") or ""
    label = business.get("project_name") or pid or "未关联项目"

    if task_type in ("active_dm_scan", "active_dm_send"):
        if platform != "douyin":
            return "主动私信任务仅支持抖音"
        if not pid:
            return "主动私信任务必须关联业务项目"
        if not config.get("intent_campaign_id"):
            return "主动私信任务必须选择意向活动"

    if platform == "xiaohongshu" and task_type == "comment":
        if pid != "comment-ops" and sub != "comment_ops":
            return (
                f"评论任务需关联项目「小红书评论获客」(comment-ops)，"
                f"当前为「{label}」({pid}/{sub or '-'})"
            )
    if platform == "xiaohongshu" and task_type in ("reply_comment", "reply_dm"):
        if pid != "comment-ops" and sub not in ("comment_ops", "reply"):
            return (
                f"被动回复任务需关联项目「小红书评论获客」(comment-ops)，"
                f"当前为「{label}」({pid}/{sub or '-'})"
            )
    if platform == "xiaohongshu" and task_type == "search":
        if pid not in ("central-ac",) and sub not in ("acquisition", "fill_red_ids"):
            return (
                f"搜索/采集任务建议关联 central-ac 项目，当前为「{label}」({pid}/{sub or '-'})"
            )
    if task_type == "publish":
        if pid != "content-creation" and sub not in ("copywriting", "publish"):
            return (
                f"发表任务需关联「观徼科技推广内容创作」(content-creation)，"
                f"当前为「{label}」({pid}/{sub or '-'})"
            )
    return None


def run_account_task(ctx: dict) -> dict:
    task_type = ctx.get("task_type") or ctx.get("type")
    executor = EXECUTORS.get(task_type)
    if not executor:
        return _fail(f"未知任务类型: {task_type}")

    if ctx.get("stop_event") and ctx["stop_event"].is_set():
        return _fail("任务已停止")

    business = load_business(ctx)
    ctx = dict(ctx)
    ctx.setdefault("config", {})
    ctx["config"].setdefault("project_id", business.get("project_id"))
    ctx["config"].setdefault("project_name", business.get("project_name"))
    ctx["config"].setdefault("sub_task_id", business.get("sub_task_id"))
    ctx["config"].setdefault("sub_task_name", business.get("sub_task_name"))
    ctx["config"].setdefault("script", business.get("script"))

    _log_step(
        ctx,
        "info",
        "start",
        f"加载业务: {business.get('project_name') or business.get('project_id')} / {business.get('sub_task_name') or business.get('sub_task_id') or '-'}",
    )

    cfg = ctx.get("config") or {}
    batch_engagement = cfg.get("batch_job") and task_type in (
        "like",
        "collect",
        "follow",
        "page_view",
    )
    mismatch = None if batch_engagement else _validate_task_business(
        task_type, ctx.get("platform", ""), business, cfg
    )
    if mismatch:
        _log_step(ctx, "error", "failed", mismatch)
        return _fail(mismatch, business=business.get("project_name"))

    try:
        with browser_login_session(ctx, business) as session:
            if ctx.get("stop_event") and ctx["stop_event"].is_set():
                _log_step(ctx, "warn", "stop", "任务在登录前被停止")
                return _fail("任务已停止")
            _log_step(
                ctx,
                "info",
                "execute",
                f"执行业务 Skill: {task_type}",
                extra={"skill_phase": "business"},
            )
            result = executor(ctx, session, business)
            if isinstance(result, dict):
                result.setdefault("business", business.get("project_name"))
                result.setdefault("account", session.account_key)
                result.setdefault("steps", ["browser_login", task_type])
            return result
    except Exception as e:
        _log_step(ctx, "error", "failed", f"Skill 异常: {e}")
        return _fail(str(e), business=business.get("project_name"))


def _skill_wrapper(task_type: str):
    def _run(ctx: dict) -> dict:
        merged = dict(ctx)
        merged["task_type"] = task_type
        return run_account_task(merged)
    return _run


SKILL_HANDLERS = {k: _skill_wrapper(k) for k in EXECUTORS}
