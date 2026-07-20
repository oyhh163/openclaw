"""根据业务描述 AI 生成词库。"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

VOCAB_SCHEMA_HINT = """
{
  "name": "词库显示名称",
  "description": "一句话说明词库用途",
  "business": "行业标签，如 暖通/家电/装修",
  "search_keywords": ["平台搜索词1", "搜索词2", "至少15个，覆盖价格/选购/品牌/避坑等意图"],
  "keywords": {
    "high": {"多少钱": 0.8, "报价": 0.85},
    "medium": {"怎么样": 0.6, "值得吗": 0.65},
    "low": {"好看": 0.3, "分享": 0.25},
    "ban": ["已安装", "装好了", "广告", "同行"]
  },
  "title_filters": ["核心业务词1", "核心业务词2"],
  "platform_hints": {
    "xiaohongshu": {"note": "小红书搜索与评论特点简述", "search_keywords_extra": []},
    "douyin": {"note": "抖音特点简述"}
  }
}
"""


def slugify_vocab_id(text: str, *, prefix: str = "vocab") -> str:
    raw = (text or "").strip().lower()
    slug = re.sub(r"[^\w\-]+", "_", raw, flags=re.UNICODE)
    slug = re.sub(r"_+", "_", slug).strip("_")
    if slug and re.search(r"[a-z0-9]", slug):
        return slug[:48]
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _extract_json(text: str) -> dict:
    if not text:
        raise ValueError("模型未返回内容")
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", s)
    if fence:
        s = fence.group(1).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("无法解析 JSON")
    return json.loads(s[start : end + 1])


def _clamp_weight(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.5
    return max(0.1, min(1.0, round(f, 2)))


def normalize_vocab(raw: dict, *, vocab_id: str = "", business_description: str = "") -> dict:
    """校验并规范化词库结构。"""
    if not isinstance(raw, dict):
        raise ValueError("词库必须是 JSON 对象")

    name = (raw.get("name") or "").strip() or "自定义词库"
    description = (raw.get("description") or business_description or "").strip()
    business = (raw.get("business") or "").strip() or "通用"

    search_keywords = raw.get("search_keywords") or []
    if isinstance(search_keywords, str):
        search_keywords = [x.strip() for x in re.split(r"[,，\n]", search_keywords) if x.strip()]
    search_keywords = [str(x).strip() for x in search_keywords if str(x).strip()]
    search_keywords = list(dict.fromkeys(search_keywords))[:40]

    kws_in = raw.get("keywords") if isinstance(raw.get("keywords"), dict) else {}
    keywords: dict[str, Any] = {"high": {}, "medium": {}, "low": {}, "ban": []}
    for level in ("high", "medium", "low"):
        block = kws_in.get(level) or {}
        if isinstance(block, dict):
            for word, weight in block.items():
                w = str(word).strip()
                if w:
                    keywords[level][w] = _clamp_weight(weight)
        elif isinstance(block, list):
            default_w = {"high": 0.8, "medium": 0.6, "low": 0.35}[level]
            for word in block:
                w = str(word).strip()
                if w:
                    keywords[level][w] = default_w

    ban = kws_in.get("ban") or []
    if isinstance(ban, str):
        ban = [x.strip() for x in re.split(r"[,，\n]", ban) if x.strip()]
    keywords["ban"] = list(dict.fromkeys(str(x).strip() for x in ban if str(x).strip()))[:50]

    title_filters = raw.get("title_filters") or []
    if isinstance(title_filters, str):
        title_filters = [x.strip() for x in re.split(r"[,，\n]", title_filters) if x.strip()]
    title_filters = list(dict.fromkeys(str(x).strip() for x in title_filters if str(x).strip()))[:20]

    platform_hints = raw.get("platform_hints") if isinstance(raw.get("platform_hints"), dict) else {}

    if len(search_keywords) < 8:
        raise ValueError(f"搜索词过少（{len(search_keywords)}），至少需要 8 个")
    if len(keywords["high"]) < 5:
        raise ValueError("高意向关键词过少，至少需要 5 个")

    return {
        "name": name,
        "description": description,
        "business": business,
        "version": "1.0",
        "last_updated": datetime.now().strftime("%Y-%m-%d"),
        "search_keywords": search_keywords,
        "keywords": keywords,
        "title_filters": title_filters or search_keywords[:3],
        "platform_hints": platform_hints,
        "_vocab_id": vocab_id,
    }


def build_generate_prompt(business_description: str, *, business: str = "", extra_hints: str = "") -> str:
    biz = business.strip() or "根据描述推断"
    hints = f"\n补充要求：{extra_hints}" if extra_hints.strip() else ""
    return f"""你是 OpenClaw 获客词库设计专家。根据以下业务描述，生成一份用于社交媒体（小红书/抖音）评论意向识别的 JSON 词库。

业务描述：
{business_description}

行业标签：{biz}
{hints}

要求：
1. search_keywords：15~25 个真实用户会搜的短语，覆盖价格、选购、品牌、避坑、本地需求等
2. keywords.high：强购买/询价意向词，每个带 0.65~0.95 权重
3. keywords.medium：咨询/对比意向词，权重 0.5~0.75
4. keywords.low：弱意向或泛讨论词，权重 0.2~0.45
5. keywords.ban：已成交、广告、无关讨论等排除词（字符串数组）
6. title_filters：帖子标题需包含的核心词 2~6 个
7. 只输出 JSON，不要 markdown 说明

JSON 结构示例：
{VOCAB_SCHEMA_HINT}
"""


def generate_vocab_from_description(
    business_description: str,
    *,
    business: str = "",
    vocab_id: str = "",
    extra_hints: str = "",
) -> dict:
    """调用 LLM 生成词库（已规范化）。"""
    desc = (business_description or "").strip()
    if len(desc) < 10:
        raise ValueError("业务描述至少 10 个字")

    prompt = build_generate_prompt(desc, business=business, extra_hints=extra_hints)
    raw_text = _call_vocab_llm(prompt)
    if not raw_text:
        raise RuntimeError("AI 生成失败，请检查 DeepSeek API 配置")

    parsed = _extract_json(raw_text)
    vid = (vocab_id or "").strip() or slugify_vocab_id(parsed.get("name") or desc[:20])
    vocab = normalize_vocab(parsed, vocab_id=vid, business_description=desc)
    vocab.pop("_vocab_id", None)
    return {"vocab_id": vid, "vocab": vocab, "raw_preview": raw_text[:500]}


def _call_vocab_llm(prompt: str, *, max_tokens: int = 4096) -> str:
    from platforms.content_gen_unified import resolve_deepseek_config

    import requests

    cfg = resolve_deepseek_config()
    if not cfg.get("api_key"):
        return ""
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg["model"],
        "messages": [
            {
                "role": "system",
                "content": "你是 OpenClaw 获客词库设计专家。严格按用户要求输出 JSON 词库，不要 markdown 包裹，不要额外解释。",
            },
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.55,
        "stream": False,
    }
    try:
        resp = requests.post(cfg["api_url"], json=payload, headers=headers, timeout=120)
        data = resp.json()
        if data.get("choices"):
            return data["choices"][0]["message"]["content"] or ""
    except Exception as e:
        print(f"[vocab/generator] LLM 失败: {e}")
    return ""
