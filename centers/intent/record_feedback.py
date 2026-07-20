"""意向明细记录的人工反馈（是否搜到用户、是否回复、是否成单）。"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Any

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_UNSET = object()


def _now_iso() -> str:
    return datetime.now().isoformat()


def _feedback_path(campaign_id: str, source_id: str = "main") -> str:
    sid = source_id or "main"
    return os.path.join(_DATA_DIR, campaign_id, f"record_feedback_{sid}.json")


def _load_file(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {"version": 1, "records": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "records" in data:
            return data
    except Exception:
        pass
    return {"version": 1, "records": {}}


def _save_file(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data["updated_at"] = _now_iso()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def make_record_key(record: dict[str, Any], tier: str = "") -> str:
    """为采集记录生成稳定 key。"""
    parts = [
        str(record.get("user_id") or record.get("unique_id") or record.get("sec_uid") or ""),
        str(record.get("content") or record.get("text") or record.get("comment") or ""),
        str(record.get("search_keyword") or ""),
        str(record.get("note_id") or record.get("video_id") or record.get("aweme_id") or ""),
        str(record.get("red_id") or ""),
        tier or "",
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def load_feedback(campaign_id: str, source_id: str = "main") -> dict[str, dict[str, Any]]:
    data = _load_file(_feedback_path(campaign_id, source_id))
    return dict(data.get("records") or {})


def get_record_feedback(
    campaign_id: str, record_key: str, source_id: str = "main"
) -> dict[str, Any] | None:
    return load_feedback(campaign_id, source_id).get(record_key)


def update_record_feedback(
    campaign_id: str,
    record_key: str,
    *,
    source_id: str = "main",
    user_found: Any = _UNSET,
    has_replied: Any = _UNSET,
    converted: Any = _UNSET,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = _feedback_path(campaign_id, source_id)
    data = _load_file(path)
    records = data.setdefault("records", {})
    entry = dict(records.get(record_key) or {})

    def _set_bool(field: str, val: Any) -> None:
        if val is _UNSET:
            return
        if val is None:
            entry.pop(field, None)
        else:
            entry[field] = bool(val)

    _set_bool("user_found", user_found)
    _set_bool("has_replied", has_replied)
    _set_bool("converted", converted)
    entry["updated_at"] = _now_iso()
    if snapshot:
        entry["snapshot"] = {
            k: snapshot.get(k)
            for k in (
                "nickname",
                "user_display",
                "user_id",
                "content",
                "text",
                "search_keyword",
                "score",
                "source_platform",
            )
            if snapshot.get(k) is not None
        }
    records[record_key] = entry
    _save_file(path, data)
    return entry


def merge_feedback(record: dict[str, Any], feedback: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(record)
    if not feedback:
        return out
    if "user_found" in feedback:
        out["user_found"] = feedback["user_found"]
    if "has_replied" in feedback:
        out["has_replied"] = feedback["has_replied"]
    if "converted" in feedback:
        out["converted"] = feedback["converted"]
    return out


def compute_feedback_stats(
    realtime: dict[str, Any],
    feedback_map: dict[str, dict[str, Any]],
    *,
    tier: str | None = None,
) -> dict[str, Any]:
    """统计搜到/回复/成单（可按当前分级）。"""
    tiers = [tier] if tier else ("high", "medium", "low", "possible")
    total = 0
    user_found = 0
    replied = 0
    converted = 0
    marked_user_found = 0
    marked_reply = 0
    marked_convert = 0

    for t in tiers:
        for rec in realtime.get(t) or []:
            total += 1
            key = make_record_key(rec, t)
            fb = feedback_map.get(key) or {}
            uf = fb.get("user_found")
            hr = fb.get("has_replied")
            cv = fb.get("converted")
            if uf is not None:
                marked_user_found += 1
                if uf is True:
                    user_found += 1
            if hr is not None:
                marked_reply += 1
                if hr is True:
                    replied += 1
            if cv is not None:
                marked_convert += 1
                if cv is True:
                    converted += 1

    return {
        "total": total,
        "user_found": user_found,
        "replied": replied,
        "converted": converted,
        "marked_user_found": marked_user_found,
        "marked_reply": marked_reply,
        "marked_convert": marked_convert,
        "user_found_rate": round(user_found / total, 3) if total else 0,
        "reply_rate": round(replied / total, 3) if total else 0,
        "convert_rate": round(converted / total, 3) if total else 0,
        "user_found_rate_marked": round(user_found / marked_user_found, 3) if marked_user_found else 0,
        "reply_rate_marked": round(replied / marked_reply, 3) if marked_reply else 0,
        "convert_rate_marked": round(converted / marked_convert, 3) if marked_convert else 0,
    }


def _is_fully_marked(fb: dict[str, Any]) -> bool:
    return (
        fb.get("user_found") is not None
        and fb.get("has_replied") is not None
        and fb.get("converted") is not None
    )


def compute_marking_progress(
    realtime: dict[str, Any],
    feedback_map: dict[str, dict[str, Any]],
    *,
    tier: str | None = None,
) -> dict[str, Any]:
    tiers = [tier] if tier else ("high", "medium", "low", "possible")
    total = 0
    marked_complete = 0
    for t in tiers:
        for rec in realtime.get(t) or []:
            total += 1
            key = make_record_key(rec, t)
            fb = feedback_map.get(key) or {}
            if _is_fully_marked(fb):
                marked_complete += 1
    unmarked = max(0, total - marked_complete)
    return {
        "total": total,
        "marked_complete": marked_complete,
        "unmarked": unmarked,
        "progress_pct": round(marked_complete / total * 100, 1) if total else 0,
        "ready": total > 0 and marked_complete == total,
    }


_TIER_HUMAN_LABEL = {
    "high": "高意向",
    "medium": "中意向",
    "low": "低意向",
    "possible": "可能",
}


def collect_feedback_samples(
    realtime: dict[str, Any],
    feedback_map: dict[str, dict[str, Any]],
    *,
    only_complete: bool = True,
    tier: str | None = None,
) -> list[dict[str, Any]]:
    from centers.intent.csv_import import normalize_feedback_record

    tiers = [tier] if tier else ("high", "medium", "low", "possible")
    records: list[dict[str, Any]] = []
    for t in tiers:
        for rec in realtime.get(t) or []:
            key = make_record_key(rec, t)
            fb = feedback_map.get(key) or {}
            if only_complete and not _is_fully_marked(fb):
                continue
            if not only_complete and not fb:
                continue
            snap = fb.get("snapshot") or {}
            content = (
                rec.get("content")
                or rec.get("text")
                or rec.get("comment")
                or snap.get("content")
                or snap.get("text")
                or ""
            )
            if t in ("high", "medium"):
                has_intent: bool | None = True
            elif t == "low":
                has_intent = False if fb.get("converted") is False else None
            else:
                has_intent = True if fb.get("converted") is True else None
            row = {
                "content": content,
                "text": content,
                "search_keyword": rec.get("search_keyword") or snap.get("search_keyword") or "",
                "score": rec.get("score") if rec.get("score") is not None else snap.get("score"),
                "user_found": fb.get("user_found"),
                "has_replied": fb.get("has_replied"),
                "has_intent": has_intent,
                "converted": fb.get("converted"),
                "human_label": _TIER_HUMAN_LABEL.get(t, t),
                "tier": t,
                "record_key": key,
                "source_platform": rec.get("source_platform") or snap.get("source_platform") or "",
                "intent_reason": rec.get("intent_reason") or "",
            }
            records.append(normalize_feedback_record(row))
    return records
