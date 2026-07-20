# 🖋️ 小墨 · AI 全自动运营平台

> AI Auto Operations Platform — 以小红书为起点，打造可扩展的全自动内容运营系统。

## 系统架构

```
┌─────────────────────────────────────────────────────────────┐
│                     🖋️ 小墨 Web 管理面板                       │
│              FastAPI + 单页应用 (HTML/JS)                     │
├────────────┬──────────┬──────────┬──────────┬───────────────┤
│  🎨 内容   │ 🤝 互动   │ 💚 健康   │ 🛡️ 风控   │ ⚙️ 配置       │
│  生成工厂   │  引擎     │  监控     │  检测     │  中心         │
├────────────┴──────────┴──────────┴──────────┴───────────────┤
│                    🧠 任务调度引擎 (Task Engine)                │
│              线程池 · 优先级队列 · 重试 · 回调                  │
├─────────────────────────────────────────────────────────────┤
│                    📦 数据层 (SQLite/PostgreSQL)               │
│                 SQLAlchemy · Alembic 迁移                      │
├─────────────────────────────────────────────────────────────┤
│                    🌐 平台适配层                                │
│         小红书 · 抖音 · 微信 · 微博 (可扩展)                    │
└─────────────────────────────────────────────────────────────┘
```

## ✨ 核心模块

### 🎨 内容生成工厂 (Content Factory)
- AI 驱动的笔记创作（支持 5 种内容类型、5 套模板）
- 批量生成 + 定时发布
- 智能标题、正文、标签、配图描述
- 可配置的风格、受众、温度参数

### 🤝 主动互动引擎 (Interaction Engine)
- 自动点赞、评论、关注、收藏
- 4 种策略：激进增长 / 平衡 / 保守 / 内容优先
- 真人行为模拟：随机延迟、作息模拟、会话管理
- AI 生成上下文相关的真实评论

### 💚 账号健康度监控 (Health Monitor)
- 5 维度评分：内容质量(10%) / 互动健康(25%) / 账号稳定(25%) / 风险历史(25%) / 活动一致性(15%)
- 异常检测 + 自动暂停
- AI 生成健康报告
- 实时告警回调

### 🛡️ 风控检测引擎 (Risk Detector)
- 代理管理（支持代理池）
- 行为模拟（打字节奏、浏览模式）
- API 响应风险信号分析
- 自动冷却 + 自适应风险等级
- 安全操作预算计算

### ⚙️ 配置中心 (Config Center)
- 多环境配置文件（YAML/JSON）
- 环境变量覆盖 + 热重载
- 多账号管理
- 定时任务（cron 表达式）
- 配置快照 / 导入导出

## 🚀 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 OpenAI API Key 等配置

# 3. 启动 Web 管理面板
python main.py

# 4. 或使用 CLI 模式
python main.py --cli

# 访问 http://localhost:8080
```

## 📡 API 概览

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/status` | 系统状态 |
| GET | `/api/accounts` | 账号列表 |
| POST | `/api/accounts` | 添加账号 |
| DELETE | `/api/accounts/{id}` | 删除账号 |
| GET | `/api/content/types` | 内容类型+模板 |
| POST | `/api/content/generate` | AI 生成内容 |
| POST | `/api/interaction/session` | 运行互动会话 |
| GET | `/api/health/check/{id}` | 健康检查 |
| GET | `/api/health/report/{id}` | 健康报告 |
| GET | `/api/risk/assessment/{id}` | 风险评估 |
| GET | `/api/config` | 配置查看 |
| POST | `/api/config/{module}` | 更新配置 |
| GET | `/api/schedules` | 定时任务列表 |

## 📦 项目结构

```
ai-auto-ops/
├── main.py                      # 入口
├── core/                        # 核心引擎
│   ├── config.py                # 配置中心
│   ├── database.py              # 数据库
│   ├── ai_engine.py             # AI 引擎
│   └── engine.py                # 任务调度
├── platforms/                   # 平台适配
│   └── xiaohongshu/             # 小红书
│       ├── client.py            # API 客户端
│       └── models.py            # 数据模型
├── modules/                     # 业务模块
│   ├── content_factory/         # 内容生成
│   ├── interaction/             # 互动引擎
│   ├── health/                  # 健康监控
│   ├── risk/                    # 风控检测
│   └── config_center.py         # 统一配置
├── web/                         # Web 面板
│   └── app.py                   # FastAPI + HTML
├── config/profiles/             # 配置文件
├── data/                        # 数据存储
├── logs/                        # 日志
├── tests/                       # 测试
├── .env.example                 # 环境变量模板
└── requirements.txt             # 依赖清单
```

## 🔧 扩展其他平台

```python
# 1. 在 platforms/ 下创建目录
# 2. 实现 client.py（参考 XHSClient 接口）
# 3. 注册到引擎
# 4. 搞定
```

## 🧪 运行测试

```bash
pytest tests/
```

## 📜 License

MIT
