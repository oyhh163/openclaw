---
name: LocalPlatformAcquisition
description: |
  标准 Skill：网页看板启动意向 → 本机 OpenClaw 连接 → Chrome CDP → 平台采集脚本 → 词库绑定 → 数据落库 → 实时同步服务器。
  适用于 runtime=local 的 acquisition/search 任务。
metadata:
  platform: all
  capability: local-acquisition
  skill_library: skills/library/shared/local-acquisition
  runtime_entry: centers/tasks/local_engine.py
  loader: skills/library/loader.py
  desktop_entry: installer/mac/launcher.py
  min_openclaw_version: "1.5.6"
  status: verified
  verified_at: "2026-06-10"
---

# 本地平台意向采集 · 标准 Skill

> **适用：** Mac OpenClaw + 远程看板 + Chrome CDP 执行 **意向获客**（`task_type=acquisition`）。  
> **平台实现：** 小红书读 [xiaohongshu/acquisition/SKILL.md](../../xiaohongshu/acquisition/SKILL.md)（含词库绑定与搜索细节）。  
> **不适用：** `runtime=server`、发表/评论等非采集任务。

---

## 1. 端到端流程

```mermaid
flowchart TD
  A[网页看板登录] --> B[意向页 · 启动意向 / 下载本地控制器]
  B --> C[write_vocab_snapshot 绑定词库]
  C --> D[创建 local acquisition 任务]
  D --> E[OpenClaw 8765 连接 + 同账号登录]
  E --> F[prepare_local_acquisition 加载 Skill]
  F --> G[启动 Chrome 并登录平台]
  G --> H[local_engine 轮询 current-task]
  H --> I[task-package 注入 _vocab_snapshot]
  I --> J[run_analysis 搜索采集]
  J --> K[JSON + SQLite 双写]
  K --> L[sync-lead / sync-progress 实时推服务器]
  L --> M[控制器与意向明细数据一致]
```

### 1.1 用户操作清单

| 步骤 | 操作 | 成功标志 |
|------|------|----------|
| 1 | 网页看板 **同一账号** 登录 | 可见自己的意向活动 |
| 2 | 点击 **启动意向** 或 **下载本地控制器** | 服务器创建 `runtime=local` 任务 + 词库快照 |
| 3 | 打开 **OpenClaw.app**（≥1.5.6） | 日志 `OpenClaw v1.5.6 已启动` |
| 4 | 控制面板填服务器 + **账号密码** → **连接** | `已登录: xxx` |
| 5 | 确认 **当前采集任务** 卡片（活动名、词库名） | 非「无任务」 |
| 6 | **启动 Chrome 并打开平台** + 登录 | Chrome 已启动 |
| 7 | 观察运行日志 | 见 [§5 验收](#5-验收标准) |

> 网页账号、本地登录账号、活动 `owner_id` 必须一致。

---

## 2. Skill 强制加载

凡 `runtime=local` 且 `task_type ∈ {acquisition, search}`：

```python
from skills.library.loader import prepare_local_acquisition

prep = prepare_local_acquisition(platform, task_type, config)
if not prep.get("ok"):
    raise RuntimeError(prep["error"])  # 拒绝启动
```

| 阶段 | 调用位置 |
|------|----------|
| 网页启动意向 | `IntentCenter.start_campaign_acquisition` |
| 任务打包 | `server._build_task_package` |
| 本地轮询启动 | `local_engine._run_one_remote` |
| 任务中心执行 | `TaskCenter.run` |
| 平台脚本 | `run_analysis` 入口前 |

加载成功时 `config` 附带：

- `_skill_paths`: `[shared/local-acquisition/SKILL.md, {platform}/acquisition/SKILL.md]`
- `_skill_bundle`: shared_id + platform_id

连接 OpenClaw 时自动同步到本机 workspace：

```
centers/tasks, centers/intent, centers/vocab, platforms/xiaohongshu, skills/library, skills/account_ops
```

---

## 3. 词库关联（跨平台标准）

### 3.1 关系

```
意向活动 campaign ──vocab_id──► centers/vocab/vocab_xxx.json
       │
       ├── 快照  centers/intent/data/{campaign_id}/vocab.json
       └── 任务 config.vocab_id + task-package.vocab → config._vocab_snapshot
```

### 3.2 加载顺序（平台脚本统一）

1. `config._vocab_snapshot`（task-package，**首选**）
2. `intent/data/{campaign_id}/vocab.json`（启动意向快照）
3. `VocabCenter.load(vocab_id)`
4. 失败 → **抛错**，禁止默认词库

### 3.3 词库字段用途

| 字段 | 用途 |
|------|------|
| `search_keywords` | 搜索轮询关键词 |
| `keywords.high/medium/low` | 评论意向打分 |
| `ban_keywords` | 评论黑名单 |
| `title_filters` | 帖子标题过滤（`[]` = 不过滤） |

小红书字段映射与打分阈值见 [xiaohongshu/acquisition/SKILL.md §2–§6](../../xiaohongshu/acquisition/SKILL.md)。

---

## 4. 架构与模块

| 层级 | 路径 | 职责 |
|------|------|------|
| Skill 加载器 | `skills/library/loader.py` | `prepare_local_acquisition` |
| 共享 Skill | `skills/library/shared/local-acquisition/` | 本文 |
| 平台 Skill | `skills/library/{platform}/acquisition/` | 平台可执行细节 |
| 桌面控制面板 | `installer/mac/launcher.py` | 8765 UI |
| 本地引擎 | `centers/tasks/local_engine.py` | remote 轮询、同步 |
| 平台脚本 | `platforms/{platform}/tasks/acquisition.py` | 搜索/评论/打分 |
| 意向 DB | `centers/intent/db.py` | SQLite 明细 |
| 同步客户端 | `centers/intent/sync_client.py` | sync-lead / sync-progress / sync-data |

### 4.1 环境变量

| 变量 | 含义 |
|------|------|
| `OPENCLAW_LOCAL_STANDALONE=0` | 桌面 remote 模式 |
| `OPENCLAW_SERVER` | 看板 URL |
| `OPENCLAW_AUTH_TOKEN` | API Token |
| `OPENCLAW_CDP_PORT` | 默认 `9222` |
| `OPENCLAW_WORKSPACE` | `~/.openclaw/workspace` |

---

## 5. 服务端 API

### 5.1 任务发现（普通用户）

| API | 用途 |
|-----|------|
| **`GET /api/centers/local/current-task`** | 按活动 owner 匹配 local 任务（**首选**） |
| **`POST /api/centers/task-package`** | config + **vocab** + skill paths |
| `GET /api/centers/account` | 普通用户可能为空（勿单独依赖） |

### 5.2 启动意向

```http
POST /api/centers/intent/campaign/start
Body: { "campaign_id", "source_id", "platform" }
```

任务 config 必须含：

```json
{
  "runtime": "local",
  "campaign_id": "camp_xxx",
  "vocab_id": "vocab_xxx",
  "source_id": "xiaohongshu",
  "high_target": 20,
  "skill_id": "acquisition"
}
```

### 5.3 数据同步 API（实时）

| API | 频率 | 作用 |
|-----|------|------|
| `POST .../campaign/sync-lead` | 每条 high/medium/low | **意向明细增量** |
| `POST .../campaign/sync-progress` | 每次保存 | 进度计数 |
| `POST .../campaign/sync-data` | ~20s 全量 + 轮询 12s 兜底 | 快照对齐 |

本地引擎同步时 **以 JSON 最新快照为准**（避免空 DB 覆盖服务器）。

---

## 6. Chrome / CDP 标准

- 端口 `9222`，Profile `~/.openclaw/browser/openclaw/user-data`
- 须由控制面板按钮启动
- 新建标签：**`PUT /json/new`**（禁止 GET → 405）
- 实现：`platforms/{platform}/chrome.py` :: `create_temp_tab()`
- 就绪：`GET /json` 至少一个 `type=page` 标签

---

## 7. 数据一致性

| 消费者 | 数据源 |
|--------|--------|
| 本地控制器（8765） | 本地 SQLite（回退 JSON），与服务器 merge |
| 网页意向明细 | 服务器 SQLite（sync-lead 实时） |
| 网页活动统计 | 服务器 DB `load_realtime` |

每次采集 `_save()` 双写 JSON + `sync_realtime_snapshot` → 本地 DB。

---

## 8. 验收标准

2～3 分钟内日志应含：

```
🔍 搜索「…」找到 N 篇
新发现 M 篇，取 K 篇
📖 … (N评)
💬 获取 X 条评论
📝 +Y高意向
```

数据检查：

```bash
# 本地 DB
sqlite3 ~/.openclaw/workspace/centers/intent/intent.db \
  "SELECT level,count(*) FROM intent_leads WHERE campaign_id='camp_xxx' GROUP BY level;"
```

控制器高意向数 ≈ 网页明细高意向数（允许 2～3 秒延迟）。

---

## 9. 故障排查

| 现象 | 原因 | 处理 |
|------|------|------|
| 无任务 | 未连接 / 账号不一致 | 连接 + 网页启动意向 |
| Chrome 不可用 | 未启动 CDP | 控制面板启 Chrome |
| 有找到 N 篇，feedsScanned=0 | displayTitle/过滤/CDP GET | 读平台 acquisition Skill §4 |
| 控制器有数、明细无 | sync-lead 未生效 | 升级 ≥1.5.6，检查 token |
| 搜中央空调词 | 词库未绑定 / 多任务并行 | 检查 task-package vocab、暂停其他采集 |
| Skill 加载失败 | 缺 `skills/library` | 重连 OpenClaw 自动同步 |

---

## 10. 版本要求

| 组件 | 版本 |
|------|------|
| OpenClaw.app | **≥ 1.5.6**（实时 sync-lead、DB 双写、控制器 merge） |
| 看板 server | 含 sync-lead / sync-progress / local/current-task |

---

## 11. 相关 Skill

| Skill | 路径 |
|-------|------|
| **小红书获客（执行）** | [xiaohongshu/acquisition/SKILL.md](../../xiaohongshu/acquisition/SKILL.md) |
| 浏览器登录 | [browser-login/SKILL.md](../browser-login/SKILL.md) |
| 控制面板透传 | [local-control-handoff/SKILL.md](../local-control-handoff/SKILL.md) |
| CDP 操作 | [crawl-display/SKILL.md](../../crawl-display/SKILL.md) |

---

## 12. 变更记录

| 日期 | 说明 |
|------|------|
| 2026-06-10 | v1.0：current-task、CDP PUT、displayTitle |
| 2026-06-10 | v1.1：词库绑定链、sync-lead 实时同步、DB 双写、skills/library 同步 |
