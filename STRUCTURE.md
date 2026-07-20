# 龙虾 (OpenClaw) 文件结构说明

> 服务器路径：`/root/.openclaw` · 更新时间：2026-05

## 一、顶层：`~/.openclaw/`

| 路径 | 用途 |
|------|------|
| `openclaw.json` | Gateway 主配置（模型、通道、Control UI） |
| `agents/` | 智能体运行时（main 等） |
| `logs/` | Gateway / 运行日志 |
| `devices/` | 已配对设备 |
| `memory/` | 全局记忆存储 |
| `canvas/` | Canvas 相关静态页 |
| `workspace/` | **主工作区**（智能体 + 运营） |

## 二、工作区：`workspace/`

### 智能体核心（勿随意移动）

| 路径 | 用途 |
|------|------|
| `AGENTS.md` / `SOUL.md` / `USER.md` / `TOOLS.md` | 智能体身份与工具说明 |
| `MEMORY.md` / `memory/` | 长期记忆 |
| `skills/` | 技能包 |
| `platforms/` | 各平台任务与配置（小红书、抖音等） |
| `notes/` / `xhs_ops/` | 笔记与运营记录 |

### 运营中心：`ops/`

```
ops/
├── hubs/              # modules.html、arch.html
├── dashboards/行业/   # 中央空调、社保、企业社保、龙虾…
├── rules/             # 文案编辑规则、运营规则手册
├── data/              # 实时 JSON 等
└── lobster/           # 文件结构.html
```

### 看板后端：`centers/`

| 路径 | 用途 |
|------|------|
| `server.py` | 8898 端口 HTTP 服务 |
| `看板.html` / `内容生产.html` / `风控中心.html` | 综合运营看板 |
| `accounts/` `projects/` `vocab/` `tasks/` | 四大中心 API |

### 其他

| 路径 | 用途 |
|------|------|
| `ai-auto-ops/` | AI 自动运营实验项目 |
| `arch.html` `modules.html` | → 软链至 `ops/hubs/` |

## 三、兼容路径

| 旧路径 | 现指向 |
|--------|--------|
| `~/Desktop/销售话术` | `workspace/ops/dashboards/行业` |
| `workspace/文案编辑规则-*.md` | `ops/rules/`（迁移后） |

## 四、访问入口

| 服务 | 端口 | 说明 |
|------|------|------|
| OpenClaw Gateway / Control UI | 18789 | 聊天、运营中心 Tab |
| 运营看板 `centers/server.py` | 8898 | 各 HTML 看板与 API |

Mac 本地通过 SSH 隧道访问 `127.0.0.1:18789` 与 `127.0.0.1:8898`。
