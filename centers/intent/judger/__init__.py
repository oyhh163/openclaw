"""V2.3 judger 子包入口: 导出 IntentJudger 单例 (懒加载)."""
from .data_cleaner import clean_lead, clean_batch
from .sentence_classifier import extract_tags, is_pure_share_or_spam
from .tier import calc_final_score, calc_tier, refine_action
from .judger import IntentJudger, JudgeResult

_JUDGER = None


def get_judger():
    """获取 IntentJudger 单例."""
    global _JUDGER
    if _JUDGER is None:
        _JUDGER = IntentJudger()
    return _JUDGER


__all__ = [
    "clean_lead", "clean_batch",
    "extract_tags", "is_pure_share_or_spam",
    "calc_final_score", "calc_tier", "refine_action",
    "get_judger", "IntentJudger", "JudgeResult",
]
