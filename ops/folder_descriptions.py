"""
目录与文件说明表：按名称或路径匹配，用于文件结构树展示。
"""

from __future__ import annotations

import os
from typing import Optional

ROOT_DESCRIPTIONS: dict[str, str] = {
    "openclaw": "龙虾主目录：Gateway 配置、智能体、日志、设备配对等。",
    "workspace": "智能体工作区：身份文档、技能、平台任务与运营资源。",
    "ops": "运营统一目录：集成页、行业看板、规则、数据、龙虾页。",
    "centers": "8898 看板服务：综合/内容/风控 HTML 与四大中心 API。",
    "dashboards": "各行业运营看板与实时 JSON（原销售话术）。",
    "hubs": "运营模块中心与系统架构页（modules、arch）。",
    "rules": "文案编辑规则与运营规则手册。",
    "data": "实时数据 JSON 等运营数据文件。",
    "lobster": "龙虾专用页，含「文件结构」浏览器。",
    "agents": "OpenClaw 智能体实例（如 main）。",
    "desktop": "桌面：一键脚本、SSH 隧道、UI 补丁。",
}

BY_NAME: dict[str, str] = {
    "agents": "智能体运行时与 agent 配置。",
    "canvas": "Canvas 画布静态资源。",
    "logs": "Gateway 运行日志。",
    "memory": "记忆存储目录。",
    "devices": "已配对设备。",
    "cron": "定时任务。",
    "plugins": "插件。",
    "npm": "本地 npm 依赖（树中跳过 node_modules）。",
    "identity": "身份与认证数据。",
    "media": "媒体缓存。",
    "flows": "流程文件。",
    "completions": "对话补全缓存。",
    "skills": "Agent Skills 技能包。",
    "platforms": "各平台任务代码（小红书、抖音等）。",
    "notes": "运营笔记。",
    "xhs_ops": "小红书运营专项。",
    "ai-auto-ops": "AI 自动运营实验项目。",
    "centers": "看板 server.py 与 HTML。",
    "accounts": "账号中心模块。",
    "projects": "项目中心模块。",
    "vocab": "词库中心 JSON。",
    "tasks": "任务中心模块。",
    "hubs": "modules.html、arch.html。",
    "dashboards": "看板目录容器。",
    "行业": "各行业看板根目录。",
    "rules": "规则类 Markdown。",
    "data": "JSON 等数据文件。",
    "lobster": "龙虾文件结构等页面。",
    "中央空调": "空调行业看板、采集日志、实时数据。",
    "社保": "社保看板与实时数据。",
    "企业社保": "企业服务看板与意向 JSON。",
    "龙虾": "龙虾行业看板（旧）；文件结构见 ops/lobster。",
    "douyin": "抖音话术与实时数据。",
    "xiaohongshu": "小红书内容与日志。",
    "pengyouquan": "朋友圈素材。",
    "gongzhonghao": "公众号素材。",
    "config": "配置相关代码或 profile。",
    "core": "ai-auto-ops 核心引擎。",
    "modules": "ai-auto-ops 业务模块。",
    "web": "ai-auto-ops Web 端。",
    "schemas": "平台数据结构定义。",
    "销售话术": "行业看板（软链至 ops/dashboards/行业）。",
}

BY_PATH_CONTAINS: list[tuple[str, str]] = [
    ("/.openclaw/agents/main", "主智能体 main 目录。"),
    ("/workspace/centers", "8898 HTTP 服务与看板页面。"),
    ("/ops/dashboards", "行业看板根。"),
    ("/ops/hubs", "运营中心集成页。"),
    ("/ops/lobster", "龙虾文件结构页所在目录。"),
    ("/ops/rules", "文案/运营规则文档。"),
    ("/platforms/", "平台子目录：各渠道任务实现。"),
]


# ─── 文件：精确文件名 ───
FILE_BY_NAME: dict[str, str] = {
    "openclaw.json": "Gateway 主配置：模型、通道、Control UI、工作区路径等。",
    "openclaw.json.bak": "openclaw.json 自动备份。",
    "index.html": "页面入口 HTML（看板/画布/控制台等）。",
    "modules.html": "运营模块中心：多 Tab 嵌入各行业看板。",
    "arch.html": "系统架构导航页与架构图。",
    "看板.html": "综合运营看板（四大中心汇总）。",
    "内容生产.html": "内容生产工厂看板页面。",
    "风控中心.html": "风控管理看板页面。",
    "文件结构.html": "龙虾文件结构浏览器（本页）。",
    "server.py": "8898 端口看板 HTTP 服务与 API 路由。",
    "config.py": "配置中心 Python 入口。",
    "center.py": "某「中心」业务逻辑模块。",
    "AGENTS.md": "智能体行为规范与工具使用说明。",
    "SOUL.md": "智能体人格与语气设定。",
    "USER.md": "用户信息与偏好。",
    "TOOLS.md": "可用工具清单与用法。",
    "MEMORY.md": "长期记忆摘要。",
    "HEARTBEAT.md": "心跳/巡检说明。",
    "IDENTITY.md": "身份标识配置。",
    "BOOTSTRAP.md": "工作区初始化引导。",
    "STRUCTURE.md": "龙虾目录结构总说明文档。",
    "README.md": "项目或子目录说明。",
    "运营规则手册.md": "运营业务规则手册。",
    "实时数据.json": "行业实时数据（评论/意向等）。",
    "实时数据_北京.json": "北京地区社保实时数据。",
    "实时数据_企业.json": "企业服务意向实时数据。",
    "实时数据_douyin.json": "抖音渠道实时数据。",
    "实时数据_龙虾.json": "龙虾渠道实时数据备份。",
    "content_log.json": "内容生产任务执行日志。",
    "content_gen_last.log": "该平台最近一次内容生成日志。",
    "exec-approvals.json": "命令执行审批白名单/记录。",
    "gateway-supervisor-restart-handoff.json": "Gateway 重启交接状态。",
    "projects.json": "项目中心项目列表数据。",
    "account_states.json": "各平台账号状态快照。",
    "central_ac.json": "中央空调行业词库。",
    "social_security.json": "社保行业词库。",
    "apply-openclaw-modules-tab-patch.mjs": "为 Control UI 注入「运营中心」侧栏 Tab。",
    "reorganize-openclaw-structure.sh": "整理 workspace/ops 目录结构脚本。",
    "openclaw-tunnel.sh": "Mac 本地 SSH 隧道（18789+8898）。",
    "龙虾一键重启并配对(1).sh": "一键启动 Gateway、看板、配对与隧道。",
    "paths.py": "运营目录统一路径常量。",
    "file_tree.py": "文件结构树 API 数据生成。",
    "folder_descriptions.py": "目录/文件用途说明词典。",
    "main.py": "ai-auto-ops 主程序入口。",
    "requirements.txt": "Python 依赖列表。",
    ".env": "环境变量（密钥等，勿泄露）。",
    "package.json": "npm 包定义（技能或插件）。",
    "SKILL.md": "技能包说明与触发方式。",
    "inbound_image.png": "入站消息附带图片缓存。",
    "xiaomo-architecture.html": "小莫架构图（历史/备用页面）。",
}

# ─── 文件：路径片段（优先于仅文件名）───
FILE_BY_PATH_CONTAINS: list[tuple[str, str]] = [
    ("/openclaw.json", "Gateway 核心配置文件。"),
    ("/control-ui/assets/index-", "Control UI 前端主 JS 打包文件。"),
    ("/control-ui/assets/zh-CN", "Control UI 简体中文语言包。"),
    ("/control-ui/index.html", "Control UI 入口页（18789）。"),
    ("/control-ui-72jmgem7.js", "Control UI HTTP 服务与 CSP 头。"),
    ("/centers/server.py", "8898 看板服务主程序。"),
    ("/ops/hubs/modules.html", "运营模块中心集成页。"),
    ("/ops/hubs/arch.html", "系统架构页。"),
    ("/ops/lobster/文件结构.html", "龙虾 Tab 文件结构浏览页。"),
    ("/ops/rules/文案编辑规则", "文案编辑规则某版本。"),
    ("/agents/main/agent", "main 智能体 agent 目录内配置。"),
    ("/skills/", "技能包目录下的技能文件。"),
    ("/platforms/", "平台任务或配置实现文件。"),
    ("/Desktop/openclaw-modules-tab-patch", "服务器上的 UI 补丁脚本。"),
    ("/看板.html", "HTML 看板页面。"),
    ("/canvas/acquisition-dashboard/index.html", "获客/采集看板 Canvas 页面入口。"),
    ("/canvas/index.html", "Canvas 根入口页。"),
    ("/采集中_", "中央空调数据采集过程日志。"),
    ("/帖子维度报告_", "空调帖子维度分析报告。"),
    ("/导出报告.command", "macOS 一键导出报告脚本。"),
    ("/启动看板.command", "macOS 本地启动看板脚本。"),
]

# ─── 文件：扩展名默认说明 ───
FILE_BY_EXT: dict[str, str] = {
    ".html": "网页/看板页面，浏览器打开。",
    ".htm": "网页文件。",
    ".json": "JSON 数据或配置文件。",
    ".md": "Markdown 文档说明。",
    ".py": "Python 源码或脚本。",
    ".sh": "Shell 脚本（启动/部署/隧道）。",
    ".mjs": "ES Module 脚本（Node 补丁等）。",
    ".js": "JavaScript（前端或 Node）。",
    ".css": "样式表。",
    ".log": "运行日志，排查问题用。",
    ".txt": "纯文本报告或备注。",
    ".command": "macOS 可双击执行的命令脚本。",
    ".png": "图片资源。",
    ".jpg": "图片资源。",
    ".jpeg": "图片资源。",
    ".yaml": "YAML 配置文件。",
    ".yml": "YAML 配置文件。",
    ".env": "环境变量配置。",
    ".csv": "表格数据导出。",
    ".xlsx": "Excel 数据导出。",
    ".bak": "备份文件。",
    ".pyc": "Python 编译缓存（可忽略）。",
}

# 文案编辑规则版本
FILE_NAME_PREFIX: list[tuple[str, str]] = [
    ("文案编辑规则", "文案编辑规则文档（版本见文件名）。"),
    ("openclaw.json.bak", "openclaw.json 历史备份。"),
    ("index-BsIpAbsh", "OpenClaw Control UI 主前端包。"),
    ("zh-CN-", "Control UI 中文语言包。"),
    ("看板.html", "行业或综合看板页面。"),
]


def describe_folder(path: str, name: str) -> Optional[str]:
    norm = path.replace("\\", "/")
    for fragment, desc in BY_PATH_CONTAINS:
        if fragment in norm:
            return desc
    if name in BY_NAME:
        return BY_NAME[name]
    return None


def describe_file(path: str, name: str) -> str:
    """返回文件作用说明（必有回退文案）。"""
    norm = path.replace("\\", "/")

    for fragment, desc in FILE_BY_PATH_CONTAINS:
        if fragment in norm:
            return desc

    if name in FILE_BY_NAME:
        return FILE_BY_NAME[name]

    for prefix, desc in FILE_NAME_PREFIX:
        if name.startswith(prefix) or prefix in name:
            return desc

    base, ext = os.path.splitext(name)
    if ext in FILE_BY_EXT:
        ext_desc = FILE_BY_EXT[ext]
        # 结合父目录给一点上下文
        parent = os.path.basename(os.path.dirname(path))
        if parent and parent in BY_NAME:
            return f"{ext_desc}（位于 {parent}：{BY_NAME[parent]}）"
        return ext_desc

    if base in BY_NAME:
        return FILE_BY_NAME[base]

    parent = os.path.basename(os.path.dirname(path))
    if parent in BY_NAME:
        return f"文件，所属目录：{BY_NAME[parent]}"

    return "数据或配置文件，具体用途可打开查看或询问智能体。"
