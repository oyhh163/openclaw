"""
账号中心
=========
以平台为根，管理多账号池 + 风控规则 + 冷却状态 + 任务调度。

每个平台下有多个账号，每个账号有独立：
  - 账号信息（昵称、ID、状态）
  - 冷却状态
  - 任务列表（每个任务可单独启用/关闭、设置定时频次）
  - 每日操作统计

使用：
    from centers.accounts.center import AccountCenter
    ac = AccountCenter()

    # 列出平台的账号
    ac.list_accounts("xiaohongshu")

    # 添加账号
    ac.add_account("xiaohongshu", {
        "nickname": "号1",
        "account_id": "...",
        "desc": "主号"
    })

    # 账号的任务管理
    ac.list_tasks("xiaohongshu", "acc_xxx")
    ac.add_task("xiaohongshu", "acc_xxx", {
        "type": "comment",
        "enabled": True,
        "schedule": {"every": 3600}
    })
    ac.toggle_task("xiaohongshu", "acc_xxx", "task_xxx", False)  # 关闭
    ac.update_task_frequency("xiaohongshu", "acc_xxx", "task_xxx", {"every": 7200})

    # 风控检查
    ac.is_cooldown("xiaohongshu", "acc_xxx")
    ac.trigger_cooldown("xiaohongshu", "300013", "acc_xxx")

    # 状态汇总
    ac.status()
"""

from __future__ import annotations

import os, json, time, importlib
from datetime import datetime, timedelta
from copy import deepcopy

from centers.accounts.cron_schedule import compute_task_next_run, validate_cron
from centers.accounts.task_state import (
    TASK_RUN_STATE_LABELS,
    TASK_RUN_STATES,
    ensure_task_hook_id,
    get_run_mode,
    get_task_hook_id,
    is_cron_task,
    is_hook_task,
    is_manual_task,
    is_passive_poll_task,
    normalize_task_run_state,
)

# 状态持久化文件
_ACCOUNTS_DIR = os.path.dirname(os.path.abspath(__file__))
_STATUS_FILE = os.path.join(_ACCOUNTS_DIR, "account_states.json")


def _generate_id(prefix="acc"):
    """生成简短唯一ID"""
    from hashlib import md5
    t = str(time.time_ns())
    h = md5(t.encode()).hexdigest()[:8]
    return f"{prefix}_{h}"


class AccountCenter:
    """
    账号中心 — 管理多账号、风控、冷却、任务调度

    数据结构：
    {
      "xiaohongshu": {                        # 平台名
        "accounts": {                          # 多账号字典
          "acc_xxx": {                         # 账号 ID
            "nickname": "号1",
            "account_id": "",                  # 平台上的账号 ID
            "desc": "",
            "status": "active" | "disabled" | "banned",
            "health": "healthy",
            "cooldown_until": null | "永久" | ISO,
            "cooldown_reason": "",
            "last_operation": ISO,
            "daily_stats": {},                 # "2026-05-22": {searches,comments,...}
            "operations_log": [],              # 操作历史
            "account_info": {},                # 平台绑定的公开信息
            "tasks": {                         # 该账号下的任务
              "task_xxx": {
                "type": "comment" | "reply" |
                        "search" | "collect" |
                        "page_view" | "like" | "follow",
                "enabled": true | false,
                "schedule": {                  # 定时配置
                  "every": 3600,               # 间隔秒（cron 模式时忽略）
                  "cron": null | "0 */2 * * *",
                  "tz": "Asia/Shanghai"
                },
                "last_run": null | ISO,
                "next_run": null | ISO,
                "run_count": 0,
                "error_count": 0,
                "config": {}                   # 任务额外参数
              }
            }
          }
        },
        "daily_stats": {},                     # 平台级汇总（兼容旧数据）
        "account_info": {}                     # 旧格式兼容
      }
    }
    """

    def __init__(self):
        self._rules = {}       # platform → 风控规则字典
        self._states = {}      # platform → 完整状态（含多账号）
        self._load_states()

    # ═══════════════════════════════════════
    # 加载规则
    # ═══════════════════════════════════════

    def load_platform(self, platform_name):
        """加载一个平台的风控规则"""
        if platform_name in self._rules:
            return

        try:
            mod = importlib.import_module(
                f"centers.accounts.platforms.{platform_name}"
            )
            self._rules[platform_name] = {
                "browser": getattr(mod, "BROWSER", {}),
                "comment": getattr(mod, "COMMENT", {}),
                "interaction": getattr(mod, "INTERACTION", {}),
                "cooldown_map": getattr(mod, "COOLDOWN_MAP", {}),
                "api_quota": getattr(mod, "API_QUOTA", {}),
                "time_windows": getattr(mod, "TIME_WINDOWS", {}),
                "version": getattr(mod, "VERSION", "0"),
            }
            try:
                from centers.config import CONFIG_HUB
                cfg = CONFIG_HUB.register(platform_name)
                cfg_cooldown = cfg.get("cooldown_map", {})
                if cfg_cooldown:
                    self._rules[platform_name]["cooldown_map"] = cfg_cooldown
                    rc = cfg.get("risk_control", {})
                    if rc:
                        self._rules[platform_name]["browser"] = rc.get("browser", self._rules[platform_name]["browser"])
                        self._rules[platform_name]["comment"] = rc.get("comment", self._rules[platform_name]["comment"])
                        self._rules[platform_name]["interaction"] = rc.get("interaction", self._rules[platform_name]["interaction"])
                        self._rules[platform_name]["api_quota"] = rc.get("api", self._rules[platform_name]["api_quota"])
                        self._rules[platform_name]["time_windows"] = rc.get("time_windows", self._rules[platform_name]["time_windows"])
            except Exception:
                pass
        except ModuleNotFoundError:
            raise ValueError(f"平台 {platform_name} 规则未找到")

    def rules(self, platform):
        """获取平台规则"""
        self.load_platform(platform)
        return self._rules.get(platform, {})

    def get(self, platform, key_path, default=None):
        """从风控规则中读配置"""
        self.load_platform(platform)
        keys = key_path.split(".")
        val = self._rules.get(platform, {})
        for k in keys:
            if isinstance(val, dict) and k in val:
                val = val[k]
            else:
                return default
        return val

    # ═══════════════════════════════════════
    # 持久化
    # ═══════════════════════════════════════

    def reload_from_disk(self):
        """从磁盘重新加载账号状态（与 Runner / API 同步）。"""
        self._load_states()

    def _load_states(self):
        if os.path.exists(_STATUS_FILE):
            try:
                with open(_STATUS_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self._states = self._migrate_legacy(raw)
            except Exception:
                self._states = {}
        # 确保每个平台有初始空结构
        for p in self._list_platforms():
            self._states.setdefault(p, {"accounts": {}})
        self._normalize_all_task_run_states()

    def _normalize_all_task_run_states(self) -> None:
        changed = False
        for plat in self._states.values():
            for acc in plat.get("accounts", {}).values():
                for task in acc.get("tasks", {}).values():
                    before = task.get("run_state"), task.get("enabled")
                    normalize_task_run_state(task)
                    after = task.get("run_state"), task.get("enabled")
                    if before != after:
                        changed = True
        if changed:
            self._save_states()

    def _save_states(self):
        os.makedirs(os.path.dirname(_STATUS_FILE), exist_ok=True)
        with open(_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(self._states, f, ensure_ascii=False, indent=2)

    def _migrate_legacy(self, raw):
        """将旧版单账号格式迁移到新版多账号格式"""
        migrated = {}
        for p, v in raw.items():
            # 如果已有 accounts 字段，是新格式
            if isinstance(v, dict) and "accounts" in v:
                migrated[p] = v
                continue
            # 旧格式：直接把平台级别的状态转成一个默认账号
            if isinstance(v, dict):
                acc_id = "acc_default"
                # 提取已有的任务（如果有）
                tasks = v.pop("tasks", {})
                accounts = {
                    acc_id: {
                        "nickname": f"{p} 默认号",
                        "account_id": v.get("account_info", {}).get("user_id", ""),
                        "desc": "自动迁移的默认账号",
                        "status": "active" if v.get("health") != "banned" else "banned",
                        "health": v.get("health", "unknown"),
                        "cooldown_until": v.get("cooldown_until"),
                        "cooldown_reason": v.get("cooldown_reason", ""),
                        "last_operation": v.get("last_operation"),
                        "daily_stats": v.get("daily_stats", {}),
                        "operations_log": v.get("operations_log", []),
                        "account_info": v.get("account_info", {}),
                        "tasks": tasks,
                    }
                }
                migrated[p] = {"accounts": accounts}
        return migrated

    def _list_platforms(self):
        """扫描可用平台"""
        pdir = os.path.join(_ACCOUNTS_DIR, "platforms")
        platforms = []
        if os.path.isdir(pdir):
            for f in os.listdir(pdir):
                if f.endswith(".py") and not f.startswith("_"):
                    platforms.append(f[:-3])
        return platforms

    # ═══════════════════════════════════════
    # 账号管理
    # ═══════════════════════════════════════

    def ensure_platform(self, platform):
        """确保平台存在初始状态"""
        self.load_platform(platform)
        if platform not in self._states:
            self._states[platform] = {"accounts": {}}
        if "accounts" not in self._states[platform]:
            self._states[platform]["accounts"] = {}

    def list_accounts(self, platform):
        """列出平台下所有账号"""
        self.ensure_platform(platform)
        return dict(self._states[platform].get("accounts", {}))

    @staticmethod
    def account_owner(acc: dict | None) -> str:
        return ((acc or {}).get("owner") or (acc or {}).get("owner_id") or "").strip()

    def resolve_account_for_owner(self, platform: str, owner_id: str) -> str:
        """按用户选择平台账号；若无则自动创建专属账号。"""
        self.ensure_platform(platform)
        owner_id = (owner_id or "admin").strip() or "admin"
        accounts = self._states[platform].get("accounts", {})
        for acc_id, acc in accounts.items():
            if acc.get("status") != "active":
                continue
            if self.account_owner(acc) == owner_id:
                return acc_id
        label = owner_id if owner_id != "admin" else "管理员"
        return self.add_account(
            platform,
            {
                "nickname": f"{label} · 小红书",
                "desc": f"自动创建 · 归属 {owner_id}",
                "owner": owner_id,
            },
        )

    def get_account(self, platform, account_id):
        """获取单个账号"""
        self.ensure_platform(platform)
        return self._states[platform].get("accounts", {}).get(account_id)

    def add_account(self, platform, info):
        """添加账号
        
        info: {
            "nickname": str,
            "account_id": str (平台用户ID),
            "desc": str,
            "account_info": dict (可选),
        }
        返回: account_id
        """
        self.ensure_platform(platform)
        acc_id = _generate_id("acc")
        now = datetime.now().isoformat()
        account = {
            "nickname": info.get("nickname", f"新号_{acc_id[-6:]}"),
            "account_id": info.get("account_id", ""),
            "desc": info.get("desc", ""),
            "status": "active",
            "health": "healthy",
            "cooldown_until": None,
            "cooldown_reason": "",
            "last_operation": None,
            "daily_stats": {},
            "operations_log": [],
            "account_info": info.get("account_info", {}),
            "created_at": now,
            "tasks": {},
        }
        owner = (info.get("owner") or info.get("owner_id") or "").strip()
        if owner:
            account["owner"] = owner
        self._states[platform]["accounts"][acc_id] = account
        self._save_states()
        return acc_id

    def update_account(self, platform, account_id, updates):
        """更新账号信息"""
        self.ensure_platform(platform)
        acc = self._states[platform]["accounts"].get(account_id)
        if not acc:
            raise ValueError(f"账号 {account_id} 不存在")
        for k in ("nickname", "account_id", "desc", "account_info", "status"):
            if k in updates:
                acc[k] = updates[k]
        self._states[platform]["accounts"][account_id]["last_operation"] = datetime.now().isoformat()
        self._save_states()

    def remove_account(self, platform, account_id):
        """删除账号"""
        self.ensure_platform(platform)
        if account_id in self._states[platform].get("accounts", {}):
            del self._states[platform]["accounts"][account_id]
            self._save_states()

    def toggle_account(self, platform, account_id, enabled):
        """启用或停用账号"""
        self.ensure_platform(platform)
        acc = self._states[platform]["accounts"].get(account_id)
        if acc:
            old = acc.get("status")
            acc["status"] = "active" if enabled else "disabled"
            now = datetime.now().isoformat()
            if old != acc["status"]:
                log = acc.setdefault("operations_log", [])
                log.append({
                    "time": now,
                    "type": "account_status",
                    "extra": {"from": old, "to": acc["status"]}
                })
                if len(log) > 200:
                    acc["operations_log"] = log[-200:]
            self._save_states()

    # ═══════════════════════════════════════
    # 账号冷却管理
    # ═══════════════════════════════════════

    def is_cooldown(self, platform, account_id=None):
        """检查账号是否在冷却中"""
        acc = self._resolve_account(platform, account_id)
        if not acc:
            return False
        until = acc.get("cooldown_until")
        if not until:
            return False
        if until == "永久":
            return True
        try:
            dt = datetime.fromisoformat(until)
            return datetime.now() < dt
        except:
            return True

    def trigger_cooldown(self, platform, code, account_id=None, reason_extra=""):
        """
        触发冷却
        
        返回: (cooldown_hours, cooldown_type, account_id)
        """
        self.load_platform(platform)
        acc = self._resolve_account(platform, account_id)
        if not acc:
            return 0, "unknown", account_id

        cmap = self._rules.get(platform, {}).get("cooldown_map", {})
        rule = cmap.get(code) or cmap.get("_default", {})
        cooldown_hours = rule.get("cooldown_hours", 1)
        cooldown_type = rule.get("type", "mild")
        desc = rule.get("desc", "未知")

        if cooldown_type == "ban":
            cooldown_hours = -1

        now = datetime.now()
        if cooldown_hours < 0:
            acc["health"] = "banned"
            acc["cooldown_until"] = "永久"
        elif cooldown_hours > 0:
            until = now + timedelta(hours=cooldown_hours)
            acc["cooldown_until"] = until.isoformat()
            acc["health"] = "blocked" if cooldown_hours >= 12 else "cooling"
        else:
            acc["health"] = "healthy"
            acc["cooldown_until"] = None

        acc["cooldown_reason"] = f"{desc} | {code or ''} | {reason_extra}".strip(" |")
        acc["last_operation"] = now.isoformat()

        # 记操作日志
        log = acc.setdefault("operations_log", [])
        log.append({
            "time": now.isoformat(),
            "type": "risk_trigger",
            "extra": {"code": code, "reason": desc}
        })
        if len(log) > 500:
            acc["operations_log"] = log[-500:]

        self._save_states()
        return cooldown_hours, cooldown_type, account_id

    def clear_cooldown(self, platform, account_id=None):
        """手动解除冷却"""
        acc = self._resolve_account(platform, account_id)
        if acc:
            acc["health"] = "healthy"
            acc["cooldown_until"] = None
            acc["cooldown_reason"] = None
            log = acc.setdefault("operations_log", [])
            log.append({
                "time": datetime.now().isoformat(),
                "type": "cooldown_cleared",
            })
            self._save_states()

    def health_summary(self, platform, account_id=None):
        """返回健康摘要文字"""
        acc = self._resolve_account(platform, account_id)
        if not acc:
            return "⚪ 无账号"
        health = acc.get("health", "unknown")
        emoji = {"healthy": "🟢", "cooling": "🟡", "blocked": "🔴", "banned": "⛔", "unknown": "⚪"}
        reason = acc.get("cooldown_reason", "")
        until = acc.get("cooldown_until", "")
        parts = [f"{emoji.get(health, '⚪')} {platform}: {health}"]
        if reason:
            parts.append(f"原因: {reason}")
        return " | ".join(parts)

    def _resolve_account(self, platform, account_id=None):
        """内部：解析出账号对象，默认取第一个活跃号"""
        self.ensure_platform(platform)
        accounts = self._states[platform].get("accounts", {})
        if account_id:
            return accounts.get(account_id)
        # 取第一个活跃账号
        for aid, a in accounts.items():
            if a.get("status") == "active":
                return a
        # 实在没有，取第一个
        for a in accounts.values():
            return a
        return None

    def _resolve_account_id(self, platform, account_id=None):
        """内部：解析出实际 account_id str"""
        self.ensure_platform(platform)
        accounts = self._states[platform].get("accounts", {})
        if account_id and account_id in accounts:
            return account_id
        for aid, a in accounts.items():
            if a.get("status") == "active":
                return aid
        for aid in accounts:
            return aid
        return None

    # ═══════════════════════════════════════
    # 任务管理（每个账号独立）
    # ═══════════════════════════════════════

    TASK_TYPES = [
        "comment",   # 评论
        "reply",     # 拉取通知
        "reply_comment",  # 被动回复评论
        "reply_dm",  # 被动回复私信
        "search",    # 搜索
        "like",      # 点赞
        "collect",   # 收藏
        "follow",    # 关注
        "page_view", # 浏览
        "publish",   # 发表/内容生成
    ]

    TASK_TYPE_LABELS = {
        "comment": "💬 评论",
        "reply": "↩️ 拉取通知",
        "reply_comment": "💬 回复评论",
        "reply_dm": "✉️ 回复私信",
        "search": "🔍 搜索",
        "like": "👍 点赞",
        "collect": "⭐ 收藏",
        "follow": "👤 关注",
        "page_view": "👁️ 浏览",
        "publish": "📝 发表",
    }

    def list_tasks(self, platform, account_id=None):
        """列出账号下的所有任务"""
        acc = self._resolve_account_id(platform, account_id)
        if not acc:
            return {}
        return dict(self._states[platform]["accounts"][acc].get("tasks", {}))

    def add_task(self, platform, account_id, task_def):
        """
        添加任务
        
        task_def: {
            "type": "comment"|"reply"|"search"|...,
            "enabled": True|False,
            "schedule": {
                "every": 3600,        # 间隔秒数
                "cron": None,         # cron 表达式（优先于 every）
                "tz": "Asia/Shanghai",
            },
            "config": {}              # 任务特定参数（可选）
        },
        返回 task_id
        """
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            raise ValueError("没有可用的账号")
        task_type = task_def.get("type", "comment")
        from centers.accounts.task_state import is_task_type_allowed

        if not is_task_type_allowed(platform, task_type):
            raise ValueError(f"平台 {platform} 不支持任务类型: {task_type}")
        task_id = _generate_id("task")
        now = datetime.now()

        schedule = dict(task_def.get("schedule") or {"every": 3600})
        run_mode = get_run_mode(task_def)
        if is_cron_task({"run_mode": run_mode}):
            cron_expr = (schedule.get("cron") or "").strip()
            ok, err = validate_cron(cron_expr)
            if not ok:
                raise ValueError(err or "无效的 cron 表达式")
            schedule.setdefault("tz", "Asia/Shanghai")
        config = dict(task_def.get("config") or {})
        task = {
            "type": task_type,
            "run_mode": run_mode,
            "enabled": task_def.get("enabled", False),
            "run_state": task_def.get("run_state", "idle"),
            "schedule": schedule,
            "last_run": None,
            "next_run": None,
            "run_count": 0,
            "error_count": 0,
            "created_at": now.isoformat(),
            "config": config,
        }
        if is_hook_task(task):
            ensure_task_hook_id(task)
            task["enabled"] = False
            task["run_state"] = "idle"
            task["next_run"] = None
        elif is_cron_task(task):
            task["enabled"] = bool(task_def.get("enabled", True))
            task["run_state"] = task_def.get("run_state", "scheduled" if task["enabled"] else "idle")
            task["next_run"] = compute_task_next_run(task, base=now)
        normalize_task_run_state(task)
        if task.get("run_state") == "running" and is_manual_task(task):
            task["next_run"] = now.isoformat()
        self._states[platform]["accounts"][aid]["tasks"][task_id] = task
        self._save_states()
        return task_id

    def remove_task(self, platform, account_id, task_id) -> bool:
        """删除任务。优先改内存中的单例状态，避免 reload 覆盖并发写入导致删不掉。"""
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return False
        tasks = self._states[platform]["accounts"][aid].get("tasks", {})
        if task_id not in tasks:
            return True
        del tasks[task_id]
        self._save_states()
        return True

    def toggle_task(self, platform, account_id, task_id, enabled):
        """启用/关闭任务（非被动回复任务）。被动回复请用 set_task_run_state。"""
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return
        tasks = self._states[platform]["accounts"][aid].get("tasks", {})
        task = tasks.get(task_id)
        if not task:
            return
        if is_passive_poll_task(task.get("type", "")):
            self.set_task_run_state(
                platform,
                account_id,
                task_id,
                "running" if enabled else "paused",
            )
            return
        if is_hook_task(task):
            return
        task["enabled"] = enabled
        task["run_state"] = "running" if enabled else "idle"
        now = datetime.now()
        if enabled:
            if is_cron_task(task):
                task["run_state"] = "scheduled"
                task["next_run"] = compute_task_next_run(task, base=now) or now.isoformat()
            else:
                task["next_run"] = now.isoformat()
        else:
            task["next_run"] = None
        self._save_states()

    def set_task_run_state(self, platform, account_id, task_id, run_state: str):
        """
        设置任务运行状态。

        run_state: idle | running | paused | scheduled
        scheduled 预留定时任务；到期后由调度器切到 running。
        """
        if run_state not in TASK_RUN_STATES:
            raise ValueError(f"无效 run_state: {run_state}")

        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return None
        task = self._states[platform]["accounts"][aid].get("tasks", {}).get(task_id)
        if not task:
            return None

        now = datetime.now()
        task["run_state"] = run_state
        normalize_task_run_state(task)

        if run_state == "running":
            task["next_run"] = now.isoformat()
        elif run_state == "scheduled":
            task["next_run"] = compute_task_next_run(task, base=now) or task.get("next_run")
            if not task.get("next_run"):
                schedule = task.get("schedule") or {}
                every = int(schedule.get("every") or 3600)
                task["next_run"] = (now + timedelta(seconds=every)).isoformat()
        else:
            task["next_run"] = None

        self._save_states()
        return task

    def update_task_frequency(self, platform, account_id, task_id, schedule):
        """
        更新任务频次
        
        schedule: {
            "every": 3600,        # 间隔秒
            "cron": "0 */2 * * *",  # cron 表达式
            "tz": "Asia/Shanghai",
        }
        """
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return
        task = self._states[platform]["accounts"][aid].get("tasks", {}).get(task_id)
        if task:
            if is_cron_task(task):
                cron_expr = (schedule.get("cron") or "").strip()
                ok, err = validate_cron(cron_expr)
                if not ok:
                    raise ValueError(err or "无效的 cron 表达式")
            task["schedule"] = schedule
            if task.get("enabled") or task.get("run_state") in ("running", "scheduled"):
                task["next_run"] = compute_task_next_run(task) or datetime.now().isoformat()
            self._save_states()

    def update_task_config(self, platform, account_id, task_id, config):
        """更新任务的自定义配置"""
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return
        task = self._states[platform]["accounts"][aid].get("tasks", {}).get(task_id)
        if task:
            task["config"].update(config)
            self._save_states()

    def mark_task_run(self, platform, account_id, task_id, success=True):
        """标记任务执行结果，更新下次运行时间"""
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return
        task = self._states[platform]["accounts"][aid].get("tasks", {}).get(task_id)
        if not task:
            return

        task["last_run"] = datetime.now().isoformat()

        if success:
            task["run_count"] = task.get("run_count", 0) + 1
        else:
            task["error_count"] = task.get("error_count", 0) + 1

        task["next_run"] = compute_task_next_run(task) or task.get("next_run")
        self._save_states()

    def get_due_tasks(self, platform=None):
        """
        获取所有到期待执行的任务
        
        返回: [(platform, account_id, task_id, task), ...]
        """
        now = datetime.now()
        due = []
        platforms = [platform] if platform else self._states.keys()
        for p in platforms:
            if p not in self._states:
                continue
            accounts = self._states[p].get("accounts", {})
            for aid, acc in accounts.items():
                if acc.get("status") != "active":
                    continue
                for tid, task in acc.get("tasks", {}).items():
                    normalize_task_run_state(task)
                    if is_hook_task(task):
                        continue
                    if is_manual_task(task):
                        if not task.get("enabled") and task.get("run_state") not in ("running", "scheduled"):
                            continue
                    elif is_cron_task(task):
                        if task.get("run_state") not in ("scheduled", "running") and not task.get("enabled"):
                            continue
                    elif not task.get("enabled") and task.get("run_state") not in ("running", "scheduled"):
                        continue
                    if is_passive_poll_task(task.get("type", "")):
                        # 被动回复：仅 run_state=scheduled 且到期时由调度器触发；running 由长驻线程负责
                        if task.get("run_state") != "scheduled":
                            continue
                    nxt = task.get("next_run")
                    if nxt:
                        try:
                            dt = datetime.fromisoformat(nxt)
                            if now >= dt:
                                due.append((p, aid, tid, task))
                        except:
                            pass
        return due

    def find_task_by_hook_id(self, hook_id: str):
        """按 hook_id 查找任务，返回 (platform, account_id, task_id, task) 或 None。"""
        if not hook_id:
            return None
        for p, plat in self._states.items():
            for aid, acc in (plat.get("accounts") or {}).items():
                for tid, task in (acc.get("tasks") or {}).items():
                    if get_task_hook_id(task) == hook_id:
                        return p, aid, tid, task
        return None

    def get_task_hook_info(self, platform, account_id, task_id):
        """返回任务的钩子调用说明（仅 hook 模式）。"""
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return None
        task = self._states[platform]["accounts"][aid].get("tasks", {}).get(task_id)
        if not task:
            return None
        if not is_hook_task(task):
            return {
                "run_mode": get_run_mode(task),
                "hook_id": None,
                "endpoint": "/api/centers/account/task/hook",
            }
        hook_id = ensure_task_hook_id(task)
        self._save_states()
        return {
            "run_mode": "hook",
            "platform": platform,
            "account_id": aid,
            "task_id": task_id,
            "hook_id": hook_id,
            "endpoint": "/api/centers/account/task/hook",
            "example": {
                "hook_id": hook_id,
                "payload": {"action": "run"},
            },
        }

    # ═══════════════════════════════════════
    # 操作记录
    # ═══════════════════════════════════════

    TASK_TO_BUCKET = {
        "search": "searches",
        "comment": "comments",
        "reply": "comments",
        "reply_comment": "reply_comments",
        "reply_dm": "reply_dms",
        "like": "likes",
        "collect": "collects",
        "follow": "follows",
        "page_view": "page_views",
    }

    def append_account_log(
        self,
        platform,
        account_id,
        op_type,
        *,
        details=None,
        count=1,
    ):
        """追加一条账号操作日志（同 record_operation，名称更直观）。"""
        self.record_operation(
            platform, op_type, count=count, account_id=account_id, details=details
        )

    def record_operation(self, platform, op_type, count=1, account_id=None, details=None):
        """
        记录操作次数，并追加详细操作日志
        
        op_type: search / comment / reply / like / collect / follow / page_view
        
        details (可选富信息):
            post_id: 帖子 ID
            post_title: 帖子标题
            post_url: 帖子链接
            target_user: 目标用户昵称
            target_user_id: 目标用户 ID
            content: 评论/回复内容
            status: ok / failed / blocked
            error: 错误信息
            task_id: 关联的任务 ID
        """
        self.ensure_platform(platform)
        aid = self._resolve_account_id(platform, account_id)
        if not aid:
            return
        acc = self._states[platform]["accounts"][aid]
        today = datetime.now().strftime("%Y-%m-%d")
        daily = acc.setdefault("daily_stats", {})
        day_stats = daily.setdefault(today, {})

        bucket = self.TASK_TO_BUCKET.get(op_type, "other")
        day_stats[bucket] = day_stats.get(bucket, 0) + count
        acc["last_operation"] = datetime.now().isoformat()

        # 组装详细日志条目
        entry = {
            "time": datetime.now().isoformat(),
            "type": op_type,
            "extra": {"count": count, **(details or {})},
        }

        # 追加操作日志
        log = acc.setdefault("operations_log", [])
        log.append(entry)
        if len(log) > 2000:
            acc["operations_log"] = log[-2000:]

        # 同时记录到平台级汇总（兼容旧 operation_stats.json）
        try:
            from centers.server import _STATIC_DIR as _SD
            stats_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "operation_stats.json")
            if os.path.exists(stats_path):
                with open(stats_path, "r", encoding="utf-8") as f:
                    stats = json.load(f)
            else:
                stats = {"platforms": {}, "total": {}, "last_update": ""}
            if platform in stats.get("platforms", {}):
                pf = stats["platforms"][platform]
                if op_type in pf:
                    pf[op_type] = pf.get(op_type, 0) + count
                log2 = pf.setdefault("operations_log", [])
                log2.append(entry)
                if len(log2) > 500:
                    pf["operations_log"] = log2[-500:]
                stats["total"][op_type] = stats["total"].get(op_type, 0) + count
                stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(stats_path, "w", encoding="utf-8") as f:
                    json.dump(stats, f, ensure_ascii=False, indent=2)
        except Exception:
            pass  # 平台级记录不是必须的

        self._save_states()

    def query_operations_log(self, platform=None, account_id=None, op_type=None,
                              date_from=None, date_to=None, keyword=None,
                              page=1, page_size=50):
        """
        查询操作日志，支持过滤和分页
        
        返回: {"items": [...], "total": N, "page": P, "page_size": S}
        """
        from datetime import datetime as dt
        results = []

        platforms = [platform] if platform else self._states.keys()
        for p in platforms:
            if p not in self._states:
                continue
            accts = self._states[p].get("accounts", {})
            for aid, acc in accts.items():
                if account_id and aid != account_id:
                    continue
                log = acc.get("operations_log", [])
                for entry in log:
                    t = entry.get("time", "")
                    tp = entry.get("type", "")
                    extra = entry.get("extra", {})

                    # 类型过滤
                    if op_type and tp != op_type:
                        continue

                    # 日期过滤
                    if date_from and t < date_from:
                        continue
                    if date_to and t > date_to + "T23:59:59":
                        continue

                    # 关键词过滤
                    if keyword:
                        content = extra.get("content", "").lower()
                        post_title = extra.get("post_title", "").lower()
                        target = extra.get("target_user", "").lower()
                        if keyword.lower() not in content and keyword.lower() not in post_title and keyword.lower() not in target:
                            continue

                    results.append({
                        "platform": p,
                        "account_id": aid,
                        "account_nickname": acc.get("nickname", aid),
                        "time": t,
                        "type": tp,
                        "extra": extra,
                    })

        # 按时间倒序
        results.sort(key=lambda x: x.get("time", ""), reverse=True)

        total = len(results)
        start = (page - 1) * page_size
        items = results[start:start+page_size]

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": max(1, (total + page_size - 1) // page_size),
        }

    def get_daily_stats(self, platform, date=None, account_id=None):
        """获取某账号某日操作统计"""
        acc = self._resolve_account(platform, account_id)
        if not acc:
            return {}
        daily = acc.get("daily_stats", {})
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        return daily.get(date, {})

    def check_quota(self, platform, op_type, account_id=None):
        """检查是否超出日配额"""
        self.load_platform(platform)
        today_stats = self.get_daily_stats(platform, account_id=account_id)
        quota_map = {
            "comment": ("comment.max_per_day", "今天{0}条评论，上限{1}"),
            "like": ("interaction.like_max_per_day", "今天{0}个赞，上限{1}"),
            "collect": ("interaction.collect_max_per_day", "今天{0}个收藏，上限{1}"),
            "follow": ("interaction.follow_max_per_day", "今天{0}个关注，上限{1}"),
        }
        if op_type not in quota_map:
            return True, ""
        rule_path, msg_tpl = quota_map[op_type]
        limit = self.get(platform, rule_path, 999)
        count_buckets = {"comment": "comments", "like": "likes", "collect": "collects", "follow": "follows"}
        current = today_stats.get(count_buckets[op_type], 0)
        if current >= limit:
            return False, msg_tpl.format(current, limit)
        return True, f"({current}/{limit})"

    # ═══════════════════════════════════════
    # 状态汇总
    # ═══════════════════════════════════════

    def status(self):
        """打印所有平台+账号状态"""
        lines = ["===== 账号中心状态 ====="]
        for p in self._list_platforms():
            self.ensure_platform(p)
            accounts = self._states[p].get("accounts", {})
            if not accounts:
                lines.append(f"  ⚪ {p}: 无账号")
                continue
            for aid, acc in accounts.items():
                nick = acc.get("nickname", aid)
                health = acc.get("health", "unknown")
                emoji = {"healthy": "🟢", "cooling": "🟡", "blocked": "🔴", "banned": "⛔"}
                tasks = acc.get("tasks", {})
                enabled_tasks = [t for t in tasks.values() if t.get("enabled")]
                lines.append(f"  {emoji.get(health, '⚪')} {p}/{nick} [{health}] {len(enabled_tasks)}/{len(tasks)} 任务活跃")
        return "\n".join(lines)

    def to_dict(self):
        """导出完整状态（用于 API）"""
        result = {}
        for p in self._list_platforms():
            self.ensure_platform(p)
            accounts_data = {}
            for aid, acc in self._states[p].get("accounts", {}).items():
                acopy = deepcopy(acc)
                # 为前端补充冷却详情
                until = acopy.get("cooldown_until")
                cd_detail = {}
                if until and until != "永久":
                    try:
                        dt = datetime.fromisoformat(until)
                        now = datetime.now()
                        if now < dt:
                            rem = (dt - now).total_seconds()
                            h, m = divmod(int(rem), 3600)
                            m = m // 60
                            cd_detail["remaining_hours"] = round(rem / 3600, 1)
                            cd_detail["display"] = f"{h}h{m}m"
                    except:
                        pass
                elif until == "永久":
                    cd_detail["display"] = "永久"
                acopy["_cooldown_detail"] = cd_detail

                # 任务数统计
                tasks = acopy.get("tasks", {})
                acopy["_task_count"] = len(tasks)
                acopy["_task_enabled_count"] = sum(1 for t in tasks.values() if t.get("enabled"))

                # 今日统计 shortcut
                today = datetime.now().strftime("%Y-%m-%d")
                daily = acopy.get("daily_stats", {})
                acopy["_today_stats"] = daily.get(today, {})

                accounts_data[aid] = acopy

            result[p] = {
                "accounts": accounts_data,
                "_account_count": len(accounts_data),
                "_healthy_count": sum(1 for a in accounts_data.values() if a.get("health") == "healthy"),
                "_cooling_count": sum(1 for a in accounts_data.values() if a.get("health") in ("cooling", "blocked", "banned")),
            }
        return result


_SHARED_AC: "AccountCenter | None" = None


def get_account_center() -> "AccountCenter":
    """全局单例，避免 API 与 Runner 各持一份内存状态。"""
    global _SHARED_AC
    if _SHARED_AC is None:
        _SHARED_AC = AccountCenter()
    return _SHARED_AC
