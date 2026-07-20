"""从项目中心加载任务关联的业务上下文。"""

from __future__ import annotations

import json
import os
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
PROJECTS_FILE = os.path.join(WORKSPACE, "centers", "projects", "projects.json")


def _load_projects() -> dict:
    if not os.path.isfile(PROJECTS_FILE):
        return {}
    try:
        with open(PROJECTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_business(ctx: dict) -> dict[str, Any]:
    config = ctx.get("config") or {}
    pid = config.get("project_id") or ""
    projects = _load_projects()
    project = projects.get(pid) if pid else None

    sub_id = config.get("sub_task_id") or ""
    sub_task = None
    if project and sub_id:
        for st in project.get("sub_tasks") or []:
            if st.get("id") == sub_id:
                sub_task = st
                break

    script = config.get("script") or (sub_task or {}).get("script") or ""
    if script.startswith("（"):
        script = ""

    return {
        "project_id": pid,
        "project_name": config.get("project_name") or (project or {}).get("name", ""),
        "project_description": (project or {}).get("description", ""),
        "project_status": (project or {}).get("status", ""),
        "project_metrics": (project or {}).get("metrics", {}),
        "project_notes": (project or {}).get("notes", ""),
        "sub_task_id": sub_id,
        "sub_task_name": config.get("sub_task_name") or (sub_task or {}).get("name", ""),
        "script": script,
        "execution_count": config.get("execution_count"),
        "task_id": config.get("task_id") or ctx.get("task_id"),
    }
