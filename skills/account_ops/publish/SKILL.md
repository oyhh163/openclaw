---
name: AccountPublish
description: |
  小红书发表任务入口（调度层）。完整流程、排错与验收见 Skill 库：
  skills/library/xiaohongshu/publish/SKILL.md
metadata:
  task_type: publish
  platform: xiaohongshu
  skill_library_ref: skills/library/xiaohongshu/publish/SKILL.md
---

# 小红书发表 · 调度入口

> **完整 Skill 文档（已调通）：** [skills/library/xiaohongshu/publish/SKILL.md](../../library/xiaohongshu/publish/SKILL.md)

本目录为账号中心 **dispatch → ops.execute_publish** 的薄入口；流程、登录、CDP 发布、验收标准均以 Skill 库为准。

## 快速链接

| 项 | 路径 |
|----|------|
| 任务实现 | `platforms/xiaohongshu/tasks/publish_note.py` |
| 执行入口 | `skills/account_ops/ops.py` :: `execute_publish` |
| 联调脚本 | `ops/run_publish_test.py` |

## 一句话流程

创作者中心登录 → `publish_note.run_publish` → CDP 填表 → AX 点击发布 → `/publish/success` → 笔记管理验收。
