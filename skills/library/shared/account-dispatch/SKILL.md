---
name: AccountDispatch
description: |
  账号中心任务 Skill 总调度：加载业务 → 前置 browser-login → 执行业务 ops。
metadata:
  platform: all
  capability: dispatch
  skill_library: skills/library/shared/account-dispatch
---

# 账号任务调度 · Skill 库

> **运行时入口：** `skills/account_ops/dispatch.py` :: `run_account_task`

## 统一流程

```
账号中心开启任务
  → TaskCenter.run(platform, task_type)
  → dispatch.run_account_task(ctx)
  → load_business(ctx)                    # projects.json
  → browser_login_session(ctx, business)  # 前置 Skill：Chrome + 登录
  → ops.EXECUTORS[task_type](ctx, session, business)
  → 写 task_execution_log
```

**前置 Skill 文档：** [shared/browser-login/SKILL.md](../browser-login/SKILL.md)

## 业务关联（projects.json）

| 项目 ID | 适用 task_type |
|---------|----------------|
| comment-ops | comment, reply, reply_comment, reply_dm |
| central-ac | search |
| content-creation | publish |

任务 `config` 建议含：`project_id`, `sub_task_id`, `execution_count`, `runtime`（server/local）

## 登录策略（前置 Skill 摘要）

| 平台 | task_type | 登录域 | 检测 |
|------|-----------|--------|------|
| xiaohongshu | publish | 创作者中心 | `check_login()` |
| xiaohongshu | 其他 | 主页 | `check_home_login()` / 标签扫描 |
| douyin | 全部 | douyin.com | Cookie / DOM |
| pengyouquan / gongzhonghao | publish | 跳过 | 内容生成脚本 |
| 其他 | — | Chrome 预留 | 不强制登录 |

发表任务扫码见 [xiaohongshu/publish](../../xiaohongshu/publish/SKILL.md) 与 [browser-login/platforms/xiaohongshu.md](../browser-login/platforms/xiaohongshu.md)。

## 模块索引

| 模块 | 路径 |
|------|------|
| **前置登录** | `skills/account_ops/browser_login.py` |
| 浏览器会话 | `skills/account_ops/browser_session.py` |
| 登录二维码 | `skills/account_ops/login_qr.py` |
| 业务加载 | `skills/account_ops/business.py` |
| 操作实现 | `skills/account_ops/ops.py` |
| 任务路由 | `centers/tasks/center.py` |

## Skill 库按平台

见 [registry.yaml](../../registry.yaml) 与 [README.md](../../README.md)。
