---
name: AccountOps
description: |
  账号中心任务 Skill 总入口。完整调度文档见 Skill 库 shared/account-dispatch。
metadata:
  trigger: 账号任务执行
  platform: all
  skill_library_ref: skills/library/shared/account-dispatch/SKILL.md
---

# 账号操作 Skill · 调度入口

> **Skill 库（调度总览）：** [skills/library/shared/account-dispatch/SKILL.md](../library/shared/account-dispatch/SKILL.md)  
> **Skill 库索引：** [skills/library/registry.yaml](../library/registry.yaml)

```
加载业务 → 前置 browser-login → 执行业务 Skill
```

## 前置 Skill

所有任务执行前自动走 [browser-login/SKILL.md](../library/shared/browser-login/SKILL.md)（`browser_login_session`）。

## 子能力入口（均指向 Skill 库）

| task_type | 薄入口 | Skill 库 |
|-----------|--------|----------|
| publish | [publish/SKILL.md](./publish/SKILL.md) | xiaohongshu/publish |
| comment | [comment/SKILL.md](./comment/SKILL.md) | xiaohongshu/comment |
| reply | [reply/SKILL.md](./reply/SKILL.md) | xiaohongshu/reply |
| search | [search/SKILL.md](./search/SKILL.md) | xiaohongshu/search, douyin/search |
| like/collect/… | [engagement/SKILL.md](./engagement/SKILL.md) | xiaohongshu/engagement |

## 运行时模块

- `dispatch.py` — 调度
- `browser_login.py` — **前置**浏览器登录
- `browser_session.py` — Chrome 租约、`BrowserSession`
- `ops.py` — 各操作实现
