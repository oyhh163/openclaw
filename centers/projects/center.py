"""
项目中心
=========
管理正在进行的项目，项目可以跨平台、跨任务。

一个项目包含：
  - 基本信息（名称、描述、状态、优先级）
  - 关联的平台
  - 一组需要协作的子任务（sub_tasks）
    sub_task = {
      "id": "acquisition",          # 任务ID，用于关联任务中心
      "name": "意向用户采集",        # 显示名
      "script": "platforms/xiaohongshu/tasks/acquisition.py",  # 脚本路径
      "type": "auto",               # auto=自动执行 / manual=手动触发
      "depends_on": [],             # 前置依赖任务ID列表
      "enabled": true,
    }
  - 进度与数据指标
  - 阻塞项 / 备注

使用：
    from centers.projects.center import ProjectCenter
    pc = ProjectCenter()
    pc.add_project({...})
    pc.list_projects()
    pc.update_metrics("central-ac", {"🔥高意向": 290})
    pc.summary()
"""

import os, json
from datetime import datetime


_PROJECTS_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_FILE = os.path.join(_PROJECTS_DIR, "projects.json")


class ProjectCenter:

    def __init__(self):
        self._projects = {}
        self._load()

    def _load(self):
        if os.path.exists(_DATA_FILE):
            try:
                with open(_DATA_FILE, "r", encoding="utf-8") as f:
                    self._projects = json.load(f)
            except:
                self._projects = {}

    def _save(self):
        os.makedirs(os.path.dirname(_DATA_FILE), exist_ok=True)
        with open(_DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(self._projects, f, ensure_ascii=False, indent=2)

    def add_project(self, project):
        pid = project.get("id")
        if not pid:
            raise ValueError("项目必须有 id")
        project["created_at"] = datetime.now().isoformat()
        project.setdefault("updated_at", project["created_at"])
        project.setdefault("status", "planning")
        project.setdefault("priority", "medium")
        project.setdefault("platforms", [])
        project.setdefault("sub_tasks", [])   # 子任务列表
        project.setdefault("metrics", {})
        project.setdefault("blockers", "")
        project.setdefault("notes", "")
        self._projects[pid] = project
        self._save()
        return pid

    def update_project(self, pid, updates):
        if pid not in self._projects:
            raise KeyError(f"项目 {pid} 不存在")
        updates["updated_at"] = datetime.now().isoformat()
        self._projects[pid].update(updates)
        self._save()

    def remove_project(self, pid):
        self._projects.pop(pid, None)
        self._save()

    def get_project(self, pid):
        return self._projects.get(pid)

    def list_projects(self, status=None):
        projects = list(self._projects.values())
        if status:
            projects = [p for p in projects if p.get("status") == status]
        projects.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
        return projects

    def update_metrics(self, pid, metrics_dict):
        if pid not in self._projects:
            raise KeyError(f"项目 {pid} 不存在")
        self._projects[pid]["metrics"].update(metrics_dict)
        self._projects[pid]["updated_at"] = datetime.now().isoformat()
        self._save()

    def summary(self):
        lines = ["===== 项目中心 ====="]
        status_emoji = {"planning": "📋", "running": "▶️", "paused": "⏸️",
                        "completed": "✅", "archived": "📦"}
        for p in self.list_projects():
            emoji = status_emoji.get(p.get("status", ""), "❓")
            tasks = ", ".join(t.get("name", "?") for t in p.get("sub_tasks", []))
            metrics = " | ".join(f"{k}: {v}" for k, v in p.get("metrics", {}).items())
            lines.append(f"  {emoji} {p.get('name','?')}")
            if tasks: lines.append(f"    子任务: {tasks}")
            if metrics: lines.append(f"    指标: {metrics}")
        if not self._projects:
            lines.append("  （暂无项目）")
        return "\n".join(lines)

    def to_dict(self):
        return {
            "projects": list(self._projects.values()),
            "count": len(self._projects),
            "by_status": { s: len([p for p in self._projects.values() if p.get("status") == s])
                           for s in ["planning", "running", "paused", "completed", "archived"] },
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }


PROJECT_CENTER = ProjectCenter()
