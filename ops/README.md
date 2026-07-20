# 运营目录 (ops)

OpenClaw 工作区内的运营与看板资源统一放在此目录。

| 子目录 | 说明 |
|--------|------|
| `hubs/` | 集成页：`modules.html`（运营模块中心）、`arch.html`（系统架构） |
| `dashboards/行业/` | 各行业看板与实时数据（原 `Desktop/销售话术`） |
| `centers/` | （逻辑上对应 `../centers/`）Python 看板 API 与综合看板 HTML |
| `rules/` | 文案编辑规则、运营规则手册 |
| `data/` | 工作区根目录迁移的 JSON / 原始数据 |
| `lobster/` | 龙虾专用页面（文件结构浏览器等） |

工作区根目录保留 `AGENTS.md`、`skills/`、`platforms/` 等，供 OpenClaw 智能体直接读取。

完整说明见 `../STRUCTURE.md`。
