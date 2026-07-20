"""
抖音平台 · 风控与账号规则
============================
由 platforms/douyin/config.py 统一管理风控参数。
此文件作为账号中心的规则层入口，与 ConfigHub 协作。

读取顺序：
  1. 优先从 platforms/douyin/config.py 的 CONFIG 读取风控参数
  2. 本文件的静态配置作为后备默认值
"""

# 平台标识
PLATFORM = "douyin"
VERSION = "2.0"

# ---------- 浏览器风控（后备默认） ----------
BROWSER = {
    "page_load_limit": 40,
    "page_load_interval": 3,
    "clear_cookie_ban_days": [3, 14],
    "navigation_rules": {
        "spa_same_tab_limit": 3,
        "new_tab_delay": [3, 8],
        "max_temp_tabs": 3,
        "create_tab_delay": 3,
    },
}

# ---------- 评论风控（后备默认） ----------
COMMENT = {
    "max_per_day": 20,
    "min_interval": 30,
    "new_account_limit": 5,
    "long_review_weight": 3,
    "content_rules": {
        "min_chars": 5,
        "max_chars": 80,
        "forbidden_patterns": [
            "微信", "加我", "手机号", "私聊",
            "代购", "代发", "刷单",
        ],
    },
}

# ---------- 交互风控（后备默认） ----------
INTERACTION = {
    "like_max_per_day": 30,
    "like_interval": [15, 40],
    "like_consecutive_max": 3,
    "collect_max_per_day": 20,
    "collect_interval": 15,
    "follow_max_per_day": 10,
    "follow_interval": [30, 60],
}

# ---------- 冷却映射（后备默认） ----------
COOLDOWN_MAP = {
    "anti_spider": {"type": "block", "desc": "反爬检测", "cooldown_hours": 1},
    "ip_limited": {"type": "block", "desc": "IP 被限制", "cooldown_hours": 4},
    "device_limited": {"type": "block", "desc": "设备被限制", "cooldown_hours": 12},
    "freq_exceeded": {"type": "block", "desc": "操作频率过快", "cooldown_hours": 1},
    "account_abnormal": {"type": "block", "desc": "账号状态异常", "cooldown_hours": 24},
    "login_expired": {"type": "mild", "desc": "登录过期", "cooldown_hours": 0.1},
    "redirected": {"type": "mild", "desc": "被重定向", "cooldown_hours": 0.5},
    "no_cookie": {"type": "mild", "desc": "无 cookie", "cooldown_hours": 0.1},
    "api_rate_exceeded": {"type": "block", "desc": "API 频率超限", "cooldown_hours": 1},
    "api_daily_exceeded": {"type": "block", "desc": "API 日配额超限", "cooldown_hours": 24},
    "api_comment_blocked": {"type": "block", "desc": "评论 API 被限制", "cooldown_hours": 12},
    "_default": {"type": "mild", "desc": "未知异常", "cooldown_hours": 1},
}

# ---------- API 配额（后备默认） ----------
API_QUOTA = {
    "qps": 1,
    "per_minute": 60,
    "per_day": 2000,
}

# ---------- 时间窗口（后备默认） ----------
TIME_WINDOWS = {
    "active_hours": [10, 22],
    "heavy_ops_cooldown": 72,
    "medium_ops_cooldown": 24,
    "mild_ops_cooldown": 1,
}
