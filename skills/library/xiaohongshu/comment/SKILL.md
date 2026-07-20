---
name: XiaohongshuComment
description: 小红书评论引流 Skill — 主页登录 + comment-ops 项目 + xhs_operator
metadata:
  platform: xiaohongshu
  capability: comment
  task_type: comment
  project_id: comment-ops
  status: draft
---

# 小红书 · 评论 Skill

## 前置条件

1. 账号中心关联项目 **comment-ops** / 子任务 **comment_ops**
2. 小红书 **主页** 已登录（`check_home_login()`，非创作者中心）
3. Chrome CDP 可用（账号独立 Profile）

## 账号中心路径

```
dispatch → open_session → ops.execute_comment
  → xhs_operator.run_daily_task(max_comments=execution_count)
```

## 配置

| 字段 | 说明 |
|------|------|
| execution_count | 本轮评论条数（1–30） |
| runtime | server / local |
| project_id | 必须为 `comment-ops` |

## 独立调试

```bash
cd ~/.openclaw/workspace/skills/xiaohongshuskills/scripts
# 确保 Chrome 9222 已开且主页已登录
python3 -c "from xhs_operator import run_daily_task; run_daily_task(max_comments=3)"
```

## 验收

- 任务日志 phase=done，无 error
- 目标笔记下出现评论（按项目脚本规则）

## 排错

| 现象 | 处理 |
|------|------|
| 需关联 comment-ops | 任务编辑里选「小红书评论获客」 |
| 未登录 | 任务日志扫码（主页 QR，非创作者） |
| CDP 403 | Chrome 加 `--remote-allow-origins='*'` |
