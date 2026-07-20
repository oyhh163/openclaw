"""抖音主动私信扫描、审核后发送及命令行验证入口。"""

from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime
from typing import Any

from platforms.douyin.active_dm_collector import ActiveDmCollector
from platforms.douyin.active_dm_sender import ActiveDmSender
from platforms.douyin.active_dm_store import ActiveDmStore
from platforms.douyin.active_dm_strategy import ActiveDmStrategy
from platforms.douyin.cdp_session import BrowserOperationLease


def _log(ctx: dict[str, Any], level: str, phase: str, message: str, extra: dict | None = None) -> None:
    print(f"[active_dm] {phase}: {message}", flush=True)
    try:
        from centers.tasks.task_log import append
        config = ctx.get("config") or {}
        append(
            ctx.get("platform", "douyin"),
            ctx.get("account_id", ""),
            ctx.get("task_id") or config.get("task_id", ""),
            level,
            phase,
            message,
            extra,
        )
    except Exception:
        pass


def _port(session: Any, config: dict[str, Any]) -> int:
    meta = getattr(session, "meta", None) or {}
    return int(meta.get("cdp_port") or config.get("cdp_port") or 9242)


def _stopped(session: Any) -> bool:
    check = getattr(session, "check_stop", None)
    return bool(check and check())


def _scan_config(ctx: dict[str, Any], business: dict[str, Any]) -> dict[str, Any]:
    config = ctx.get("config") or {}
    result = {
        "owner_id": str(config.get("owner_id") or ctx.get("owner_id") or "admin"),
        "account_id": str(ctx.get("account_id") or config.get("account_id") or ""),
        "project_id": str(config.get("project_id") or business.get("project_id") or ""),
        "campaign_id": str(config.get("intent_campaign_id") or ""),
        "scope": str(config.get("work_scope") or "recent"),
        "selected_ids": config.get("work_ids") or config.get("selected_work_ids") or [],
        "recent_count": int(config.get("recent_count") or 1),
        "dry_run": bool(config.get("dry_run")),
    }
    required = [key for key in ("account_id", "project_id", "campaign_id") if not result[key]]
    if required:
        raise ValueError(f"active_dm_config_missing:{','.join(required)}")
    return result


def _collect_scope(
    collector: ActiveDmCollector,
    port: int,
    config: dict[str, Any],
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], list[dict[str, Any]]]]]:
    with BrowserOperationLease(port):
        profile, works = collector.collect_works()
        selected = collector.select_works(
            works,
            config["scope"],
            selected_ids=config["selected_ids"],
            recent_count=config["recent_count"],
        )
    collected = []
    for work in selected:
        with BrowserOperationLease(port):
            comments = collector.collect_comments(work, profile["sec_uid"])
        collected.append((work, comments))
    return profile, collected


def run_scan(session: Any, business: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    config = _scan_config(ctx, business)
    port = _port(session, ctx.get("config") or {})
    strategy = ActiveDmStrategy()
    context = strategy.load_context(
        config["campaign_id"], config["project_id"], config["owner_id"]
    )
    collector = ActiveDmCollector(port)
    profile, collected = _collect_scope(collector, port, config)
    raw_count = sum(len(comments) for _, comments in collected)
    if config["dry_run"]:
        output = [{"work": work, "comments": comments} for work, comments in collected]
        print(json.dumps({"profile": profile, "items": output}, ensure_ascii=False, indent=2))
        return {"success": True, "dry_run": True, "works": len(collected), "comments": raw_count}

    store = ActiveDmStore()
    seen_users: set[str] = set()
    stats = {"works": len(collected), "comments": raw_count, "duplicates": 0,
             "rejected": 0, "candidates": 0, "strategy_errors": 0}
    task_id = str(ctx.get("task_id") or "")
    for work, comments in collected:
        for comment in comments:
            if _stopped(session):
                break
            sec_uid = str(comment.get("sec_uid") or "")
            if sec_uid in seen_users:
                stats["duplicates"] += 1
                continue
            seen_users.add(sec_uid)
            result = strategy.judge(
                context,
                str(comment.get("comment_text") or ""),
                str(comment.get("nickname") or ""),
                str(work.get("desc") or ""),
            )
            if result.error:
                stats["strategy_errors"] += 1
            if not result.eligible:
                stats["rejected"] += 1
                continue
            candidate_id = store.upsert_candidate({
                "owner_id": config["owner_id"], "platform": "douyin",
                "account_id": config["account_id"], "campaign_id": config["campaign_id"],
                "project_id": config["project_id"], "task_id": task_id,
                "work_id": work.get("aweme_id"), "work_type": work.get("work_type"),
                "work_desc": work.get("desc"), "comment_id": comment.get("comment_id"),
                "comment_text": comment.get("comment_text"), "sec_uid": sec_uid,
                "nickname": comment.get("nickname"),
                "relation_type": comment.get("relation_type", "unknown"),
                "intent_level": result.intent_level, "intent_score": result.intent_score,
                "intent_reason": result.intent_reason, "business_topic": result.business_topic,
                "draft": result.draft,
            })
            store.append_event(config["owner_id"], candidate_id, "scanned", task_id,
                               {"work_id": work.get("aweme_id")})
            stats["candidates"] += 1
    _log(ctx, "info", "scan", f"主动私信扫描完成: {stats}", stats)
    return {"success": True, **stats}


def _send_config(ctx: dict[str, Any], business: dict[str, Any]) -> dict[str, Any]:
    config = ctx.get("config") or {}
    ids = config.get("candidate_ids") or []
    if isinstance(ids, str):
        ids = [value.strip() for value in ids.split(",") if value.strip()]
    result = {
        "owner_id": str(config.get("owner_id") or ctx.get("owner_id") or "admin"),
        "account_id": str(ctx.get("account_id") or config.get("account_id") or ""),
        "project_id": str(config.get("project_id") or business.get("project_id") or ""),
        "campaign_id": str(config.get("intent_campaign_id") or ""),
        "candidate_ids": [int(value) for value in ids],
        "outside_window_confirmed": config.get("outside_window_confirmed") is True,
    }
    if not result["account_id"] or not result["project_id"] or not result["campaign_id"]:
        raise ValueError("active_dm_send_config_missing")
    if not result["candidate_ids"]:
        raise ValueError("active_dm_candidate_ids_required")
    return result


def run_send(session: Any, business: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    config = _send_config(ctx, business)
    current_hour = datetime.now().hour
    outside_window = not 10 <= current_hour < 22
    if outside_window and not config["outside_window_confirmed"]:
        return {
            "success": False,
            "error": "active_dm_outside_time_window",
            "message": "当前不在主动私信发送时段（10:00-22:00）",
        }
    store = ActiveDmStore()
    sent_today = store.sent_today(config["owner_id"], config["account_id"])
    remaining = max(0, 3 - sent_today)
    if not remaining:
        return {"success": False, "error": "active_dm_daily_limit_reached", "sent_today": sent_today}
    sender = ActiveDmSender(_port(session, ctx.get("config") or {}))
    task_id = str(ctx.get("task_id") or "")
    if outside_window:
        _log(
            ctx,
            "warn",
            "risk_override",
            f"用户已确认本次在建议时段外发送，当前小时: {current_hour}",
            {"window": "10:00-22:00", "current_hour": current_hour},
        )
    results = []
    uncertain_count = 0
    ids = config["candidate_ids"][:remaining]
    for index, candidate_id in enumerate(ids):
        if _stopped(session):
            break
        candidate = store.get(config["owner_id"], candidate_id)
        if not candidate or candidate.get("account_id") != config["account_id"]:
            results.append({"id": candidate_id, "status": "failed", "error": "candidate_not_owned"})
            continue
        if candidate.get("campaign_id") != config["campaign_id"]:
            results.append({"id": candidate_id, "status": "failed", "error": "candidate_campaign_mismatch"})
            continue
        if outside_window:
            store.append_event(
                config["owner_id"],
                candidate_id,
                "outside_window_confirmed",
                task_id,
                {"window": "10:00-22:00", "current_hour": current_hour},
            )
        claimed = store.claim_approved(config["owner_id"], [candidate_id], task_id)
        if not claimed:
            results.append({"id": candidate_id, "status": "failed", "error": "candidate_not_approved"})
            continue
        try:
            outcome = sender.send(claimed[0], task_id=task_id)
        except Exception as exc:
            outcome = {
                "status": "uncertain",
                "error": "active_dm_sender_exception",
                "exception": f"{type(exc).__name__}: {exc}",
            }
            _log(
                ctx,
                "error",
                "send",
                f"主动私信发送器异常，已标记待核实: {type(exc).__name__}: {exc}",
            )
        status = str(outcome.get("status") or "failed")
        target_status = status if status in {"sent", "failed", "uncertain", "blocked"} else "failed"
        store.transition(config["owner_id"], candidate_id, target_status, task_id, outcome)
        results.append({"id": candidate_id, **outcome})
        uncertain_count = uncertain_count + 1 if status == "uncertain" else 0
        if status == "blocked" or uncertain_count >= 2:
            break
        if index < len(ids) - 1 and not _stopped(session):
            delay = random.uniform(60, 180)
            _log(ctx, "info", "cooldown", f"等待 {delay:.0f} 秒后处理下一位候选")
            time.sleep(delay)
    sent = sum(1 for item in results if item.get("status") == "sent")
    _log(ctx, "info", "send", f"主动私信发送完成: 确认成功 {sent}/{len(results)}")
    return {"success": sent > 0, "sent": sent, "results": results, "sent_today": sent_today + sent}


def _main() -> None:
    parser = argparse.ArgumentParser(description="抖音主动私信功能验证")
    parser.add_argument("--mode", choices=("scan", "prepare-only"), required=True)
    parser.add_argument("--port", type=int, default=9242)
    parser.add_argument("--scope", choices=("selected", "recent", "all"), default="recent")
    parser.add_argument("--work-id", action="append", default=[])
    parser.add_argument("--recent-count", type=int, default=1)
    parser.add_argument("--candidate-id", type=int)
    parser.add_argument("--owner-id", default="admin")
    args = parser.parse_args()
    if args.mode == "scan":
        collector = ActiveDmCollector(args.port)
        with BrowserOperationLease(args.port):
            profile, works = collector.collect_works()
            selected = collector.select_works(works, args.scope, args.work_id, args.recent_count)
        output = []
        for work in selected:
            with BrowserOperationLease(args.port):
                output.append({"work": work, "comments": collector.collect_comments(work, profile["sec_uid"])})
        print(json.dumps({"profile": profile, "items": output}, ensure_ascii=False, indent=2))
        return
    candidate = ActiveDmStore().get(args.owner_id, int(args.candidate_id or 0))
    if not candidate:
        raise SystemExit("candidate_not_found")
    print(json.dumps(ActiveDmSender(args.port).send(candidate, prepare_only=True), ensure_ascii=False))


if __name__ == "__main__":
    _main()
