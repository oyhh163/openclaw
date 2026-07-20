# 智客源 AI 获客系统 · Windows 客户端

与 Mac M 版（`openclaw-desktop-mac`）功能对齐的 Windows 桌面客户端：登录意向中心、管理活动、内置采集引擎、原生控制面板（8765 API）。

> **必须在 Windows 10/11 x64 本机构建**，不能在 Linux 服务器上交叉编译 `.exe`。

---

## 一、拉取代码

仓库地址（Gitee）：

```bash
git clone git@gitee.com:gou-xiaobao/openclaw.git
cd openclaw/openclaw-desktop-windows
```

目录结构（monorepo 内）：

```text
openclaw/                          ← git 仓库根
├── centers/                       ← 服务端代码
├── installer/mac/launcher.py      ← 共享采集引擎
└── openclaw-desktop-windows/      ← 本目录
    ├── build-app.bat
    ├── version.json
    └── shell/
```

若本地是「兄弟目录」布局（`openclaw` 与 `openclaw-desktop-windows` 并列），脚本会自动识别 `..\openclaw` 路径，同样可用。

---

## 二、环境要求

| 项目 | 要求 |
|------|------|
| 系统 | Windows 10 / 11 x64 |
| Python | 3.9+，已加入 PATH |
| 浏览器 | Google Chrome（采集用） |
| 网络 | 能访问 `streage.cn:8890`（意向中心） |
| 上传（可选） | 本机配置 `ssh lobster`（见下文） |

首次构建会自动安装 `pyinstaller`、`websockets`。

---

## 三、本地构建

在 **本目录** 打开 cmd 或 PowerShell：

```bat
build-app.bat
```

约 5–10 分钟，成功后产出：

| 文件 | 说明 |
|------|------|
| `dist\智客源AI获客系统\智客源AI获客系统.exe` | 可运行客户端 |
| `ZhiKeYuanAI-win.zip` | 上传用压缩包 |

本地验证：

1. 双击 `dist\智客源AI获客系统\智客源AI获客系统.exe`
2. 使用意向中心账号登录（默认服务器 `http://streage.cn:8890`）
3. 选择活动 → 开始采集 → 在「控制面板」启动 Chrome

---

## 四、上传服务器（测试包）

### 4.1 配置 SSH（首次）

在本机 `~/.ssh/config` 增加：

```sshconfig
Host lobster
    HostName 115.190.121.4
    User root
    IdentityFile ~/.ssh/id_lobster
```

Windows 可用 Git Bash / WSL 执行下面的 bash 命令。

### 4.2 归档并上传

```bash
cd openclaw-desktop-windows

# 写入本地 releases/test/windows/ 并生成 manifest.json
bash scripts/archive-release.sh ZhiKeYuanAI-win.zip

# 上传到生产服务器测试包目录
UPLOAD_RELEASE=1 bash scripts/archive-release.sh ZhiKeYuanAI-win.zip
```

**服务器测试包路径：**

```text
/root/.openclaw/workspace/installer/mac/releases/test/windows/
├── manifest.json
└── ZhiKeYuanAI-win-v{版本}-build{build}-engine{引擎}.zip
```

上传完成后，在浏览器打开 **下载平台 → Windows Tab**，即可看到测试包列表。

### 4.3 手动 scp（无 UPLOAD_RELEASE 时）

```bash
scp releases/test/windows/*.zip releases/test/windows/manifest.json \
    lobster:/root/.openclaw/workspace/installer/mac/releases/test/windows/
```

---

## 五、设为线上（管理员）

1. 打开 `http://streage.cn:8898/client-releases.html`（或意向中心 → 下载平台）
2. 切换到 **Windows** Tab
3. 管理员登录后，在测试包行点击 **「设为线上」**

系统自动：

| 动作 | 服务器路径 |
|------|------------|
| 复制线上备份 | `installer/mac/releases/online/windows/` |
| 更新生产下载包 | `installer/windows/dist/ZhiKeYuanAI-win.zip` |
| 对外下载地址 | `http://streage.cn:8898/download/ZhiKeYuanAI-win.zip` |

---

## 六、版本号

编辑 `version.json` 后重新 `build-app.bat`：

```json
{
  "client_version": "0.5.0",
  "client_build": 27
}
```

引擎版本来自 `installer/mac/launcher.py` 中的 `APP_VERSION`（与 Mac 共用）。

---

## 七、常见问题

**Q：能在 Linux 服务器上 build 吗？**  
A：不能。PyInstaller 无法在无 Windows 环境生成 `.exe`，只能在 Windows 本机构建后上传 zip。

**Q：和旧版 `OpenClaw-win-x64.zip` 的关系？**  
A：旧包是引擎-only；本客户端是 **智客源 branded 完整壳 + 内置引擎**。线上推荐 `ZhiKeYuanAI-win.zip`。

**Q：上传后下载平台看不到？**  
A：确认 `manifest.json` 与 zip 在同一目录 `releases/test/windows/`，且文件名在 manifest 的 `releases` 列表中。

**Q：构建报 DEFAULT_SERVER 注入失败？**  
A：确认 `installer/mac/launcher.py` 存在且含 `DEFAULT_SERVER = os.environ.get(...)` 行。

---

## 八、流程图

```text
Windows 打包机                         生产服务器 (lobster)
────────────────                        ────────────────────
git pull
build-app.bat
archive-release.sh + UPLOAD_RELEASE=1  →  releases/test/windows/
管理员「设为线上」                       →  windows/dist/ZhiKeYuanAI-win.zip
用户下载                               ←  /download/ZhiKeYuanAI-win.zip
```

更详细的平台备份说明见：`docs/desktop-client-releases.md`（仓库根目录）。
