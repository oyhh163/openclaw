"""确定性质量门：事实、数字、导流、结构与抖音适配检查。"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .models import ContentProject


DIMENSION_MAX = {
    "accuracy": 25,
    "pain_selling_match": 20,
    "completion_potential": 20,
    "interaction_design": 15,
    "compliance": 10,
    "platform_fit": 10,
}

ABSOLUTE_CLAIMS = (
    "国家级",
    "最顶级",
    "第一品牌",
    "百分百",
    "100%",
    "绝对有效",
    "保证效果",
    "治愈",
    "根治",
    "保本",
    "稳赚",
    "无风险",
    "保过",
    "保就业",
)
OFF_PLATFORM_TERMS = ("微信", "vx", "v信", "qq", "加我", "扫码", "二维码", "外部链接")
PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
NUMERIC_CLAIM_RE = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)?\s*(?:%|％|元|万元|万|天|个月|月|年|小时|分钟|秒|个|条|倍|折|人|平|㎡|米)"
)


def _all_public_text(variant: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in (
        "title",
        "script",
        "cover_text",
        "pinned_comment",
        "call_to_action",
        "main_selling_point",
    ):
        value = variant.get(key)
        if value:
            parts.append(str(value))
    parts.extend(str(item) for item in variant.get("titles") or [])
    parts.extend(str(item) for item in variant.get("hashtags") or [])
    return "\n".join(parts)


def _normalized_claims(text: str) -> set[str]:
    return {re.sub(r"\s+", "", claim) for claim in NUMERIC_CLAIM_RE.findall(text or "")}


def _unsupported_numeric_claims(public_text: str, source_text: str) -> list[str]:
    supported = _normalized_claims(source_text)
    return sorted(
        claim
        for claim in _normalized_claims(public_text)
        if claim not in supported
    )


def _contains_any(text: str, values: Iterable[str]) -> list[str]:
    lowered = text.lower()
    return [value for value in values if value.lower() in lowered]


def evaluate_script(
    variant: dict[str, Any],
    project: ContentProject,
    *,
    round_no: int = 1,
) -> dict[str, Any]:
    """返回与需求文档 11.3 对齐的质量评分结构。"""
    text = _all_public_text(variant)
    script = str(variant.get("script") or "").strip()
    title = str(variant.get("title") or "").strip()
    veto_items: list[str] = []
    deductions: list[dict[str, Any]] = []
    comments: list[str] = []
    scores = dict(DIMENSION_MAX)

    unsupported_numbers = _unsupported_numeric_claims(text, project.source_facts_text())
    if unsupported_numbers:
        veto_items.append("unsupported_numeric_claim")
        scores["accuracy"] = 0
        comments.append("删除或补充客户资料支撑的数字：" + "、".join(unsupported_numbers))

    absolute_hits = _contains_any(text, ABSOLUTE_CLAIMS)
    if absolute_hits:
        veto_items.append("false_or_absolute_claim")
        scores["compliance"] = 0
        comments.append("包含绝对化/高风险表达：" + "、".join(absolute_hits))

    custom_forbidden = _contains_any(text, project.forbidden_expressions)
    if custom_forbidden:
        veto_items.append("customer_forbidden_expression")
        scores["compliance"] = 0
        comments.append("命中客户禁用表达：" + "、".join(custom_forbidden))

    off_platform_hits = _contains_any(text, OFF_PLATFORM_TERMS)
    if off_platform_hits or PHONE_RE.search(text) or URL_RE.search(text):
        veto_items.append("off_platform_diversion")
        scores["compliance"] = 0
        comments.append("仅允许抖音站内转化，不得出现站外联系方式、链接或二维码")

    char_count = len(re.sub(r"\s+", "", script))
    if char_count < 150:
        points = min(8, max(2, (150 - char_count) // 20 + 2))
        scores["completion_potential"] -= points
        deductions.append(
            {"dimension": "completion_potential", "points": points, "reason": "口播稿少于150字"}
        )
    elif char_count > 300:
        points = min(12, max(4, (char_count - 300) // 30 + 4))
        scores["completion_potential"] -= points
        deductions.append(
            {"dimension": "completion_potential", "points": points, "reason": "口播稿超过300字"}
        )

    sentences = [item.strip() for item in re.split(r"[。！？!?\n]+", script) if item.strip()]
    long_sentences = [item for item in sentences if len(item) > 15]
    if long_sentences:
        points = min(5, len(long_sentences))
        scores["platform_fit"] -= points
        deductions.append(
            {"dimension": "platform_fit", "points": points, "reason": "存在超过15字的口播句"}
        )

    hook = sentences[0] if sentences else ""
    hook_markers = ("你", "别", "为什么", "还在", "没想到", "注意", "小心", "？", "?")
    if not hook or not any(marker in hook for marker in hook_markers):
        scores["completion_potential"] -= 4
        deductions.append(
            {"dimension": "completion_potential", "points": 4, "reason": "前3秒钩子不明确"}
        )

    pain_point = str(variant.get("pain_point") or "").strip()
    selling_point = str(variant.get("main_selling_point") or "").strip()
    if not pain_point or not selling_point:
        scores["pain_selling_match"] -= 8
        deductions.append(
            {"dimension": "pain_selling_match", "points": 8, "reason": "痛点或核心卖点缺失"}
        )

    cta = str(variant.get("call_to_action") or "").strip()
    if not cta:
        scores["interaction_design"] -= 8
        deductions.append(
            {"dimension": "interaction_design", "points": 8, "reason": "缺少站内转化动作"}
        )

    if not title:
        scores["platform_fit"] -= 5
        deductions.append(
            {"dimension": "platform_fit", "points": 5, "reason": "缺少标题"}
        )

    hashtags = variant.get("hashtags") or []
    if len(hashtags) < 3:
        scores["platform_fit"] -= 2
        deductions.append(
            {"dimension": "platform_fit", "points": 2, "reason": "话题标签少于3个"}
        )

    for key, maximum in DIMENSION_MAX.items():
        scores[key] = max(0, min(maximum, int(scores[key])))
    total = sum(scores.values())
    passed = not veto_items and total >= 80
    if not passed and not comments:
        comments.append("按扣分项重写后重新评分")

    return {
        "total": total,
        "passed": passed,
        "status": "ready_for_manual_review" if passed else "rewrite_required",
        "round": round_no,
        "veto_items": list(dict.fromkeys(veto_items)),
        "dimension_scores": scores,
        "deductions": deductions,
        "rewrite_required": not passed and not veto_items,
        "review_comments": comments,
    }
