---
name: XiaohongshuReplyComment
description: |
  小红书被动回复评论 Skill。轮询「评论和@」通知，对未处理条目在对应评论下楼中楼回复（非笔记一级评论）。
  触发：账号中心「回复评论」任务、reply_comment 定时任务、独立调试 passive_reply.py。
metadata:
  platform: xiaohongshu
  capability: reply_comment
  task_type: reply_comment
  project_id: comment-ops
  status: draft
  skill_library: skills/library/xiaohongshu/reply-comment
---

# 小红书 · 被动回复评论 Skill

> **Skill 库路径：** `skills/library/xiaohongshu/reply-comment/`  
> **状态：** draft（测试文案联调）  
> **边界：** 本 Skill 管「别人评论/@ 我时自动回评」；主动评论引流见 [comment](../comment/SKILL.md)。

---

## 1. 端到端流程

```mermaid
flowchart TD
  A[账号中心开启「回复评论」任务] --> B[dispatch.run_account_task]
  B --> C[browser_session.open_session]
  C --> D{主页已登录?}
  D -->|否| E[login_qr 截主页二维码]
  E --> F[用户 App 扫码]
  F --> D
  D -->|是| G[ops.execute_reply_comment]
  G --> H[passive_reply.run_reply_comment]
  H --> I[get_notification_mentions]
  I --> J[过滤已回复记录]
  J --> K[reply_to_comment_on_feed 楼中楼回复]
  K --> L[写入 passive_reply_state.json]
```

### 1.1 账号中心路径（生产）

```
runtime=server 的「回复评论」任务
  → skills/account_ops/dispatch.py
  → browser_session.open_session（Chrome 租约 + 主页登录）
  → skills/account_ops/ops.py :: execute_reply_comment
  → platforms/xiaohongshu/passive_reply.py :: run_reply_comment
  → cdp_publish.get_notification_mentions + reply_to_comment_on_feed（target_comment_id）
```

### 1.2 独立调试

```bash
cd ~/.openclaw/workspace
export DISPLAY=:99

python3 - <<'PY'
from skills.account_ops.browser_session import open_session
from skills.account_ops.business import load_business
from platforms.xiaohongshu.passive_reply import run_reply_comment

ctx = {
    "platform": "xiaohongshu",
    "account_id": "acc_default",
    "task_id": "debug_reply_comment",
    "task_type": "reply_comment",
    "config": {"dry_run": True, "max_replies": 3},
}
business = load_business(ctx)
with open_session(ctx, business) as session:
    print(run_reply_comment(session, business, ctx))
PY
```

---

## 2. 前置条件

| 检查 | 方法 | 通过标准 |
|------|------|----------|
| 主页登录 | `check_home_login()` | 可访问 `www.xiaohongshu.com` 且非登录弹窗 |
| CDP | `ensure_chrome_account` | 任务独立端口 + Profile |
| 项目关联 | `project_id=comment-ops` | 评论获客项目 |

**注意：** 本 Skill 使用 **主页登录**，不是创作者中心。

---

## 3. 运行状态（run_state）

| run_state | 含义 | 是否轮询 |
|-----------|------|----------|
| `idle` | 空闲（新建默认） | 否 |
| `running` | **运行中** | **是**，每 60s 扫描并回复 |
| `paused` | 已暂停 | 否 |
| `scheduled` | 定时待命（预留） | 到点后自动切 `running` |

**只有 `run_state=running` 时才会拉取通知/私信并回复。** 账号中心点「▶️ 开始运行」→ `running`；点「⏹️ 停止运行」→ `paused`。

API：`POST /api/centers/account/task/run-state` · body: `{ "run_state": "running" | "paused" | "idle" | "scheduled" }`

## 4. 轮询模式（持续运行）

开启任务后进入 **持续轮询**，直到在账号中心关闭：

| 层级 | 默认 | 说明 |
|------|------|------|
| 轮询间隔 | **60 秒** | `schedule.every` 或 `config.poll_interval_seconds` |
| 每轮上限 | **5 条** | `config.execution_count` / `max_replies` |
| 停止条件 | 关闭任务开关 | 发送 stop 信号，当前轮结束后退出 |

```
开启任务 → 打开 Chrome（一次）→ 每 60s 扫 mentions → 有新评论/@ 则回复 → 直到关闭
```

调度器每 8 秒检查到期任务，但被动回复任务运行中会占住 `_running`，不会重复启动。

## 4. 任务 config

| 字段 | 默认 | 说明 |
|------|------|------|
| `poll_interval_seconds` | `60` | 轮询间隔（秒），最小 15 |
| `reply_text` | `[测试] 感谢您的评论，我们会尽快回复～` | 回复正文 |
| `max_replies` | `execution_count` 或 `5` | 每轮最多回复条数（1–20） |
| `wait_seconds` | `8` | 拉取 mentions 等待秒数 |
| `dry_run` | `false` | 仅扫描不发送 |
| `runtime` | `server` | 云服务器执行 |

---

## 5. 去重与状态

已回复条目写入：

```
centers/tasks/passive_reply_state.json
```

键路径：`xiaohongshu.{account_id}.reply_comment[]`

同一 mention/comment 不会重复回复（保留最近 500 条 key）。

---

## 5. 代码地图

| 文件 | 职责 |
|------|------|
| `platforms/xiaohongshu/passive_reply.py` | 拉通知、去重、发评论回复 |
| `platforms/xiaohongshu/tasks/reply_comment.py` | 任务入口 |
| `skills/account_ops/ops.py` | `execute_reply_comment` |
| `skills/xiaohongshuskills/scripts/cdp_publish.py` | mentions API + 发评论 |

---

## 6. 验收清单

- [ ] 任务日志 phase=scan 显示「待回复 N 条」
- [ ] 成功时日志含 `已回复评论 …`（非「已回复笔记」）
- [ ] 对应评论下出现楼中楼测试回复（带 `[测试]` 前缀）
- [ ] `passive_reply_state.json` 写入新 key
- [ ] 第二轮执行不会重复回复同一通知

---

## 7. 排错

| 现象 | 原因 | 处理 |
|------|------|------|
| 待回复 0 但 App 有通知 | mentions 结构变化 | 开 `dry_run` 看 items；补 `_extract_note_from_mention` |
| 缺 note_id/xsec_token | 通知无笔记链接 | 跳过该条；检查 raw item 字段 |
| 评论发不出去 | 主页未登录 / 风控 | 重新扫码；降频 |
| 重复回复 | state 文件未写入 | 检查 `centers/tasks/` 写权限 |

---

## 8. 操作禁忌

1. **禁止** 用创作者中心登录代替主页登录
2. **禁止** 无去重直接高频回复（易触发风控）
3. test 文案会 **真实公开出现在笔记评论区**，标题带 `[测试]` 便于识别
4. 正式文案接入前请走词库/合规检查（禁用「私信我」等）

---

## 9. 延伸阅读

- 主动评论引流：[comment/SKILL.md](../comment/SKILL.md)
- 被动回复私信：[reply-dm/SKILL.md](../reply-dm/SKILL.md)
- 发表笔记：[publish/SKILL.md](../publish/SKILL.md)
