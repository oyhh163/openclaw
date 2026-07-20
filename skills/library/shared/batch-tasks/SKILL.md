---
name: BatchTasks
description: |
  批量任务：点赞/收藏/关注/浏览/评论等多账号轮询执行，不占用单账号任务槽。
metadata:
  platform: all
  capability: batch
  ui: /batch-tasks.html
  api_prefix: /api/centers/batch/
---

# 批量任务

与「账号中心 → 单账号任务」分离：

| 单账号任务 | 批量任务 |
|-----------|---------|
| 绑定一个账号槽位，长期调度 | 一次选多个账号，执行完即结束 |
| 评论获客、被动回复、搜索、发表 | 点赞、收藏、关注、浏览、指定轮次评论 |

**入口：** [批量任务.html](/batch-tasks.html)（旧链 `/batch-engagement.html` 仍可用）  
**存储：** `centers/tasks/batch_engagement_jobs.json`  
**执行：** `centers/batch_engagement/runner.py` → `dispatch.run_account_task`（`config.batch_job=true`）

## 运行方式

| 模式 | 行为 |
|------|------|
| `manual` | 仅点「开始执行」手动跑 |
| `cron` | `schedule.cron` 自动调度，可「开启 Cron」 |
| `hook` | `POST /api/centers/batch/hook` 触发 |

详见 [task-hook Skill](/skills/library/shared/task-hook/SKILL.md)。
