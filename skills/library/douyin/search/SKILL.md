---
name: DouyinSearch
description: 抖音 central-ac 意向采集
metadata:
  platform: douyin
  capability: search
  task_type: search
  project_id: central-ac
  status: draft
---

# 抖音 · 搜索 / 采集 Skill

## 流程

关联 **central-ac**：

```
ops.execute_search → python3 platforms/douyin/tasks/acquisition.py
```

## 验收

- 进程 exit 0
- 采集数据 / 看板更新

详见 [crawl-display/SKILL.md](../../crawl-display/SKILL.md) 抖音章节。
