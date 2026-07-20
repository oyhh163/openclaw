---
name: crawl-display-ops
description: |
  小红书 + 抖音的【纯操作】Skill：Chrome/CDP 启动、爬虫脚本怎么跑、
  用户 ID 怎么补、看板怎么起、数据 JSON 怎么读写、页面怎么显示 ID。
  不含业务设计（搜索词、意向规则、行业目标）——业务请读各平台 config 与 centers/vocab。
metadata:
  trigger: 爬虫操作 / 怎么采集 / 怎么补号 / 启动看板 / CDP / fill / 实时数据格式
  platforms: [xiaohongshu, douyin]
  scope: operations-only
---

# 双平台爬虫操作 Skill（不含业务配置）

> **边界：** 本 Skill 只讲「怎么操作」。  
> **业务**（搜什么词、打多少分算高意向、写到哪个行业目录）→ 读配置，不要写死在本 Skill：
> - `platforms/xiaohongshu/config.json` / `platforms/douyin/config.json`
> - `centers/vocab/{词库名}.json`
> - `centers/projects/projects.json`
> - 业务细则文档（待单独维护）：`ops/docs/爬虫业务配置说明.md`

工作目录：`~/.openclaw/workspace`

---

## 0. 操作前检查（固定三步）

```bash
cd ~/.openclaw/workspace

# ① 看板 HTTP（8898）
pgrep -af "centers/server.py" || nohup python3 centers/server.py >>/tmp/centers-server.log 2>&1 &

# ② Chrome CDP（18800 优先，9222 备用）
curl -s http://127.0.0.1:18800/json/version || curl -s http://127.0.0.1:9222/json/version

# ③ 账号是否可跑（仅读状态，不改业务规则）
python3 -c "import json;print(json.load(open('centers/accounts/account_states.json')))"
```

`health` 为 `blocked` / `cooling` 时 **停止采集**，先处理账号。

---

## 1. Chrome / CDP 操作

### 1.1 端口

| 端口 | 典型用途 |
|------|----------|
| **18800** | 采集、评论 API、小红书 fill_red_ids |
| **9222** | 小红书评论引流 `xhs_operator`、fill_author_ids |
| **8898** | 看板 `centers/server.py` |

端口列表以各平台 `config.json` → `chrome.ports` 为准。

### 1.2 启动 Chrome（Linux）

```bash
google-chrome \
  --remote-debugging-port=18800 \
  --remote-allow-origins='*' \
  --user-data-dir="$HOME/.openclaw/browser/openclaw/user-data" \
  --no-first-run --no-default-browser-check \
  "about:blank" &
```

> Chrome 148+ 必须加 `--remote-allow-origins='*'`，否则 WebSocket CDP 403。

### 1.3 启动 Chrome（Mac）

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=18800 \
  --remote-allow-origins='*' \
  --user-data-dir="$HOME/.openclaw/browser/openclaw/user-data" \
  --no-first-run "about:blank" &
```

9222 日常 profile：`xhs_ops/start_chrome.sh`

### 1.4 验证 CDP

```bash
curl -s http://127.0.0.1:18800/json/version
curl -s http://127.0.0.1:18800/json | python3 -m json.tool   # 标签页列表
```

采集前确认目标平台已在浏览器中**登录**（小红书 / 抖音）。

---

## 2. 小红书 · 操作

### 2.1 脚本与能力

| 脚本 | 能力 | 默认 CDP |
|------|------|----------|
| `platforms/xiaohongshu/tasks/acquisition.py` | 搜索 → 进帖 → 滚评论 → 写 JSON → **自动**调 fill | 18800/9222 |
| `platforms/xiaohongshu/tasks/fill_red_ids.py` | 补 `red_id`（可搜小红书号） | 18800/9222 |
| `xhs_ops/fill_ac_red_ids.py` | 同上（独立入口） | 18800/9222 |
| `xhs_ops/xhs_operator.py` | 评论引流调度（非采集） | **9222** |
| `xhs_ops/fill_author_ids.py` | 补帖子作者 ID → `ops_state.json` | **9222** |

**跑采集：**

```bash
cd ~/.openclaw/workspace
python3 platforms/xiaohongshu/tasks/acquisition.py
```

**输出路径不在本 Skill 写死**，从配置读：

```bash
python3 -c "
from platforms.xiaohongshu.config import CONFIG
CONFIG.load()
print(CONFIG.data_file('realtime_json'))
"
```

### 2.2 采集操作链（技术步骤）

```
detect_port() → 选已登录 XHS 标签页
  → 按 config + 词库中的 search_keywords 搜索（业务配置）
  → CDP 进帖、滚评论区、提取评论文本
  → 按词库 keywords 打分 → 写入 high/medium/low/possible（分级阈值在词库/脚本配置）
  → save 到 config 指定的 realtime_json
  → run_fill() 补 red_id
```

### 2.3 补 red_id 操作

**机制：** CDP 打开 `https://www.xiaohongshu.com/user/profile/{user_id}` → 执行 `config.json` 里 `fill_red_ids.extract_script` → 读 `__INITIAL_STATE__` 得 `redId`

```bash
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --status
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --max=50
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --dry-run
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --force --max=100
```

**被其他脚本调用：**

```python
from platforms.xiaohongshu.tasks.fill_red_ids import run_fill
run_fill(data_ref=data_dict, no_stdout_title=True, max_users=50)
```

**参数：** `--max=N` 每批上限；`--force` 覆盖已有 red_id；`--dry-run` 只统计不写盘。

### 2.4 小红书 JSON 字段（操作/展示用）

| 字段 | 操作含义 |
|------|----------|
| `user_id` | 内部 profile ID，用于打开主页、fill 输入 |
| `red_id` | **fill 产出**，App 可搜的小红书号 |
| `nickname` | 昵称 |
| `content` | 评论 |
| `score` / `matched_keywords` | 采集脚本写入（打分规则见业务配置） |
| `source_platform` | 固定写 `xiaohongshu` 时，看板可按平台筛 |

---

## 3. 抖音 · 操作

### 3.1 脚本与能力（按技术方式选，不按行业选）

| 脚本 | 评论获取方式 | 用户 ID 是否可靠 | 何时用 |
|------|--------------|------------------|--------|
| `platforms/douyin/tasks/batch_collect_enterprise.py` | **评论 API**（CDP 内 fetch） | ✅ | 需要可靠抖音号时 **优先** |
| `platforms/douyin/workflow_beijing.md` | browser 导航 + CDP fetch API | ✅ | 手动/Agent 逐步操作时参考 |
| `platforms/douyin/tasks/fix_beijing_user_ids.py` | 回源评论 API 修复 ID | ✅ | 历史脏数据修复 |
| `platforms/douyin/tasks/douyin_collect_simple.py` | DOM 文本 scrape | ❌ | 仅快速试跑，需后续 fix |
| `platforms/douyin/tasks/acquisition.py` | DOM scrape | ❌ | 同上 |
| `platforms/douyin/tasks/fill_user_ids.py` | — | — | **未实现，勿用** |

**常用命令：**

```bash
cd ~/.openclaw/workspace

# API 批量（视频列表在脚本内或需改脚本 — 属业务配置）
python3 platforms/douyin/tasks/batch_collect_enterprise.py

# DOM 简易采集（词库名参数 = 业务配置）
python3 platforms/douyin/tasks/douyin_collect_simple.py [vocab_name]

# DOM 引擎
python3 platforms/douyin/tasks/acquisition.py
```

**输出路径：**

```bash
python3 -c "
from platforms.douyin.config import CONFIG as C
print(C.data_file('realtime_json'))
"
```

或写入脚本内指定的 JSON 路径（改路径 = 业务/运维配置，不是本 Skill 范畴）。

### 3.2 评论 API 操作（标准写法）

**必须在已登录抖音的页面 context 内执行**（带 cookie），禁止裸 requests。

```javascript
// 在 CDP Runtime.evaluate 中 async 执行
const r = await fetch(
  'https://www.douyin.com/aweme/v1/web/comment/list/?aweme_id=' + videoId +
  '&count=50&cursor=' + cursor + '&item_type=0',
  { credentials: 'include', headers: { 'Accept': 'application/json' } }
);
const d = await r.json();
// d.comments[].user.sec_uid
// d.comments[].user.unique_id || user.short_id
// d.comments[].text
// d.comments[].user.nickname
```

**Python 侧（WebSocket CDP）：** 见 `batch_collect_enterprise.py` 的 `do_fetch()`、`fix_beijing_user_ids.py` 的 `_fetch_comments_index()`。

**分页：** `cursor` + `has_more`，每页最多 50 条。

### 3.3 抖音 ID 写入规范（操作硬性规则）

| 字段 | 存什么 | 能否 App 搜人 |
|------|--------|---------------|
| `user_id` | **优先** `unique_id`，否则 `sec_uid` | unique_id ✅ |
| `unique_id` | 短抖音号 | ✅ |
| `sec_uid` | `MS4wLjAB...` | ❌ 仅内部去重 |

```python
# ✅ 正确
user_id = unique_id or sec_uid or ""
if not user_id:
    continue

# ❌ 禁止
user_id = comment_text
user_id = unique_id or comment_text
```

展示给用户搜人时，`user_id` 应为短号；`sec_uid` 单独字段保存。

### 3.4 修复脏数据操作

**脚本：** `platforms/douyin/tasks/fix_beijing_user_ids.py`  
（脚本名含 beijing 是历史原因；操作上是**通用**「按 video_id 回源 API 修 ID」）

```bash
# 默认 DATA_PATH 在脚本顶部常量，可改路径指向任意 JSON
python3 platforms/douyin/tasks/fix_beijing_user_ids.py              # 修 sec_uid + unique_id
python3 platforms/douyin/tasks/fix_beijing_user_ids.py --searchable # user_id → 可搜短号
python3 platforms/douyin/tasks/fix_beijing_user_ids.py --dry-run
```

**阶段说明：**
1. 无 `--searchable`：把评论误存的 `user_id` 换成 API 里的 sec_uid / unique_id  
2. `--searchable`：把 `user_id` 统一改为 App 可搜的 `unique_id`，sec_uid 挪到 `sec_uid` 字段

---

## 4. 看板 · 操作

### 4.1 启动服务

```bash
cd ~/.openclaw/workspace
python3 centers/server.py
# 前台；或 nohup ... &
# → http://127.0.0.1:8898/看板.html
```

未启动时综合看板各模块会一直 **「加载中」**。

### 4.2 路由机制（server.py）

静态 HTML 与 JSON 由 `centers/server.py` 映射到磁盘文件：

- `/看板.html` → `workspace/centers/看板.html`
- `/{行业}/看板.html` → `~/Desktop/销售话术/{行业}/看板.html`（具体行业目录取 `ops/paths.py` / server 内 `industry()`）
- `/实时数据.json`、 `/{行业}/实时数据*.json` → 对应目录下 JSON

**查当前映射：** 读 `centers/server.py` 中 `实时数据` 路由段（约 195–250 行）。

### 4.3 综合看板加载（操作逻辑）

`centers/看板.html` 启动时：

```
Promise.all([
  /api/centers/project, config, account, task, content, operation/stats, vocab
])
→ 渲染中心卡片
→ _loadRealtime() 并行 fetch 各行业的 实时数据.json（URL 在 HTML 内配置）
→ 30s 轮询
```

改「显示哪个行业、哪份 JSON」= 改 HTML/配置（业务/运维），不是爬虫操作本身。

### 4.4 详情看板 · ID 显示逻辑（操作）

**抖音**（`社保/看板.html` 等详情页中的 `_douyinId`）：

```javascript
function _douyinId(u) {
  const uid = u.user_id || u.unique_id || '';
  if (!uid) return '-';
  if (uid.startsWith('MS4wLjAB')) return u.unique_id || '-';
  if (/[\u4e00-\u9fff，。！？]/.test(uid)) return '-';
  return uid;
}
```

**小红书**（空调等详情页）：展示列用 `red_id`；无 red_id 显示 `-` → 需跑 fill。

CSV 导出与表格共用同一套字段函数。

---

## 5. 标准操作流程（Agent 照做）

### 流程 A：小红书采集 + 补号

```bash
curl -s http://127.0.0.1:18800/json/version || echo "先启动 Chrome"
cd ~/.openclaw/workspace
python3 platforms/xiaohongshu/tasks/acquisition.py
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --status
# 若 red_id 仍缺：
python3 platforms/xiaohongshu/tasks/fill_red_ids.py --max=50
```

### 流程 B：抖音 API 采集

```bash
# 1. Chrome 18800 + 登录抖音
# 2. 确认脚本内 video 列表 / 词库 / 输出路径（业务配置）
python3 platforms/douyin/tasks/batch_collect_enterprise.py
```

### 流程 C：抖音 JSON 修 ID + 可搜化

```bash
python3 platforms/douyin/tasks/fix_beijing_user_ids.py --searchable
```

### 流程 D：看板验证

```bash
python3 centers/server.py &
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8898/看板.html
# 对具体 JSON：
curl -s http://127.0.0.1:8898/社保/实时数据_北京.json | python3 -c "import sys,json;d=json.load(sys.stdin);print(len(d.get('high',[])))"
```

---

## 6. 操作禁忌

1. 禁止把**评论正文**写入抖音 `user_id`
2. 禁止在**未登录页面外**裸调抖音评论 API
3. 禁止把 `MS4wLjAB...` sec_uid 当「抖音号」给用户搜人（应用 `--searchable` 或写入 unique_id）
4. 禁止使用 `fill_user_ids.py`（stub）
5. 小红书采集后若要看板显示小红书号，**必须**跑 `fill_red_ids`
6. **禁止在本 Skill 修改**搜索词、意向阈值、行业目录 — 改对应 config / vocab / projects

---

## 7. 延伸阅读

| 文档 | 内容 |
|------|------|
| `ops/docs/双平台爬虫与看板手册.md` | 技术细节、Schema、排错 |
| `ops/docs/爬虫业务配置说明.md` | **业务配置**（词库、项目、搜索词、输出目录） |
| `platforms/douyin/workflow_beijing.md` | 抖音 browser+API 逐步操作参考 |
