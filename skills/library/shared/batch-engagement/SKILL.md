---
name: BatchEngagement
description: |
  批量互动流程：点赞/收藏/关注/浏览/评论等多账号轮询执行，不占用单账号任务槽。
metadata:
  platform: all
  capability: batch
  ui: /batch-engagement.html
  api_prefix: /api/centers/batch/
---

# 批量互动

与「账号中心 → 单账号任务」分离：

| 单账号任务 | 批量互动 |
|-----------|---------|
| 绑定一个账号槽位，长期调度 | 一次选多个账号，执行完即结束 |
| 评论获客、被动回复、搜索、发表 | 点赞、收藏、关注、浏览、指定轮次评论 |

**入口：** [批量互动.html](/batch-engagement.html)  
**存储：** `centers/tasks/batch_engagement_jobs.json`  
**执行：** `centers/batch_engagement/runner.py` → `dispatch.run_account_task`（`config.batch_job=true`）
