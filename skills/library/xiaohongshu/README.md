# 小红书 · Skill 库

平台 ID：`xiaohongshu`

## 能力列表

| 能力 | 目录 | 状态 |
|------|------|------|
| 发表笔记 | [publish/](./publish/SKILL.md) | **verified** |
| 评论引流 | [comment/](./comment/SKILL.md) | draft |
| 拉取通知 | [reply/](./reply/SKILL.md) | draft |
| 被动回复评论 | [reply-comment/](./reply-comment/SKILL.md) | draft |
| 被动回复私信 | [reply-dm/](./reply-dm/SKILL.md) | draft |
| **意向获客（标准）** | [acquisition/](./acquisition/SKILL.md) | **verified** |
| 搜索/采集（入口） | [search/](./search/SKILL.md) | verified → 指向 acquisition |
| 互动 | [engagement/](./engagement/SKILL.md) | like/collect/follow/page_view |

## 两层登录

| 域 | 检测 | 用途 |
|----|------|------|
| 主页 | `check_home_login()` | 评论、搜索、互动 |
| 创作者中心 | `check_login()` | **发表** |

## 意向获客快速入口

Agent 执行搜索采集任务时读 **[acquisition/SKILL.md](./acquisition/SKILL.md)**（词库绑定、CDP、打分、同步全流程）。

## 相关代码

| 模块 | 路径 |
|------|------|
| 意向采集 | `platforms/xiaohongshu/tasks/acquisition.py` |
| 发表 | `platforms/xiaohongshu/tasks/publish_note.py` |
| CDP | `skills/xiaohongshuskills/scripts/cdp_publish.py` |
| 调度 | `skills/account_ops/dispatch.py` |
