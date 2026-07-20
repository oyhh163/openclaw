"""根据人工验证 / CSV 反馈（是否搜到、是否回复、是否成单）分析并生成词库优化建议"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Callable

from centers.intent.csv_import import normalize_feedback_record


def normalize_human_label(label: str) -> str:
    from centers.intent.csv_import import _normalize_human_label

    return _normalize_human_label(label)


def _text_blob(record: dict[str, Any]) -> str:
    parts = [
        record.get("content"),
        record.get("text"),
        record.get("intent_reason"),
        record.get("reason"),
        record.get("notes"),
        record.get("备注"),
    ]
    return " ".join(str(p) for p in parts if p)


def _extract_candidate_phrases(text: str, min_len: int = 2, max_len: int = 8) -> list[str]:
    if not text:
        return []
    found = re.findall(r"[\u4e00-\u9fff]{2,8}", text)
    return [w for w in found if min_len <= len(w) <= max_len]


def _record_label(rec: dict[str, Any]) -> str:
    """优先使用 CSV 推导的 effective_label，兼容旧 human_label。"""
    eff = (rec.get("effective_label") or "").strip()
    if eff in ("high", "medium", "low", "reject"):
        return eff
    return normalize_human_label(rec.get("human_label") or rec.get("label") or "")


def _bool_stats(records: list[dict[str, Any]], field: str) -> dict[str, Any]:
    yes = sum(1 for r in records if r.get(field) is True)
    no = sum(1 for r in records if r.get(field) is False)
    total = yes + no
    return {
        "yes": yes,
        "no": no,
        "total": total,
        "rate": round(yes / total, 3) if total else 0,
    }


def _phrase_counter(
    records: list[dict[str, Any]],
    predicate: Callable[[dict[str, Any]], bool],
    *,
    limit: int = 10,
    phrase_limit: int = 8,
) -> list[tuple[str, int]]:
    counter: Counter[str] = Counter()
    for rec in records:
        if not predicate(rec):
            continue
        for phrase in _extract_candidate_phrases(_text_blob(rec))[:phrase_limit]:
            counter[phrase] += 1
    return counter.most_common(limit)


def _search_keyword_insights(
    records: list[dict[str, Any]],
    predicate: Callable[[dict[str, Any]], bool],
    *,
    min_total: int = 2,
) -> list[dict[str, Any]]:
    perf: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "hit": 0})
    for rec in records:
        sk = (rec.get("search_keyword") or "").strip()
        if not sk:
            continue
        perf[sk]["total"] += 1
        if predicate(rec):
            perf[sk]["hit"] += 1
    out: list[dict[str, Any]] = []
    for sk, row in sorted(perf.items(), key=lambda x: (-x[1]["hit"] / max(1, x[1]["total"]), -x[1]["total"])):
        total = row["total"]
        if total < min_total:
            continue
        rate = row["hit"] / total
        out.append(
            {
                "search_keyword": sk,
                "total": total,
                "hit": row["hit"],
                "rate": round(rate, 3),
            }
        )
    return out


def _merge_patch(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    merged = {
        "add_ban": list(base.get("add_ban") or []),
        "add_high": dict(base.get("add_high") or {}),
        "add_medium": dict(base.get("add_medium") or {}),
        "add_search": list(base.get("add_search") or []),
    }
    for word in extra.get("add_ban") or []:
        if word not in merged["add_ban"]:
            merged["add_ban"].append(word)
    for word, weight in (extra.get("add_high") or {}).items():
        merged["add_high"].setdefault(word, weight)
    for word, weight in (extra.get("add_medium") or {}).items():
        if word not in merged["add_high"]:
            merged["add_medium"].setdefault(word, weight)
    for word in extra.get("add_search") or []:
        if word not in merged["add_search"]:
            merged["add_search"].append(word)
    return merged


def _analyze_user_found_dimension(
    records: list[dict[str, Any]],
    *,
    existing_high: set[str],
    existing_medium: set[str],
    existing_ban: set[str],
    existing_search: set[str],
) -> dict[str, Any]:
    stats = _bool_stats(records, "user_found")
    found = [r for r in records if r.get("user_found") is True]
    not_found = [r for r in records if r.get("user_found") is False]

    top_yes = _phrase_counter(records, lambda r: r.get("user_found") is True)
    top_no = _phrase_counter(records, lambda r: r.get("user_found") is False)
    search_insights = _search_keyword_insights(records, lambda r: r.get("user_found") is True)

    add_search = [
        row["search_keyword"]
        for row in search_insights
        if row["rate"] >= 0.5 and row["search_keyword"] not in existing_search
    ][:5]
    add_high: dict[str, float] = {}
    for phrase, count in top_yes[:8]:
        if phrase not in existing_high and count >= 1:
            add_high[phrase] = 0.85
    add_ban = [
        phrase
        for phrase, count in top_no[:12]
        if count >= 2 and phrase not in existing_ban and phrase not in existing_high
    ][:6]

    recommendations: list[str] = []
    if stats["total"]:
        recommendations.append(
            f"搜到率 {int(stats['rate'] * 100)}%（{stats['yes']}/{stats['total']}），"
            + ("偏低时需优化搜索词与用户识别词" if stats["rate"] < 0.5 else "可强化高搜到率搜索词与命中词")
        )
    if not_found:
        recommendations.append(
            f"未搜到 {stats['no']} 条：检查评论关键词是否过宽导致难以定位用户，或搜索词覆盖不足"
        )
    if add_search:
        recommendations.append(f"建议新增 {len(add_search)} 个高搜到率搜索词")
    if add_ban:
        recommendations.append(f"从未搜到样本提取 {len(add_ban)} 个需复核/排除词")

    return {
        "key": "user_found",
        "label": "是否搜到",
        "stats": stats,
        "recommendations": recommendations,
        "top_yes_phrases": top_yes,
        "top_no_phrases": top_no,
        "search_insights": search_insights[:8],
        "patch": {
            "add_ban": add_ban,
            "add_high": add_high,
            "add_medium": {},
            "add_search": add_search,
        },
    }


def _analyze_reply_dimension(
    records: list[dict[str, Any]],
    *,
    existing_high: set[str],
    existing_medium: set[str],
    existing_ban: set[str],
    existing_search: set[str],
) -> dict[str, Any]:
    pool = [r for r in records if r.get("user_found") is True] or records
    stats = _bool_stats(pool, "has_replied")
    replied = [r for r in pool if r.get("has_replied") is True]
    not_replied = [r for r in pool if r.get("has_replied") is False]

    top_yes = _phrase_counter(pool, lambda r: r.get("has_replied") is True)
    top_no = _phrase_counter(pool, lambda r: r.get("has_replied") is False)
    search_insights = _search_keyword_insights(pool, lambda r: r.get("has_replied") is True)

    add_medium: dict[str, float] = {}
    for phrase, count in top_yes[:8]:
        if phrase not in existing_high and phrase not in existing_medium and count >= 1:
            add_medium[phrase] = 0.72
    add_search = [
        row["search_keyword"]
        for row in search_insights
        if row["rate"] >= 0.35 and row["search_keyword"] not in existing_search
    ][:4]

    recommendations: list[str] = []
    if stats["total"]:
        recommendations.append(
            f"回复率 {int(stats['rate'] * 100)}%（{stats['yes']}/{stats['total']}，基于已搜到样本）"
        )
    if not_replied:
        recommendations.append(
            f"已搜到未回复 {stats['no']} 条：词库侧强化「易引发回复」的中意向表达；跟进话术需单独优化"
        )
    if top_yes:
        recommendations.append("从已回复评论提取中意向词，提升私信触达命中率")
    if add_search:
        recommendations.append(f"建议新增 {len(add_search)} 个高回复率搜索词")

    return {
        "key": "has_replied",
        "label": "是否回复",
        "stats": stats,
        "scope": "user_found" if any(r.get("user_found") is True for r in records) else "all",
        "recommendations": recommendations,
        "top_yes_phrases": top_yes,
        "top_no_phrases": top_no,
        "search_insights": search_insights[:8],
        "patch": {
            "add_ban": [],
            "add_high": {},
            "add_medium": add_medium,
            "add_search": add_search,
        },
    }


def _analyze_convert_dimension(
    records: list[dict[str, Any]],
    *,
    existing_high: set[str],
    existing_medium: set[str],
    existing_ban: set[str],
    existing_search: set[str],
) -> dict[str, Any]:
    pool = [r for r in records if r.get("has_replied") is True] or records
    stats = _bool_stats(pool, "converted")
    converted = [r for r in pool if r.get("converted") is True]
    not_converted = [r for r in pool if r.get("converted") is False]

    top_yes = _phrase_counter(pool, lambda r: r.get("converted") is True, phrase_limit=8)
    top_no = _phrase_counter(pool, lambda r: r.get("converted") is False, phrase_limit=6)
    search_insights = _search_keyword_insights(pool, lambda r: r.get("converted") is True)

    add_high: dict[str, float] = {}
    for phrase, count in top_yes[:12]:
        if phrase not in existing_high and count >= 1:
            add_high[phrase] = 0.93
    add_medium: dict[str, float] = {}
    for phrase, count in top_no[:8]:
        if (
            phrase not in existing_high
            and phrase not in existing_medium
            and count >= 2
            and phrase not in add_high
        ):
            add_medium[phrase] = 0.66
    add_search = [
        row["search_keyword"]
        for row in search_insights
        if row["rate"] >= 0.2 and row["search_keyword"] not in existing_search
    ][:5]

    recommendations: list[str] = []
    if stats["total"]:
        recommendations.append(
            f"成单率 {int(stats['rate'] * 100)}%（{stats['yes']}/{stats['total']}，基于已回复样本）"
        )
    if converted:
        recommendations.append(f"已成单 {stats['yes']} 条：优先写入高意向词（权重≥0.93）")
    if not_converted:
        recommendations.append(
            f"已回复未成单 {stats['no']} 条：补充中意向词，并复盘报价/信任/时效等非词库因素"
        )
    if add_search:
        recommendations.append(f"建议新增 {len(add_search)} 个高成单率搜索词")

    return {
        "key": "converted",
        "label": "是否成单",
        "stats": stats,
        "scope": "has_replied" if any(r.get("has_replied") is True for r in records) else "all",
        "recommendations": recommendations,
        "top_yes_phrases": top_yes,
        "top_no_phrases": top_no,
        "search_insights": search_insights[:8],
        "patch": {
            "add_ban": [],
            "add_high": add_high,
            "add_medium": add_medium,
            "add_search": add_search,
        },
    }


def analyze_verification_import(
    import_doc: dict[str, Any],
    vocab: dict[str, Any],
) -> dict[str, Any]:
    """
    分析验证导入，按「是否搜到 / 是否回复 / 是否成单」三维度输出词库优化建议。
    """
    raw_records = import_doc.get("records") or []
    records = [normalize_feedback_record(r) for r in raw_records]

    kws = vocab.get("keywords") or {}
    existing_high = set((kws.get("high") or {}).keys())
    existing_medium = set((kws.get("medium") or {}).keys())
    existing_ban = set(kws.get("ban") or [])
    existing_search = set(vocab.get("search_keywords") or [])

    ctx = {
        "existing_high": existing_high,
        "existing_medium": existing_medium,
        "existing_ban": existing_ban,
        "existing_search": existing_search,
    }

    dim_found = _analyze_user_found_dimension(records, **ctx)
    dim_reply = _analyze_reply_dimension(records, **ctx)
    dim_convert = _analyze_convert_dimension(records, **ctx)
    dimensions = {
        "user_found": dim_found,
        "has_replied": dim_reply,
        "converted": dim_convert,
    }

    patch = {"add_ban": [], "add_high": {}, "add_medium": {}, "add_search": []}
    for dim in dimensions.values():
        patch = _merge_patch(patch, dim.get("patch") or {})

    patch["add_search"] = list(dict.fromkeys(patch["add_search"]))[:8]

    summary = {
        "total": len(records),
        "high": 0,
        "medium": 0,
        "low": 0,
        "reject": 0,
        "user_found": dim_found["stats"]["yes"],
        "not_user_found": dim_found["stats"]["no"],
        "replied": dim_reply["stats"]["yes"],
        "not_replied": dim_reply["stats"]["no"],
        "converted": dim_convert["stats"]["yes"],
        "not_converted": dim_convert["stats"]["no"],
        "has_intent": 0,
        "no_intent": 0,
        "intent_not_converted": 0,
    }

    search_perf: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "high": 0,
            "reject": 0,
            "medium": 0,
            "low": 0,
            "total": 0,
            "converted": 0,
            "intent": 0,
            "replied": 0,
            "user_found": 0,
        }
    )
    search_review: list[dict[str, Any]] = []

    for rec in records:
        label = _record_label(rec)
        if label in ("high", "medium", "low", "reject"):
            summary[label] += 1
        if rec.get("has_intent") is True:
            summary["has_intent"] += 1
        elif rec.get("has_intent") is False:
            summary["no_intent"] += 1
        if rec.get("has_intent") is True and rec.get("converted") is False:
            summary["intent_not_converted"] += 1

        sk = (rec.get("search_keyword") or "").strip()
        if sk:
            search_perf[sk]["total"] += 1
            if label in search_perf[sk]:
                search_perf[sk][label] += 1
            if rec.get("user_found") is True:
                search_perf[sk]["user_found"] += 1
            if rec.get("has_replied") is True:
                search_perf[sk]["replied"] += 1
            if rec.get("converted") is True:
                search_perf[sk]["converted"] += 1
            if rec.get("has_intent") is True:
                search_perf[sk]["intent"] += 1

    for sk, perf in sorted(search_perf.items(), key=lambda x: -x[1]["total"]):
        total = perf["total"]
        if total < 3:
            continue
        reject_rate = perf["reject"] / total
        convert_rate = perf["converted"] / total
        found_rate = perf["user_found"] / total
        if reject_rate >= 0.5:
            search_review.append(
                {
                    "search_keyword": sk,
                    "reject_rate": round(reject_rate, 2),
                    "found_rate": round(found_rate, 2),
                    "convert_rate": round(convert_rate, 2),
                    "total": total,
                    "suggestion": "误报占比过高，建议缩小或替换该搜索词",
                }
            )

    recommendations: list[str] = []
    for dim in (dim_found, dim_reply, dim_convert):
        prefix = f"【{dim['label']}】"
        for line in dim.get("recommendations") or []:
            recommendations.append(f"{prefix}{line}")
    if search_review:
        recommendations.append(f"【综合】{len(search_review)} 个搜索词需人工复核")

    funnel: dict[str, Any] = {}
    if summary["total"] > 0:
        t = summary["total"]
        funnel = {
            "user_found_rate": dim_found["stats"]["rate"],
            "reply_rate": round(summary["replied"] / t, 3),
            "convert_rate": round(summary["converted"] / t, 3),
            "found_to_reply": (
                round(summary["replied"] / max(1, summary["user_found"]), 3)
                if summary["user_found"]
                else 0
            ),
            "reply_to_convert": (
                round(summary["converted"] / max(1, summary["replied"]), 3)
                if summary["replied"]
                else 0
            ),
            "intent_rate": round(summary["has_intent"] / t, 3) if summary["has_intent"] else 0,
        }

    return {
        "success": True,
        "summary": summary,
        "funnel": funnel,
        "dimensions": dimensions,
        "recommendations": recommendations,
        "patch": patch,
        "search_review": search_review,
        "top_converted_phrases": dim_convert.get("top_yes_phrases") or [],
        "top_reject_phrases": dim_found.get("top_no_phrases") or [],
        "top_missed_high_phrases": dim_reply.get("top_no_phrases") or [],
        "top_intent_not_converted_phrases": dim_convert.get("top_no_phrases") or [],
        "search_performance": dict(search_perf),
    }
