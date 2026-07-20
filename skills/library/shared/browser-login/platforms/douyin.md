# 抖音 · 浏览器登录

> **Handler：** `login_douyin`  
> **代码：** `skills/account_ops/browser_login.py`

## 登录域

抖音统一走 **www.douyin.com 主页**。

## 流程

1. `ensure_chrome_account`（platform=douyin）
2. CDP 导航至 `https://www.douyin.com/`
3. `_douyin_logged_in(port)` 检测：
   - URL 不含 `passport.douyin.com`
   - Cookie 含 `passport_csrf_token` / `sessionid` / `sid_tt`，或
   - 页面存在可见头像 / 用户链接
4. 未登录：
   - **server**：报错，提示在 Chrome（对应 CDP 端口）扫码或账号中心「📷 扫码」
   - **local**：报错，提示在本地 Chrome Profile 中手动登录

## 与小红书差异

- 暂无 `login_qr` 自动截码等待流程（后续可接入）
- `BrowserSession.publisher` 为 `None`，业务 Skill 自行通过 CDP 操作

## 本地手动登录

在对应 Chrome Profile 中打开 https://www.douyin.com 并完成登录即可。

## 返回

`BrowserSession.meta = { cdp_port, logged_in: true }`
