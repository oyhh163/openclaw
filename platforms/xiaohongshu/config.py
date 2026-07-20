"""
小红书平台 · 配置中心
=====================
所有配置集中管理，可移植。换机器只需改 export_path 和 chrome_ports。

配置读取优先级：
  1. 环境变量（最高优先级，适合临时覆盖）
  2. config.json 配置文件（持久化覆盖）
  3. 内置默认值

使用方式：
  from platforms.xiaohongshu.config import CONFIG
  CONFIG.get("chrome.port")          # 取配置
  CONFIG.set("chrome.port", 18801)   # 运行时修改
  CONFIG.export(path)                # 导出到文件，方便迁移
  CONFIG.import(path)                # 从文件导入
"""

import os, json, copy
from pathlib import Path

# ---------- 内置默认配置 ----------
_DEFAULT = {
    # 版本
    "version": "1.0",
    "platform": "xiaohongshu",

    # Chrome 连接
    "chrome": {
        "ports": [18800, 9222],       # 自动检测顺序
        "label": {
            18800: "中央空调专用",
            9222: "评论引流/日常运营",
        },
    },

    # 文件路径（相对于桌面）
    "paths": {
        "export_base": "~/Desktop/销售话术/",
    },

    # 中央空调采集任务
    "acquisition": {
        "enabled": True,
        "target_high": 300,
        "max_rounds": 1000,
        "max_feeds_per_round": 6,
        "max_scrolls_search": 3,
        "max_scrolls_comments": 3,
        "max_comments_per_post": 500,
        # 风控冷却（秒）
        "delay": {
            "page_load": [3, 6],
            "scroll": [0.5, 1.5],
            "after_post": [2, 4],
            "after_round": [5, 10],
            "after_empty": [3, 6],
        },
        # 时间限制：超过此天数的降级为 possible
        "time_limit_days": 40,
    },

    # 补号子任务
    "fill_red_ids": {
        "enabled": True,
        "max_per_run": 50,
        "batch_size": 5,              # 每批休息
        "rest_seconds": [5, 10],
        # 提取 red_id 的 JS 表达式（按优先级）
        "extract_script": """(() => {
    const s = window.__INITIAL_STATE__;
    if (!s || !s.user) return null;
    try {
        const raw = (s.user.userPageData?._rawValue || s.user.userPageData);
        if (raw?.basicInfo?.redId) return raw.basicInfo.redId;
    } catch(e) {}
    try {
        const ui = s.user.userInfo?._rawValue || s.user.userInfo;
        if (ui?.redId) return ui.redId;
    } catch(e) {}
    return null;
})()""",
    },

    # 采集数据文件路径（支持 {export_base} 变量）
    "data_files": {
        "realtime_json": "{export_base}/中央空调/实时数据.json",
        "realtime_txt": "{export_base}/中央空调/中央空调实时报告.txt",
        "dashboard_html": "{export_base}/中央空调/看板.html",
    },

    # 搜索关键词
    "search_keywords": [
        "中央空调 多少钱", "中央空调 报价", "中央空调 费用",
        "中央空调 价格", "家用中央空调", "中央空调 怎么选",
        "中央空调 安装 费用", "大金 中央空调 报价",
        "日立 中央空调 价格", "格力 中央空调 多少钱",
        "美的 中央空调 一拖四", "三菱 中央空调 报价",
        "东芝 中央空调 价格",
    ],

    # 标题过滤（帖子标题需包含任意关键词才采集）
    "title_filters": ["空调", "中央空调", "风管机", "多联机", "家用中央"],

    # 关键词库
    "keywords": {
        "high": {
            "多少钱": 0.80, "价格": 0.75, "报价": 0.80, "贵吗": 0.85,
            "贵不贵": 0.85, "价位": 0.75, "预算": 0.70,
            "要多少": 0.80, "花多少": 0.80, "费用": 0.70,
            "怎么买": 0.75, "哪里买": 0.75, "在哪买": 0.75,
            "推荐": 0.70, "推荐一下": 0.75,
            "求推荐": 0.80, "求建议": 0.75, "建议": 0.65,
            "准备买": 0.85, "打算买": 0.85, "想买": 0.80,
            "要买": 0.75, "打算装": 0.85, "准备装": 0.85,
            "想装": 0.80, "要装": 0.75,
            "下单": 0.85, "已定": 0.70, "订了": 0.70,
            "怎么谈": 0.80, "谈到": 0.80, "还能便宜": 0.85,
            "划算": 0.70, "省钱": 0.65, "渠道": 0.65, "经销商": 0.70,
        },
        "medium": {
            "怎么样": 0.60, "好用吗": 0.65, "值得买吗": 0.70,
            "纠结": 0.65, "性价比": 0.60, "质量": 0.55,
            "制冷效果": 0.65, "耗电": 0.55, "省电": 0.55, "噪音": 0.55,
            "保修": 0.50, "安装费": 0.55,
            "一拖四": 0.60, "一拖五": 0.60, "一拖六": 0.60,
            "对比": 0.60, "哪个好": 0.70, "选哪个": 0.65,
            "怎么选": 0.65, "怎么挑": 0.60,
            "日立": 0.55, "大金": 0.55, "三菱": 0.55,
            "格力": 0.50, "美的": 0.50, "东芝": 0.55,
        },
        "low": {
            "好看": 0.30, "不错": 0.35, "可以": 0.25,
            "还行": 0.30, "分享": 0.20, "同款": 0.35,
            "同问": 0.50, "请问": 0.50, "蹲": 0.35, "蹲一个": 0.40,
        },
        "ban": [
            "装好了", "用了三年", "用了两年", "已经装好", "已经买了",
            "刚装好", "用了一年", "用了五年", "已装", "已买",
        ],
    },

    # 评论引流任务
    "comment_ops": {
        "enabled": False,
        "cron_schedule": "0 9-23 * * *",
        "max_comments_per_day": 30,
        "comment_interval_seconds": 20,
        "search_keywords": [
            "西安公司社保代缴", "西安企业社保托管",
            "西安小微企业社保", "西安企业代缴社保",
            "西安离职社保", "西安个人交社保", "西安社保断缴",
        ],
        "comment_templates": [
            "我们是西安本地的社保托管机构，专注为企业和个人解决交社保的难题，小程序可查进度，每月准时回款。",
            "在西安创业几年了，见到太多因为社保断缴影响医保报销、孩子上学的案例。有类似困扰的朋友可以主页看看～",
            "我们做社保代记账和人力资源外包的，西安本地公司，小程序实时查进度，每个月准时帮客户交。",
            # ... 更多模板 ...
        ],
    },

    # 数据导出
    "export": {
        "csv_encoding": "utf-8",
        "csv_delimiter": ",",
    },
}


class Config:
    """
    配置中心 — 支持 JSON 持久化 & 导出迁移
    
    使用：
        from platforms.xiaohongshu.config import CONFIG
        port = CONFIG.get("chrome.ports")[0]
        kw = CONFIG.get("keywords.high")
    """

    def __init__(self):
        self._data = copy.deepcopy(_DEFAULT)
        self._config_path = None
        self._loaded_path = None

    # ---- 读取 ----

    def get(self, key_path, default=None):
        """通过点号路径取值，如 'chrome.ports'"""
        keys = key_path.split(".")
        val = self._data
        for k in keys:
            if isinstance(val, dict) and k in val:
                val = val[k]
            else:
                return default
        return val

    def set(self, key_path, value):
        """通过点号路径设值"""
        keys = key_path.split(".")
        target = self._data
        for k in keys[:-1]:
            if k not in target or not isinstance(target[k], dict):
                target[k] = {}
            target = target[k]
        target[keys[-1]] = value

    # ---- 路径解析 ----

    def resolve_path(self, path_template):
        """解析含 {export_base} 变量的路径"""
        export_base = os.path.expanduser(self.get("paths.export_base", "~/Desktop/销售话术/"))
        return path_template.replace("{export_base}", export_base.rstrip("/"))

    def data_file(self, name):
        """获取数据文件的完整路径"""
        template = self.get(f"data_files.{name}")
        if template:
            return self.resolve_path(template)
        return None

    # ---- 持久化 ----

    def load(self, json_path=None):
        """从 JSON 文件加载配置（覆盖默认值）"""
        if json_path is None:
            # 默认路径：platforms/xiaohongshu/config.json
            json_path = os.path.join(os.path.dirname(__file__), "config.json")
        
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                overrides = json.load(f)
            self._deep_merge(self._data, overrides)
            self._loaded_path = json_path
            print(f"[配置中心] 已加载: {json_path}")
        else:
            print(f"[配置中心] 文件不存在，使用默认配置: {json_path}")

    def save(self, json_path=None):
        """保存当前配置到 JSON 文件"""
        if json_path is None:
            json_path = os.path.join(os.path.dirname(__file__), "config.json")
        
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        self._config_path = json_path
        print(f"[配置中心] 已保存: {json_path}")

    def export(self, export_path=None):
        """
        导出完整配置到 JSON 文件（用于迁移到另一台机器）
        新机器只需修改 paths.export_base 和 chrome.ports
        """
        if export_path is None:
            base = os.path.expanduser(self.get("paths.export_base", "~/Desktop/"))
            export_path = os.path.join(base, "config_小红书平台.json")

        os.makedirs(os.path.dirname(export_path), exist_ok=True)
        with open(export_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        
        print(f"[配置中心] 📤 已导出配置（可移植）: {export_path}")
        print(f"       迁移到新机器后修改：")
        print(f"         1. paths.export_base → 新机器桌面路径")
        print(f"         2. chrome.ports → 新机器的 Chrome 调试端口")
        return export_path

    # ---- 状态 ----

    def summary(self):
        """打印配置概览"""
        d = self._data
        lines = [
            f"===== 小红书平台配置中心 (v{d.get('version','?')}) =====",
            f"Chrome 端口: {d.get('chrome',{}).get('ports',[])}",
            f"数据目录: {self.resolve_path(d.get('data_files',{}).get('realtime_json','?'))}",
            f"采集目标: 高意向 ≥{d.get('acquisition',{}).get('target_high','?')} 条",
            f"时间限制: {d.get('acquisition',{}).get('time_limit_days','?')} 天",
            f"搜索关键词: {len(d.get('search_keywords',[]))} 个",
            f"高意向关键词: {len(d.get('keywords',{}).get('high',{}))} 个",
            f"补号每批最多: {d.get('fill_red_ids',{}).get('max_per_run','?')} 条",
        ]
        print("\n".join(lines))
        return "\n".join(lines)

    @staticmethod
    def _deep_merge(base, overrides):
        """递归合并字典"""
        for key, val in overrides.items():
            if key in base and isinstance(base[key], dict) and isinstance(val, dict):
                Config._deep_merge(base[key], val)
            else:
                base[key] = copy.deepcopy(val)

# ---- 全局单例 ----
CONFIG = Config()

# ---- 自动加载 ----
CONFIG.load()
