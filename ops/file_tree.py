"""
生成 OpenClaw 目录树（供 8898 API 使用）
"""

from __future__ import annotations

import os
from typing import List, Optional

OPENCLAW_HOME = os.path.expanduser("~/.openclaw")
WORKSPACE = os.path.join(OPENCLAW_HOME, "workspace")

SKIP_DIRS = {
    "node_modules",
    "__pycache__",
    ".git",
    ".clawhub",
    "npm",
    ".cache",
    ".npm",
}

SKIP_EXT = {".pyc", ".pyo"}


def _should_skip(name: str, full: str, *, allow_hidden: bool) -> bool:
    if name in SKIP_DIRS:
        return True
    if not allow_hidden and name.startswith("."):
        return True
    return False


def _dir_size_hint(path: str) -> int:
    total = 0
    try:
        for e in os.scandir(path):
            if e.is_file(follow_symlinks=False):
                try:
                    total += e.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def build_tree(
    root: str,
    *,
    name: Optional[str] = None,
    max_depth: int = 6,
    max_entries: int = 800,
    allow_hidden: bool = False,
    counter: Optional[List[int]] = None,
) -> dict:
    """返回可 JSON 序列化的树节点。"""
    if counter is None:
        counter = [0]

    root = os.path.abspath(root)
    label = name or os.path.basename(root) or root

    if not os.path.exists(root):
        return {
            "name": label,
            "path": root,
            "type": "missing",
            "children": [],
        }

    is_dir = os.path.isdir(root)
    node: dict = {
        "name": label,
        "path": root,
        "type": "dir" if is_dir else "file",
    }

    if is_dir:
        try:
            from ops.folder_descriptions import describe_folder

            desc = describe_folder(root, label)
            if desc:
                node["desc"] = desc
        except ImportError:
            pass

    if os.path.isfile(root):
        try:
            node["size"] = os.path.getsize(root)
        except OSError:
            node["size"] = 0
        return node

    if max_depth <= 0 or counter[0] >= max_entries:
        node["children"] = []
        node["truncated"] = True
        return node

    children = []
    try:
        entries = sorted(os.scandir(root), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError as err:
        node["error"] = str(err)
        node["children"] = []
        return node

    for entry in entries:
        if counter[0] >= max_entries:
            node["truncated"] = True
            break
        if _should_skip(entry.name, entry.path, allow_hidden=allow_hidden):
            continue
        counter[0] += 1
        if entry.is_dir(follow_symlinks=False):
            children.append(
                build_tree(
                    entry.path,
                    name=entry.name,
                    max_depth=max_depth - 1,
                    max_entries=max_entries,
                    allow_hidden=allow_hidden,
                    counter=counter,
                )
            )
        elif entry.is_file(follow_symlinks=False):
            if os.path.splitext(entry.name)[1] in SKIP_EXT:
                continue
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0
            file_node = {
                "name": entry.name,
                "path": entry.path,
                "type": "file",
                "size": size,
            }
            try:
                from ops.folder_descriptions import describe_file

                file_node["desc"] = describe_file(entry.path, entry.name)
            except ImportError:
                pass
            children.append(file_node)

    node["children"] = children
    if os.path.isdir(root) and not node.get("truncated"):
        node["dirSizeHint"] = _dir_size_hint(root)
    return node


def default_roots() -> list[dict]:
    """运营中心「龙虾·文件结构」默认展示的根目录。"""
    from ops.paths import DASHBOARDS, HUBS, OPENCLAW_HOME, WORKSPACE, RULES, DATA, LOBSTER

    from ops.folder_descriptions import ROOT_DESCRIPTIONS

    roots = [
        ("openclaw", OPENCLAW_HOME, "OpenClaw 主目录 (~/.openclaw)"),
        ("workspace", WORKSPACE, "智能体工作区 (workspace)"),
        ("ops", os.path.join(WORKSPACE, "ops"), "运营目录 (ops)"),
        ("centers", os.path.join(WORKSPACE, "centers"), "看板服务 (centers)"),
        ("dashboards", DASHBOARDS, "行业看板 (dashboards/行业)"),
        ("hubs", HUBS, "集成页 (hubs)"),
        ("rules", RULES, "规则文档 (rules)"),
        ("data", DATA, "数据文件 (data)"),
        ("lobster", LOBSTER, "龙虾页面 (lobster)"),
        ("agents", os.path.join(OPENCLAW_HOME, "agents"), "智能体运行时 (agents)"),
        ("desktop", os.path.expanduser("~/Desktop"), "桌面脚本与补丁 (Desktop)"),
    ]
    out = []
    for rid, path, title in roots:
        out.append({
            "id": rid,
            "title": title,
            "path": path,
            "desc": ROOT_DESCRIPTIONS.get(rid, ""),
        })
    return out


def build_full_snapshot(*, max_depth: int = 5, max_entries: int = 1200) -> dict:
    trees = []
    for r in default_roots():
        root_node = build_tree(
            r["path"], name=r["title"], max_depth=max_depth, max_entries=max_entries
        )
        if r.get("desc") and root_node.get("type") == "dir":
            root_node["desc"] = r["desc"]
        trees.append(
            {
                "id": r["id"],
                "title": r["title"],
                "desc": r.get("desc", ""),
                "root": root_node,
            }
        )
    return {
        "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "limits": {"maxDepth": max_depth, "maxEntries": max_entries},
        "trees": trees,
    }
