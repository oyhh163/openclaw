"""V2.3 阶段 1+3: LLM 调度 (judger 核心).

- 阶段 1: 25条/批 LLM 有效性过滤 (is_valid + intent_score)
- 阶段 3: 20条/批 LLM 8 维精判 (demand/stage/role/dm/urgency/co/entity/confidence)
- 阶段 0/2/4 复用 data_cleaner/sentence_classifier/tier 模块

JUDGE_ENABLED=0 时不调 LLM, 全部走规则降级 (用于测试 / 无 LLM 凭证).
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any

# 环境变量配置 (优先级: openclaw_secrets 中心 -> os.environ)
def _env_int(key: str, default: int) -> int:
    try:
        from openclaw_secrets import get as _sc
        v = _sc(key, default=None)
        if v is None or v == "":
            v = os.environ.get(key, str(default))
        return int(v)
    except ImportError:
        return int(os.environ.get(key, str(default)))

def _env_float(key: str, default: float) -> float:
    try:
        from openclaw_secrets import get as _sc
        v = _sc(key, default=None)
        if v is None or v == "":
            v = os.environ.get(key, str(default))
        return float(v)
    except ImportError:
        return float(os.environ.get(key, str(default)))

JUDGE_ENABLED = _env_int("JUDGE_ENABLED", 0)
JUDGE_VALIDITY_BATCH = _env_int("JUDGE_VALIDITY_BATCH", 25)
JUDGE_JUDGE_BATCH = _env_int("JUDGE_JUDGE_BATCH", 20)
JUDGE_INTENT_MIN_SCORE = _env_float("JUDGE_INTENT_MIN_SCORE", 0.4)

VALID_RESULTS_KEYS = ("demand", "stage", "role", "decision_maker", "urgency",
                      "contact_openness", "entity_size", "confidence", "summary")


@dataclass
class JudgeResult:
    """单条 lead 的精判结果."""
    lead_id: int = 0
    demand: int = 0
    stage: int = 0
    role: str = ""
    decision_maker: str = ""
    urgency: int = 0
    contact_openness: int = 0
    entity_size: int = 0
    confidence: float = 0.0
    intent_score: float = 0.0
    is_valid: bool = True
    tags: list = field(default_factory=list)
    final_score: float = 0.0
    tier: str = ""
    summary: str = ""
    status: str = ""  # ''/ok/ok_repaired/failed/skipped
    error: str = ""
    clean_content: str = ""
    tags_json: str = "[]"

    def to_db_dict(self) -> dict:
        d = asdict(self)
        d["tags_json"] = json.dumps(self.tags, ensure_ascii=False)
        d.pop("is_valid", None)
        d.pop("lead_id", None)
        return d


def _llm_call(prompt: str, system: str = "", max_tokens: int = 2048,
              json_mode: bool = True) -> str:
    """调用 LLM (复用现有 resolve_deepseek_config). 失败返回 ''."""
    if not JUDGE_ENABLED:
        return ""
    try:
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
                {"role": "system", "content": system or "你是客户意向分析师。严格按 JSON 输出, 不要 markdown 包裹。"},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        resp = requests.post(cfg["api_url"], json=payload, headers=headers, timeout=60)
        data = resp.json()
        if data.get("choices"):
            return data["choices"][0]["message"]["content"] or ""
    except Exception as e:
        print(f"[judger] LLM 失败: {e}")
    return ""


def _parse_json_lenient(text: str) -> dict:
    """尽量从 LLM 文本中抽出 JSON. 允许 markdown 包裹."""
    if not text:
        return {}
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", s)
    if fence:
        s = fence.group(1).strip()
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        return json.loads(s[start: end + 1])
    except Exception:
        return {}


# ---------- 阶段 1: 有效性过滤 ----------

_VALIDITY_SYSTEM = "你是内容有效性分析师。判断每条小红书评论是否包含真实业务需求或询问。严格 JSON 输出。"

_VALIDITY_USER_TMPL = """判断以下 {n} 条评论是否包含真实业务意图 (咨询/需求/求推荐/求对比/价格询问/企业 HR/招聘/创业 等)。
对每条输出 {{"id": lead_id, "is_valid": true/false, "intent_score": 0-1}}。

评论列表:
{leads_block}

严格输出 JSON 格式:
{{"results": [{{"id": 1, "is_valid": true, "intent_score": 0.85}}, ...]}}
"""


def _build_validity_block(leads: list) -> str:
    lines = []
    for i, l in enumerate(leads, 1):
        text = (l.get("clean_content") or l.get("content") or "")[:200]
        lines.append(f"[{l.get('id', i)}] {text}")
    return "\n".join(lines)


def judge_validity_batch(leads: list) -> dict:
    """对一批 lead 做阶段 1 过滤. 返回 {lead_id: {is_valid, intent_score}}.

    JUDGE_ENABLED=0 时走规则降级: 关键词打分, 无 LLM 调用.
    """
    out: dict = {}
    if not leads:
        return out
    if not JUDGE_ENABLED:
        # 规则降级: 复用 sentence_classifier
        from .sentence_classifier import extract_tags, is_pure_share_or_spam
        for l in leads:
            tags = extract_tags(l.get("clean_content") or l.get("content") or "")
            pure = is_pure_share_or_spam(tags)
            is_valid = not pure
            n = len(tags)
            intent_score = min(0.9, 0.3 + n * 0.15)
            out[l["id"]] = {"is_valid": is_valid, "intent_score": round(intent_score, 2)}
        return out
    # 真实 LLM
    block = _build_validity_block(leads)
    prompt = _VALIDITY_USER_TMPL.format(n=len(leads), leads_block=block)
    raw = _llm_call(prompt, system=_VALIDITY_SYSTEM, max_tokens=2048, json_mode=True)
    parsed = _parse_json_lenient(raw)
    results = parsed.get("results") or []
    for r in results:
        try:
            lid = int(r.get("id") or 0)
            if lid <= 0:
                continue
            out[lid] = {
                "is_valid": bool(r.get("is_valid", True)),
                "intent_score": float(r.get("intent_score", 0.5)),
            }
        except Exception:
            continue
    return out


# ---------- 阶段 3: 8 维精判 ----------

_JUDGE_SYSTEM = """你是 B2B 客户意向分析师。基于评论判断: 是否有真实需求、购买阶段、谁是决策者、紧迫度、联系开放度、客户规模、AI 把握度。
对每条评论给出 8 维评分 (1-5 或指定枚举), 并 1 句话总结。严格 JSON 输出。"""

_JUDGE_USER_TMPL = """对以下 {n} 条评论做 8 维精判, 输出 {{"id": lead_id, "demand": 1-5, "stage": 1-5, "role": "决策者/影响者/同行/广告/黑粉/助手/未知", "decision_maker": "是/否/不确定", "urgency": 1-5, "contact_openness": 1-5, "entity_size": 1-5, "confidence": 0-1, "summary": "1句话"}}。

维度说明:
- demand 需求强度 (1=随口问, 5=迫切)
- stage 阶段 (1=认知, 2=比较, 3=决策, 4=试用, 5=已购)
- role 角色 (7 选 1)
- decision_maker 决策者 (3 选 1)
- urgency 紧迫度 (1=以后再说, 5=立即)
- contact_openness 联系开放度 (1=纯讨论, 5=主动留联系方式)
- entity_size 客户规模 (1=个人, 5=50+人)
- confidence AI 把握度 (0-1)

评论:
{leads_block}

严格输出 JSON: {{"results": [{{"id": 1, "demand": 4, ...}}, ...]}}
"""


def _build_judge_block(leads: list) -> str:
    return _build_validity_block(leads)


def _normalize_judge_item(item: dict) -> dict:
    """单条 8 维结果归一化 + 一致性约束 (Bug 6)."""
    try:
        demand = max(1, min(5, int(item.get("demand") or 0)))
    except Exception:
        demand = 0
    try:
        stage = max(1, min(5, int(item.get("stage") or 0)))
    except Exception:
        stage = 0
    role = str(item.get("role") or "未知")
    if role not in ("决策者", "影响者", "同行", "广告", "黑粉", "助手", "未知"):
        role = "未知"
    dm = str(item.get("decision_maker") or "不确定")
    if dm not in ("是", "否", "不确定"):
        dm = "不确定"
    # Bug 6: role/dm 一致性约束
    repaired = False
    if role == "决策者" and dm != "是":
        dm = "是"; repaired = True
    elif role == "影响者" and dm != "否":
        dm = "否"; repaired = True
    elif role in ("同行", "广告", "黑粉"):
        dm = "否"; repaired = True
    elif role == "未知" and dm == "是":
        dm = "不确定"; repaired = True
    try:
        urgency = max(1, min(5, int(item.get("urgency") or 0)))
    except Exception:
        urgency = 0
    try:
        co = max(1, min(5, int(item.get("contact_openness") or 0)))
    except Exception:
        co = 0
    try:
        ent = max(1, min(5, int(item.get("entity_size") or 0)))
    except Exception:
        ent = 0
    try:
        conf = max(0.0, min(1.0, float(item.get("confidence") or 0)))
    except Exception:
        conf = 0.0
    summary = str(item.get("summary") or "").strip()[:200]
    return {
        "demand": demand, "stage": stage, "role": role,
        "decision_maker": dm, "urgency": urgency,
        "contact_openness": co, "entity_size": ent,
        "confidence": round(conf, 2), "summary": summary,
        "repaired": repaired,
    }


def judge_8d_batch(leads: list) -> dict:
    """阶段 3: 8 维精判. 返回 {lead_id: 8 维 dict}.

    JUDGE_ENABLED=0 时走降级: demand=round(intent_score*5), 其余从文本启发.
    """
    out: dict = {}
    if not leads:
        return out
    if not JUDGE_ENABLED:
        # 降级: 不调 LLM, 但保持 8 维有合理值
        from .sentence_classifier import extract_tags
        for l in leads:
            tags = extract_tags(l.get("clean_content") or l.get("content") or "")
            intent_score = float(l.get("judge_intent_score") or 0.5)
            ent = 3 if "企业" in tags else 1
            role = "决策者" if "企业" in tags else "未知"
            dm = "是" if role == "决策者" else "不确定"
            out[l["id"]] = {
                "demand": max(1, round(intent_score * 5)),
                "stage": 2,
                "role": role, "decision_maker": dm,
                "urgency": 2, "contact_openness": 2,
                "entity_size": ent, "confidence": 0.4,
                "summary": "降级结果 (LLM 关闭)",
                "repaired": False,
            }
        return out
    # 真实 LLM
    block = _build_judge_block(leads)
    prompt = _JUDGE_USER_TMPL.format(n=len(leads), leads_block=block)
    # V2.7: 注入客户自定义规则到 system prompt
    system = _JUDGE_SYSTEM
    try:
        if leads:
            cid = leads[0].get("campaign_id") or ""
            if cid:
                from .rule import build_rule_prompt_section
                rule_section = build_rule_prompt_section(cid)
                if rule_section:
                    system = system + rule_section
    except Exception as e:
        print(f"[judger] 注入规则失败 (不影响主流程): {e}")
    raw = _llm_call(prompt, system=system, max_tokens=4096, json_mode=True)
    parsed = _parse_json_lenient(raw)
    results = parsed.get("results") or []
    seen_ids = set()
    for r in results:
        try:
            lid = int(r.get("id") or 0)
            if lid <= 0:
                continue
            seen_ids.add(lid)
            out[lid] = _normalize_judge_item(r)
        except Exception:
            continue
    # Bug 7 错误隔离: 缺漏的 lead 走降级
    for l in leads:
        if l["id"] not in seen_ids:
            intent_score = float(l.get("judge_intent_score") or 0.5)
            out[l["id"]] = {
                "demand": max(1, round(intent_score * 5)),
                "stage": 2, "role": "未知", "decision_maker": "不确定",
                "urgency": 2, "contact_openness": 2, "entity_size": 1,
                "confidence": 0.3, "summary": "降级 (LLM 漏返回)", "repaired": False,
            }
    return out


# ---------- 全流水线 ----------

def judge_full_pipeline(lead: dict) -> JudgeResult:
    """0+4 级流水线 (单条). 接收 lead dict, 返回 JudgeResult."""
    from .data_cleaner import clean_lead
    from .sentence_classifier import extract_tags, is_pure_share_or_spam
    from .tier import calc_final_score, calc_tier

    lid = int(lead.get("id") or 0)
    res = JudgeResult(lead_id=lid)

    # 阶段 0
    cleaned = clean_lead(lead)
    res.clean_content = cleaned["clean_content"]
    if cleaned["is_dirty"]:
        res.status = "skipped"
        res.error = f"0级淘汰:{cleaned['dirty_reason']}"
        res.tier = "D1"
        res.final_score = 0.0
        return res

    # 阶段 1
    v = judge_validity_batch([{"id": lid, "clean_content": res.clean_content, "content": lead.get("content")}])
    v1 = v.get(lid) or {"is_valid": False, "intent_score": 0.0}
    res.intent_score = v1["intent_score"]
    if not v1["is_valid"] or v1["intent_score"] < JUDGE_INTENT_MIN_SCORE:
        res.status = "skipped"
        res.error = f"1级淘汰:is_valid={v1['is_valid']},score={v1['intent_score']}"
        res.tier = "D1"
        res.final_score = 0.0
        return res

    # 阶段 2
    tags = extract_tags(res.clean_content)
    res.tags = tags
    res.tags_json = json.dumps(tags, ensure_ascii=False)
    if is_pure_share_or_spam(tags):
        res.status = "skipped"
        res.error = "2级淘汰:纯分享/无意图"
        res.tier = "D1"
        res.final_score = 0.0
        return res

    # 阶段 3
    lead_with_score = {
        "id": lid,
        "clean_content": res.clean_content,
        "content": lead.get("content"),
        "judge_intent_score": res.intent_score,
    }
    j = judge_8d_batch([lead_with_score])
    j3 = j.get(lid)
    if not j3:
        res.status = "failed"
        res.error = "3级失败:LLM 无返回"
        return res
    res.demand = j3["demand"]
    res.stage = j3["stage"]
    res.role = j3["role"]
    res.decision_maker = j3["decision_maker"]
    res.urgency = j3["urgency"]
    res.contact_openness = j3["contact_openness"]
    res.entity_size = j3["entity_size"]
    res.confidence = j3["confidence"]
    res.summary = j3["summary"]
    res.status = "ok_repaired" if j3.get("repaired") else "ok"

    # 阶段 4
    score = calc_final_score({
        "demand": res.demand, "stage": res.stage, "role": res.role,
        "decision_maker": res.decision_maker, "urgency": res.urgency,
        "contact_openness": res.contact_openness, "entity_size": res.entity_size,
        "confidence": res.confidence, "tags": res.tags,
    })
    res.final_score = score
    res.tier = calc_tier(res, score)
    return res


class IntentJudger:
    """对外主类, 单例模式使用."""
    def __init__(self):
        self.enabled = bool(JUDGE_ENABLED)

    def judge_lead(self, lead: dict) -> JudgeResult:
        return judge_full_pipeline(lead)

    def judge_batch(self, leads: list) -> list:
        return [judge_full_pipeline(l) for l in leads]
