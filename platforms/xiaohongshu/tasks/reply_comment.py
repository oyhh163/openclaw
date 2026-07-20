"""账号中心任务入口：被动回复评论/@。"""

from __future__ import annotations

from typing import Any

from platforms.xiaohongshu.passive_reply import run_reply_comment as _run


def run_reply_comment(session, business: dict, ctx: dict | None = None) -> dict[str, Any]:
    return _run(session, business, ctx)
