---
name: XiaohongshuSearch
description: 小红书搜索/采集 Skill — 入口索引，本地意向采集请读 acquisition
metadata:
  platform: xiaohongshu
  capability: search
  task_type: search
  project_id: central-ac
  status: draft
---

# 小红书 · 搜索 / 采集 Skill

> **本地 Mac 意向采集（推荐、已 verified）** → 请读 **[acquisition/SKILL.md](./acquisition/SKILL.md)**  
> 标准端到端流程（OpenClaw + Chrome + 看板）→ **[shared/local-acquisition/SKILL.md](../shared/local-acquisition/SKILL.md)**

## 两种模式

### A. 本地意向用户采集（推荐 · verified）

关联 **central-ac** / 子任务 **acquisition** / `runtime=local`：

```
网页启动意向 → OpenClaw 连接 → Chrome CDP
  → platforms/xiaohongshu/tasks/acquisition.py :: run_analysis()
```

完整标准见 [acquisition/SKILL.md](./acquisition/SKILL.md)。

### B. 关键词搜索（服务端 / 旧模式）

任务 `config.keyword`（默认「社保」）：

```
publisher.search_feeds(keyword, sort_by="最新", note_type="图文")
```

## 配置

| 字段 | 说明 |
|------|------|
| project_id | `central-ac` |
| runtime | 本地采集必须为 `local` |
| skill_id | `acquisition` |
| keyword | 模式 B 搜索词 |
| execution_count | 账号中心执行次数 |

## 爬虫操作细节

补号、看板、JSON 格式见 [crawl-display/SKILL.md](../../crawl-display/SKILL.md)。

## 验收

- 模式 A：见 [acquisition §7](./acquisition/SKILL.md#7-验收)
- 模式 B：日志显示笔记条数
