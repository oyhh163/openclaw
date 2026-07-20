# 公众号 · 浏览器登录

> **Handler：** `login_content_platform`  
> **代码：** `skills/account_ops/browser_login.py`

## 策略

与朋友圈相同：内容生成类任务通常无需浏览器。

| task_type | 行为 |
|-----------|------|
| `publish` | **跳过**浏览器登录，`meta.skip_browser_login=true` |
| 其他 | `login_generic` — 预留 Chrome，不强制登录 |

## 日志

```
[login] gongzhonghao 发表任务走内容生成脚本，无需浏览器登录
```

## 扩展

若需对接微信公众平台后台，应新增 `login_gongzhonghao` handler，检测 mp.weixin.qq.com 登录态并接入扫码流程。
