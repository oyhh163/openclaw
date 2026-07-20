"""
抖音评论话术模板配置
==================
固定话术 + 轮换策略，避免重复使用相同话术
"""

# 引流话术模板（30字以内，自然亲切）
COMMENT_TEMPLATES = [
    "想了解更多社保方案，评论区聊聊~",
    "有社保问题可以问我，专业解答~",
    "关注我，每天分享社保干货知识",
    "需要社保托管服务，欢迎私信~",
    "看完有疑问？评论区留言，看到回复~",
    "社保断缴别慌，专业方案帮您解决~",
    "公积金贷款问题，点击主页私信咨询~",
    "西安社保问题，在线为您解答~",
    "专业社保托管，让您的社保不断缴~",
    "有任何社保疑问，评论区见~",
]

# 上一条使用的模板索引（模块级变量，用于轮换）
_last_template_index = -1


def get_random_template(last_used: str = None) -> str:
    """
    获取随机话术模板，确保不连续重复

    Args:
        last_used: 上一次使用的话术（用于避免连续重复）

    Returns:
        随机选择的话术
    """
    import random

    if not COMMENT_TEMPLATES:
        return "有社保问题欢迎咨询~"

    # 如果只有一个模板，直接返回
    if len(COMMENT_TEMPLATES) == 1:
        return COMMENT_TEMPLATES[0]

    # 排除上一个使用的，重新选择
    candidates = [t for i, t in enumerate(COMMENT_TEMPLATES) if t != last_used]
    if not candidates:
        candidates = COMMENT_TEMPLATES

    selected = random.choice(candidates)
    return selected


def get_template_by_index(index: int) -> str:
    """根据索引获取模板（用于调试）"""
    if 0 <= index < len(COMMENT_TEMPLATES):
        return COMMENT_TEMPLATES[index]
    return COMMENT_TEMPLATES[0] if COMMENT_TEMPLATES else ""
