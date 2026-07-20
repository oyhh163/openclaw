"""V2.3 prompts 包: 集中管理 LLM 提示词.

3 个模板:
- base.txt         - system 通用
- validity_filter.txt - 阶段 1
- lead_judge.txt   - 阶段 3
- bad_cases.txt    - 后期填 (本期空)
"""
__all__ = [
    "BASE_PROMPT",
    "VALIDITY_FILTER_PROMPT",
    "LEAD_JUDGE_PROMPT",
    "BAD_CASES_PROMPT",
]

BASE_PROMPT = """你是 B2B 客户意向分析师, 负责分析小红书/抖音等社媒评论的购买意图.
工作原则:
- 严格基于评论内容, 不臆测
- 输出严格 JSON, 不用 markdown 包裹
- 不确定时 confidence 给低分
"""

VALIDITY_FILTER_PROMPT = """判断每条评论是否包含真实业务意图 (咨询/需求/求推荐/求对比/价格询问/企业 HR/招聘/创业 等).
排除: 纯分享/晒单/广告/同行/无意义短句.

输入: JSON 数组, 每条 {id, text}
输出: {"results": [{"id": N, "is_valid": bool, "intent_score": 0-1}, ...]}
"""

LEAD_JUDGE_PROMPT = """对每条评论做 8 维精判.

输入: JSON 数组, 每条 {id, text}
输出: {"results": [
  {
    "id": N,
    "demand": 1-5,           // 需求强度
    "stage": 1-5,            // 1=认知, 2=比较, 3=决策, 4=试用, 5=已购
    "role": "决策者|影响者|同行|广告|黑粉|助手|未知",
    "decision_maker": "是|否|不确定",
    "urgency": 1-5,          // 紧迫度
    "contact_openness": 1-5, // 联系开放度
    "entity_size": 1-5,      // 客户规模 (1=个人, 5=50+人)
    "confidence": 0-1,       // AI 把握度
    "summary": "1 句话总结"
  }, ...
]}
"""

BAD_CASES_PROMPT = """(本期 V2.3 留空, 后期 V2.4+ 填入典型 bad case 供 LLM 借鉴)"""
