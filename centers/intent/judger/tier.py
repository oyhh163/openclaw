"""V2.3 阶段 4: 主辅维度 70/30 加权 + S/A/B/C/D1/D2 分级 (0 token).

V2.3 核心 (Bug 9 修复): 6 维 LLM 同源强相关 → 简单加权会虚高 2-3 倍.
本模块用主辅维度分离, 彻底解决虚高问题.
详见 docs/intent-judge-dev-spec.md §2.6.
"""

# 维度分值 (0-5)
_ROLE_SCORES = {
    "决策者": 5.0,
    "影响者": 3.5,
    "助手":   2.0,
    "未知":   1.5,
    "同行":   0.5,
    "广告":   0.0,
    "黑粉":   0.0,
}
_DM_SCORES = {"是": 5.0, "不确定": 3.0, "否": 0.0}

# 阶段分 (1-5) → 0-5
def _stage_to_score(stage: int) -> float:
    """stage 1-5: 认知→比较→决策→试用→已购."""
    s = max(1, min(5, int(stage or 0)))
    if s == 1: return 1.0  # 认知
    if s == 2: return 2.5  # 比较
    if s == 3: return 4.0  # 决策
    if s == 4: return 4.5  # 试用
    if s == 5: return 0.0  # 已购 (反向)
    return 0.0


# V2.3 加权公式
def _calc_heat(demand: int, stage: int, urgency: int, contact_openness: int,
               main_ratio: float = 0.70) -> float:
    """主: max(demand, stage_score)  辅: (urgency + co)/2."""
    stage_s = _stage_to_score(stage)
    main = max(float(demand or 0), stage_s)
    aux = (float(urgency or 0) + float(contact_openness or 0)) / 2.0
    return main * main_ratio + aux * (1.0 - main_ratio)


def _calc_quality(dm: str, entity_size: int, role: str,
                  main_ratio: float = 0.70) -> float:
    """主: (dm + entity_size)/2  辅: role_score."""
    dm_s = _DM_SCORES.get(str(dm or ""), 1.5)
    main = (dm_s + float(entity_size or 0)) / 2.0
    aux = _ROLE_SCORES.get(str(role or ""), 1.5)
    return main * main_ratio + aux * (1.0 - main_ratio)


def calc_final_score(j, weights: dict = None) -> float:
    """V2.3 主辅维度公式.

    j 是 dataclass 或 dict, 含字段:
      demand, stage, role, decision_maker, urgency, contact_openness,
      entity_size, confidence, tags (list, optional)
    """
    w = weights or {
        "heat_main": 0.70,
        "quality_main": 0.70,
        "fe_heat": 0.50,
        "fe_quality": 0.40,
        "fe_trust": 0.10,
    }
    if isinstance(j, dict):
        d = j
    else:
        d = {
            "demand": getattr(j, "demand", 0),
            "stage": getattr(j, "stage", 0),
            "role": getattr(j, "role", ""),
            "decision_maker": getattr(j, "decision_maker", ""),
            "urgency": getattr(j, "urgency", 0),
            "contact_openness": getattr(j, "contact_openness", 0),
            "entity_size": getattr(j, "entity_size", 0),
            "confidence": getattr(j, "confidence", 0),
            "tags": getattr(j, "tags", []) or [],
        }
    heat = _calc_heat(
        d.get("demand", 0), d.get("stage", 0),
        d.get("urgency", 0), d.get("contact_openness", 0),
        main_ratio=w["heat_main"],
    )
    quality = _calc_quality(
        d.get("decision_maker", ""), d.get("entity_size", 0), d.get("role", ""),
        main_ratio=w["quality_main"],
    )
    trust = float(d.get("confidence", 0) or 0)
    score = heat * w["fe_heat"] + quality * w["fe_quality"] + trust * 5 * w["fe_trust"]
    # 标签加成: 需求/企业 类正向标签
    tags = d.get("tags") or []
    tag_bonus = 0.0
    if "企业" in tags:
        tag_bonus += 0.5
    if "需求" in tags:
        tag_bonus += 0.3
    if "价格" in tags:
        tag_bonus += 0.2
    score = min(score + tag_bonus * 0.3, 5.0)
    return round(score, 2)


def calc_tier(j, final_score: float = None) -> str:
    """综合得分 + 特殊规则 → S/A/B/C/D1/D2.

    特殊规则:
      1. role ∈ {同行, 广告, 黑粉}  → D1
      2. stage = 5 (已购)          → D2
      3. confidence < 0.5          → C 封顶
      4. role=影响者 AND dm=否 AND score>3.4 → B 封顶
      5. entity_size >= 4 AND score >= 2.5 → 至少 A
    """
    if isinstance(j, dict):
        d = j
    else:
        d = {
            "role": getattr(j, "role", ""),
            "stage": getattr(j, "stage", 0),
            "decision_maker": getattr(j, "decision_maker", ""),
            "entity_size": getattr(j, "entity_size", 0),
            "confidence": getattr(j, "confidence", 0),
        }
    role = str(d.get("role") or "")
    if role in ("同行", "广告", "黑粉"):
        return "D1"
    if int(d.get("stage") or 0) == 5:
        return "D2"
    if final_score is None:
        final_score = calc_final_score(j)
    if float(d.get("confidence") or 0) < 0.5:
        return "C" if final_score < 2.5 else "C"  # conf<0.5 强制 C
    if role == "影响者" and d.get("decision_maker") == "否" and final_score > 3.4:
        final_score = min(final_score, 3.4)
    if int(d.get("entity_size") or 0) >= 4 and final_score >= 2.5:
        final_score = max(final_score, 3.5)
    if final_score >= 4.0:
        return "S"
    if final_score >= 3.5:
        return "A"
    if final_score >= 2.5:
        return "B"
    if final_score >= 1.5:
        return "C"
    return "D1"  # 极低分也踢


def refine_action(tier: str) -> str:
    return {
        "S":  "1 小时内电话",
        "A":  "当天重点跟进",
        "B":  "3 天内培育",
        "C":  "14 天 nurture",
        "D1": "永久删除 (本期: 仅标记)",
        "D2": "180 天冷库 (本期: 仅分类)",
    }.get(tier, "未分级")
