"""
小红书平台 · 风控与账号规则
============================
对应 skills/platform-rules/xiaohongshu.json5 的账号层配置。
账号中心从这里读取风控参数，管理冷却状态。
"""

PLATFORM = "xiaohongshu"
VERSION = "1.1"

# ---------- 浏览器风控 ----------
BROWSER = {
    "page_load_limit": 60,       # 每小时最多加载页面数
    "page_load_interval": 2,     # 翻页最小间隔（秒）
    "clear_cookie_ban_days": [7, 30],  # 清Cookie后恢复时间范围
    "navigation_rules": {
        "spa_same_tab_limit": 2, # 同标签页连续导航次数
        "new_tab_delay": [3, 8], # 新标签页打开后等待时间
        "max_temp_tabs": 4,      # 临时标签页上限（每任务最多 4 个 tab）
        "create_tab_delay": 2,   # 创建标签页后等待秒数
    },
}

# ---------- 评论风控 ----------
COMMENT = {
    "max_per_day": 30,           # 每天最多评论数
    "min_interval": 20,          # 评论最小间隔（秒）
    "new_account_limit": 10,     # 新号每天最多
    "long_review_weight": 4,     # 长评论(>15字)权重系数
    "content_rules": {
        "min_chars": 8,
        "max_chars": 100,
        "forbidden_patterns": [
            "代缴", "私信我", "加我微信", "联系电话",
            "手机号", "微信号",
        ],
    },
}

# ---------- 交互风控 ----------
INTERACTION = {
    "like_max_per_day": 50,
    "like_interval": [10, 30],   # 点赞间隔范围（秒）
    "like_consecutive_max": 5,   # 连续点赞上限
    "collect_max_per_day": 50,
    "collect_interval": 10,      # 收藏最小间隔
    "follow_max_per_day": 20,
    "follow_interval": [30, 60],
}

# ---------- 冷却映射（code → 冷却策略） ----------
# 从 xhs_ops/cooldown_rules.json 同源
COOLDOWN_MAP = {
    # 浏览风控
    "300001": {"type": "ban", "desc": "永久封禁", "cooldown": -1},
    "300010": {"type": "block", "desc": "被拦截", "cooldown_hours": 1},
    "300011": {"type": "block", "desc": "IP限制", "cooldown_hours": 2},
    "300012": {"type": "block", "desc": "设备限制", "cooldown_hours": 4},
    "300013": {"type": "block", "desc": "请求频率过快", "cooldown_hours": 0.5},
    
    # 账号安全
    "account_abnormal": {"type": "block", "desc": "当前账号存在异常", "cooldown_hours": 24},
    "security_page": {"type": "block", "desc": "安全限制页面", "cooldown_hours": 48},
    "login_expired": {"type": "mild", "desc": "登录过期", "cooldown_hours": 0.1},
    "redirected": {"type": "mild", "desc": "被重定向", "cooldown_hours": 0.5},
    "no_cookie": {"type": "mild", "desc": "无cookie", "cooldown_hours": 0.1},
    
    # API 配额
    "api_rate_exceeded": {"type": "block", "desc": "API频率超限", "cooldown_hours": 1},
    "api_daily_exceeded": {"type": "block", "desc": "API日配额超限", "cooldown_hours": 24},
    "api_search_blocked": {"type": "block", "desc": "搜索被限制", "cooldown_hours": 6},
    "api_comment_blocked": {"type": "block", "desc": "评论API被限制", "cooldown_hours": 12},
    "no_target_result": {"type": "mild", "desc": "搜索结果为空", "cooldown_hours": 0.1},
    
    # 未知/默认
    "_default": {"type": "mild", "desc": "未知异常", "cooldown_hours": 1},
}

# ---------- API 配额 ----------
API_QUOTA = {
    "qps": 2,                   # 每秒请求数
    "per_minute": 200,          # 每分钟最多
    "per_day": 5000,            # 每天最多
    "professional_qps": 500,    # 专业版企业QPS
}

# ---------- 时间窗口 ----------
TIME_WINDOWS = {
    "active_hours": [9, 23],    # 操作时间段（24小时制）
    "heavy_ops_cooldown": 72,   # 重度操作后冷却（小时）
    "medium_ops_cooldown": 24,  # 中度操作后冷却
    "mild_ops_cooldown": 1,     # 轻度操作后冷却
}
