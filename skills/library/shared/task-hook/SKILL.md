---
name: TaskHook
description: |
  账号/批量任务三种运行方式：手动、Cron 定时、Skill 钩子。
metadata:
  platform: all
  capability: hook
  api_account: /api/centers/account/task/hook
  api_batch: /api/centers/batch/hook
---

# 任务运行方式

| run_mode | 说明 |
|----------|------|
| `manual` | **手动执行**（原逻辑）：开启 / 立即执行 / 开始运行；开启后按 `schedule.every` 秒重复 |
| `cron` | **Cron 定时**：`schedule.cron` 五段表达式，如 `0 9 * * *`（每天 9:00） |
| `hook` | **Skill 钩子**：仅 `POST .../task/hook` 或 `batch/hook` 触发 |

旧字段 `run_mode=scheduled` 会自动视为 `manual`。

## Cron 示例

| 表达式 | 含义 |
|--------|------|
| `0 9 * * *` | 每天 9:00 |
| `0 */2 * * *` | 每 2 小时整点 |
| `30 8 * * 1-5` | 工作日 8:30 |

时区默认 `Asia/Shanghai`（写在 `schedule.tz`）。

## 账号任务钩子

`POST /api/centers/account/task/hook`

```json
{
  "hook_id": "hook_xxxxxxxx",
  "payload": { "action": "run" }
}
```

被动回复：`action` 可为 `start` / `stop` / `run`。

## 批量任务钩子

`POST /api/centers/batch/hook` — `{ "hook_id": "..." }`
