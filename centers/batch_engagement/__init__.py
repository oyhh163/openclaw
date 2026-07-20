"""批量任务：多账号轮询执行点赞/关注/评论等，不绑定单一账号槽位任务。"""

from centers.batch_engagement.types import (
    BATCH_ENGAGEMENT_TYPES,
    BATCH_TASK_TYPES,
    BATCH_TYPE_LABELS,
)

__all__ = ["BATCH_TASK_TYPES", "BATCH_ENGAGEMENT_TYPES", "BATCH_TYPE_LABELS"]
