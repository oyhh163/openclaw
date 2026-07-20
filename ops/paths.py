"""
OpenClaw 运营目录路径（统一入口）
行业看板实际目录：workspace/ops/dashboards/行业
Desktop/销售话术 为兼容软链接，仍指向同一目录。
"""

import os

OPENCLAW_HOME = os.path.expanduser("~/.openclaw")
WORKSPACE = os.path.join(OPENCLAW_HOME, "workspace")
OPS = os.path.join(WORKSPACE, "ops")
HUBS = os.path.join(OPS, "hubs")
DASHBOARDS = os.path.join(OPS, "dashboards", "行业")
RULES = os.path.join(OPS, "rules")
DATA = os.path.join(OPS, "data")
LOBSTER = os.path.join(OPS, "lobster")

# 兼容：一键脚本与旧配置仍使用此路径（软链接）
DESKTOP_SALES = os.path.expanduser("~/Desktop/销售话术")


def _first_existing(*paths: str) -> str:
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[0] if paths else ""


def industry(*parts: str) -> str:
    """行业看板下的路径，如 industry('社保', '看板.html')"""
    return os.path.join(DASHBOARDS, *parts)


def workspace(*parts: str) -> str:
    return os.path.join(WORKSPACE, *parts)


def openclaw(*parts: str) -> str:
    return os.path.join(OPENCLAW_HOME, *parts)


# 常用文件快捷路径
PATHS = {
    "arch": _first_existing(os.path.join(HUBS, "arch.html"), os.path.join(WORKSPACE, "arch.html")),
    "modules": _first_existing(
        os.path.join(HUBS, "modules.html"),
        os.path.join(WORKSPACE, "modules.html"),
    ),
    "dashboard_main": os.path.join(WORKSPACE, "centers", "看板.html"),
    "content_factory": os.path.join(WORKSPACE, "centers", "内容生产.html"),
    "risk": os.path.join(WORKSPACE, "centers", "风控中心.html"),
    "ac_board": industry("中央空调", "看板.html"),
    "social_board": industry("社保", "看板.html"),
    "enterprise_board": industry("企业社保", "看板.html"),
    "lobster_board": industry("龙虾", "看板.html"),
    "lobster_tree": _first_existing(
        os.path.join(LOBSTER, "文件结构.html"),
        os.path.join(WORKSPACE, "ops", "lobster", "文件结构.html"),
    ),
    "rules_main": _first_existing(
        os.path.join(RULES, "文案编辑规则-v2.3.md"),
        os.path.join(WORKSPACE, "文案编辑规则-v2.3.md"),
    ),
    "rules_ops": _first_existing(
        os.path.join(RULES, "运营规则手册.md"),
        os.path.join(WORKSPACE, "运营规则手册.md"),
    ),
    "openclaw_json": os.path.join(OPENCLAW_HOME, "openclaw.json"),
}
