"""
意向数据统一入库
=================
所有平台 / 渠道抓取到的 leads，必须经本模块写入 intent.db。

标准流程:
  1. persist_lead()      — 单条 lead 实时入库
  2. persist_snapshot()  — 批量快照入库 (progress + 各级别 leads)
  3. persist_progress()  — 仅更新运行进度

禁止各平台脚本直接 json.dump 实时数据或绕过 DB 写盘。
"""
from __future__ import annotations

import os
from typing import Any

VALID_LEVELS = frozenset({"high", "medium", "low", "possible", "scanned"})


def _db():
    from centers.intent import db as idb
    idb.init_db()
    return idb


def require_context(campaign_id: str, source_id: str) -> tuple[str, str]:
    cid = (campaign_id or os.environ.get("OPENCLAW_CAMPAIGN_ID") or "").strip()
    sid = (source_id or os.environ.get("OPENCLAW_SOURCE_ID") or "").strip()
    if not cid:
        raise ValueError("缺少 campaign_id：采集数据必须绑定意向活动")
    if not sid:
        raise ValueError("缺少 source_id：采集数据必须绑定数据源")
    return cid, sid


def normalize_lead(
    item: dict[str, Any],
    *,
    platform: str = "",
    source_id: str = "",
) -> dict[str, Any]:
    d = dict(item or {})
    plat = (platform or d.get("platform") or d.get("source_platform") or "").strip().lower()
    if plat:
        d["platform"] = plat
        d.setdefault("source_platform", plat)
    d.setdefault("nickname", d.get("username") or d.get("user_display") or "")
    d.setdefault("content", (d.get("text") or d.get("comment") or "")[:500])
    if not d.get("score"):
        d["score"] = float(d.get("ai_score") or d.get("keyword_score") or 0)
    d.setdefault("note_id", str(d.get("video_id") or d.get("aweme_id") or d.get("note_id") or ""))
    d.setdefault("source_post", d.get("feed_title") or d.get("video_title") or d.get("source_post") or "")
    sk = d.get("search_keyword") or d.get("keyword") or ""
    if sk:
        d["search_keyword"] = sk
    if source_id:
        d.setdefault("source_id", source_id)
    return d


def normalize_realtime(data: dict[str, Any], *, platform: str = "") -> dict[str, Any]:
    out = dict(data or {})
    plat = (platform or out.get("platform") or out.get("source_platform") or "").strip().lower()
    if plat:
        out["platform"] = plat
    for level in VALID_LEVELS:
        out.setdefault(level, [])
    out.setdefault("progress", {})
    out.setdefault("logs", out.get("logs") or [])
    out.setdefault("status", out.get("status") or "running")
    return out


def douyin_payload_to_realtime(data: dict[str, Any]) -> dict[str, Any]:
    """抖音 _data 结构 → 标准 realtime 快照。"""
    d = dict(data or {})
    p = dict(d.get("progress") or {})
    return normalize_realtime(
        {
            "status": d.get("status") or "running",
            "updateTime": d.get("updateTime") or "",
            "platform": "douyin",
            "high": list(d.get("high") or []),
            "medium": list(d.get("medium") or []),
            "low": list(d.get("low") or []),
            "possible": list(d.get("possible") or []),
            "scanned": list(d.get("scanned") or []),
            "logs": list(d.get("logs") or []),
            "progress": {
                "round": p.get("round") or 0,
                "highTarget": p.get("highTarget") or 100,
                "highCount": p.get("highCount") or len(d.get("high") or []),
                "mediumCount": p.get("mediumCount") or len(d.get("medium") or []),
                "lowCount": p.get("lowCount") or len(d.get("low") or []),
                "possibleCount": p.get("possibleCount") or len(d.get("possible") or []),
                "scannedCount": len(d.get("scanned") or []),
                "feedsScanned": p.get("feedsScanned") or 0,
                "totalComments": p.get("totalComments") or 0,
                "currentPost": p.get("currentPost") or "",
            },
        },
        platform="douyin",
    )


def persist_lead(
    campaign_id: str,
    source_id: str,
    level: str,
    item: dict[str, Any],
    *,
    platform: str = "",
    push_remote: bool = True,
) -> None:
    cid, sid = require_context(campaign_id, source_id)
    if level not in VALID_LEVELS:
        return
    lead = normalize_lead(item, platform=platform, source_id=sid)
    _db().upsert_lead(cid, sid, level, lead)
    if push_remote and (os.environ.get("OPENCLAW_SERVER") or "").strip():
        try:
            from centers.intent.sync_client import sync_lead_to_server
            sync_lead_to_server(cid, sid, level, lead)
        except Exception as e:
            print(f"[ingest] 远程 lead 同步失败: {e}")


def persist_snapshot(
    campaign_id: str,
    source_id: str,
    realtime: dict[str, Any],
    *,
    platform: str = "",
    push_remote: bool = False,
) -> None:
    cid, sid = require_context(campaign_id, source_id)
    plat = (platform or (realtime or {}).get("platform") or "").strip().lower()
    data = normalize_realtime(realtime, platform=plat)
    for level in VALID_LEVELS:
        normed = []
        for it in data.get(level) or []:
            if isinstance(it, dict):
                normed.append(normalize_lead(it, platform=plat, source_id=sid))
        data[level] = normed
    _db().sync_realtime_snapshot(cid, sid, data)
    if push_remote and (os.environ.get("OPENCLAW_SERVER") or "").strip():
        try:
            from centers.intent.sync_client import sync_realtime_to_server
            sync_realtime_to_server(cid, sid, data)
        except Exception as e:
            print(f"[ingest] 远程快照同步失败: {e}")


def persist_progress(
    campaign_id: str,
    source_id: str,
    *,
    status: str = "running",
    progress: dict[str, Any] | None = None,
    platform: str = "",
) -> None:
    cid, sid = require_context(campaign_id, source_id)
    p = dict(progress or {})
    _db().upsert_run(
        cid,
        sid,
        status=str(status or "running"),
        high_target=int(p.get("highTarget") or 100),
        high_count=int(p.get("highCount") or 0),
        medium_count=int(p.get("mediumCount") or 0),
        low_count=int(p.get("lowCount") or 0),
        possible_count=int(p.get("possibleCount") or 0),
        feeds_scanned=int(p.get("feedsScanned") or 0),
        total_comments=int(p.get("totalComments") or 0),
        round=int(p.get("round") or 0),
        current_post=str(p.get("currentPost") or ""),
    )
