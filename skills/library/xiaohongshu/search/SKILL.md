---
name: XiaohongshuSearch
description: |
  小红书搜索/采集入口。意向获客请使用 acquisition Skill（本文指向标准流程）。
metadata:
  platform: xiaohongshu
  capability: search
  task_type: search
  aliases: [acquisition]
  canonical_skill: skills/library/xiaohongshu/acquisition/SKILL.md
  status: verified
  verified_at: "2026-06-10"
---

# 小红书 · 搜索 / 采集 Skill

> **意向获客（搜索帖子 → 抓评论 → 打分）请直接读：**  
> **[xiaohongshu/acquisition/SKILL.md](./acquisition/SKILL.md)**  
>  
> `task_type=search` 且 `runtime=local` 时，加载器与 `acquisition` 共用同一套 Skill 流程（见 `loader.py` :: `LOCAL_COLLECTION_TASK_TYPES`）。

---

## 执行标准（摘要）

1. `prepare_local_acquisition("xiaohongshu", "acquisition"|"search", config)`
2. 词库经 `task-package` → `_vocab_snapshot` 注入（见 acquisition Skill §2）
3. `run_analysis()` @ `platforms/xiaohongshu/tasks/acquisition.py`
4. 数据实时同步：`sync-lead` + `sync-progress`（见 shared/local-acquisition Skill §5.3）

完整步骤、词库结构、CDP 字段映射、验收清单 → **[acquisition/SKILL.md](./acquisition/SKILL.md)**。

---

## 与旧入口的区别

| 模式 | 入口 | 状态 |
|------|------|------|
| **意向获客（标准）** | `acquisition.py` :: `run_analysis` | ✅ verified |
| 账号中心 keyword 搜索 | `publisher.search_feeds` | draft，非意向链路 |

---

## 相关

- [本地平台采集标准](../../shared/local-acquisition/SKILL.md)
- [小红书获客执行标准](./acquisition/SKILL.md)
