---
name: XiaohongshuLocalAcquisition
description: |
  小红书 · 本地意向获客 Skill（可执行标准）。
  读本文 + shared/local-acquisition 即可执行搜索采集：词库绑定 → CDP 搜索 → 抓评论 → 打分 → 落库 → 实时同步看板。
metadata:
  platform: xiaohongshu
  capability: acquisition
  task_type: acquisition
  project_id: intent-center
  sub_task_id: acquisition
  runtime: local
  skill_library: skills/library/xiaohongshu/acquisition
  runtime_entry: platforms/xiaohongshu/tasks/acquisition.py
  runtime_function: run_analysis
  parent_skill: skills/library/shared/local-acquisition/SKILL.md
  loader: skills/library/loader.py
  min_openclaw_version: "1.5.6"
  status: verified
  verified_at: "2026-06-10"
---

# 小红书 · 本地意向获客 Skill（执行标准）

> **Agent 执行采集时必读本文。**  
> 前置连接与 Chrome 步骤见 [本地平台采集标准 Skill](../../shared/local-acquisition/SKILL.md)。  
> **禁止** 在未加载 Skill 的情况下启动 `runtime=local` 的 acquisition 任务。

---

## 0. 一句话流程

```
网页启动意向 → 绑定词库 → OpenClaw 连接 → Chrome 登录
→ prepare_local_acquisition 加载 Skill
→ run_analysis 按 search_keywords 轮询搜索
→ 抓评论 → 词库打分 → 本地 DB/JSON → 增量同步服务器 → 看板明细实时可见
```

---

## 1. 强制入口（代码必须先过 Skill）

| 阶段 | 模块 | 动作 |
|------|------|------|
| 创建任务 | `IntentCenter.start_campaign_acquisition` | `attach_skill_defaults` 写入 `skill_id=acquisition` |
| 启动意向 | `centers/intent/vocab_snapshot.py` | `write_vocab_snapshot(campaign_id, vocab_id)` |
| 任务打包 | `server._build_task_package` | 返回 `config` + `vocab` + `skills.paths` |
| 本地轮询 | `local_engine._run_one_remote` | `prepare_local_acquisition()` **失败则拒绝启动** |
| 任务执行 | `TaskCenter.run` → `run_analysis` | `_apply_task_config` 加载词库后进入主循环 |

```python
from skills.library.loader import prepare_local_acquisition

prep = prepare_local_acquisition("xiaohongshu", "acquisition", config)
if not prep.get("ok"):
    raise RuntimeError(prep.get("error"))
config = prep["config"]  # 含 _skill_paths / _skill_bundle
```

---

## 2. 词库如何关联（核心）

### 2.1 三层绑定关系

```
意向活动 campaign_id  ──vocab_id──►  词库 centers/vocab/vocab_xxx.json
        │
        ├── 启动时快照  centers/intent/data/{campaign_id}/vocab.json
        │
        └── 任务 config  campaign_id + vocab_id + source_id + high_target
```

| 实体 | 示例 | 说明 |
|------|------|------|
| `campaign_id` | `camp_5facab8b` | 意向活动，决定数据目录 |
| `vocab_id` | `vocab_3af400cf` | 词库 ID，挂在活动上 |
| `source_id` | `xiaohongshu` | 数据源，决定文件名后缀 |
| `task_id` | `task_c86d009f` | 账号中心任务，执行器轮询用 |

### 2.2 词库文件结构（`centers/vocab/vocab_xxx.json`）

```json
{
  "name": "北京友邦保险获客词库",
  "search_keywords": ["友邦保险怎么样", "友邦保险价格", "..."],
  "keywords": {
    "high":   { "多少钱": 0.85, "报价": 0.9, "价格": 0.8 },
    "medium": { "怎么样": 0.6, "靠谱吗": 0.6, "理赔": 0.6 },
    "low":    { "分享": 0.3, "了解": 0.35 },
    "ban":    ["已买", "广告", "同行"]
  },
  "ban_keywords": ["已买", "广告"],
  "title_filters": ["友邦", "保险", "北京"]
}
```

| 字段 | 采集中的用途 |
|------|----------------|
| `search_keywords` | 每轮搜索关键词（轮询取模） |
| `keywords.high/medium/low` | 评论内容子串匹配 + 权重 → 意向分 |
| `ban_keywords` / `keywords.ban` | 命中则丢弃该评论 |
| `title_filters` | 帖子标题过滤；**空数组 = 不过滤** |

### 2.3 词库加载优先级（`acquisition.py` :: `_apply_task_config`）

**严格顺序，禁止静默回退到平台默认词库：**

1. **`config._vocab_snapshot`** — 来自 `POST /api/centers/task-package` 的 `vocab` 字段（**首选**）
2. **`centers/intent/data/{campaign_id}/vocab.json`** — 启动意向时写的快照
3. **`VocabCenter().load(vocab_id)`** — 词库中心文件
4. **失败** — `RuntimeError`，不继续采集

加载成功后注入全局：

| 全局变量 | 来源 |
|----------|------|
| `SEARCH_KEYWORDS` | `search_keywords` |
| `HIGH_KEYWORDS` / `MEDIUM_KEYWORDS` / `LOW_KEYWORDS` | `keywords.*` |
| `BAN_KEYWORDS` | `ban_keywords` 或 `keywords.ban` |
| `TITLE_FILTER` | `title_filters`（显式 `[]` 表示清空过滤） |

### 2.4 任务包如何带上词库

`local_engine._remote_tasks_from_current_task` 调用：

```http
POST /api/centers/task-package
Body: { "platform": "xiaohongshu", "account_id": "acc_default", "task_id": "task_xxx" }
```

响应：

```json
{
  "success": true,
  "task": { "config": { "campaign_id": "...", "vocab_id": "...", "runtime": "local" } },
  "vocab": { "search_keywords": [...], "keywords": {...}, "title_filters": [...] },
  "skills": { "paths": ["skills/library/shared/local-acquisition/SKILL.md", "..."] }
}
```

本地引擎将 `vocab` 注入 `config["_vocab_snapshot"]`，保证 Mac 与服务器词库一致。

### 2.5 词库错乱防护

- 同一时刻只跑 **一个** acquisition 线程（`local_engine` 互斥 + 单活动优选）
- 禁止多个 `run_state=running` 的 local 采集并行（服务端 `start_campaign_acquisition` 会 pause 其他活动）
- 本地 workspace 须存在 `skills/library/`（OpenClaw ≥1.5.4 连接时自动同步）

---

## 3. 采集主循环（`run_analysis`）

```
for round in 1..MAX_ROUNDS:
  if 高意向数 >= high_target: break

  keyword = search_keywords[(round-1) % len(search_keywords)]
  feeds = _search(keyword)                    # §4
  new_feeds = 标题过滤(feeds)                  # §4.2
  for feed in top MAX_FEEDS by commentCount:
    comments = _get_comments(feed.id)         # §5
    result = _analyze(comments, 词库打分)      # §6
    合并 high/medium/low/scanned
    _save()                                   # §7
```

---

## 4. 搜索帖子（`_search`）

### 4.1 搜索 URL

```
https://www.xiaohongshu.com/search_result?keyword={urlencode(kw)}&source=web_explore_feed
```

### 4.2 搜索页 JSON 字段映射（必须遵守）

| 业务字段 | 正确路径 | ❌ 废弃 |
|----------|----------|--------|
| 帖子 ID | **`f.id`**（搜索结果顶层） | `noteCard.noteId` |
| 标题 | **`noteCard.displayTitle`** → 回退 `title` / `desc` | 仅用 `noteCard.title` |
| 评论数 | **`noteCard.interactInfo.commentCount`**（字符串需 `int()`） | `noteCard.commentCount` |
| xsec_token | **`f.xsecToken`** | — |

### 4.3 标题过滤

```python
# title_filters 非空：标题须包含任一 filter 词才进入读帖
# title_filters 为 []：不过滤，所有 feeds 进入读帖
```

日志：`⚠️ 搜索到 N 篇，标题过滤后 0 篇` → 检查 `displayTitle` 解析或 `title_filters` 过严。

### 4.4 CDP 创建标签页

```http
PUT http://127.0.0.1:{port}/json/new
```

**禁止 GET**（405）。必须用 `platforms/xiaohongshu/chrome.py` :: `create_temp_tab()`。

端口：优先 `OPENCLAW_CDP_PORT`（默认 9222）。

---

## 5. 抓取评论（`_get_comments`）

详情 URL：

```
https://www.xiaohongshu.com/explore/{feed_id}?xsec_token={token}&xsec_source=pc_feed
```

JS 提取：

```javascript
window.__INITIAL_STATE__.note.noteDetailMap[*].comments.list
```

映射：`userInfo.userId`、`content`、`likeCount`、`createTime`。

未登录或 token 失效 → `💬 未获取到评论，跳过`。

---

## 6. 评论打分（`_analyze`）

对每条评论：

1. 跳过空 `user_id` / `content`
2. `ban_keywords` 正则命中 → 丢弃
3. 按 **high → medium → low** 顺序子串匹配，取最高权重 `kw_score`
4. `ai_score = round(kw_score * 100, 1)`
5. 分级：

| ai_score | level |
|----------|-------|
| ≥ 65 | `high` |
| ≥ 50 | `medium` |
| ≥ 30 | `low` |
| 其他 | `scanned`（仍入库） |

每条调用 `_persist_lead(level, entry)`。

---

## 7. 数据落库与实时同步

### 7.1 本地存储（双写）

| 存储 | 路径 |
|------|------|
| JSON 快照 | `centers/intent/data/{campaign_id}/实时数据_{source_id}.json` |
| SQLite | `centers/intent/intent.db`（表 `intent_leads` / `intent_runs`） |

每次 `_save()`：

1. 写 JSON
2. `db.sync_realtime_snapshot(campaign_id, source_id, data)` 镜像到 SQLite
3. `sync_progress_to_server` — 进度计数
4. 全量 `sync-data` 节流（20s 一次，兜底）

每条高/中/低意向 additionally：

- `db.upsert_lead(...)`
- **`sync_lead_to_server`** → `POST /api/centers/intent/campaign/sync-lead`（**明细页秒级可见**）

### 7.2 服务器 API

| API | 时机 | 作用 |
|-----|------|------|
| `POST .../sync-lead` | 每条 high/medium/low | 意向明细增量 |
| `POST .../sync-progress` | 每次 `_save` | 控制器计数 |
| `POST .../sync-data` | 每 20s + 轮询 12s 兜底 | 全量快照 |

### 7.3 控制器 vs 明细一致性

- 控制器（8765）：读 **本地 SQLite**（回退 JSON），与服务器进度 **merge 取较大值**
- 网页意向明细：读 **服务器 SQLite**（经 sync-lead 实时更新）

---

## 8. 日志验收标准

连接 + Chrome 登录后 **2～3 分钟**内应出现：

```
🚀 采集启动
🔁 第1轮 搜索「{search_keywords[0]}」 高0/{high_target}
🔍 搜索「…」找到 N 篇          # N>0
新发现 M 篇，取 K 篇            # M>0 才进入读帖
📖 {displayTitle} ({评论数}评)
💬 获取 X 条评论               # X>0
📝 +Y高意向  或  📋 +Z条已扫描入库
```

| 只有…没有… | 说明 |
|------------|------|
| 有 `🔁` 无 `🔍` | CDP/Chrome 未就绪 |
| 有 `🔍` 无 `新发现` | 标题过滤全灭或字段解析错误 |
| 有 `📖` 无 `💬` | 未登录 / feed_id 错误 |
| 有 `💬` 无 `📝` | 评论未命中高意向词（可能仍有 scanned） |

---

## 9. Agent 执行清单（可直接照做）

### 9.1 启动前检查

- [ ] `prepare_local_acquisition("xiaohongshu", "acquisition", config)` 返回 `ok: true`
- [ ] `config` 含 `campaign_id`、`vocab_id`、`_vocab_snapshot.search_keywords`
- [ ] `OPENCLAW_CDP_PORT=9222`，Chrome 已登录小红书
- [ ] `skills/library` 目录存在于 `OPENCLAW_WORKSPACE`

### 9.2 执行

```python
# TaskCenter 标准入口（生产环境）
TaskCenter().run(
    "xiaohongshu", "acquisition",
    account_id="acc_default",
    task_id="task_xxx",
    config=config,  # 含 _vocab_snapshot、_sync_callback
)
# 内部调用 run_analysis(**kwargs)
```

### 9.3 验收

- [ ] `实时数据_xiaohongshu.json` → `progress.feedsScanned` > 0
- [ ] `intent.db` → `intent_leads` 有 `level=high` 记录
- [ ] 网页意向明细与高意向数与控制器一致（刷新后）

---

## 10. 本地开发单测

```bash
export OPENCLAW_CDP_PORT=9222
export OPENCLAW_WORKSPACE=$HOME/.openclaw/workspace
cd $OPENCLAW_WORKSPACE

python3 << 'PY'
import json
import platforms.xiaohongshu.tasks.acquisition as acq

vocab = json.load(open("centers/vocab/vocab_3af400cf.json"))  # 换成你的 vocab_id
acq._apply_task_config({"config": {
    "campaign_id": "camp_5facab8b",
    "source_id": "xiaohongshu",
    "_vocab_snapshot": vocab,
    "high_target": 20,
}})
acq._load()
kw = acq.SEARCH_KEYWORDS[0]
feeds = acq._search(kw, max_scrolls=1)
assert feeds and feeds[0].get("title"), feeds
f = max(feeds, key=lambda x: x.get("commentCount", 0))
comments = acq._get_comments(f["id"], f.get("xsecToken", ""))
print("keyword", kw, "feeds", len(feeds), "title", f["title"][:40], "comments", len(comments))
if comments:
    r = acq._analyze(comments, f["title"], f["id"], kw)
    print("high", len(r["high"]), "medium", len(r["medium"]), "scanned", len(r["scanned"]))
PY
```

---

## 11. 相关代码索引

| 模块 | 路径 |
|------|------|
| 采集主逻辑 | `platforms/xiaohongshu/tasks/acquisition.py` |
| Chrome/CDP | `platforms/xiaohongshu/chrome.py` |
| 词库快照 | `centers/intent/vocab_snapshot.py` |
| 意向 DB | `centers/intent/db.py` |
| 服务器同步客户端 | `centers/intent/sync_client.py` |
| Skill 加载器 | `skills/library/loader.py` |
| 本地引擎 | `centers/tasks/local_engine.py` |
| 补 red_id | `platforms/xiaohongshu/tasks/fill_red_ids.py` |

---

## 12. 变更记录

| 日期 | 版本 | 说明 |
|------|------|------|
| 2026-06-10 | 1.0 | displayTitle 解析、PUT /json/new、词库绑定链 |
| 2026-06-10 | 1.1 | sync-lead/sync-progress 实时同步、DB 双写、词库防错乱、可执行 Agent 清单 |
