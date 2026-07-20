"""
任务中心
=========
统一调度各平台的任务执行，不直接操作数据。
"""

import os
import importlib
import importlib.util
from datetime import datetime


_TASK_ROUTING = {
    "xiaohongshu": {
        "acquisition": {
            "module": "platforms.xiaohongshu.tasks.acquisition",
            "entry": "run_analysis",
            "type": "main",
            "weight": "heavy",
            "sub_tasks": ["fill_red_ids"],
        },
        "fill_red_ids": {
            "module": "platforms.xiaohongshu.tasks.fill_red_ids",
            "entry": "run_fill",
            "type": "sub",
            "weight": "mild",
        },
        "fill_author_ids": {
            "module": "xhs_ops.fill_author_ids",
            "entry": "run_fill",
            "type": "sub",
            "weight": "mild",
        },
        "comment": {
            "skill": "comment",
            "weight": "medium",
        },
        "reply": {
            "skill": "reply",
            "weight": "medium",
        },
        "reply_comment": {
            "skill": "reply_comment",
            "weight": "medium",
        },
        "reply_dm": {
            "skill": "reply_dm",
            "weight": "medium",
        },
        "search": {
            "skill": "search",
            "weight": "heavy",
        },
        "like": {"skill": "like", "weight": "mild"},
        "collect": {"skill": "collect", "weight": "mild"},
        "follow": {"skill": "follow", "weight": "mild"},
        "page_view": {"skill": "page_view", "weight": "mild"},
        "publish": {"skill": "publish", "weight": "medium"},
    },
    "douyin": {
        "search": {"skill": "search", "weight": "heavy"},
        "comment": {"skill": "comment", "weight": "medium"},
        "publish": {"skill": "publish", "weight": "medium"},
        "active_dm_scan": {"skill": "active_dm_scan", "weight": "heavy"},
        "active_dm_send": {"skill": "active_dm_send", "weight": "medium"},
    },
    "gongzhonghao": {
        "search": {"skill": "search", "weight": "heavy"},
        "publish": {"skill": "publish", "weight": "medium"},
    },
    "pengyouquan": {
        "search": {"skill": "search", "weight": "heavy"},
        "publish": {"skill": "publish", "weight": "medium"},
    },
}


class TaskCenter:
    def __init__(self, account_center=None):
        self.ac = account_center
        self._results = []

    def run(self, platform, task_name, **kwargs):
        routing = _TASK_ROUTING.get(platform, {}).get(task_name)
        if not routing:
            return False, f"未知任务: {platform}/{task_name}"

        # 搜索任务强制使用本地浏览器，禁止服务端执行
        if task_name == "search":
            config = kwargs.get("config") or {}
            runtime = config.get("runtime", "server")
            if runtime != "local":
                return False, (
                    f"❌ 搜索任务「{platform}/search」仅支持本地浏览器执行。"
                    f"请将 config.runtime 设为 'local'，或通过 local_runner 在本地 Mac 上运行。"
                )

        task_label = f"{platform}/{task_name}"
        print(f"\n📋 [{task_label}] 开始执行")

        if self.ac and self.ac.is_cooldown(platform, kwargs.get("account_id")):
            health = self.ac.health_summary(platform, kwargs.get("account_id"))
            msg = f"⛔ {health} —— 跳过任务"
            print(f"  {msg}")
            return False, msg

        if routing.get("skill"):
            from skills.account_ops.dispatch import run_account_task

            ctx = {
                "platform": platform,
                "task_type": task_name,
                "account_id": kwargs.get("account_id"),
                "account_nickname": kwargs.get("account_nickname"),
                "task_id": kwargs.get("task_id"),
                "config": kwargs.get("config", {}),
                "stop_event": kwargs.get("stop_event"),
            }
            result = run_account_task(ctx)
            ok = bool(result.get("success"))
            self._results.append(
                {
                    "task": task_label,
                    "status": "success" if ok else "error",
                    "time": datetime.now().isoformat(),
                    "error": result.get("error"),
                }
            )
            return ok, result

        mod_name = routing["module"]
        entry_name = routing["entry"]
        weight = routing.get("weight", "mild")

        try:
            mod = importlib.import_module(mod_name)
            entry_func = getattr(mod, entry_name, None)
            if not entry_func:
                return False, f"❌ 模块 {mod_name} 中找不到入口函数 {entry_name}"
        except Exception as e:
            return False, f"❌ 导入模块失败: {mod_name} → {e}"

        try:
            print(f"  ⚡ 调用 {mod_name}.{entry_name}({kwargs})")
            result = entry_func(**kwargs)
            if self.ac:
                op_type_map = {"heavy": "search", "medium": "comment", "mild": "page_view"}
                self.ac.record_operation(
                    platform,
                    op_type_map.get(weight, "other"),
                    account_id=kwargs.get("account_id"),
                )
            self._results.append(
                {"task": task_label, "status": "success", "time": datetime.now().isoformat()}
            )
            print(f"  ✅ [{task_label}] 完成")
            for sub in routing.get("sub_tasks", []):
                try:
                    self.run(platform, sub, **{**kwargs, "no_stdout_title": True})
                except Exception as e:
                    print(f"    ⚠️ 子任务 {sub} 失败: {e}")
            return True, result
        except Exception as e:
            if self.ac:
                self.ac.trigger_cooldown(platform, "other", kwargs.get("account_id"), str(e))
            self._results.append(
                {
                    "task": task_label,
                    "status": "error",
                    "error": str(e),
                    "time": datetime.now().isoformat(),
                }
            )
            print(f"  ❌ [{task_label}] 出错: {e}")
            return False, str(e)

    def summary(self):
        if not self._results:
            return "（无任务记录）"
        lines = ["===== 任务中心 · 本次运行 ====="]
        for r in self._results:
            status_emoji = "✅" if r["status"] == "success" else "❌"
            lines.append(f"  {status_emoji} {r['task']} | {r['time'][:19]}")
            if r.get("error"):
                lines.append(f"     └─ {r['error']}")
        return "\n".join(lines)
