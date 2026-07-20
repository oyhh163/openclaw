---
name: BrowserLogin
description: |
  前置 Skill：打开 Chrome → 登录平台账号。所有账号中心任务在执行业务 Skill 之前必须先经过本 Skill。
metadata:
  platform: all
  capability: prelude
  skill_library: skills/library/shared/browser-login
  runtime_entry: skills/account_ops/browser_login.py
---

# 浏览器登录 · 前置 Skill

> **运行时入口：** `skills/account_ops/browser_login.py` :: `run_browser_login` / `browser_login_session`  
> **调用方：** `skills/account_ops/dispatch.py` :: `run_account_task`（每次任务自动执行）

## 何时执行

**所有**账号中心任务在执行业务 Skill 之前，必须先完成本前置 Skill：

```
账号中心开启任务
  → dispatch.run_account_task(ctx)
  → load_business(ctx)
  → run_browser_login(ctx, business)     ← 本 Skill（phase=prelude）
  → ops.EXECUTORS[task_type](...)        ← 业务 Skill
```

被动回复长轮询（`runner._execute_passive_poll`）同样通过 `open_session` → `browser_login_session` 进入本流程。

**全局空闲回收：** 全平台无任何 `run_state=running` 任务、无执行线程、无扫码租约，且连续空闲超过 5 分钟（`OPENCLAW_IDLE_BROWSER_CLEANUP_SEC`）时，`browser_registry.shutdown_all_browsers_on_global_idle` 会关闭 CDP 范围内全部 Chrome。用户再次开启任务时仍走本前置 Skill 重新打开浏览器并登录；`passive_reply_state.json` 等去重进度不受影响。

## 统一流程

```mermaid
flowchart TD
  A[dispatch / runner 启动任务] --> B[run_browser_login]
  B --> C{platform}
  C -->|xiaohongshu| D[login_xiaohongshu]
  C -->|douyin| E[login_douyin]
  C -->|pengyouquan / gongzhonghao| F[login_content_platform]
  C -->|其他| G[login_generic]
  D --> H[ensure_chrome_account + 登录检测]
  E --> H
  F --> I{publish?}
  I -->|是| J[跳过浏览器，meta.skip_browser_login]
  I -->|否| G
  G --> H
  H --> K{已登录?}
  K -->|否 server| L[login_qr 扫码等待 / 报错指引]
  K -->|否 local| M[报错 + 本地 login 命令]
  K -->|是| N[BrowserSession 就绪]
  N --> O[执行业务 Skill]
  O --> P[disconnect + close_task_browser]
```

## 平台登录策略

| 平台 | handler | 登录域 | 文档 |
|------|---------|--------|------|
| xiaohongshu | `login_xiaohongshu` | publish → 创作者中心；其他 → 主页 | [platforms/xiaohongshu.md](./platforms/xiaohongshu.md) |
| douyin | `login_douyin` | douyin.com 主页 Cookie / DOM | [platforms/douyin.md](./platforms/douyin.md) |
| pengyouquan | `login_content_platform` | publish 跳过；其他预留 Chrome | [platforms/pengyouquan.md](./platforms/pengyouquan.md) |
| gongzhonghao | `login_content_platform` | 同上 | [platforms/gongzhonghao.md](./platforms/gongzhonghao.md) |
| 其他 | `login_generic` | 仅启动 Chrome，不强制登录 | — |

登录域解析：`resolve_login_domain(ctx)` — 见 `browser_login.py`。

## 日志 phase

| phase | 含义 |
|-------|------|
| `prelude` | 开始执行前置 Skill |
| `browser` | 打开 Chrome |
| `login` | 登录检测 / 扫码 / 就绪 |
| `execute` | 进入业务 Skill（`skill_phase=business`） |

任务日志示例：

```
[prelude] 执行前置 Skill「浏览器登录」platform=xiaohongshu task=reply_comment
[browser] 正在打开 Chrome 并检查登录状态…
[login] 小红书已登录（主页）
[login] 前置登录完成，账号就绪: 唯一 (xiaohongshu_唯一)
[execute] 执行业务 Skill: reply_comment
```

## 运行时 API

```python
from skills.account_ops.browser_login import (
    run_browser_login,
    browser_login_session,
    login_platform,
    PLATFORM_LOGIN_HANDLERS,
)

# 推荐：上下文管理（dispatch 使用）
with browser_login_session(ctx, business) as session:
    executor(ctx, session, business)

# 或直接调用（需自行 cleanup）
session = run_browser_login(ctx, business)
```

`browser_session.open_session` 为兼容别名，内部委托 `browser_login_session`。

## 扩展新平台

1. 在 `browser_login.py` 实现 `login_<platform>(ctx, business) -> BrowserSession`
2. 注册到 `PLATFORM_LOGIN_HANDLERS`
3. 在 `platforms/<platform>.md` 写登录说明
4. 更新本文件平台表与 [registry.yaml](../../registry.yaml)

## 相关模块

| 模块 | 职责 |
|------|------|
| `browser_login.py` | 前置登录逻辑与平台 handler |
| `browser_session.py` | Chrome 租约、CDP 端口、`BrowserSession` |
| `login_qr.py` | 云服务器扫码等待（小红书） |
| `browser_verify.py` | 标签扫描、Publisher 重连 |
| `dispatch.py` | 任务调度，强制先走本 Skill |
