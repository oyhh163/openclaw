---
name: XiaohongshuLocalAcquisition
description: |
  小红书 · 本地意向采集 Skill。CDP 搜索帖子、抓取评论、词库打分、写入意向数据目录并同步看板。
metadata:
  platform: xiaohongshu
  capability: acquisition
  task_type: acquisition
  project_id: central-ac
  sub_task_id: acquisition
  runtime: local
  skill_library: skills/library/xiaohongshu/acquisition
  runtime_entry: platforms/xiaohongshu/tasks/acquisition.py
  parent_skill: skills/library/shared/local-acquisition/SKILL.md
  status: verified
  verified_at: "2026-06-10"
---

# 小红书 · 本地意向采集 Skill

> **前置：** 必须先完成 [本地平台采集标准 Skill](../../shared/local-acquisition/SKILL.md) 中的连接 + Chrome 步骤。  
> **运行时入口：** `platforms/xiaohongshu/tasks/acquisition.py` :: `run_analysis(**kwargs)`

## 1. 调用链

```
OpenClaw launcher (8765)
  → LocalExecutor._loop()
  → LocalTaskEngine._poll_once_remote()
  → GET /api/centers/local/current-task
  → POST /api/centers/task-package
  → TaskCenter.run("xiaohongshu", "acquisition", config=...)
  → run_analysis(**kwargs)
```

服务器创建任务（网页「启动意向」）：

```
IntentCenter.start_campaign_acquisition()
  → AccountCenter.add_task(type=acquisition, config.runtime=local, skill_id=acquisition)
```

## 2. 任务 config 字段

| 字段 | 必填 | 说明 |
|------|------|------|
| `runtime` | ✓ | 必须为 `local` |
| `campaign_id` | ✓ | 意向活动 ID |
| `vocab_id` | ✓ | 词库 ID → `centers/vocab/{id}.json` |
| `source_id` | ✓ | 通常 `xiaohongshu` |
| `high_target` |  | 高意向目标条数 |
| `skill_id` |  | 固定 `acquisition`，供 task-package 加载本 Skill |
| `owner_id` |  | 活动所属用户 |

词库注入（`_apply_task_config`）：

- `search_keywords` → 轮询搜索词
- `keywords.high/medium/low` → 评论打分
- `title_filters` → 帖子标题过滤（见 §4）
- `ban_keywords` → 评论黑名单

## 3. 采集主循环

```
for round in 1..MAX_ROUNDS:
  1. _search(keyword)           # CDP 打开搜索页，读 __INITIAL_STATE__
  2. 标题过滤 → new_feeds
  3. for feed in round_feeds:
       _get_comments(feed_id)   # CDP 打开笔记详情
       _analyze(comments)       # 词库打分 → high/medium/low/scanned
       _persist_lead()          # SQLite
       _save()                  # JSON + sync 回调
```

数据文件：

```
~/.openclaw/workspace/centers/intent/data/{campaign_id}/实时数据_{source_id}.json
~/.openclaw/workspace/centers/intent/data/{campaign_id}/实时报告_{source_id}.txt
```

## 4. 搜索页 JSON 字段映射（硬性标准）

小红书搜索 API 返回结构与早期代码不一致，**必须**按下列映射解析（`acquisition.py` :: `_search`）：

| 业务字段 | JSON 路径 | 错误写法（已废弃） |
|----------|-----------|-------------------|
| 帖子 ID | **`f.id`**（顶层） | `noteCard.noteId` |
| 标题 | **`noteCard.displayTitle`** | `noteCard.title` |
| 评论数 | **`noteCard.interactInfo.commentCount`** | `noteCard.commentCount` |
| xsec_token | **`f.xsecToken`** | — |

ID 若含 `#` 后缀，取 `#` 之前部分。

### 4.1 标题过滤规则

```python
# 有 title_filters 且标题非空：标题须包含任一 filter 词
# 标题为空：保留（搜索词已约束主题）
```

词库示例（代记账行业）：

```json
"title_filters": ["代记账", "代理记账", "代账", "记账", "报税", "财务"]
```

## 5. CDP 操作标准

| 操作 | 标准实现 | 端口 |
|------|----------|------|
| 检测端口 | `platforms/xiaohongshu/chrome.py` :: `detect_port()` | 优先 `OPENCLAW_CDP_PORT`，其次 config `chrome.ports` |
| 新建标签 | **`create_temp_tab(port)` → PUT /json/new** | 同左 |
| 关闭标签 | `close_tab_by_id(tab_id, port)` | |
| 搜索 URL | `https://www.xiaohongshu.com/search_result?keyword={kw}&source=web_explore_feed` | |
| 详情 URL | `https://www.xiaohongshu.com/explore/{feed_id}?xsec_token={token}` | |

评论提取：笔记页 `window.__INITIAL_STATE__.note.noteDetailMap[*].comments.list`

## 6. 日志语义

| 日志 | 含义 |
|------|------|
| `🔁 第N轮 搜索「词」` | 新一轮关键词 |
| `🔍 搜索「词」找到 N 篇` | CDP 搜索成功 |
| `新发现 M 篇，取 K 篇` | 通过标题过滤，进入读帖 |
| `📖 标题 (N评)` | 打开帖子 |
| `💬 获取 N 条评论` | 评论抓取成功 |
| `💬 未获取到评论，跳过` | 未登录 / token 失效 / ID 错误 |
| `📝 +N高意向` | 命中高意向词库 |
| `📋 +N条已扫描入库` | 低分评论仍入库 scanned |
| `❌ Chrome 不可用` | CDP 端口无 page 标签 |
| `⚠️ N 篇标题未匹配过滤器` | 标题过滤全灭 |

**只有「找到 N 篇」而没有「新发现 / 📖 / 💬」= 解析或过滤阶段失败。**

## 7. 验收

- [ ] 单轮搜索：`feeds` 含非空 `displayTitle` 与正确 `69809b...` 格式 ID
- [ ] 单帖评论：`_get_comments` ≥ 1 条
- [ ] 单帖分析：high+medium+low+scanned ≥ 1
- [ ] JSON 中 `progress.feedsScanned` 递增
- [ ] 网页看板 sync 后高/扫描数更新

### 7.1 本地单测（开发）

```bash
export OPENCLAW_CDP_PORT=9222
export OPENCLAW_WORKSPACE=$HOME/.openclaw/workspace
cd $OPENCLAW_WORKSPACE

python3 << 'PY'
import platforms.xiaohongshu.tasks.acquisition as acq
acq._apply_task_config({"config": {
    "vocab_id": "vocab_a499eb56",
    "campaign_id": "camp_5f6de704",
    "source_id": "xiaohongshu",
    "high_target": 120,
}})
acq._load()
feeds = acq._search("北京代记账多少钱", max_scrolls=1)
assert feeds and feeds[0]["title"], feeds
comments = acq._get_comments(feeds[0]["id"], feeds[0].get("xsecToken", ""))
print("feeds", len(feeds), "title", feeds[0]["title"][:30], "comments", len(comments))
PY
```

## 8. 相关代码

| 模块 | 路径 |
|------|------|
| 采集主逻辑 | `platforms/xiaohongshu/tasks/acquisition.py` |
| Chrome/CDP | `platforms/xiaohongshu/chrome.py` |
| 平台配置 | `platforms/xiaohongshu/config.json` |
| 本地引擎 | `centers/tasks/local_engine.py` |
| 任务路由 | `centers/tasks/center.py` → `_TASK_ROUTING["xiaohongshu"]["acquisition"]` |
| 补 red_id 子任务 | `platforms/xiaohongshu/tasks/fill_red_ids.py` |

## 9. 扩展其他平台

1. 复制本 Skill 结构到 `skills/library/{platform}/acquisition/SKILL.md`
2. 实现 `platforms/{platform}/tasks/acquisition.py` + `chrome.py`
3. 在 `registry.yaml` 注册 `task_type: acquisition`
4. 在 `local_engine.py` 的 remote 轮询中保持 `local/current-task` 不变（平台无关）
5. 更新 [local-acquisition 标准 Skill](../../shared/local-acquisition/SKILL.md) 平台表
