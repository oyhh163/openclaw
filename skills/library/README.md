# OpenClaw Skill 库

Skill 库按**平台**组织可复用的 Agent 工作流文档。每个平台一个目录，平台内按**能力**（发表、评论、登录等）再分子目录，每个能力至少包含一份 `SKILL.md`。

## 目录约定

```
skills/library/
├── README.md                 # 本文件
├── registry.yaml             # 平台 / Skill 注册表
├── shared/                   # 跨平台（调度、通用流程）
├── crawl-display/            # 双平台爬虫操作（不含业务规则）
└── {platform}/               # xiaohongshu、douyin、pengyouquan、gongzhonghao
    ├── README.md
    └── {capability}/SKILL.md
```

## 与代码的关系

| 层级 | 位置 | 职责 |
|------|------|------|
| **Skill 库（文档）** | `skills/library/` | 流程、前置条件、命令、排错、验收 |
| **账号调度（运行时）** | `skills/account_ops/` | 浏览器、登录、dispatch、日志 |
| **平台任务（实现）** | `platforms/{platform}/tasks/` | 业务脚本 |
| **CDP 底层** | `skills/xiaohongshuskills/scripts/` | Chrome / DOM 自动化 |

**原则：** 改代码后同步更新对应 `SKILL.md`。`skills/account_ops/{能力}/SKILL.md` 仅为薄入口，指向 Skill 库。

## 平台索引

完整列表见 [registry.yaml](./registry.yaml)。

| 平台 | 目录 | 已收录 |
|------|------|--------|
| 共享 | [shared/](./shared/) | 账号调度 |
| 爬虫操作 | [crawl-display/](./crawl-display/) | 小红书+抖音 CDP/看板 |
| 小红书 | [xiaohongshu/](./xiaohongshu/) | publish✓ comment reply search engagement |
| 抖音 | [douyin/](./douyin/) | publish search |
| 朋友圈 | [pengyouquan/](./pengyouquan/) | publish |
| 公众号 | [gongzhonghao/](./gongzhonghao/) | publish |

## Agent 使用方式

1. 查 `registry.yaml` 定位平台与能力路径。
2. 执行前阅读对应 `SKILL.md`。
3. 账号中心任务仍经 `skills/account_ops/dispatch.py` 调度。
