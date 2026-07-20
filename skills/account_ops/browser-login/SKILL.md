---
name: BrowserLoginOps
description: |
  前置 Skill 运行时薄入口。完整文档见 Skill 库 shared/browser-login。
metadata:
  trigger: 所有账号任务执行前
  platform: all
  skill_library_ref: skills/library/shared/browser-login/SKILL.md
---

# 浏览器登录 · 运行时入口

> **Skill 库：** [skills/library/shared/browser-login/SKILL.md](../../library/shared/browser-login/SKILL.md)

所有账号中心任务在执行业务 Skill **之前**自动调用：

```
load_business → browser_login_session → ops.EXECUTORS[task_type]
```

## 模块

| 符号 | 文件 |
|------|------|
| `run_browser_login` | `../browser_login.py` |
| `browser_login_session` | `../browser_login.py` |
| `PLATFORM_LOGIN_HANDLERS` | `../browser_login.py` |

## 平台文档

- [小红书](../../library/shared/browser-login/platforms/xiaohongshu.md)
- [抖音](../../library/shared/browser-login/platforms/douyin.md)
- [朋友圈](../../library/shared/browser-login/platforms/pengyouquan.md)
- [公众号](../../library/shared/browser-login/platforms/gongzhonghao.md)
