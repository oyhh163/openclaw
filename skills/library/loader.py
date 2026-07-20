"""
Skill 库加载器
==============
本地意向采集（runtime=local）任务在创建、打包、启动、执行前必须通过本模块读取标准 Skill 流程。

标准文档：
  - skills/library/shared/local-acquisition/SKILL.md
  - skills/library/{platform}/acquisition/SKILL.md
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any

LOCAL_COLLECTION_TASK_TYPES = frozenset({"acquisition", "search"})
SHARED_LOCAL_SKILL_ID = "local-acquisition"
DEFAULT_PLATFORM_SKILL_ID = "acquisition"


def workspace_root() -> str:
    env = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    if env:
        return os.path.expanduser(env)
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", ".."))


def _registry_path() -> str:
    return os.path.join(workspace_root(), "skills", "library", "registry.yaml")


def _read_skill_file(rel_path: str) -> str:
    path = rel_path
    if not os.path.isabs(path):
        path = os.path.join(workspace_root(), rel_path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Skill 文件不存在: {rel_path}")
    with open(path, encoding="utf-8") as f:
        return f.read()


def _parse_frontmatter(content: str) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if not content.startswith("---"):
        return meta
    end = content.find("\n---", 3)
    if end < 0:
        return meta
    block = content[3:end].strip()
    for line in block.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        meta[key.strip()] = val.strip().strip('"').strip("'")
    return meta


def _skill_info(entry: dict[str, Any]) -> dict[str, Any]:
    rel = str(entry.get("path") or "").strip()
    content = _read_skill_file(rel)
    meta = _parse_frontmatter(content)
    nested = meta.get("metadata") or {}
    if isinstance(nested, str):
        nested = {}
    return {
        "id": entry.get("id") or "",
        "name": entry.get("name") or entry.get("id") or "",
        "path": rel,
        "status": entry.get("status") or "",
        "task_type": entry.get("task_type") or "",
        "content": content,
        "min_openclaw_version": nested.get("min_openclaw_version") or meta.get("min_openclaw_version") or "",
    }


_FALLBACK_REGISTRY: dict[str, Any] = {
    "shared": [
        {
            "id": "local-acquisition",
            "name": "本地平台意向采集（标准）",
            "path": "skills/library/shared/local-acquisition/SKILL.md",
            "status": "verified",
        },
    ],
    "platforms": {
        "xiaohongshu": {
            "skills": [
                {
                    "id": "acquisition",
                    "name": "本地意向采集",
                    "path": "skills/library/xiaohongshu/acquisition/SKILL.md",
                    "task_type": "acquisition",
                    "status": "verified",
                },
                {
                    "id": "search",
                    "name": "搜索/采集",
                    "path": "skills/library/xiaohongshu/search/SKILL.md",
                    "task_type": "search",
                },
            ],
        },
    },
}


@lru_cache(maxsize=1)
def load_registry() -> dict[str, Any]:
    path = _registry_path()
    if os.path.isfile(path):
        try:
            import yaml

            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            if data:
                return data
        except ImportError:
            pass
        except Exception:
            pass
    return _FALLBACK_REGISTRY


def is_local_collection_task(task_type: str, config: dict | None = None) -> bool:
    cfg = config or {}
    if str(cfg.get("runtime") or "").strip().lower() != "local":
        return False
    return str(task_type or "").strip().lower() in LOCAL_COLLECTION_TASK_TYPES


def resolve_shared_local_skill() -> dict[str, Any]:
    registry = load_registry()
    for entry in registry.get("shared") or []:
        if entry.get("id") == SHARED_LOCAL_SKILL_ID:
            return _skill_info(entry)
    raise FileNotFoundError(
        f"未在 registry.yaml 找到 shared skill: {SHARED_LOCAL_SKILL_ID}"
    )


def resolve_platform_skill(
    platform: str,
    *,
    skill_id: str = "",
    task_type: str = "",
) -> dict[str, Any]:
    registry = load_registry()
    plat = (registry.get("platforms") or {}).get(platform) or {}
    skills = plat.get("skills") or []
    sid = (skill_id or "").strip()
    ttype = (task_type or "").strip().lower()

    for entry in skills:
        match = False
        if sid and entry.get("id") == sid:
            match = True
        elif ttype and (
            entry.get("task_type") == ttype
            or ttype in (entry.get("task_types") or [])
        ):
            match = True
        elif not sid and not ttype and entry.get("id") == DEFAULT_PLATFORM_SKILL_ID:
            match = True
        if match:
            return _skill_info(entry)

    if ttype == "search":
        for entry in skills:
            if entry.get("id") == "search":
                return _skill_info(entry)

    raise FileNotFoundError(
        f"未找到平台 Skill: platform={platform} skill_id={sid or '-'} task_type={ttype or '-'}"
    )


def resolve_local_acquisition_bundle(
    platform: str,
    *,
    skill_id: str = "",
    task_type: str = "acquisition",
) -> dict[str, Any]:
    shared = resolve_shared_local_skill()
    plat = resolve_platform_skill(platform, skill_id=skill_id or DEFAULT_PLATFORM_SKILL_ID, task_type=task_type)
    return {
        "shared": shared,
        "platform": plat,
        "paths": [shared["path"], plat["path"]],
    }


def workflow_checklist_lines() -> list[str]:
    return [
        "Skill 标准流程: 网页启动意向 → 词库快照 → OpenClaw 连接 → Chrome 登录 → task-package 词库 → 采集 → sync-lead 实时同步",
        "必读(共享): skills/library/shared/local-acquisition/SKILL.md",
        "必读(小红书执行): skills/library/xiaohongshu/acquisition/SKILL.md",
        "透传: skills/library/shared/local-control-handoff/SKILL.md",
    ]


def prepare_local_acquisition(
    platform: str,
    task_type: str,
    config: dict | None = None,
) -> dict[str, Any]:
    """
    本地采集任务启动前强制读取 Skill。成功时返回 enriched config 与 skill 包。
    """
    cfg = dict(config or {})
    if not is_local_collection_task(task_type, cfg):
        return {"ok": True, "config": cfg, "skills": None, "log_lines": []}

    try:
        bundle = resolve_local_acquisition_bundle(
            platform,
            skill_id=str(cfg.get("skill_id") or DEFAULT_PLATFORM_SKILL_ID),
            task_type=task_type,
        )
    except Exception as e:
        return {
            "ok": False,
            "error": f"无法加载本地采集 Skill 流程: {e}",
            "config": cfg,
            "skills": None,
            "log_lines": [],
        }

    cfg.setdefault("runtime", "local")
    cfg.setdefault("skill_id", bundle["platform"]["id"] or DEFAULT_PLATFORM_SKILL_ID)
    cfg["_skill_shared_path"] = bundle["shared"]["path"]
    cfg["_skill_platform_path"] = bundle["platform"]["path"]
    cfg["_skill_paths"] = list(bundle["paths"])
    cfg["_skill_bundle"] = {
        "shared_id": bundle["shared"]["id"],
        "platform_id": bundle["platform"]["id"],
        "paths": bundle["paths"],
    }

    min_ver = bundle["shared"].get("min_openclaw_version") or ""
    log_lines = [
        f"已加载 Skill 标准: {bundle['shared']['path']}",
        f"已加载平台 Skill: {bundle['platform']['path']}",
    ]
    if min_ver:
        log_lines.append(f"要求 OpenClaw >= {min_ver}")

    return {
        "ok": True,
        "config": cfg,
        "skills": bundle,
        "log_lines": log_lines,
    }


def attach_skill_defaults(platform: str, task_type: str, config: dict | None = None) -> dict:
    """创建任务时写入 skill_id / runtime 默认值。"""
    cfg = dict(config or {})
    if task_type in LOCAL_COLLECTION_TASK_TYPES:
        cfg.setdefault("runtime", "local")
        cfg.setdefault("skill_id", DEFAULT_PLATFORM_SKILL_ID)
        try:
            bundle = resolve_local_acquisition_bundle(platform, task_type=task_type, skill_id=cfg.get("skill_id", ""))
            cfg["_skill_paths"] = bundle["paths"]
        except Exception:
            pass
    return cfg
