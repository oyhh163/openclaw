---
name: XiaohongshuPublish
description: |
  小红书发表笔记 Skill（已调通）。流程：创作者中心登录 → 准备封面/文案 → CDP 上传图文 →
  点击 xhs-publish-btn 发布 → 校验 success 页 → 笔记管理验收。
  触发：账号中心「发表」任务、publish_mode=test|generated|fill_only、独立调试 publish_note.py。
metadata:
  platform: xiaohongshu
  capability: publish
  task_type: publish
  status: verified
  skill_library: skills/library/xiaohongshu/publish
---

# 小红书 · 发表笔记 Skill

> **Skill 库路径：** `skills/library/xiaohongshu/publish/`  
> **状态：** 已调通（2026-05-26，服务器 CDP + 账号「唯一」验证）  
> **边界：** 本 Skill 管「怎么把图文发到小红书」；文案规则见 `ops/rules/`，生成见 `content_gen_unified.py`。

---

## 1. 端到端流程

```mermaid
flowchart TD
  A[账号中心开启发表任务] --> B[dispatch.run_account_task]
  B --> C[browser_session.open_session]
  C --> D{创作者中心已登录?}
  D -->|否| E[login_qr 截创作者中心二维码]
  E --> F[用户 App 扫码]
  F --> D
  D -->|是| G[ops.execute_publish]
  G --> H[publish_note.run_publish]
  H --> I{publish_mode}
  I -->|test| J[build_test_bundle 测试文案+封面]
  I -->|generated| K[content_gen → 解析 小红书.md]
  I -->|fill_only| J
  J --> L[cdp_publish.publish 填表上传]
  K --> L
  L --> M[_click_publish_via_accessibility]
  M --> N{URL 含 /publish/success?}
  N -->|是| O[status=published 写日志]
  N -->|否| P[status=failed 排错]
  O --> Q[创作者中心笔记管理 / App 验收]
```

### 1.1 账号中心路径（生产）

```
runtime=server 的「发表」任务
  → skills/account_ops/dispatch.py
  → browser_session.open_session（Chrome 租约 + 登录等待）
  → skills/account_ops/ops.py :: execute_publish
  → platforms/xiaohongshu/tasks/publish_note.py :: run_publish
  → skills/xiaohongshuskills/scripts/cdp_publish.py
```

### 1.2 独立调试路径

```bash
cd ~/.openclaw/workspace
export DISPLAY=:99   # Linux 服务器

python3 ops/run_publish_test.py
# 或
python3 platforms/xiaohongshu/tasks/publish_note.py --mode test --account xiaohongshu_默认号
```

---

## 2. 前置条件

### 2.1 服务与显示

```bash
# 看板 / 账号中心
pgrep -af centers/server.py || (cd ~/.openclaw/workspace && nohup python3 centers/server.py >>/tmp/centers-server.log 2>&1 &)

# Linux 无图形界面
export DISPLAY=:99
# Xvfb 未运行时 browser_session 会尝试启动
```

### 2.2 Chrome 与端口

- 端口由 `resolve_cdp_port_for_task(platform, account_id, task_id)` 分配（例：`task_880b3f54` → `9244`）。
- `ensure_chrome_account` 会校验 Profile：端口上 Chrome 的 `user-data-dir` 与账号不一致时会 **自动重启**。
- 禁止多任务共用一个 CDP 端口（见 `browser-one-per-task` 规则）。

### 2.3 登录（必做：创作者中心）

| 检查 | 方法 | 通过标准 |
|------|------|----------|
| 创作者中心 | `pub.check_login()` | 访问 `creator.xiaohongshu.com` 后 URL **不含** `login` |
| 主页（参考） | `pub.check_home_login()` | 不能单独作为「可发表」依据 |

**扫码入口（账号中心）：**

1. 打开 `http://127.0.0.1:8898/账号中心.html`（SSH 隧道 8898）
2. 小红书 → 默认号 → 任务卡片 → **📷 扫码**
3. API：`POST /api/centers/account/task/request-login?platform=xiaohongshu&account_id=acc_default&task_id=...`
4. 扫的是 **创作者中心** 二维码（`creator.xiaohongshu.com/login`），不是仅主页登录。

**注意：** 等待扫码时不要用 `check_login()` 轮询（会刷新页面导致二维码失效）；用 `passive=True` 的 `_ensure_creator_logged_in`。

---

## 3. 发表模式（任务 config）

| 字段 | 默认 | 说明 |
|------|------|------|
| `publish_mode` | `generated` | `generated` / `test` / `fill_only` |
| `auto_publish` | `true` | `fill_only` 时为 `false` |
| `title` / `content` | — | 覆盖测试文案 |
| `image_paths` | — | 封面绝对路径列表 |
| `runtime` | `server` | 云服务器扫码发表 |

环境变量：`OPENCLAW_PUBLISH_MODE`、`OPENCLAW_ACCOUNT`、`OPENCLAW_LOGIN_WAIT`

### 3.1 test（推荐联调）

- 标题：`[测试] OpenClaw 发表连通 {YYYYMMDD_HHMMSS}`
- 封面：`notes/publish/{date}/test/cover_*.jpg`（Pillow 3:4 竖图）
- **会真实点击发布**，请在 App 删除测试笔记

### 3.2 generated

1. `content_gen_unified.py` → `notes/generated-content/{date}/小红书.md`
2. 解析标题/正文 + 生成封面 → CDP 发表

### 3.3 fill_only

- 填表上传，**不点发布**，供人工在创作者中心检查后手动发

---

## 4. CDP 发表步骤（cdp_publish）

创作者中心 URL：`https://creator.xiaohongshu.com/publish/publish`

| 步骤 | 动作 | 关键选择器 / 说明 |
|------|------|-------------------|
| 1 | 打开发表页 | `XHS_CREATOR_URL` |
| 2 | 点「上传图文」 | `motion.div.creator-tab` + 文案「上传图文」 |
| 3 | 上传图片 | `input.upload-input` / `input[type=file]`，至少 1 张 |
| 4 | 等待编辑器 | `UPLOAD_WAIT`（默认 6s） |
| 5 | 填标题 | `input[placeholder*="填写标题"]` |
| 6 | 填正文 | `motion.div.tiptap.ProseMirror` |
| 7 | **点发布** | 见 §5（Shadow DOM） |
| 8 | **验收** | URL 含 `/publish/success` 或笔记管理可见 |

---

## 5. 发布按钮（已调通要点）

2026 年创作者中心改版后，「发布」在自定义组件 **`<xhs-publish-btn>`** 的 **closed Shadow DOM** 内：

- 页面上 **看不到** 普通 `button` 文本「发布」的 DOM 节点
- 坐标点击 footer **无效**（会误报成功）
- **正确做法：** Accessibility 树找 `role=button, name=发布` → `DOM.resolveNode` → `DOM.requestNode` → `Runtime.callFunctionOn` 执行 `this.click()`

实现位置：`cdp_publish.py` → `_click_publish_via_accessibility()` + `_wait_publish_success()`

**真成功标准：**

```
https://creator.xiaohongshu.com/publish/success?...
```

`publish_note.publish_via_cdp` 仅在检测到 success 页或明确链接时返回 `status=published`；否则 `status=failed`。

---

## 6. 代码地图

| 文件 | 职责 |
|------|------|
| `platforms/xiaohongshu/tasks/publish_note.py` | 模式选择、封面、`_ensure_creator_logged_in`、`publish_via_cdp` |
| `skills/xiaohongshuskills/scripts/cdp_publish.py` | CDP 连接、填表、AX 发布、success 等待 |
| `skills/account_ops/ops.py` | `execute_publish` 入口 |
| `skills/account_ops/dispatch.py` | 任务调度、登录等待 |
| `skills/account_ops/login_qr.py` | 创作者中心 QR 截取（`prefer_creator=True`） |
| `skills/account_ops/browser_session.py` | Chrome/端口/Profile |
| `skills/account_ops/browser_registry.py` | 任务 Chrome 租约（`qr_scan` 不杀浏览器） |
| `ops/run_publish_test.py` | 服务器一键联调 |
| `centers/server.py` | 账号中心 API、QR 静态文件 |

---

## 7. 命令速查

```bash
WORKSPACE=~/.openclaw/workspace
cd $WORKSPACE
export DISPLAY=:99

# ① 验证创作者登录
cd skills/xiaohongshuskills/scripts
python3 -c "
from cdp_publish import XiaohongshuPublisher
p = XiaohongshuPublisher(port=9244, account_name='xiaohongshu_默认号')
p.connect(reuse_existing_tab=True)
p._clear_login_cache()
print('creator:', p.check_login())
p.disconnect()
"

# ② 完整发表测试
python3 ops/run_publish_test.py

# ③ 仅填表不发布
python3 platforms/xiaohongshu/tasks/publish_note.py --mode test --no-click

# ④ 请求登录 QR（账号中心同源 API）
curl -s -X POST 'http://127.0.0.1:8898/api/centers/account/task/request-login?platform=xiaohongshu&account_id=acc_default&task_id=task_880b3f54' \
  -H 'Content-Type: application/json' -d '{}'
```

---

## 8. 验收清单

发表完成后 **必须** 逐项确认：

- [ ] 日志 / 脚本输出含 `Publish success page detected` 或 URL `/publish/success`
- [ ] 创作者中心 → **笔记管理 → 已发布** 出现对应标题（如 `[测试] OpenClaw 发表连通 ...`）
- [ ] App 登录 **同一账号**（服务器 Profile 对应昵称，如「唯一」）
- [ ] App「我 → 笔记」或搜索标题可见（可能有 1–5 分钟延迟）

**不能** 仅凭任务状态「完成」或 `content_gen` 结束判断已发表。

---

## 9. 排错

| 现象 | 原因 | 处理 |
|------|------|------|
| 任务完成但 App 无笔记 | 旧版只跑 content_gen；或发布按钮坐标误点 | 确认走 `publish_note`；检查 success 页 |
| 获取二维码失败 | Chrome 未启动；`qr_scan` 租约被 reconcile 杀掉 | 重启 Chrome；`browser_registry` 已保护 `source=qr_scan` |
| QR 图片裂图 | 文件名含中文 URL 编码失败 | 使用 `login_acc_default_*.png`（ASCII 名） |
| 主页已登录仍无法发表 | 未扫创作者中心码 | 再扫 creator 二维码 |
| 找不到「上传图文」 | 创作者中心未登录 | `check_login()` 先过 |
| 点击发布无反应 | Shadow DOM | 用 `_click_publish_via_accessibility`，勿仅用坐标 |
| 误报 published | 未校验 success 页 | 升级 `publish_note.publish_via_cdp` |
| Chrome Profile 错乱 | 端口被 default Profile 占用 | `port_matches_account` 自动重启 |
| 等待扫码时 QR 失效 | 轮询 `check_login()` 刷新页面 | 等待时用 `passive=True` |

---

## 10. 操作禁忌

1. **禁止** 无封面发表（图文至少 1 张图）
2. **禁止** 把 `content_gen` 完成当作已发表
3. **禁止** 仅用主页登录判断可发表
4. **禁止** 无 success 页验收就标记 published
5. test 模式会发 **真实公开笔记**，标题带 `[测试]` 便于识别删除
6. 几个任务几个 Chrome，勿手动杀任务专用浏览器（除非 reconcile 日志提示）

---

## 11. 输出路径

| 路径 | 内容 |
|------|------|
| `notes/publish/{date}/test/cover_*.jpg` | 测试封面 |
| `notes/publish/{date}/generated/cover_*.jpg` | 正式封面 |
| `centers/tasks/qr_cache/login_*.png` | 登录 QR 截图 |
| `centers/tasks/task_execution_log.json` | 任务 phase=login/publish/done |
| 创作者中心笔记管理 | 最终验收来源 |

---

## 12. 延伸阅读

- Skill 库总览：`skills/library/README.md`
- 平台总览：`skills/library/xiaohongshu/README.md`
- 账号调度：`skills/account_ops/SKILL.md`
- CDP 手册：`ops/docs/双平台爬虫与看板手册.md`
