"""批量任务类型（不绑定单一账号，可多账号轮询执行）。"""

from __future__ import annotations

# 仅允许在「批量任务」流程中创建的类型
BATCH_TASK_TYPES = frozenset(
    {
        "comment",
        "like",
        "collect",
        "follow",
        "page_view",
    }
)

# 兼容旧名
BATCH_ENGAGEMENT_TYPES = BATCH_TASK_TYPES

BATCH_TYPE_LABELS = {
    "comment": "💬 评论",
    "like": "👍 点赞",
    "collect": "⭐ 收藏",
    "follow": "👤 关注",
    "page_view": "👁️ 浏览",
}

# 各类型在 job.config 中常用字段（UI 提示用）
BATCH_CONFIG_HINTS = {
    "like": ["feed_id", "xsec_token"],
    "collect": ["feed_id", "xsec_token"],
    "page_view": ["feed_id", "xsec_token"],
    "follow": ["target_user_id"],
    "comment": ["execution_count"],
}
