# 朋友圈 · 浏览器登录

> **Handler：** `login_content_platform`  
> **代码：** `skills/account_ops/browser_login.py`

## 策略

朋友圈任务以**内容生成脚本**为主，多数场景不需要浏览器登录。

| task_type | 行为 |
|-----------|------|
| `publish` | **跳过**浏览器登录，`meta.skip_browser_login=true`，直接走内容生成 |
| 其他 | 调用 `login_generic` — 尝试启动 Chrome 预留，不强制登录 |

## 日志

```
[login] pengyouquan 发表任务走内容生成脚本，无需浏览器登录
```

## 扩展

若后续需要真实发朋友圈（微信 Web / 客户端自动化），在此 handler 中增加专用登录逻辑并更新本文件。
