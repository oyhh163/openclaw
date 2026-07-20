"""
小红书数据模型 · Xiaohongshu Data Models
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class XHSUser(BaseModel):
    """小红书用户信息"""
    user_id: str
    nickname: str
    avatar: str = ""
    signature: str = ""
    followers_count: int = 0
    following_count: int = 0
    notes_count: int = 0
    liked_count: int = 0
    red_official: bool = False
    is_verified: bool = False


class XHSNote(BaseModel):
    """小红书笔记"""
    note_id: str
    title: str = ""
    desc: str = ""
    type: str = "normal"  # normal, video, image
    images: list[str] = Field(default_factory=list)
    video_url: str = ""
    tags: list[str] = Field(default_factory=list)
    author: XHSUser | None = None
    like_count: int = 0
    collect_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    created_at: datetime | None = None


class XHSComment(BaseModel):
    """小红书评论"""
    comment_id: str
    note_id: str
    user_id: str
    nickname: str = ""
    content: str
    like_count: int = 0
    reply_count: int = 0
    created_at: str = ""
    parent_comment_id: str = ""


class XHSActionResponse(BaseModel):
    """通用操作响应"""
    success: bool
    message: str = ""
    data: dict = Field(default_factory=dict)
    raw_response: str = ""


class XHSAccountInfo(BaseModel):
    """账号概览"""
    user_id: str
    nickname: str
    notes_today: int = 0
    notes_total: int = 0
    fans_total: int = 0
    daily_likes: int = 0
    daily_comments: int = 0
    daily_follows: int = 0
    daily_collects: int = 0
    risk_level: str = "normal"  # normal, cautious, restricted, banned
    remaining_actions_today: int = 0
