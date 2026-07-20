---
name: LocalPlatformAcquisition
description: |
  标准 Skill：网页看板启动意向 → 本机 OpenClaw 连接 → Chrome CDP → 平台采集脚本 → 数据落库 → 同步服务器。
  适用于 runtime=local 的 acquisition/search 任务，解决「连上了但没任务 / Chrome 不可用 / 搜到了但没数据」等常见问题。
metadata:
  platform: all
  capability: local-acquisition
  skill_library: skills/library/shared/local-acquisition
  runtime_entry: centers/tasks/local_engine.py
  loader: skills/library/loader.py
  desktop_entry: installer/mac/launcher.py
  min_openclaw_version: "1.5.4"
  status: verified
  verified_at: "2026-06-10"
---

# 本地平台意向采集 · 标准 Skill

> **适用场景：** 用户在 Mac 上安装 OpenClaw，连接远程看板（如 `http://streage.cn:8898`），用 Chrome 执行小红书等平台 **意向用户采集**（`task_type=acquisition`）。  
> **不适用：** 纯服务器端采集（`runtime=server`）、发表/评论等非采集任务。

## 1. 端到端流程（标准顺序）

```mermaid
flowchart TD
  A[网页看板登录] --> B[意向明细页 · 下载本地控制器]
  B --> C[POST campaign/start 创建 local 任务]
  C --> D[桌面客户端页 · 任务参数补全]
  D --> E[打开 8765 控制面板 · URL 透传 pending-task]
  E --> F[填写服务器 + 同账号密码 · 连接]
  F --> G[GET local/current-task 识别任务]
  G --> H[手动启动 Chrome 并登录平台]
  H --> I[local_engine 轮询 + CDP 就绪检测]
  I --> J[TaskCenter.run acquisition]
  J --> K[搜索 → 读帖 → 抓评论 → 打分]
  K --> L[本地 JSON/SQLite 落库]
  L --> M[sync-lead / sync-data 同步服务器]
  M --> N[网页看板刷新进度]
```

> **任务透传（8765 未连接即显示任务卡片）** → 读 **[local-control-handoff/SKILL.md](../local-control-handoff/SKILL.md)**

### 1.1 用户操作清单（必须按序）

| 步骤 | 操作 | 成功标志 |
|------|------|----------|
| 1 | 网页看板用 **同一账号** 登录 | 能看到自己的意向活动 |
| 2 | 意向明细页点击 **「下载本地控制器」** | 先出现「准备任务…」，再打开下载页；**8765 应显示待连接任务卡片** |
| 3 | 桌面页点击 **「打开本地控制面板」** | 8765 带任务参数打开（见 handoff Skill） |
| 4 | 安装/打开 **OpenClaw.app**（勿从 DMG 直接运行） | 日志 `OpenClaw v1.5.4+ 已启动` |
| 5 | 控制面板填服务器地址 + **账号密码** → **连接** | `已登录: xxx` |
| 6 | 确认 **当前采集任务** 卡片有活动名、状态「采集中」 | 不是「无任务」 |
| 7 | 点击 **「启动 Chrome 并打开{平台}」** | Chrome 已启动 + 已登录平台 |
| 8 | 观察运行日志 | 见 [§5 验收标准](#5-验收标准) |

> **禁止跳步：** 未连接就看不到真实任务；未启动 Chrome 只会轮询等待；网页账号与本地登录账号必须一致。

---

## 2.1 运行时强制加载（代码入口）

凡 `runtime=local` 且 `task_type ∈ {acquisition, search}`，**必须**经 `skills/library/loader.py`：

| 阶段 | 调用位置 |
|------|----------|
| 网页启动意向 | `IntentCenter.start_campaign_acquisition` → `attach_skill_defaults` |
| 任务打包 | `server._build_task_package` → `prepare_local_acquisition` |
| 本地轮询启动 | `local_engine._run_one_remote` → `prepare_local_acquisition` |
| 任务中心执行 | `TaskCenter.run` → `prepare_local_acquisition` |
| 平台脚本入口 | `acquisition.run_analysis` → `prepare_local_acquisition` |
| 桌面连接 | `launcher._handle_connect` → `workflow_checklist_lines` |

加载失败则 **拒绝启动采集**（返回 error 并写 task log phase=`skill`）。

## 2. 架构与模块

| 层级 | 路径 | 职责 |
|------|------|------|
| **Skill 加载器（强制）** | `skills/library/loader.py` | 创建/打包/启动/执行前读取 Skill |
| **Skill 文档（本文件）** | `skills/library/shared/local-acquisition/` | 标准流程、API、排错 |
| **平台实现 Skill** | `skills/library/{platform}/acquisition/` | 字段映射、CDP 细节 |
| **桌面控制面板** | `installer/mac/launcher.py` | 8765 UI、连接、启 Chrome、任务展示、**任务透传** |
| **本地任务引擎** | `centers/tasks/local_engine.py` | `remote` 模式轮询 + 拉起采集线程 |
| **平台采集脚本** | `platforms/{platform}/tasks/acquisition.py` | 搜索/评论/打分/落库 |
| **Chrome 工具** | `platforms/{platform}/chrome.py` | 端口检测、标签页 PUT 创建 |
| **看板 API** | `centers/server.py` | 任务创建、current-task、task-package、sync |
| **意向中心** | `centers/intent/center.py` | `start_campaign_acquisition` |

### 2.2 运行模式

| 环境变量 | 值 | 含义 |
|----------|-----|------|
| `OPENCLAW_LOCAL_STANDALONE` | `0` | 桌面 App **remote** 模式（连远程看板） |
| `OPENCLAW_SERVER` | 看板 URL | API 根地址 |
| `OPENCLAW_AUTH_TOKEN` | 登录 token | 所有 authenticated API 必带 |
| `OPENCLAW_CDP_PORT` | 默认 `9222` | OpenClaw 专用 Chrome 调试端口 |
| `OPENCLAW_WORKSPACE` | `~/.openclaw/workspace` | 数据与词库目录 |

---

## 3. 服务端 API（remote 模式必知）

### 3.1 不要用账号 API 单独判断任务

登录普通用户后，`GET /api/centers/account` 会因 **数据隔离** 返回空账号列表，但服务器上 **local 任务仍存在**。

| API | 方法 | 用途 |
|-----|------|------|
| **`/api/centers/local/current-task`** | GET | 按 **活动 owner** 匹配 local 任务（**首选**） |
| **`/api/centers/task-package`** | POST | 拉完整 config + 词库 + skill 指令 |
| `/api/centers/account` | GET | 仅 admin 或有可见账号的用户可用 |
| `/api/centers/intent/campaign/sync-data` | POST | 本地实时 JSON 回写服务器 |
| `/api/centers/local/heartbeat` | POST | 桌面 App 心跳 |

`local/current-task` 需 Header：`Authorization: Bearer {token}`

### 3.2 创建 local 任务

网页「下载本地控制器」或「启动意向」调用：

```
POST /api/centers/intent/campaign/start
Body: { campaign_id, source_id, platform }
```

任务 config 必须包含：

```json
{
  "runtime": "local",
  "campaign_id": "camp_xxx",
  "vocab_id": "vocab_xxx",
  "source_id": "xiaohongshu",
  "high_target": 120,
  "skill_id": "acquisition"
}
```

---

## 4. Chrome / CDP 标准

### 4.1 OpenClaw 专用 Chrome（Mac）

- **端口：** `9222`（`launcher_config.json` → `cdp_port`）
- **Profile：** `~/.openclaw/browser/openclaw/user-data`
- **必须由控制面板按钮启动**，不要与日常 Chrome 混用同一调试端口

### 4.2 CDP 就绪判定

```python
# centers/tasks/local_engine.py :: _is_cdp_ready()
GET http://127.0.0.1:{port}/json  → 至少有一个 type=page 的标签
```

### 4.3 创建临时标签页（硬性要求）

```http
PUT http://127.0.0.1:{port}/json/new
```

**禁止** 对 `/json/new` 使用 GET（Chrome 返回 **405**，会导致「搜到了但 0 数据」）。

实现须使用 `platforms/{platform}/chrome.py` :: `create_temp_tab()`。

### 4.4 登录

- 小红书：在 OpenClaw Chrome 内打开 `xiaohongshu.com` 并完成登录
- 未登录：能搜索但评论接口为空，日志 `💬 未获取到评论`

---

## 5. 验收标准

连接 + Chrome 就绪后 **2～3 分钟内** 运行日志应出现：

```
已发现运行中任务: {活动名}
任务 task_xxx 已在后台启动采集
🔁 第1轮 搜索「{关键词}」 高0/{目标}
🔍 搜索「{关键词}」找到 N 篇
新发现 M 篇，取 K 篇
📖 {帖子标题} ({评论数}评)
💬 获取 X 条评论
📝 +Y高意向  或  📋 +Z条已扫描入库
```

本地数据文件应有增量：

```
~/.openclaw/workspace/centers/intent/data/{campaign_id}/实时数据_{source_id}.json
```

关键字段：

| 字段 | 期望 |
|------|------|
| `progress.feedsScanned` | > 0 |
| `progress.totalComments` | > 0 |
| `high` / `medium` / `low` / `scanned` | 至少 scanned 有增长 |

---

## 6. 故障排查

### 6.1 控制面板「无任务」

| 现象 | 原因 | 处理 |
|------|------|------|
| 未连接 | `/api/task-info` 未登录 | 填账号密码点连接 |
| 旧版 OpenClaw | 无 `local/current-task` | 安装 **v1.5.4+**，从应用程序打开 |
| 账号不一致 | 活动 owner ≠ 登录用户 | 网页与本地用同一账号 |
| 未启动意向 | 服务器无 running local 任务 | 网页点「下载本地控制器」或「启动意向」 |

### 6.2 「Chrome 不可用 / 未就绪」

| 现象 | 原因 | 处理 |
|------|------|------|
| 未点启动 Chrome | CDP 9222 无监听 | 控制面板点「启动 Chrome」 |
| Chrome 被关 | 轮询时 `_is_cdp_ready()` false | 重新启动 Chrome |
| 用了系统 Chrome 9222 | 端口冲突 | 只用 OpenClaw 按钮启动 |

### 6.3 有「找到 N 篇」但 feedsScanned=0

| 现象 | 原因 | 处理 |
|------|------|------|
| 标题全空 + 过滤掉 | 搜索 JSON 字段解析错误 | 见 [小红书 acquisition Skill](../xiaohongshu/acquisition/SKILL.md) |
| 标题不匹配 title_filters | 词库过滤器过严 | 检查 `centers/vocab/{id}.json` → `title_filters` |
| `/json/new` 405 | 用了 GET | 必须用 PUT / `create_temp_tab` |

### 6.4 有评论但 0 高意向

- 正常：评论未命中词库关键词仍会进 `scanned`
- 检查词库 `keywords.high/medium/low`

### 6.5 快速自检命令（Mac）

```bash
# 1. 控制面板版本
curl -s http://127.0.0.1:8765/api/status | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('version'), d.get('connected'))"

# 2. CDP
curl -s http://127.0.0.1:9222/json/version

# 3. 本地进度
python3 -c "import json;d=json.load(open('$HOME/.openclaw/workspace/centers/intent/data/camp_xxx/实时数据_xiaohongshu.json'));print(d.get('progress'), len(d.get('high',[])), len(d.get('scanned',[])))"
```

---

## 7. 版本要求

| 组件 | 最低版本 | 说明 |
|------|----------|------|
| OpenClaw.app | **1.5.4** | current-task、CDP PUT、字段解析 |
| 看板 server | 含 `local/current-task` 路由 | `centers/server.py` |
| Python | 3.9+ | 内置 venv |

下载：`/download/OpenClaw.dmg?v=154`

---

## 8. 相关 Skill

| Skill | 路径 |
|-------|------|
| 浏览器登录（前置） | [shared/browser-login/SKILL.md](../browser-login/SKILL.md) |
| 小红书采集实现 | [xiaohongshu/acquisition/SKILL.md](../../xiaohongshu/acquisition/SKILL.md) |
| CDP 操作细节 | [crawl-display/SKILL.md](../../crawl-display/SKILL.md) |
| 小红书搜索（旧入口） | [xiaohongshu/search/SKILL.md](../../xiaohongshu/search/SKILL.md) |

---

## 9. 变更记录

| 日期 | 版本 | 说明 |
|------|------|------|
| 2026-06-10 | 1.0 | 首次 verified：remote 轮询 current-task、CDP PUT、XHS displayTitle 解析 |
