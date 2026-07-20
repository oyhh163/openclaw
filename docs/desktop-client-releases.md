# 客户端三平台备份与发版

下载平台页面：`/client-releases.html`（三 Tab：Mac M / Mac Intel / Windows）。

## 目录结构（服务器）

```text
installer/mac/releases/
├── test/
│   ├── mac_arm64/     manifest.json + 测试 zip
│   ├── mac_intel/
│   └── windows/
├── online/
│   ├── mac_arm64/     每次「设为线上」复制的备份
│   ├── mac_intel/
│   └── windows/
├── production.json
└── production_history.json
```

## 各平台构建入口

| 平台 | 构建目录 | 构建命令 | 上传 |
|------|----------|----------|------|
| Mac M | `openclaw-desktop-mac/` | `./build-app.sh` | `UPLOAD_RELEASE=1 ./build-app.sh` |
| Mac Intel | 同上 | `PLATFORM_ID=mac_intel ./build-app.sh` | `UPLOAD_RELEASE=1 PLATFORM_ID=mac_intel ...` |
| Windows | `openclaw-desktop-windows/` | `build-app.bat` | `UPLOAD_RELEASE=1 bash scripts/archive-release.sh ZhiKeYuanAI-win.zip` |

详细 Windows 流程：[desktop-windows-build.md](./desktop-windows-build.md)

## 生产下载包

| 平台 | 生产文件 | 短链 |
|------|----------|------|
| Mac M | `installer/mac/ZhiKeYuanAI-mac.zip` | `/download/ZhiKeYuanAI-mac.zip` |
| Mac Intel | `installer/mac/ZhiKeYuanAI-mac-intel.zip` | `/download/ZhiKeYuanAI-mac-intel.zip` |
| Windows | `installer/windows/dist/ZhiKeYuanAI-win.zip` | `/download/ZhiKeYuanAI-win.zip` |

管理员在下载平台对应 Tab 点击 **「设为线上」** 后，系统从 `test/{platform}/` 复制到 `online/{platform}/` 并更新上表生产路径（测试包保留不删）。
