# Windows 桌面客户端 · 构建与发版

完整说明见仓库内 **[openclaw-desktop-windows/README.md](../openclaw-desktop-windows/README.md)**。

## 快速命令

```bash
# 1. 拉代码
git clone git@gitee.com:gou-xiaobao/openclaw.git
cd openclaw/openclaw-desktop-windows

# 2. Windows 本机构建（cmd）
build-app.bat

# 3. 归档 + 上传测试包（Git Bash / WSL）
UPLOAD_RELEASE=1 bash scripts/archive-release.sh ZhiKeYuanAI-win.zip
```

## 服务器路径速查

| 用途 | 路径 |
|------|------|
| 测试包 | `/root/.openclaw/workspace/installer/mac/releases/test/windows/` |
| 线上备份 | `/root/.openclaw/workspace/installer/mac/releases/online/windows/` |
| 用户下载 | `/root/.openclaw/workspace/installer/windows/dist/ZhiKeYuanAI-win.zip` |
| 下载短链 | `http://streage.cn:8898/download/ZhiKeYuanAI-win.zip` |

## 注意

- **不可** SSH 进 Linux 服务器执行 `build-app.bat`。
- Mac 客户端构建见独立仓库/目录 `openclaw-desktop-mac` 的 `build-app.sh`。
