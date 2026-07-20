"""
抖音平台 · 配置中心（完整版）
=============================
包含风控参数、搜索/评论/采集的完整配置。
ConfigHub 通过 importlib 自动发现此文件。

使用：
    from platforms.douyin.config import CONFIG
    CONFIG.get("chrome.ports")
    CONFIG.get("comment.max_per_day")
    CONFIG.get("search_keywords")
"""

import os, json
from copy import deepcopy

_DEFAULT = {
    "version": "2.0",
    "platform": "douyin",

    # ── Chrome 连接 ──
    "chrome": {
        "ports": [18800, 9222],
        "label": {},
        "headless": False,
        "user_data_dir": "",
        "douyin_host": "https://www.douyin.com",
    },

    # ── 路径配置 ──
    "paths": {
        "export_base": "~/Desktop/销售话术/",
    },
    "data_files": {
        "realtime_json": "{export_base}/douyin/实时数据.json",
    },

    # ── 采集配置 ──
    "acquisition": {
        "enabled": True,
        "target_high": 150,
        "unlimited_medium": True,
        "max_feeds_per_round": 20,
        "max_scroll_rounds": 3,
        "max_comments_per_feed": 200,
        "time_limit_days": 40,
        "delay": {
            "page_load": [3, 6],
            "scroll": [2, 4],
            "after_post": [2, 4],
            "after_round": [5, 10],
            "after_empty": [3, 6],
        },
        "realtime_json_path": "{export_base}/douyin/实时数据.json",
        "report_txt_path": "{export_base}/douyin/分析报告.txt",
    },

    # ── 搜索关键词 ──
    "search_keywords": [
        "中央空调 多少钱",
        "中央空调 报价",
        "中央空调 怎么选",
        "家用中央空调 费用",
        "中央空调 安装 价格",
        "大金 中央空调",
        "日立 中央空调",
        "格力 中央空调 价格",
        "美的 中央空调 一拖四",
        "中央空调 品牌 对比",
        "装修 中央空调 避坑",
        "中央空调 三菱 电机",
    ],

    # ── 意向关键词库 ──
    "keywords": {
        "high": {
            "多少钱": 0.8,
            "价格": 0.75,
            "报价": 0.8,
            "贵吗": 0.85,
            "贵不贵": 0.85,
            "价位": 0.75,
            "预算": 0.7,
            "费用": 0.7,
            "怎么联系": 0.8,
            "联系方式": 0.8,
            "在哪买": 0.75,
            "哪里买": 0.75,
            "怎么买": 0.75,
            "想买": 0.8,
            "要买": 0.75,
            "准备装": 0.85,
            "想装": 0.8,
            "要装": 0.75,
            "推荐": 0.7,
            "推荐一下": 0.75,
            "求推荐": 0.8,
            "划算": 0.7,
            "省钱": 0.65,
            "渠道": 0.65,
            "经销商": 0.7,
        },
        "medium": {
            "怎么样": 0.6,
            "好用吗": 0.65,
            "值得买吗": 0.7,
            "纠结": 0.65,
            "性价比": 0.6,
            "质量": 0.55,
            "制冷效果": 0.65,
            "耗电": 0.55,
            "噪音": 0.55,
            "对比": 0.6,
            "哪个好": 0.7,
            "怎么选": 0.65,
            "怎么挑": 0.6,
            "日立": 0.55,
            "大金": 0.55,
            "格力": 0.5,
            "美的": 0.5,
            "三菱": 0.55,
        },
        "low": {
            "好看": 0.3,
            "不错": 0.35,
            "可以": 0.25,
            "还行": 0.3,
            "分享": 0.2,
            "同款": 0.35,
            "请问": 0.5,
        },
        "ban": [
            "装好了",
            "已经装好",
            "已经买了",
            "刚装好",
            "用了一年",
            "已装",
            "已买",
        ],
    },

    # ── 标题/内容过滤器 ──
    "title_filters": [
        "中央空调",
        "空调",
        "风管机",
        "家用中央",
    ],

    # ── 评论运营 ──
    "comment_ops": {
        "enabled": False,
        "cron_schedule": "0 10-22 * * *",
        "max_comments_per_day": 20,
        "comment_interval_seconds": 30,
        "search_keywords": [],
        "comment_templates": [],
    },

    # ── 补号配置 ──
    "fill_user_ids": {
        "enabled": True,
        "max_per_run": 50,
        "batch_size": 5,
        "rest_seconds": [5, 10],
        "cron_schedule": "0 3 * * *",
        "timezone": "Asia/Shanghai",
    },

    # ── 风控参数 ──
    "risk_control": {
        "browser": {
            "page_load_limit_per_hour": 40,
            "page_load_interval_seconds": 3,
            "spa_same_tab_limit": 3,
            "new_tab_delay_seconds": [3, 8],
            "max_temp_tabs": 4,
            "max_concurrent_tabs": 4,
            "clear_cookie_ban_days": [3, 14],
        },
        "comment": {
            "max_per_day": 20,
            "min_interval_seconds": 30,
            "new_account_limit_per_day": 5,
            "long_review_weight": 3,
            "min_chars": 5,
            "max_chars": 80,
            "forbidden_patterns": [
                "微信", "加我", "手机号", "私聊",
                "代购", "代发", "刷单",
            ],
        },
        "interaction": {
            "like_max_per_day": 30,
            "like_interval_seconds": [15, 40],
            "like_consecutive_max": 3,
            "collect_max_per_day": 20,
            "collect_interval_seconds": 15,
            "follow_max_per_day": 10,
            "follow_interval_seconds": [30, 60],
        },
        "api": {
            "qps": 1,
            "per_minute": 60,
            "per_day": 2000,
        },
        "time_windows": {
            "active_hours": [10, 22],
            "heavy_ops_cooldown_hours": 72,
            "medium_ops_cooldown_hours": 24,
            "mild_ops_cooldown_hours": 1,
        },
    },

    # ── 冷却映射（code → 冷却策略） ──
    "cooldown_map": {
        "anti_spider": {
            "type": "block",
            "desc": "反爬检测",
            "cooldown_hours": 1,
        },
        "300010": {
            "type": "block",
            "desc": "被拦截",
            "cooldown_hours": 1,
        },
        "ip_limited": {
            "type": "block",
            "desc": "IP 被限制",
            "cooldown_hours": 4,
        },
        "device_limited": {
            "type": "block",
            "desc": "设备被限制",
            "cooldown_hours": 12,
        },
        "freq_exceeded": {
            "type": "block",
            "desc": "操作频率过快",
            "cooldown_hours": 1,
        },
        "account_abnormal": {
            "type": "block",
            "desc": "账号状态异常",
            "cooldown_hours": 24,
        },
        "login_expired": {
            "type": "mild",
            "desc": "登录过期",
            "cooldown_hours": 0.1,
        },
        "redirected": {
            "type": "mild",
            "desc": "被重定向",
            "cooldown_hours": 0.5,
        },
        "no_cookie": {
            "type": "mild",
            "desc": "无 cookie",
            "cooldown_hours": 0.1,
        },
        "api_rate_exceeded": {
            "type": "block",
            "desc": "API 频率超限",
            "cooldown_hours": 1,
        },
        "api_daily_exceeded": {
            "type": "block",
            "desc": "API 日配额超限",
            "cooldown_hours": 24,
        },
        "api_comment_blocked": {
            "type": "block",
            "desc": "评论 API 被限制",
            "cooldown_hours": 12,
        },
        "_default": {
            "type": "mild",
            "desc": "未知异常",
            "cooldown_hours": 1,
        },
    },
}

# ── 路径 ──
_CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
_CONFIG_FILE = os.path.join(_CONFIG_DIR, "config.json")


class DouYinConfig:
    """抖音平台配置"""

    def __init__(self):
        self._data = deepcopy(_DEFAULT)
        self._load_file()

    # ── 文件持久化 ──

    def _load_file(self):
        if not os.path.exists(_CONFIG_FILE):
            self.save()
            return
        try:
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                override = json.load(f)
            self._deep_merge(self._data, override)
        except Exception as e:
            print(f"[douyin/config] 加载配置失败: {e}")

    def save(self):
        os.makedirs(os.path.dirname(_CONFIG_FILE), exist_ok=True)
        with open(_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)

    # ── 取值/设值 ──

    def get(self, key_path, default=None):
        keys = key_path.split(".") if isinstance(key_path, str) else [key_path]
        val = self._data
        for k in keys:
            if isinstance(val, dict) and k in val:
                val = val[k]
            else:
                return default
        return val

    def set(self, key_path, value):
        keys = key_path.split(".") if isinstance(key_path, str) else [key_path]
        target = self._data
        for k in keys[:-1]:
            target = target.setdefault(k, {})
        target[keys[-1]] = value
        self.save()

    def data_file(self, key):
        path = self.get(f"data_files.{key}", "")
        export_base = os.path.expanduser(self.get("paths.export_base", "~/Desktop/销售话术/"))
        return path.replace("{export_base}", export_base.rstrip("/"))

    # ── 风控快捷方法 ──

    def get_risk_limits(self):
        """返回风控限制摘要字典"""
        rc = self.get("risk_control", {})
        return {
            "comment_max_per_day": self.get("risk_control.comment.max_per_day", 20),
            "comment_interval": self.get("risk_control.comment.min_interval_seconds", 30),
            "comment_max_chars": self.get("risk_control.comment.max_chars", 80),
            "like_max_per_day": self.get("risk_control.interaction.like_max_per_day", 30),
            "collect_max_per_day": self.get("risk_control.interaction.collect_max_per_day", 20),
            "follow_max_per_day": self.get("risk_control.interaction.follow_max_per_day", 10),
            "page_load_per_hour": self.get("risk_control.browser.page_load_limit_per_hour", 40),
            "page_interval": self.get("risk_control.browser.page_load_interval_seconds", 3),
            "active_hours": self.get("risk_control.time_windows.active_hours", [10, 22]),
            "api_qps": self.get("risk_control.api.qps", 1),
            "api_per_minute": self.get("risk_control.api.per_minute", 60),
            "api_per_day": self.get("risk_control.api.per_day", 2000),
        }

    def get_cooldown_rule(self, code):
        """根据异常 code 查找冷却规则"""
        cmap = self.get("cooldown_map", {})
        return cmap.get(code) or cmap.get("_default", {})

    def search_keywords_count(self):
        return len(self.get("search_keywords", []))

    def keywords_count(self):
        kw = self.get("keywords", {})
        return {
            "high": len(kw.get("high", {})),
            "medium": len(kw.get("medium", {})),
            "low": len(kw.get("low", {})),
        }

    # ── 概览 ──

    def summary(self):
        lines = [
            f"端口: {self.get('chrome.ports') or '未配置'}",
            f"输出: {self.get('paths.export_base')}",
            f"采集: {'✅' if self.get('acquisition.enabled') else '⏸️'}",
            f"评论: {'✅' if self.get('comment_ops.enabled') else '⏸️'}",
        ]
        return "\n".join(lines)

    @staticmethod
    def _deep_merge(base, overrides):
        for key, val in overrides.items():
            if key in base and isinstance(base[key], dict) and isinstance(val, dict):
                DouYinConfig._deep_merge(base[key], val)
            else:
                base[key] = deepcopy(val)


# 全局实例
CONFIG = DouYinConfig()
