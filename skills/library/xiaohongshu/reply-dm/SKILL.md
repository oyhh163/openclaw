---
name: XiaohongshuReplyDm
description: |
  小红书被动回复私信 Skill。打开私信页扫描未读会话，对未处理会话发送测试回复。
  触发：账号中心「回复私信」任务、reply_dm 定时任务、独立调试 passive_reply.py。
metadata:
  platform: xiaohongshu
  capability: reply_dm
  task_type: reply_dm
  project_id: comment-ops
  status: draft
  skill_library: skills/library/xiaohongshu/reply-dm
---

# 小红书 · 被动回复私信 Skill

> **Skill 库路径：** `skills/library/xiaohongshu/reply-dm/`  
> **状态：** draft（测试文案联调）  
> **边界：** 本 Skill 管「别人私聊我时自动回消息」；评论/@ 见 [reply-comment](../reply-comment/SKILL.md)。

---

## 1. 端到端流程

```mermaid
flowchart TD
  A[账号中心开启「回复私信」任务] --> B[dispatch.run_account_task]
  B --> C[browser_session.open_session]
  C --> D{主页已登录?}
  D -->|否| E[login_qr 截主页二维码]
  E --> F[用户 App 扫码]
  F --> D
  D -->|是| G[ops.execute_reply_dm]
  G --> H[passive_reply.run_reply_dm]
  H --> I[打开 xiaohongshu.com/im]
  I --> J[DOM 扫描未读会话]
  J --> K[点击会话 + 填测试文案 + 发送]
  K --> L[写入 passive_reply_state.json]
```

### 1.1 账号中心路径（生产）

```
runtime=server 的「回复私信」任务
  → skills/account_ops/dispatch.py
  → browser_session.open_session
  → skills/account_ops/ops.py :: execute_reply_dm
  → platforms/xiaohongshu/passive_reply.py :: run_reply_dm
```

### 1.2 独立调试

```bash
cd ~/.openclaw/workspace
export DISPLAY=:99

python3 - <<'PY'
from skills.account_ops.browser_session import open_session
from skills.account_ops.business import load_business
from platforms.xiaohongshu.passive_reply import run_reply_dm

ctx = {
    "platform": "xiaohongshu",
    "account_id": "acc_default",
    "task_id": "debug_reply_dm",
    "task_type": "reply_dm",
    "config": {"dry_run": True, "max_replies": 3},
}
business = load_business(ctx)
with open_session(ctx, business) as session:
    print(run_reply_dm(session, business, ctx))
PY
```

---

## 2. 前置条件

| 检查 | 方法 | 通过标准 |
|------|------|----------|
| 主页登录 | `check_home_login()` | 可打开私信页 |
| CDP | 任务独立 Chrome | Profile 与账号一致 |
| 项目关联 | `comment-ops` | 评论获客项目 |

私信页 URL：`https://www.xiaohongshu.com/im`

---

## 3. 运行状态（run_state）

| run_state | 含义 | 是否轮询 |
|-----------|------|----------|
| `idle` | 空闲 | 否 |
| `running` | **运行中** | **是** |
| `paused` | 已暂停 | 否 |
| `scheduled` | 定时待命（预留 cron / 指定时间） | 到点自动开始 |

仅 `running` 状态下扫描 `/im` 并回复私信。

## 4. 轮询模式（持续运行）

开启任务后 **持续轮询**，直到账号中心关闭任务：

| 层级 | 默认 | 说明 |
|------|------|------|
| 轮询间隔 | **60 秒** | `schedule.every` 或 `config.poll_interval_seconds` |
| 每轮上限 | **5 条** | `config.execution_count` / `max_replies` |
| 停止 | 关闭任务 | 当前轮结束后退出，Chrome 释放 |

```
开启 → Chrome 登录（一次）→ 每 60s 打开 /im 扫未读 → 回复 → 直到关闭
```

## 4. 任务 config

| 字段 | 默认 | 说明 |
|------|------|------|
| `poll_interval_seconds` | `60` | 轮询间隔（秒），最小 15 |
| `reply_text` | `[测试] 您好，已收到您的私信，稍后回复您～` | 私信正文 |
| `max_replies` | `execution_count` 或 `5` | 每轮最多回复会话数 |
| `dry_run` | `false` | 仅扫描不发送 |
| `runtime` | `server` | 云服务器执行 |

---

## 4. 去重与状态

```
centers/tasks/passive_reply_state.json
```

键路径：`xiaohongshu.{account_id}.reply_dm[]`

---

## 5. 实现说明（CDP DOM）

私信页 DOM 会改版，当前采用 **best-effort** 策略：

1. 导航 `/im`
2. 在会话列表中找带未读角标/「未读」文案的项
3. 点击会话 → 找 textarea/contenteditable → 填文案 → 点「发送」

若页面结构变化，优先更新 `passive_reply.py` 中 `list_unread_dm_chats` / `send_dm_reply` 的选择器。

---

## 6. 代码地图

| 文件 | 职责 |
|------|------|
| `platforms/xiaohongshu/passive_reply.py` | 扫未读、发私信 |
| `platforms/xiaohongshu/tasks/reply_dm.py` | 任务入口 |
| `skills/account_ops/ops.py` | `execute_reply_dm` |

---

## 7. 验收清单

- [ ] 任务日志显示「未读会话 N 个，待回复 M 个」
- [ ] App 私信对话中出现 `[测试]` 回复
- [ ] `passive_reply_state.json` 记录已回复会话 key
- [ ] 同一会话不会重复自动回复

---

## 8. 排错

| 现象 | 原因 | 处理 |
|------|------|------|
| 未读 0 | DOM 选择器失效 | 手动打开 `/im` 对照 class；更新选择器 |
| dm_input_not_found | 会话未点开 | 检查 click 逻辑 |
| dm_send_button_not_found | 发送按钮文案变化 | 补选择器或 AX 点击 |
| 主页未登录 | 扫码过期 | 账号中心重新扫码 |

---

## 9. 操作禁忌

1. **禁止** 无间隔高频私信（易封号）
2. test 文案会 **真实发给用户**，务必带 `[测试]` 前缀
3. 正式业务文案需合规审核后再替换 `reply_text`

---

## 10. 延伸阅读

- 被动回复评论：[reply-comment/SKILL.md](../reply-comment/SKILL.md)
- 平台总览：[README.md](../README.md)
