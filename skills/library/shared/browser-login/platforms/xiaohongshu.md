# 小红书 · 浏览器登录

> **Handler：** `login_xiaohongshu`  
> **代码：** `skills/account_ops/browser_login.py`

## 登录域

| task_type | 登录域 | 检测方法 |
|-----------|--------|----------|
| `publish` | 创作者中心 | `publisher.check_login()` |
| 其他（comment / reply / reply_comment / reply_dm / search / like …） | 主页 | `check_home_login()` + CDP 标签扫描 |

`config.prefer_creator_login=true` 时，非 publish 任务也可走创作者中心。

## 流程

1. `ensure_chrome_account` — 按账号/任务分配 CDP 端口，启动 Chrome Profile
2. `create_xhs_publisher` + `connect(reuse_existing_tab=True)`
3. `scan_tabs_for_login` — 若已有登录标签则重连
4. 按登录域调用 `check_login()` 或 `check_home_login()`
5. 未登录：
   - **server**：`login_qr.wait_for_server_login` — 截二维码 → 任务日志展示 → 轮询直到登录或超时
   - **local**：报错并提示本地 login 命令

## 本地手动登录

```bash
cd ~/.openclaw/workspace/skills/xiaohongshuskills/scripts
python3 cdp_publish.py --account <account_key> login
```

## 云服务器

- 需 `DISPLAY=:99`（Xvfb）及账号中心「📷 扫码」或任务日志内二维码
- 发表任务必须登录**创作者中心**（creator.xiaohongshu.com）
- 互动类任务登录**主页**（www.xiaohongshu.com）即可

## 返回

`BrowserSession` 含 `publisher`（XHSPublisher）、`meta.cdp_port`、`meta.login_domain`。
