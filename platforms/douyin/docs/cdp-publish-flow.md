# 抖音 CDP 发布 · 实现笔记

> 记录 2026-06-06 联调中踩过的坑和最终方案。
> 代码位置：`skills/account_ops/ops.py` :: `execute_publish` (douyin 分支)、
> `skills/account_ops/browser_login.py` :: `_cdp_set_file_input`

## 核心发现

### 1. 发布页面不通用

- `https://creator.douyin.com/creator-micro/content/publish` 是**纯视频发布页**，没有图文入口。
- 图文发布需要：`首页 → 点击"发布图文"卡片 → 进入 ?default-tab=3`
- 点击方式：遍历 `[class*=bg]` 找到 `textContent` 含"图文"的节点再 `click()`

### 2. 两步骤发布

图文发布不是一键完成：

| 步骤 | 页面 | 操作 |
|------|------|------|
| ① | 编辑页（上传图片后自动进入） | 填标题、正文 → 点"发布" |
| ② | 确认页 `/creator-micro/content/post/image` | 再次点"发布" → 触发真正发布 |

一步发布会被卡在确认页，实际没有发出。

### 3. 发布按钮选择器

两个页面使用相同的选择器：`button.primary-cECiOJ`（文字"发布"）

### 4. 标题输入框因页面而异

| 页面 | 选择器 |
|------|--------|
| 视频发布页 | `input[placeholder*="填写作品标题"]` |
| 图文编辑页 | `input[placeholder*="添加作品标题"]` |
| 兜底 | 两个都试，取先匹配到的 |

### 5. CDP 文件上传

浏览器 JS 无法创建 File 对象指向本地文件，必须走 CDP 协议：

```
Runtime.evaluate(selector, returnByValue=false) → 获取 objectId
DOM.setFileInputFiles(objectId=obj_id, files=[file_path])
```

代码：`_cdp_set_file_input()` 在 `browser_login.py`，用原生 socket + WebSocket 实现。
视频页的 `input[accept*="image"]` 是视频封面选择器，不是内容上传；
图文页直接用 `input[type=file]`。

### 6. 封面图生成

图文发布必须上传图片才能进入编辑页。当前用 Pillow 生成 9:16 竖版图：

- 尺寸：1080×1920
- 背景：深色 (#121216)
- 字体：Noto Sans CJK Bold / Regular（`/usr/share/fonts/google-noto-cjk/`）
- 布局：顶部红色装饰条 + 居中大字标题 + 底部品牌副标题

### 7. 扫脸验证弹窗

发布完成后抖音可能弹出扫脸验证弹窗，选择器 `.second_verify_panel_new-AFOWwI`。
在两次点击发布后新增了检测：如果弹窗出现，截图并以 base64 写入任务日志，
日志标记 `level=warn, phase=qr`，和登录扫码共用同一日志通道。

## 修改涉及的文件

| 文件 | 改动 |
|------|------|
| `skills/account_ops/browser_login.py` | 新增 `_cdp_set_file_input()` |
| `skills/account_ops/ops.py` | 重写 douyin 段：首页→图文卡片→上传→填表→两步发布→扫脸检测 |

## 前置依赖

- Chrome 必须以 CDP 模式运行（调试端口如 9247）
- 服务器需安装 Pillow + 中文字体（Noto Sans CJK）
- 账号需已在浏览器中登录抖音（`login_douyin` 流程已验证）

## 已修复的 Bug

- `ops.py` douyin 段缺少 `import time`，运行时报 `NameError`
- 末尾死代码 `return {"success": False, "error": f"CDP发布失败: {err3}"}`，`err3` 未定义
