---
name: DouyinPublish
description: 抖音发表/内容生成 — content-creation 项目脚本
metadata:
  platform: douyin
  capability: publish
  task_type: publish
  project_id: content-creation
  status: draft
---

# 抖音 · 发表 / 内容生成 Skill

## 账号中心路径

```
dispatch → open_session（通用 Chrome）→ ops.execute_publish
  → platforms/douyin/tasks/content_gen.py
```

## 前置条件

- 关联 **content-creation** 项目，或 config 指定 `script`
- 环境变量：`OPENCLAW_ACCOUNT`, `OPENCLAW_PROJECT`

## 验收

- 脚本 exit 0
- 产出目录有当日内容文件

## 爬虫

抖音采集操作见 [crawl-display/SKILL.md](../../crawl-display/SKILL.md)。
