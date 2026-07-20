---
name: XiaohongshuEngagement
description: 小红书互动 Skill — 点赞、收藏、浏览、关注（需 feed_id + xsec_token）
metadata:
  platform: xiaohongshu
  capabilities: [like, collect, follow, page_view]
  status: draft
---

# 小红书 · 互动 Skill（like / collect / follow / page_view）

## 共性

任务 `config` 需配置目标笔记：

```json
{
  "feed_id": "笔记ID",
  "xsec_token": "搜索/详情接口返回的 token"
}
```

需已登录 CDP 会话（`session.publisher`）。

## 各 task_type

| 类型 | 入口 | 说明 |
|------|------|------|
| like | `execute_like` | `get_feed_detail` → `_like_note()` |
| collect | `execute_collect` | `get_feed_detail` → `_collect_note()` |
| page_view | `execute_page_view` | `get_feed_detail` 读标题 |
| follow | `execute_follow` | 待接 `target_user_id` CDP |

## 验收

- like/collect/page_view：任务 success，日志含 feed_id 或标题
- follow：当前返回「待接 CDP 接口」
