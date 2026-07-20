---
name: LocalControlHandoff
description: |
  标准 Skill：网页看板开启采集 → 打开本地控制面板（8765）→ 任务信息 URL 透传 → 连接后自动同步。
  解决「桌面页有任务、控制面板空白 / 需手动找任务」问题。
metadata:
  platform: all
  capability: local-control-handoff
  skill_library: skills/library/shared/local-control-handoff
  parent_skill: skills/library/shared/local-acquisition/SKILL.md
  desktop_entry: installer/mac/launcher.py
  web_entry: centers/桌面客户端.html
  min_openclaw_version: "1.5.4"
  status: verified
  verified_at: "2026-06-10"
---

# 本地控制面板 · 任务信息透传 Skill

> **适用场景：** 用户在网页看板点击「下载本地控制器 / 打开本地控制面板」，希望 **8765 控制面板立即显示当前活动、词库、搜索词**，连接服务器后自动 `campaign/start` 并进入采集。  
> **前置 Skill：** [本地平台意向采集](../local-acquisition/SKILL.md)

## 1. 端到端流程

```mermaid
sequenceDiagram
  participant Web as 网页看板
  participant Desk as 桌面客户端页
  participant Panel as 8765 控制面板
  participant CFG as launcher_config.json
  participant Srv as 远程看板 API

  Web->>Web: POST campaign/start
  Web->>Desk: 打开 /desktop-app.html?campaign_id=...
  Desk->>Desk: GET intent/campaign + vocab 补全参数
  Desk->>Panel: 打开 8765/?campaign_id=...&vocab_name=...
  Panel->>CFG: POST /api/pending-task
  Panel->>Panel: GET /api/task-info 展示「待连接」卡片
  Note over Panel: 用户可见活动名/词库/搜索词
  Panel->>Srv: POST /api/connect 登录
  Panel->>Srv: POST campaign/start bootstrap
  Panel->>Srv: GET local/current-task
  Panel->>Panel: 刷新为「采集中/已暂停」+ 实时进度
```

### 1.1 用户操作清单

| 步骤 | 页面 | 操作 | 成功标志 |
|------|------|------|----------|
| 1 | 意向数据明细 | 点击 **下载本地控制器** | 弹出桌面客户端页，顶部绿色任务条 |
| 2 | 桌面客户端 | 点击 **打开本地控制面板** | 8765 打开，**当前采集任务** 显示活动名、词库、搜索词，状态 **待连接** |
| 3 | 8765 | 填服务器 + 账号密码 → **连接** | `已连接 · 用户名`；任务状态变为采集中/已暂停 |
| 4 | 8765 | **启动 Chrome 并打开平台** | Chrome 9222 就绪，日志出现 Skill 与采集输出 |

> **关键：** 步骤 2 完成后 **不必先连接** 即可看到任务卡片；任务参数经 URL → `pending-task` → `launcher_config.json` 持久化。

---

## 2. 透传参数规范

### 2.1 网页 → 桌面客户端页（Query String）

| 参数 | 必填 | 说明 |
|------|------|------|
| `campaign_id` | ✅ | 意向活动 ID，如 `camp_5f6de704` |
| `source` | ✅ | 数据源 ID，如 `xiaohongshu` |
| `platform` | ✅ | 平台标识 |
| `server` | 推荐 | 看板根 URL，如 `http://streage.cn:8898` |
| `campaign_name` | 推荐 | 活动显示名 |
| `vocab_id` | 推荐 | 词库 ID |
| `vocab_name` | 推荐 | 词库显示名 |
| `keyword_count` | 可选 | 搜索词数量 |
| `keywords_preview` | 可选 | 前 8 个搜索词，`\|` 分隔 |
| `high_target` | 可选 | 高意向目标数 |

**生成入口：**

- `centers/意向数据明细.html` → `enrichLocalControllerQuery()` → `/desktop-app.html?...`
- 任意页可手动拼接相同参数

### 2.2 桌面客户端页 → 8765（Query String）

桌面页 `centers/桌面客户端.html` 在加载时：

1. 读取 URL 参数；
2. 调用 `GET /api/centers/intent/campaign?id=` 与 `GET /api/centers/vocab?name=` **补全词库与搜索词**；
3. 将所有参数拼入 `http://127.0.0.1:8765/?...` 赋给「打开本地控制面板」链接。

### 2.3 8765 → 本地持久化

控制面板 `applyPendingFromUrl()` 调用：

```
POST http://127.0.0.1:8765/api/pending-task
Body: { campaign_id, source_id, platform, campaign_name, server,
        vocab_id, vocab_name, keyword_count, high_target, keywords_preview }
```

写入 `~/.openclaw/launcher_config.json` 字段：

| 配置键 | 来源 |
|--------|------|
| `pending_campaign_id` | `campaign_id` |
| `pending_source_id` | `source_id` |
| `pending_platform` | `platform` |
| `pending_campaign_name` | `campaign_name` |
| `pending_vocab_id` / `pending_vocab_name` | 词库 |
| `pending_keyword_count` | 搜索词数 |
| `pending_keywords_preview` | 数组，最多 8 个 |
| `pending_high_target` | 高意向目标 |
| `server_url` | `server` |

### 2.4 连接后自动衔接

用户点击 **连接** 后，`launcher.py`：

1. `POST /api/auth/login` 获取 token；
2. `bootstrap_pending_campaign()` → `POST /api/centers/intent/campaign/start`；
3. `fetch_current_task_info()` → `GET /api/centers/local/current-task?campaign_id=`；
4. 控制面板 `/api/task-info` 返回完整进度（与采集中一致）。

---

## 3. 模块与 API

| 模块 | 路径 | 职责 |
|------|------|------|
| 意向明细页 | `centers/意向数据明细.html` | `prepareLocalTask()` + 透传 query |
| 桌面客户端页 | `centers/桌面客户端.html` | 补全活动/词库，生成 8765 链接 |
| 控制面板 UI | `installer/mac/launcher.py` → `CONTROL_HTML` | `applyPendingFromUrl()`、`renderTask()` |
| 待连接任务 | `launcher.py` → `pending_task_info()` | 未连接时展示任务卡片 |
| 持久化 | `launcher.py` → `save_pending_task()` | 写入 `launcher_config.json` |
| 连接引导 | `launcher.py` → `bootstrap_pending_campaign()` | 连接后同步 server 任务 |

### 3.1 本地控制面板 API

| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/pending-task` | POST | 接收网页透传，写入 config |
| `/api/task-info` | GET | 未连接：返回 `pending_task_info`；已连接：返回 `current-task` 缓存 |
| `/api/status` | GET | 含 `pending_campaign_id` 供前端决定是否刷新任务 |
| `/api/connect` | POST | 登录 + bootstrap + 刷新任务 |

---

## 4. 验收标准

### 4.1 透传（未连接）

打开：

```
http://127.0.0.1:8765/?campaign_id=camp_xxx&source=xiaohongshu&platform=xiaohongshu
  &server=http://streage.cn:8898&campaign_name=测试任务&vocab_name=测试词库
  &keyword_count=24&keywords_preview=词1|词2|词3&high_target=120
```

**期望：**

- 任务卡片状态 **待连接**（橙色）
- 显示活动名、词库、平台、数据源、搜索词数量
- 关键词示例行可见
- 高意向进度 `0 / 120 (0%)`
- 服务器地址输入框已预填（若传了 `server`）

### 4.2 连接后

- 状态变为 **采集中** 或 **已暂停**
- 进度数字与网页看板一致（或本地更新更及时）
- 运行日志出现 `已同步网页采集任务: {name}`

### 4.3 命令行自检

```bash
# 模拟 pending-task 写入
curl -s -X POST http://127.0.0.1:8765/api/pending-task \
  -H 'Content-Type: application/json' \
  -d '{"campaign_id":"camp_test","source_id":"xiaohongshu","platform":"xiaohongshu","campaign_name":"测试"}'

curl -s http://127.0.0.1:8765/api/task-info | python3 -m json.tool
```

---

## 5. 常见问题

| 现象 | 原因 | 处理 |
|------|------|------|
| 打开 8765 连接被拒绝 | OpenClaw.app 未启动 | 先启动 App，再点链接 |
| 控制面板无任务 | URL 无 `campaign_id` 或未调 `pending-task` | 从桌面客户端页进入，勿裸开 8765 |
| 待连接有任务，连接后变「无任务」 | 账号不一致 / 未 bootstrap | 确认与网页同账号；查日志 `同步网页任务失败` |
| 词库/搜索词为空 | 未传 vocab 且桌面页未拉 API | 检查登录态；确认 `enrichLocalControllerQuery` 执行 |
| 重启 App 后仍有任务 | `launcher_config.json` 持久化 | 正常；连接后会用 `pending_campaign_id` 优先匹配 |

---

## 6. 扩展与维护

新增入口页（如活动列表一键打开本地控制器）时：

1. 先 `POST campaign/start`（与明细页一致）；
2. 拼接 §2.1 全部推荐参数；
3. 打开 `/desktop-app.html?...` 或直接 `8765/?...`；
4. 在本 Skill 与 [local-acquisition](../local-acquisition/SKILL.md) 中补充入口说明。

**禁止：** 仅打开裸 `http://127.0.0.1:8765` 而不写 `pending-task` — 用户看不到任务上下文。
