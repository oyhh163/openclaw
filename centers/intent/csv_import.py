"""验证反馈 CSV 解析：支持是否回复 / 是否有意向 / 是否成单 等字段。"""

from __future__ import annotations

import csv
import io
import re
from typing import Any


# 列名别名 → 标准字段
_COLUMN_ALIASES: dict[str, str] = {
    "content": "content",
    "text": "content",
    "评论": "content",
    "评论内容": "content",
    "内容": "content",
    "search_keyword": "search_keyword",
    "search": "search_keyword",
    "keyword": "search_keyword",
    "搜索词": "search_keyword",
    "来源搜索词": "search_keyword",
    "score": "score",
    "分数": "score",
    "评分": "score",
    "human_label": "human_label",
    "label": "human_label",
    "人工标注": "human_label",
    "标注": "human_label",
    "意向等级": "human_label",
    "reason": "reason",
    "备注": "reason",
    "说明": "reason",
    "是否回复": "has_replied",
    "已回复": "has_replied",
    "回复": "has_replied",
    "replied": "has_replied",
    "has_replied": "has_replied",
    "是否搜到用户": "user_found",
    "搜到用户": "user_found",
    "已搜到": "user_found",
    "搜到": "user_found",
    "user_found": "user_found",
    "found_user": "user_found",
    "是否有意向": "has_intent",
    "有意向": "has_intent",
    "意向": "has_intent",
    "has_intent": "has_intent",
    "intent": "has_intent",
    "是否成单": "converted",
    "成单": "converted",
    "已成交": "converted",
    "成交": "converted",
    "converted": "converted",
    "deal": "converted",
    "ordered": "converted",
    "note_id": "note_id",
    "笔记id": "note_id",
    "user": "user",
    "用户": "user",
}


def _norm_header(h: str) -> str:
    return (h or "").strip().lstrip("\ufeff")


def parse_yes_no(value: Any) -> bool | None:
    """解析 是/否、1/0、true/false 等。"""
    if value is None:
        return None
    s = str(value).strip().lower()
    if not s or s in ("-", "—", "na", "n/a", "未知", "空"):
        return None
    if s in ("1", "y", "yes", "true", "是"):
        return True
    if s in ("0", "n", "no", "false", "否"):
        return False
    if any(x in s for x in ("已回复", "已私信", "已成交", "已成单", "成单", "成交", "有意向")):
        return True
    if any(x in s for x in ("未回复", "未成单", "无意向", "误报", "未成交")):
        return False
    return None


def map_headers(row: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_key, val in row.items():
        key = _norm_header(raw_key)
        std = _COLUMN_ALIASES.get(key) or _COLUMN_ALIASES.get(key.lower())
        if std:
            out[std] = (val or "").strip()
        else:
            out[key] = (val or "").strip()
    return out


def _normalize_human_label(label: str) -> str:
    s = (label or "").strip().lower()
    mapping = {
        "reject": "reject",
        "false": "reject",
        "false_positive": "reject",
        "误报": "reject",
        "否": "reject",
        "排除": "reject",
        "无意向": "reject",
        "high": "high",
        "高": "high",
        "高意向": "high",
        "medium": "medium",
        "中": "medium",
        "中意向": "medium",
        "low": "low",
        "低": "low",
        "低意向": "low",
    }
    return mapping.get(s, s)


def derive_effective_label(rec: dict[str, Any]) -> str:
    """
    综合人工标注与三列反馈，得到优化用词库标签：high | medium | low | reject。
    优先级：成单 > 人工标注 > 是否有意向 > 默认 low
    """
    converted = rec.get("converted")
    if converted is True:
        return "high"
    if converted is False and rec.get("has_intent") is False:
        return "reject"

    hl = _normalize_human_label(rec.get("human_label") or rec.get("label") or "")
    if hl in ("high", "medium", "low", "reject"):
        if converted is False and hl == "high":
            return "medium"
        return hl

    intent = rec.get("has_intent")
    if intent is True:
        return "high"
    if intent is False:
        return "reject"

    return "low"


def normalize_feedback_record(raw: dict[str, Any]) -> dict[str, Any]:
    """统一单条记录字段，供词库优化器使用。"""
    rec = dict(raw)
    if "has_replied" not in rec or not isinstance(rec.get("has_replied"), bool):
        rec["has_replied"] = parse_yes_no(
            rec.get("has_replied")
            or rec.get("是否回复")
            or rec.get("已回复")
        )
    if "user_found" not in rec or not isinstance(rec.get("user_found"), bool):
        rec["user_found"] = parse_yes_no(
            rec.get("user_found")
            or rec.get("是否搜到用户")
            or rec.get("搜到用户")
        )
    if "has_intent" not in rec or not isinstance(rec.get("has_intent"), bool):
        rec["has_intent"] = parse_yes_no(
            rec.get("has_intent") or rec.get("是否有意向") or rec.get("有意向")
        )
    if "converted" not in rec or not isinstance(rec.get("converted"), bool):
        rec["converted"] = parse_yes_no(
            rec.get("converted") or rec.get("是否成单") or rec.get("成单")
        )

    if rec.get("score") is not None and rec.get("score") != "":
        try:
            rec["score"] = float(rec["score"])
        except (TypeError, ValueError):
            pass

    rec["effective_label"] = derive_effective_label(rec)
    return rec


def parse_feedback_csv(text: str) -> list[dict[str, Any]]:
    """解析 UTF-8 CSV（首行为表头）。支持逗号或制表符。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("CSV 内容为空")

    sample = text[:2048]
    delimiter = "\t" if sample.count("\t") > sample.count(",") else ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头行")

    records: list[dict[str, Any]] = []
    for i, row in enumerate(reader):
        mapped = map_headers({k: v for k, v in row.items() if k})
        if not mapped.get("content") and not mapped.get("search_keyword"):
            continue
        try:
            records.append(normalize_feedback_record(mapped))
        except Exception as e:
            raise ValueError(f"第 {i + 2} 行解析失败: {e}") from e

    if not records:
        raise ValueError("CSV 未解析到有效数据行（需至少包含「内容」或「搜索词」列）")
    return records


def csv_template_header() -> str:
    return (
        "内容,搜索词,分数,是否搜到用户,是否回复,是否有意向,是否成单,人工标注,备注\n"
        "想了解一下社保代缴价格,西安 社保代缴,72,是,是,是,否,高意向,已私信待跟进\n"
    )
