"""
V2.7 意向判断规则模块
- list_rules: 列出所有活动的规则 (campaign_id + name + version + updated_at)
- get_rule(cid): 拿单条规则的完整内容
- save_rule(cid, data): 保存/更新规则 (覆盖式)
- delete_rule(cid): 删除规则
- optimize_rule_with_llm(cid, trigger, context): 用 LLM 优化规则
- seed_all_campaigns(): 给所有没有规则的活动生成初始规则
"""
from __future__ import annotations
import json
import re
import time
import traceback
from typing import Any, Dict, List, Optional

from centers.intent import db as _db


RULE_FIELDS = [
    "target_customer", "pain_points", "buying_signals", "not_buying_signals",
    "tier_criteria", "decision_factors", "negative_keywords", "system_prompt_append",
]


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _fetch_rule(cid: str) -> Optional[Dict[str, Any]]:
    with _db._LOCK, _db._conn() as c:
        cur = c.execute(
            "SELECT campaign_id, target_customer, pain_points, buying_signals, not_buying_signals, "
            "tier_criteria, decision_factors, negative_keywords, system_prompt_append, "
            "source, version, last_optimize_at, last_optimize_reason, optimize_history, "
            "created_at, updated_at FROM intent_rules WHERE campaign_id=?", (cid,))
        row = cur.fetchone()
        if not row:
            return None
        cols = [d[0] for d in cur.description]
        d = dict(zip(cols, row))
        try:
            d["tier_criteria"] = json.loads(d.get("tier_criteria") or "{}")
        except Exception:
            d["tier_criteria"] = {}
        try:
            d["optimize_history"] = json.loads(d.get("optimize_history") or "[]")
        except Exception:
            d["optimize_history"] = []
        return d


def list_rules() -> Dict[str, Any]:
    """列出所有活动的规则状态"""
    try:
        with _db._LOCK, _db._conn() as c:
            cur = c.execute("""
                SELECT r.campaign_id, COALESCE(c.name, r.campaign_id) as name,
                       COALESCE(c.emoji, '') as emoji,
                       r.source, r.version, r.last_optimize_at, r.last_optimize_reason,
                       r.updated_at
                FROM intent_rules r
                LEFT JOIN intent_campaigns c ON c.id = r.campaign_id
                ORDER BY r.updated_at DESC
            """)
            cols = [d[0] for d in cur.description]
            rules = [dict(zip(cols, row)) for row in cur.fetchall()]

            camp_cur = c.execute("SELECT id, name, emoji FROM intent_campaigns ORDER BY name")
            camp_cols = [d[0] for d in camp_cur.description]
            campaigns = [dict(zip(camp_cols, row)) for row in camp_cur.fetchall()]

        existing_ids = {r["campaign_id"] for r in rules}
        for camp in campaigns:
            camp["has_rule"] = camp["id"] in existing_ids
        return {"success": True, "rules": rules, "campaigns": campaigns}
    except Exception as e:
        return {"success": False, "error": f"列出规则失败: {e}"}


def get_rule(cid: str) -> Dict[str, Any]:
    """拿单条规则的完整内容"""
    try:
        d = _fetch_rule(cid)
        if not d:
            return {"success": False, "error": f"活动 {cid} 没有规则"}
        return {"success": True, "rule": d}
    except Exception as e:
        return {"success": False, "error": f"拿规则失败: {e}"}


def save_rule(cid: str, data: Dict[str, Any], source: str = "manual", reason: str = "") -> Dict[str, Any]:
    """保存/更新规则 (覆盖式, 保留 optimize_history)"""
    try:
        existing = _fetch_rule(cid) or {}
        tier_criteria = data.get("tier_criteria")
        if isinstance(tier_criteria, dict):
            tier_criteria_str = json.dumps(tier_criteria, ensure_ascii=False)
        else:
            tier_criteria_str = str(tier_criteria or "{}")

        old_history = existing.get("optimize_history") or []
        if source != "manual" or reason:
            new_entry = {
                "at": _now(),
                "source": source,
                "reason": reason,
                "version_before": existing.get("version", 0),
            }
            old_history = (old_history + [new_entry])[-5:]
        history_str = json.dumps(old_history, ensure_ascii=False)

        # 自动优化才 version+1
        new_version = existing.get("version", 0)
        if source != "manual" or reason:
            new_version = new_version + 1
        new_version = max(new_version, 1)

        with _db._LOCK, _db._conn() as c:
            # 先拿 created_at
            cur = c.execute("SELECT created_at FROM intent_rules WHERE campaign_id=?", (cid,))
            row = cur.fetchone()
            created_at = row[0] if row else _now()
            c.execute("""
                INSERT INTO intent_rules (
                    campaign_id, target_customer, pain_points, buying_signals, not_buying_signals,
                    tier_criteria, decision_factors, negative_keywords, system_prompt_append,
                    source, version, last_optimize_at, last_optimize_reason, optimize_history,
                    created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(campaign_id) DO UPDATE SET
                    target_customer=excluded.target_customer,
                    pain_points=excluded.pain_points,
                    buying_signals=excluded.buying_signals,
                    not_buying_signals=excluded.not_buying_signals,
                    tier_criteria=excluded.tier_criteria,
                    decision_factors=excluded.decision_factors,
                    negative_keywords=excluded.negative_keywords,
                    system_prompt_append=excluded.system_prompt_append,
                    source=excluded.source,
                    version=excluded.version,
                    last_optimize_at=excluded.last_optimize_at,
                    last_optimize_reason=excluded.last_optimize_reason,
                    optimize_history=excluded.optimize_history,
                    updated_at=excluded.updated_at
            """, (
                cid,
                str(data.get("target_customer", "") or ""),
                str(data.get("pain_points", "") or ""),
                str(data.get("buying_signals", "") or ""),
                str(data.get("not_buying_signals", "") or ""),
                tier_criteria_str,
                str(data.get("decision_factors", "") or ""),
                str(data.get("negative_keywords", "") or ""),
                str(data.get("system_prompt_append", "") or ""),
                source,
                new_version,
                _now() if source != "manual" or reason else existing.get("last_optimize_at", ""),
                reason or existing.get("last_optimize_reason", ""),
                history_str,
                created_at,
                _now(),
            ))
        return {"success": True, "campaign_id": cid, "version": new_version}
    except Exception as e:
        return {"success": False, "error": f"保存规则失败: {e}", "trace": traceback.format_exc()}


def delete_rule(cid: str) -> Dict[str, Any]:
    try:
        with _db._LOCK, _db._conn() as c:
            cur = c.execute("DELETE FROM intent_rules WHERE campaign_id=?", (cid,))
            deleted = cur.rowcount
        return {"success": True, "deleted": deleted}
    except Exception as e:
        return {"success": False, "error": f"删除规则失败: {e}"}


def _build_optimize_prompt(cid: str, name: str, description: str, current_rule: Optional[Dict[str, Any]],
                            trigger: str, context: Dict[str, Any]) -> str:
    """构造 LLM 优化规则的 prompt"""
    current_str = ""
    if current_rule:
        current_str = f"""
当前规则 (version {current_rule.get('version', 1)}):
- 目标客户: {current_rule.get('target_customer', '')}
- 痛点: {current_rule.get('pain_points', '')}
- 购买信号: {current_rule.get('buying_signals', '')}
- 非购买信号: {current_rule.get('not_buying_signals', '')}
- 等级标准: {json.dumps(current_rule.get('tier_criteria', {}), ensure_ascii=False)}
- 决策因素: {current_rule.get('decision_factors', '')}
- 排除关键词: {current_rule.get('negative_keywords', '')}
- 附加 prompt: {current_rule.get('system_prompt_append', '')}
"""
    else:
        current_str = "(暂无规则, 需要从零生成)"

    context_str = ""
    if trigger == "judge" and context.get("batch_result"):
        br = context["batch_result"]
        context_str = f"""
最近一批追踪结果 (共 {br.get('total', 0)} 条):
- S 级: {br.get('S', 0)}
- A 级: {br.get('A', 0)}
- B 级: {br.get('B', 0)}
- C 级: {br.get('C', 0)}
- D1/D2 级: {br.get('D1', 0) + br.get('D2', 0)}
- 降级/未分析: {br.get('degraded', 0)}

典型 S 级 lead 摘要 (前 3 条):
{json.dumps((br.get('sample_S_summaries') or [])[:3], ensure_ascii=False, indent=2)}

典型 C/D 级 lead 摘要 (前 3 条):
{json.dumps((br.get('sample_low_summaries') or [])[:3], ensure_ascii=False, indent=2)}
"""
    elif trigger == "feedback" and context.get("feedback_list"):
        fb_list = context["feedback_list"]
        context_str = f"""
最近的客户反馈 (共 {len(fb_list)} 条):
{json.dumps(fb_list[:20], ensure_ascii=False, indent=2)}

请分析这些反馈跟当前精判结果的偏差, 优化规则.
"""
    elif trigger == "seed":
        context_str = "(这是首次生成, 请基于活动名/描述, 创造一组合理的初始规则)"

    return f"""你是一个资深的 B2B 销售策略专家, 专门帮优化"意向客户判断规则".

活动: {name} (id: {cid})
活动描述: {description or '(无)'}

{current_str}

{context_str}

请基于以上信息, 输出**优化后**的多维度结构化规则 (JSON 格式):

{{
  "target_customer": "目标客户画像 (1-2 句话)",
  "pain_points": "客户痛点列表 (用 \\\\n 分隔, 每行一个痛点, 至少 3 条)",
  "buying_signals": "购买信号关键词 (用 \\\\n 分隔, 每行一个, 至少 3 条)",
  "not_buying_signals": "非购买信号关键词 (用 \\\\n 分隔, 每行一个, 至少 3 条)",
  "tier_criteria": {{
    "S": "S 级标准 (极强意向, 30 天内高概率成交)",
    "A": "A 级标准 (强意向, 90 天内可能成交)",
    "B": "B 级标准 (中等意向, 3-6 个月可能成交)",
    "C": "C 级标准 (弱意向, 6 个月以上才可能)"
  }},
  "decision_factors": "关键决策因素 (用 \\\\n 分隔, 至少 3 条)",
  "negative_keywords": "排除关键词 (用 \\\\n 分隔, 命中直接打 D 级)",
  "system_prompt_append": "附加给 LLM 的额外 prompt 文本 (例如行业背景、注意事项)"
}}

要求:
1. 严格 JSON 格式, 不要任何额外说明文字
2. 每个字段都要填, 不要留空
3. 规则要具体可执行, 不要空泛
4. JSON 中的换行用 \\\\n 表示
5. 等级标准要差异化明显
"""


def optimize_rule_with_llm(cid: str, trigger: str = "manual", context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """用 LLM 优化规则 (trigger: judge / feedback / manual / seed)"""
    context = context or {}
    try:
        with _db._LOCK, _db._conn() as c:
            cur = c.execute("SELECT id, name, description FROM intent_campaigns WHERE id=?", (cid,))
            camp_row = cur.fetchone()
            if not camp_row:
                return {"success": False, "error": f"活动 {cid} 不存在"}
            name, description = camp_row[1], camp_row[2]
        current_rule = _fetch_rule(cid)

        from centers.intent.judger.judger import _llm_call
        prompt = _build_optimize_prompt(cid, name, description, current_rule, trigger, context)
        system_msg = "你是 B2B 销售策略专家, 严格按 JSON 输出, 不要 markdown 包裹。"
        response = _llm_call(prompt, system=system_msg, max_tokens=3000, json_mode=True)

        if not response:
            return {"success": False, "error": "LLM 调用失败 (返回空)"}

        if isinstance(response, dict):
            new_rule = response
        else:
            response_str = str(response).strip()
            if response_str.startswith("```"):
                response_str = re.sub(r"^```(?:json)?\s*", "", response_str)
                response_str = re.sub(r"\s*```$", "", response_str)
            try:
                new_rule = json.loads(response_str)
            except Exception as e:
                return {"success": False, "error": f"LLM 返回不是 JSON: {e}", "raw": response_str[:500]}

        old_v = current_rule.get("version", 0) if current_rule else 0
        reason_map = {
            "judge": f"基于最近追踪结果自动优化 (v{old_v} → v{old_v + 1})",
            "feedback": f"基于客户反馈自动优化 (v{old_v} → v{old_v + 1})",
            "seed": f"LLM 首次生成初始规则 (v1)",
            "manual": "手动触发 LLM 优化",
        }
        save_res = save_rule(cid, new_rule, source=f"auto_optimized_{trigger}", reason=reason_map.get(trigger, "auto"))
        if not save_res.get("success"):
            return save_res
        return {"success": True, "campaign_id": cid, "version": save_res["version"], "rule": new_rule}
    except Exception as e:
        return {"success": False, "error": f"LLM 优化失败: {e}", "trace": traceback.format_exc()}


def seed_all_campaigns(force: bool = False) -> Dict[str, Any]:
    """给所有活动生成初始规则 (force=True 会重新生成)"""
    try:
        with _db._LOCK, _db._conn() as c:
            if force:
                cur = c.execute("SELECT id, name, description FROM intent_campaigns")
            else:
                cur = c.execute("""
                    SELECT c.id, c.name, c.description FROM intent_campaigns c
                    LEFT JOIN intent_rules r ON r.campaign_id = c.id
                    WHERE r.campaign_id IS NULL
                """)
            camps = [{"id": r[0], "name": r[1], "description": r[2]} for r in cur.fetchall()]

        results = []
        for camp in camps:
            try:
                res = optimize_rule_with_llm(camp["id"], trigger="seed", context={"name": camp["name"], "description": camp["description"]})
                results.append({"campaign_id": camp["id"], "name": camp["name"], "success": res.get("success", False), "error": res.get("error", "")})
            except Exception as e:
                results.append({"campaign_id": camp["id"], "name": camp["name"], "success": False, "error": str(e)})

        success_count = sum(1 for r in results if r["success"])
        return {"success": True, "total": len(camps), "success_count": success_count, "results": results}
    except Exception as e:
        return {"success": False, "error": f"Seed 失败: {e}", "trace": traceback.format_exc()}


def build_rule_prompt_section(cid: str) -> str:
    """把规则格式化成 LLM prompt 片段, 注入到 judge prompt"""
    rule = _fetch_rule(cid)
    if not rule:
        return ""
    parts = ["\n\n## 客户自定义意向判断规则 (必须严格遵守)\n"]
    if rule.get("target_customer"):
        parts.append(f"**目标客户**: {rule['target_customer']}")
    if rule.get("pain_points"):
        parts.append(f"**核心痛点**:\n{rule['pain_points']}")
    if rule.get("buying_signals"):
        parts.append(f"**购买信号** (出现这些 → 提升等级):\n{rule['buying_signals']}")
    if rule.get("not_buying_signals"):
        parts.append(f"**非购买信号** (出现这些 → 降低等级):\n{rule['not_buying_signals']}")
    if rule.get("tier_criteria"):
        tc = rule["tier_criteria"]
        if isinstance(tc, dict) and tc:
            parts.append("**等级标准** (S > A > B > C):")
            for tier in ["S", "A", "B", "C"]:
                if tc.get(tier):
                    parts.append(f"  - {tier}: {tc[tier]}")
    if rule.get("decision_factors"):
        parts.append(f"**关键决策因素**:\n{rule['decision_factors']}")
    if rule.get("negative_keywords"):
        parts.append(f"**排除关键词** (命中 → D 级):\n{rule['negative_keywords']}")
    if rule.get("system_prompt_append"):
        parts.append(f"**附加指引**:\n{rule['system_prompt_append']}")
    parts.append(f"\n(规则版本: v{rule.get('version', 1)}, 来源: {rule.get('source', '?')}, 更新时间: {rule.get('updated_at', '?')})")
    return "\n".join(parts)
