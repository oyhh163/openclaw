# 多 Chrome Launcher 改造方案（设计文档）

> 状态: 待评审 · 编写时间: 2026-06-11
> 目标: 让一台 Mac 上的 OpenClaw Launcher 同时管理多个 Chrome 实例, 每个 Chrome 绑定一个平台
> 原则: 改动最小, 不动服务器, 不动已有功能

---

## 1. 背景与目标

### 1.1 现有问题

- **单 Chrome 单平台**: 1 个 Launcher → 1 个 Chrome → 1 个 CDP 端口 → 只能跑 1 个平台的任务
- **多平台 = 多 Launcher 进程**: 风险:
  - Chrome profile 锁冲突 (同 `--user-data-dir`)
  - `account_states.json` 写竞争 (无文件锁)
  - `executor_leases.json` 写竞争 (无文件锁, 只在单进程内 threading.Lock)
  - 风控: A 平台 Chrome 异常可能误用 B 平台 cookie 触发封号

### 1.2 目标

- **1 个 Launcher** 进程 → 启动时按**用户选定的平台列表** → 启动 N 个 Chrome (各 `--user-data-dir` 隔离) → **1 个 node_id** 心跳带 N 个 chrome_pid → 任务按 platform 路由到对应 Chrome
- 对已有功能零影响
- 改动 ~120 行

### 1.3 不在本次范围

- 服务器端多 Chrome 调度 (服务器不执行 acquisition, 只接收 sync, 无需改)
- 多机协同 (已有 lease 机制, 已 work)
- 任务并行 (同 platform 仍然串行, 不变)

---

## 2. 架构

### 2.1 现状

```
┌─────────────────────────────────────────────┐
│  Mac 本地                                    │
│  ┌──────────┐    ┌──────────────────────┐    │
│  │ Launcher │ →  │ LocalTaskEngine      │    │
│  │ (node)   │    │  ├─ Heartbeat 线程   │    │
│  └────┬─────┘    │  ├─ Polling 线程     │    │
│       │          │  └─ Worker 线程      │    │
│       │          └──────────┬───────────┘    │
│       │                     │                │
│  ┌────▼────┐         ┌──────▼─────┐          │
│  │ Chrome  │  CDP    │ acquisition│          │
│  │ :9222   │ ←────→  │   .py      │          │
│  └─────────┘         └──────┬─────┘          │
│                             │                │
│  ~/.openclaw/               │                │
│   ├─ chrome_data/ ──► login ┘                │
│   ├─ account_states.json                     │
│   └─ intent.db                               │
└─────────────────────────────────────────────┘
                │
                │ HTTP (Bearer Token)
                ▼
       ┌────────────────┐
       │ streage.cn:8898│
       │  ├─ server.py  │ ─→ 看板/意见收集/API
       │  └─ intent.db  │ ─→ 同步落地
       └────────────────┘
```

### 2.2 目标架构

```
┌─────────────────────────────────────────────────────────┐
│  Mac 本地                                                 │
│  ┌──────────┐      ┌──────────────────────────────┐      │
│  │ Launcher │ ───► │ LocalTaskEngine (单进程)     │      │
│  │ (node)   │      │  ├─ Heartbeat (N chrome_pid) │      │
│  └────┬─────┘      │  ├─ Polling                  │      │
│       │            │  └─ Worker × N (每 platform) │      │
│       │            └──────────────┬───────────────┘      │
│       │                           │                       │
│  ┌────▼────┐   CDP 18800  ┌──────▼─────┐                 │
│  │ Chrome  │ ←──────────→ │ xhs task   │                 │
│  │ xhs     │              └────────────┘                 │
│  │ :18800  │                                                │
│  └─────────┘                                                │
│  ┌─────────┐   CDP 18801  ┌─────────────┐                 │
│  │ Chrome  │ ←──────────→ │ dy task     │                 │
│  │ dy      │              └─────────────┘                 │
│  │ :18801  │                                                │
│  └─────────┘                                                │
│                                                              │
│  ~/.openclaw/                                                │
│   ├─ chrome_data/                                           │
│   │   ├─ xiaohongshu/   ←─ 独立 user-data-dir              │
│   │   └─ douyin/        ←─ 独立 user-data-dir              │
│   ├─ account_states.json                                    │
│   └─ intent.db                                              │
└─────────────────────────────────────────────────────────┘
                │
                │ HTTP (Bearer Token)
                ▼
       ┌────────────────┐
       │ streage.cn:8898│   ← 不变
       └────────────────┘
```

### 2.3 关键设计点

| 点 | 现状 | 目标 |
|---|---|---|
| Chrome 数量 | 1 | N (用户选定) |
| CDP 端口 | 1 个 (9222) | N 个, 每平台独立 |
| user-data-dir | 1 个 | N 个, 每平台独立 |
| node_id | 1 个 | **1 个** (核心: 单进程单 node) |
| heartbeat chrome_pid | 1 个 | N 个, 按 platform |
| 任务路由 | 不分 | 按 platform 选对应 Chrome |
| 任务并行 | 整台 1 个 acq | **每平台 1 个 acq** |
| 登录态 | 共享 1 个 Chrome | 物理隔离, N 个 Chrome |

---

## 3. 改动清单

### 3.1 配置文件 — `~/.openclaw/launcher_config.json`

**新增字段** (向后兼容, 旧配置仍可工作):

```json
{
  "node_id": "u_xxx",
  "cdp_port": 9222,
  "platforms": {
    "xiaohongshu": {
      "enabled": true,
      "cdp_port": 18800,
      "user_data_dir": "~/.openclaw/chrome_data/xiaohongshu"
    },
    "douyin": {
      "enabled": true,
      "cdp_port": 18801,
      "user_data_dir": "~/.openclaw/chrome_data/douyin"
    }
  }
}
```

> **向后兼容**: 若 `platforms` 字段缺失, 等价于只有 `xiaohongshu` 启用, CDP 端口用 `cdp_port` (9222)

### 3.2 `installer/mac/launcher.py` 改动 (~50 行) — **真正在用的桌面控制器**

> ⚠️ **修正**: 原方案提到的根目录 `launcher.py` 不是生产代码. 用户实际运行的是 `installer/mac/launcher.py` (1526 行, 内置 8765 端口 HTTP 控制面板). 它已经定义了 `PLATFORM_HOME_URLS` / `PLATFORM_LABELS`, **本来就是为多平台设计的**, 只是 Chrome 还是单实例. 本次只需要把"单 Chrome"扩成"多 Chrome".

**修改函数/位置**:

1. **`_chrome_pid()` (L659)**: 改为按 platform 维度取 chrome_pid, 返回 `{xhs: 1234, dy: 5678}`
2. **`_heartbeat_tasks()` (L713)**: 心跳 payload 中 `chrome_pid` 字段改为 `chrome_pids` 字典
3. **`_STATE`** (L72 附近): 加 `chrome_pids: {platform: pid}` 字段
4. **UI 改动**: 在 `_build_control_html` 中加多平台复选框 (默认全部勾选), UI 显示"已启动 N 个 Chrome"
5. **`/api/start-chrome` (L1420-1426)**: 改为遍历 `enabled_platforms` 调 `start_openclaw_chrome(port, platform)`
6. **`/api/close-chrome` (L1442)**: 改为遍历关闭所有平台 Chrome
7. **新 helper `start_openclaw_chrome_by_platforms(platforms: list[str])`**: 批量启动

**关键代码片段** (示意):

```python
PLATFORM_DEFAULTS = {
    "xiaohongshu": {"cdp_port": 18800, "user_data_dir": "~/.openclaw/chrome_data/xiaohongshu"},
    "douyin":      {"cdp_port": 18801, "user_data_dir": "~/.openclaw/chrome_data/douyin"},
    "gongzhonghao":{"cdp_port": 18802, "user_data_dir": "~/.openclaw/chrome_data/gongzhonghao"},
    "pengyouquan": {"cdp_port": 18803, "user_data_dir": "~/.openclaw/chrome_data/pengyouquan"},
}


def _resolve_platforms() -> dict[str, dict]:
    """合并用户配置和默认值, 返回最终启用的平台列表 (向后兼容)."""
    cfg = load_config()
    user_platforms = (cfg.get("platforms") or {})
    if not user_platforms:
        # 向后兼容: 旧配置只有 cdp_port, 等价于只启 xiaohongshu
        return {
            "xiaohongshu": {
                "enabled": True,
                "cdp_port": cfg.get("cdp_port", CDP_PORT),
                "user_data_dir": str(CHROME_USER_DATA),  # 旧路径
            }
        }
    out = {}
    for p, defaults in PLATFORM_DEFAULTS.items():
        merged = {**defaults, **(user_platforms.get(p) or {})}
        out[p] = merged
    return out


def _chrome_pid_per_platform() -> dict[str, int]:
    """返回当前每个启用平台对应的 Chrome PID. 0 表示未启动."""
    out = {}
    for plat, cfg in _resolve_platforms().items():
        if not cfg.get("enabled"):
            continue
        port = int(cfg.get("cdp_port") or 0)
        if not port:
            continue
        if is_chrome_running_on_port(port):
            pid = _pid_on_port(port)
            if pid:
                out[plat] = int(pid)
    return out


def start_all_chrome() -> dict:
    """启动所有 enabled 平台的 Chrome. 返回 {platform: 'ok'/'failed: ...'}."""
    results = {}
    for plat, cfg in _resolve_platforms().items():
        if not cfg.get("enabled"):
            continue
        port = int(cfg.get("cdp_port") or 0)
        udd = os.path.expanduser(cfg.get("user_data_dir", ""))
        url = PLATFORM_HOME_URLS.get(plat, "about:blank")
        if not port or not udd:
            results[plat] = "skipped:missing-config"
            continue
        if is_chrome_running_on_port(port):
            results[plat] = "already-running"
            continue
        ok = launch_chrome(port, udd, open_url=url)
        results[plat] = "ok" if ok else "failed:chrome-not-found"
    return results
```

### 3.3 `installer/shared/platform_chrome.py` — **0 改动** ✅

> `launch_chrome(port, user_data_dir, open_url=...)` **已经是多 port 多 user-data-dir 的 API**. 不需要修改.

### 3.4 `installer/windows/launcher.py` 改动 (~20 行)

Windows 版仅做兼容层: 把 Mac 的 `subprocess.Popen` 换成 `subprocess.Popen(creationflags=...)`, Chrome 操作逻辑完全委托给 `platform_chrome.py`. 所以 Mac 版改了, Windows 版薄改即可.

### 3.5 `centers/tasks/local_engine.py` 改动 (~30 行)

**修改函数**:

1. **`_launcher_node_context()` (L207)**: 改返回 `chrome_pids: {xhs: 1234, dy: 5678}` 替代单 `chrome_pid`
2. **`_is_cdp_ready()` (L26)**: 接受可选 `platform` 参数, 不传则检查"任一启用平台 Chrome 存活"
3. **`_any_remote_acquisition_running()` (L572)**: 改为可选 `platform` 参数 — 同 platform 排他, 跨 platform 允许并行
4. **`_poll_once_remote`**: 改"acq_rows 选 best"逻辑为"每 platform 各选一个 best", claim 时按 platform 取 chrome_pid

**关键代码片段** (示意):

```python
def _launcher_node_context() -> dict[str, Any]:
    """读取 node_id + 所有启用的 Chrome PID, 用于任务租约。"""
    path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    ctx: dict[str, Any] = {
        "node_id": "",
        "chrome_pids": {},  # ← 改: 从单 chrome_pid 改为按 platform 索引
        "cdp_port": 9222,   # 保留作为 fallback
        "host_label": "",
    }
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        ctx["node_id"] = str(cfg.get("node_id") or "").strip()
        ctx["cdp_port"] = int(cfg.get("cdp_port") or 9222)
        # 读各平台的 chrome_pid
        for plat, pcfg in (cfg.get("platforms") or {}).items():
            if pcfg.get("chrome_pid"):
                ctx["chrome_pids"][plat] = int(pcfg["chrome_pid"])
        # 兼容旧配置
        if not ctx["chrome_pids"]:
            ctx["chrome_pids"]["xiaohongshu"] = int(cfg.get("last_chrome_pid") or 0)
    except Exception:
        pass
    # ... host_label 不变
    return ctx


def _is_cdp_ready(platform: str = "") -> bool:
    """检查 Chrome 是否就绪。
    - 传 platform: 检查该平台的 CDP
    - 不传: 任一启用平台的 Chrome 就绪就算就绪
    """
    import json
    path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
    try:
        with open(path) as f:
            cfg = json.load(f)
    except Exception:
        return False
    platforms = cfg.get("platforms") or {}
    targets = [platform] if platform else list(platforms.keys())
    for plat in targets:
        pcfg = platforms.get(plat) or {}
        port = int(pcfg.get("cdp_port") or 0)
        if not port:
            continue
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3) as resp:
                tabs = json.loads(resp.read().decode("utf-8"))
            if any(isinstance(t, dict) and t.get("type") == "page" for t in tabs):
                return True
        except Exception:
            continue
    return False


def _any_remote_acquisition_running(self, platform: str = "") -> bool:
    """检查是否已有同 platform 的采集任务在跑。
    - 传 platform: 只检查该 platform (用于排他)
    - 不传: 检查所有 platform (用于统计)
    """
    with self._remote_lock:
        for (p, _a, _t), thread in self._remote_threads.items():
            if thread.is_alive() and (not platform or p == platform):
                return True
        return False
```

### 3.6 `platforms/xiaohongshu/tasks/acquisition.py` — **0 改动** ✅

> `_cdp_ports()` 早就是"读 `OPENCLAW_CDP_PORT` 环境变量优先", `local_engine.py` 启动 worker 前已经 `os.environ["OPENCLAW_CDP_PORT"] = str(self.cdp_port)` (L586). 现在改成"每 platform 注入对应 cdp_port"即可, acquisition.py 自身不需改动.

### 3.7 新文件 `centers/tasks/platform_config.py` (~30 行)

**单一职责**: 集中读 `launcher_config.json` 的 platforms 配置, 给所有模块用. 避免在 4 个文件里重复读 JSON 解析逻辑.

---

## 4. 行为变化

### 4.1 升级后用户视角 (升级不变)

| 场景 | 行为 |
|---|---|
| 旧配置 (无 platforms 字段) | ✅ 仍按 cdp_port=9222 跑小红书, **完全兼容** |
| 新配置: 只勾选小红书 | ✅ 行为同旧版, 单 Chrome 单平台 |
| 新配置: 勾选小红书+抖音 | ✅ 启动 2 个 Chrome, 各跑各的 |

### 4.2 UI 变化

**主面板**:
- "启动 Chrome" 按钮 → "启动选中平台的 Chrome"
- 旁边加**复选框组**: ☑ 小红书 ☐ 抖音 ☐ 视频号 ☐ 快手
- "Chrome 状态" 标签改为多行: `🟢 小红书:18800` `🟢 抖音:18801` `⚪ 视频号: 未启`

### 4.3 任务调度变化 (用户无感)

- **同台 Mac**: 之前"全局只能跑 1 个 acq" → 之后"每 platform 跑 1 个 acq, 跨 platform 并行"
- 实际效益: 之前你要等小红书跑完才能跑抖音, 之后**两个可以同时跑**
- 风险: 0 (lease 机制按 platform 隔离, DB 写入 upsert, 不会冲突)

### 4.4 服务器端变化

- **0 改动**: 服务器只接收 sync, 不发起 Chrome 操作
- 心跳格式可能微调 (chrome_pid 字段), 但**服务器端 `_handle_local_status` 接受结构是 dict, 无强校验**

---

## 5. 测试方案

### 5.1 单元测试

| 测试 | 文件 | 验证点 |
|---|---|---|
| 配置兼容 | `tests/test_platform_config.py` | 旧配置 (无 platforms) → 默认值生效 |
| 配置覆盖 | 同上 | 新配置 → 用户值优先 |
| 端口解析 | `tests/test_cdp_port.py` | `get_platform_cdp("xiaohongshu")` 返回正确端口 |
| Chrome 启动 | `tests/test_launch_chrome.py` | mock `subprocess.Popen`, 验证命令行参数正确 (含 `--user-data-dir`) |

### 5.2 集成测试 (人工)

| 场景 | 步骤 | 预期 |
|---|---|---|
| 单平台回归 | 旧配置 (无 platforms) | ✅ 行为同前 |
| 双 Chrome 启动 | 勾选小红书+抖音, 点启动 | ✅ 18800 + 18801 都 listening, 2 个独立 user-data-dir |
| 跨平台并行 | 都有和小红书各起一个 task | ✅ 同时 running, 互不干扰 |
| 数据隔离 | 跑完后看 intent.db | ✅ leads 按 campaign+source 区分, 不串 |
| 进程退出 | 关闭 launcher | ✅ 所有 Chrome 都关闭 |
| Chrome 崩溃恢复 | kill 一个 Chrome | ✅ lease 45s 后释放, 任务标记失败, 其它 Chrome 不受影响 |
| 升级回滚 | 部署新版本后回滚到 master | ✅ 配置兼容, 旧代码读新配置不会崩 |

### 5.3 防护测试 (复用现有 publish_safety 模式)

```bash
bash ops/tests/test_multi_chrome_safety.sh
```

**测试用例**:
1. 旧配置 (无 platforms) → 应能正常启动一个 Chrome
2. 新配置 platforms={} → 应能正常启动一个 Chrome (xiaohongshu 默认)
3. 新配置 platforms={xhs: enabled, dy: enabled} → 应启动 2 个 Chrome
4. 同端口冲突 (xhs 和 dy 都配 9222) → 应报错并启动失败
5. Chrome 进程被外部 kill → lease 应在 45s 内过期, 任务被标记失败
6. launcher_config.json 写竞争 (并发) → 用 fcntl 锁保护

---

## 6. 风险评估

| 风险 | 等级 | 缓解 |
|---|---|---|
| 旧配置不兼容 | 低 | platforms 字段缺失走 fallback, 完全兼容 |
| 端口冲突 (用户误配 2 个同 port) | 低 | launcher 启动时检测, 端口冲突报错 |
| Chrome profile 锁死 | 中 | 强制独立 user-data-dir (代码层) |
| 跨平台 cookie 串 | 低 | 物理隔离 user-data-dir |
| 服务器端 API 不识别新字段 | 低 | 字段是 extension, 旧逻辑忽略 |
| 心跳格式变化 | 低 | 服务器 dict schema, 接受新增字段 |
| 任务调度 bug 导致同 platform 并发 | 中 | `_any_remote_acquisition_running(platform)` 严格排他, 单测覆盖 |
| 租约失效导致同 task 重复执行 | 中 | 现有 lease 机制, 45s TTL 仍是单点; 不变 |
| 多个 worker 同时改 intent.db | 低 | SQLite WAL + `_LOCK` + UNIQUE 约束, 已 work |
| 升级时 launcher 重启导致任务中断 | 中 | lease 45s 后释放, 新 launcher 重启后自动认领, 行为同现状 |

**总体风险**: **低**。所有改动都在边界, 已有 4 重保护 (lease / UNIQUE / _LOCK / WAL) 仍有效。

---

## 7. 回滚预案

### 7.1 配置层回滚

修改 `~/.openclaw/launcher_config.json`:
- 删除 `platforms` 字段
- launcher 重启

→ 立刻回到单 Chrome 单平台模式 (旧行为)

### 7.2 代码层回滚

`git revert <commit-hash>` + `ops/publish_to_production.sh` 重发布 master

→ 1 分钟回滚完毕, 数据 0 损失 (服务器端 0 改动)

### 7.3 紧急回滚步骤 (P0)

```bash
# 1. 停止 launcher
killall -9 OpenClaw 2>/dev/null

# 2. SSH 部署回滚
ssh lobster "cd /root/.openclaw/workspace && \
  git fetch origin master && \
  git reset --hard origin/master && \
  systemctl restart openclaw-centers"

# 3. 启动旧版 launcher (用旧版 launcher_config.json)
openclaw-launcher
```

---

## 8. 实施计划

### 8.1 时间线 (预估 2-3 小时开发 + 1 小时测试)

| 步骤 | 时间 | 说明 |
|---|---|---|
| **Phase 1: 配置层** | 15 分钟 | 新增 `platform_config.py`, 配置文件 schema, 单元测试 |
| **Phase 2: Launcher UI** | 45 分钟 | 多选复选框, 多 Chrome 启动, 状态显示, 单元测试 |
| **Phase 3: 调度层** | 45 分钟 | `local_engine.py` 多 Chrome 心跳 + 同 platform 排他, 单元测试 |
| **Phase 4: acquisition.py** | 15 分钟 | cdp_port 入参, 单一改动 |
| **Phase 5: 集成测试** | 60 分钟 | 人工跑所有场景, 修 bug |
| **Phase 6: 部署** | 30 分钟 | develop → master → 服务器 → 验证 |
| **总计** | **~3.5 小时** | |

### 8.2 关键里程碑

- [ ] Phase 1: 配置文件 + `platform_config.py` 完成, 单测通过
- [ ] Phase 2: Launcher UI 改造完成, 视觉验收
- [ ] Phase 3: 调度层改造完成, 单元 + 集成测试通过
- [ ] Phase 4: acquisition.py 注入 cdp_port, 单平台回归通过
- [ ] Phase 5: 双平台并行跑通, intent.db 数据正确
- [ ] Phase 6: 部署到生产, 服务器端冒烟通过, 服务器 intent.db 完整

### 8.3 验收标准

- [ ] 单平台 (旧配置) 完全兼容
- [ ] 双平台并行跑通, 互不干扰
- [ ] 关闭/重启 Chrome 优雅 (其它平台继续)
- [ ] 关闭 launcher 所有 Chrome 都关闭
- [ ] 服务器 intent.db 数据零丢失
- [ ] 心跳正常, 租约机制不变
- [ ] 部署脚本防护依然生效
- [ ] 紧急回滚 1 分钟可完成

---

## 9. 未来扩展 (不在本次)

- [ ] **更多平台**: 视频号/快手/B 站/小红书矩阵号 (账号多 + 平台多)
- [ ] **Chrome profile 模板**: 新平台首次启动时, 从模板 user-data-dir 复制, 减少冷启动时间
- [ ] **Chrome 健康检查**: 心跳附带每个 Chrome 内存/CPU, 异常自动重启
- [ ] **平台级开关**: 临时停某个平台 (维护时), 不影响其它
- [ ] **Dashboard 远程启动 Chrome**: 现在必须在本机点启动, 以后可以 SSH 触发

---

## 10. 总结

**核心改动**: ~120 行, 集中在 4 个文件 + 1 个新文件
**核心收益**: 1 个 launcher → N 个 Chrome → N 个平台并行
**核心风险**: 低 (向后兼容, 4 重保护, 1 分钟回滚)
**核心建议**: ✅ 实施

---

> 评审签字: ____________  日期: ____________
