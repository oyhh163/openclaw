# 账号中心 AccountCenter

以平台为中心，管理所有账号信息、风控规则、冷却状态。

## 结构

```
accounts/
├── center.py              ← 账号中心核心（加载/查询/状态检查）
├── platforms/
│   └── xiaohongshu.json5  ← 小红书平台：风控规则、冷却策略
└── 大盘/                   ← 后续可扩展（微信、抖音等）
```

## 使用方法

```python
from centers.accounts.center import AccountCenter

ac = AccountCenter()
ac.load_platform("xiaohongshu")

# 风控检查
ac.get("xiaohongshu", "risk.browser.page_load_limit")
ac.get("xiaohongshu", "risk.comment.max_per_day")

# 冷却状态
ac.is_cooldown("xiaohongshu")            # 当前是否冷却中
ac.check_violation("xiaohongshu", code)  # 根据code查冷却时长

# 账号健康度
ac.health("xiaohongshu")
# → 返回带颜色的状态：🟢健康 / 🟡轻度冷却 / 🔴重度冷却 / ⛔永久封禁
```
