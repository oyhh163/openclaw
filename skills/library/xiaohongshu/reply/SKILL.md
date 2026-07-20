---
name: XiaohongshuReply
description: 小红书拉取评论/@ 通知 Skill — 仅拉取 mentions 列表，不自动回复
metadata:
  platform: xiaohongshu
  capability: reply
  task_type: reply
  project_id: comment-ops
  status: draft
---

# 小红书 · 拉取通知 Skill

> 自动回复请用 [reply-comment](../reply-comment/SKILL.md) 或 [reply-dm](../reply-dm/SKILL.md)。

## 流程

```
dispatch → open_session（主页登录）→ ops.execute_reply
  → publisher.get_notification_mentions(wait_seconds=8)
```

## 前置条件

- 小红书已登录 CDP 会话
- 建议关联 **comment-ops** 项目

## 验收

- 返回 `mentions` 数量
- 任务日志记录拉取条数
