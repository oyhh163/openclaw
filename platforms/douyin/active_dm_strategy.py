"""按意向活动和业务词库判断评论意向并生成主动私信草稿。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import requests

from centers.intent.center import get_intent_center
from centers.vocab import VocabCenter
from platforms.content_gen_unified import resolve_deepseek_config


@dataclass(frozen=True)
class StrategyResult:
    """主动私信策略的结构化输出。"""

    is_intent: bool
    intent_level: str
    intent_score: float
    intent_reason: str
    business_topic: str
    draft: str
    error: str = ""

    @property
    def eligible(self) -> bool:
        return (
            self.is_intent
            and self.intent_level == "high"
            and self.intent_score >= 0.7
            and bool(self.draft.strip())
        )


@dataclass(frozen=True)
class BusinessContext:
    """一次意向判断使用的业务上下文。"""

    campaign_id: str
    campaign_name: str
    campaign_description: str
    project_id: str
    vocab_id: str
    vocab: dict[str, Any]


def _extract_json(text: str) -> dict[str, Any]:
    value = str(text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", value)
    if fence:
        value = fence.group(1).strip()
    start, end = value.find("{"), value.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        result = json.loads(value[start:end + 1])
        return result if isinstance(result, dict) else {}
    except (TypeError, ValueError):
        return {}


def _keyword_summary(vocab: dict[str, Any], limit: int = 80) -> dict[str, list[str]]:
    keywords = vocab.get("keywords") or {}
    summary: dict[str, list[str]] = {}
    for level in ("high", "medium", "low", "ban"):
        values = keywords.get(level) or {}
        items = list(values.keys()) if isinstance(values, dict) else list(values)
        summary[level] = [str(item) for item in items[:limit]]
    return summary


class ActiveDmStrategy:
    """通用活动意向判断器，不内置具体行业。"""

    def __init__(self, vocab_center: VocabCenter | None = None):
        self.vocab_center = vocab_center or VocabCenter()

    def load_context(self, campaign_id: str, project_id: str, owner_id: str = "") -> BusinessContext:
        campaign = get_intent_center(self.vocab_center).get_campaign(campaign_id)
        if not campaign:
            raise ValueError("intent_campaign_not_found")
        campaign_owner = str(campaign.get("owner_id") or "admin")
        if owner_id and campaign_owner != owner_id:
            raise ValueError("intent_campaign_owner_mismatch")
        bound_project = str(campaign.get("project_id") or "")
        if not project_id or bound_project != project_id:
            raise ValueError("intent_campaign_project_mismatch")
        vocab_id = str(campaign.get("vocab_id") or "")
        if not vocab_id:
            raise ValueError("intent_campaign_vocab_missing")
        vocab = self.vocab_center.load(vocab_id)
        if not vocab or not (vocab.get("description") or vocab.get("keywords")):
            raise ValueError("intent_campaign_business_context_empty")
        return BusinessContext(
            campaign_id=campaign_id,
            campaign_name=str(campaign.get("name") or ""),
            campaign_description=str(campaign.get("description") or ""),
            project_id=project_id,
            vocab_id=vocab_id,
            vocab=vocab,
        )

    @staticmethod
    def _rule_rejection(comment_text: str, context: BusinessContext) -> str:
        text = str(comment_text or "").strip()
        if len(text) < 2:
            return "comment_too_short"
        summary = _keyword_summary(context.vocab)
        if any(word and word in text for word in summary.get("ban", [])):
            return "vocab_ban_keyword"
        return ""

    @staticmethod
    def _build_messages(
        context: BusinessContext,
        comment_text: str,
        nickname: str,
        work_desc: str,
    ) -> list[dict[str, str]]:
        business = {
            "campaign_name": context.campaign_name,
            "campaign_description": context.campaign_description,
            "project_id": context.project_id,
            "vocab_name": context.vocab.get("name") or context.vocab_id,
            "vocab_description": context.vocab.get("description") or "",
            "vocab_business": context.vocab.get("business") or "",
            "keywords": _keyword_summary(context.vocab),
        }
        prompt = {
            "business_context": business,
            "work_description": str(work_desc or "")[:500],
            "commenter": str(nickname or "")[:80],
            "comment": str(comment_text or "")[:500],
            "requirements": {
                "intent_level": "只能是 high、medium、low",
                "intent_score": "0 到 1",
                "draft": "仅 high 意向生成，最多80个字符，礼貌说明能提供帮助，不承诺结果",
                "prohibited": "不要要求关注，不使用固定行业假设，不输出链接或联系方式",
            },
            "output": {
                "is_intent": True,
                "intent_level": "high",
                "intent_score": 0.9,
                "intent_reason": "一句话理由",
                "business_topic": "咨询主题",
                "draft": "首条私信",
            },
        }
        return [
            {
                "role": "system",
                "content": "你是业务意向审核员。只依据输入业务上下文判断，严格输出单个 JSON 对象。",
            },
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ]

    @staticmethod
    def _parse_result(payload: dict[str, Any]) -> StrategyResult:
        required = {
            "is_intent", "intent_level", "intent_score", "intent_reason",
            "business_topic", "draft",
        }
        if not required.issubset(payload):
            return StrategyResult(False, "low", 0, "", "", "", "strategy_parse_failed")
        level = str(payload.get("intent_level") or "").lower()
        try:
            score = max(0.0, min(float(payload.get("intent_score")), 1.0))
        except (TypeError, ValueError):
            return StrategyResult(False, "low", 0, "", "", "", "strategy_parse_failed")
        if level not in {"high", "medium", "low"}:
            return StrategyResult(False, "low", 0, "", "", "", "strategy_parse_failed")
        draft = str(payload.get("draft") or "").strip()[:80]
        return StrategyResult(
            is_intent=bool(payload.get("is_intent")),
            intent_level=level,
            intent_score=score,
            intent_reason=str(payload.get("intent_reason") or "").strip()[:200],
            business_topic=str(payload.get("business_topic") or "").strip()[:100],
            draft=draft,
        )

    def judge(
        self,
        context: BusinessContext,
        comment_text: str,
        nickname: str = "",
        work_desc: str = "",
    ) -> StrategyResult:
        rejection = self._rule_rejection(comment_text, context)
        if rejection:
            return StrategyResult(False, "low", 0, rejection, "", "", rejection)
        config = resolve_deepseek_config()
        if not config.get("api_key"):
            return StrategyResult(False, "low", 0, "", "", "", "deepseek_config_missing")
        request_body = {
            "model": config.get("model") or "deepseek-chat",
            "messages": self._build_messages(context, comment_text, nickname, work_desc),
            "temperature": 0.2,
            "max_tokens": 700,
            "stream": False,
            "response_format": {"type": "json_object"},
        }
        try:
            response = requests.post(
                config.get("api_url") or "https://api.deepseek.com/chat/completions",
                json=request_body,
                headers={
                    "Authorization": f"Bearer {config['api_key']}",
                    "Content-Type": "application/json",
                },
                timeout=60,
            )
            response.raise_for_status()
            data = response.json()
            content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
            print(f"[active_dm_strategy] DeepSeek 调用失败: {exc}", flush=True)
            return StrategyResult(False, "low", 0, "", "", "", "strategy_request_failed")
        return self._parse_result(_extract_json(content))
