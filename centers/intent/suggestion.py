"""意向客户获取中心 · 意见收集模块
===================================

目标: 收集团队成员/客户对系统的反馈、建议、任务需求,
      支持分配、排期、状态流转与评论跟踪。

数据模型:
  - intent_suggestions    (id, title, content, submitter, category,
                           priority, status, assignee, schedule_at,
                           owner, created_at, updated_at)
  - intent_suggestion_comments (id, suggestion_id, author, content,
                                status_from, status_to, created_at)

状态机: pending -> assigned -> in_progress -> done (任一阶段可回退或关闭)
"""
from __future__ import annotations

import json
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime
from typing import Any


# 状态机的合法值
SUGGESTION_STATUSES = ("pending", "assigned", "in_progress", "done", "closed")
SUGGESTION_PRIORITIES = ("low", "normal", "high", "urgent")
SUGGESTION_CATEGORIES = (
    "bug",          # 故障/Bug
    "suggestion",   # 建议/需求
)

_STATUS_LABEL = {
    "pending": "待处理",
    "assigned": "已分配",
    "in_progress": "进行中",
    "done": "已完成",
    "closed": "已关闭",
}
_CATEGORY_LABEL = {
    "bug": "Bug",
    "suggestion": "建议",
}
_PRIORITY_LABEL = {
    "low": "低",
    "normal": "中",
    "high": "高",
    "urgent": "紧急",
}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _normalize_status(s: str) -> str:
    s = (s or "").strip().lower()
    return s if s in SUGGESTION_STATUSES else "pending"


def _normalize_priority(p: str) -> str:
    p = (p or "").strip().lower()
    return p if p in SUGGESTION_PRIORITIES else "normal"


def _normalize_category(c: str) -> str:
    c = (c or "").strip().lower()
    return c if c in SUGGESTION_CATEGORIES else "general"


def _safe_id(raw: str) -> str:
    """过滤 ID,只保留安全字符。"""
    if not raw:
        return ""
    return re.sub(r"[^A-Za-z0-9_\-]", "", str(raw))[:64]


def _row_to_dict(row: Any) -> dict[str, Any] | None:
    if not row:
        return None
    return {k: row[k] for k in row.keys()} if hasattr(row, "keys") else dict(row)


class SuggestionCenter:
    """意见收集中心 · 负责 CRUD / 分配 / 状态流转 / 评论。"""

    def __init__(self) -> None:
        pass

    # ---------- 列表 ----------
    def list_suggestions(
        self,
        owner_id: str | None = None,
        *,
        status: str = "",
        assignee: str = "",
        category: str = "",
        priority: str = "",
    ) -> list[dict[str, Any]]:
        from . import db as _db
        _db.init_db()
        with _db._LOCK, _db._conn() as c:
            sql = "SELECT * FROM intent_suggestions WHERE 1=1"
            params: list[Any] = []
            if owner_id:
                sql += " AND owner=?"
                params.append(owner_id)
            if status:
                sql += " AND status=?"
                params.append(_normalize_status(status))
            if assignee:
                sql += " AND assignee=?"
                params.append(assignee)
            if category:
                sql += " AND category=?"
                params.append(_normalize_category(category))
            if priority:
                sql += " AND priority=?"
                params.append(_normalize_priority(priority))
            sql += " ORDER BY CASE priority " \
                   "WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 " \
                   "WHEN 'normal' THEN 2 WHEN 'low' THEN 3 ELSE 4 END, " \
                   "datetime(updated_at) DESC"
            rows = c.execute(sql, params).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            d = _row_to_dict(r)
            if d:
                d["comments"] = self.list_comments(d["id"])
                out.append(d)
        return out

    # ---------- 单条 ----------
    def get_suggestion(self, suggestion_id: str) -> dict[str, Any] | None:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return None
        with _db._LOCK, _db._conn() as c:
            r = c.execute(
                "SELECT * FROM intent_suggestions WHERE id=?",
                (sid,),
            ).fetchone()
        d = _row_to_dict(r)
        if d:
            d["comments"] = self.list_comments(sid)
        return d

    # ---------- 创建 ----------
    def create_suggestion(
        self, payload: dict[str, Any], owner_id: str = "", *, is_admin: bool = False
    ) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        title = (payload.get("title") or "").strip()
        if not title:
            return {"success": False, "error": "标题不能为空"}
        content = (payload.get("content") or "").strip()
        if len(title) > 200:
            return {"success": False, "error": "标题过长(<=200字)"}

        sid = uuid.uuid4().hex[:16]
        submitter = (payload.get("submitter") or owner_id or "anonymous").strip()
        category = _normalize_category(payload.get("category"))
        priority = _normalize_priority(payload.get("priority"))
        status = _normalize_status(payload.get("status") or "pending")
        # 普通用户无权指派/排期 —— 服务端兜底防止绕过前端
        if is_admin:
            assignee = (payload.get("assignee") or "").strip()
            schedule_at = (payload.get("schedule_at") or "").strip()
        else:
            assignee = ""
            schedule_at = ""
        now = _now_iso()

        with _db._LOCK, _db._conn() as c:
            c.execute(
                """INSERT INTO intent_suggestions
                   (id, title, content, submitter, category, priority,
                    status, assignee, schedule_at, release_at, owner,
                    created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid, title, content, submitter, category, priority,
                 status, assignee, schedule_at, "", owner_id, now, now),
            )
        result = self.get_suggestion(sid) or {}
        return {"success": True, "suggestion": result, "id": sid}

    # ---------- 更新基础信息 ----------
    def update_suggestion(
        self, suggestion_id: str, payload: dict[str, Any], *, is_admin: bool = False
    ) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return {"success": False, "error": "ID 非法"}
        existing = self.get_suggestion(sid)
        if not existing:
            return {"success": False, "error": "意见不存在"}

        fields: list[str] = []
        values: list[Any] = []
        for k, normalizer in (
            ("title", lambda v: (str(v or "").strip()[:200])),
            ("content", lambda v: str(v or "").strip()),
            ("category", _normalize_category),
            ("priority", _normalize_priority),
            ("assignee", lambda v: str(v or "").strip()[:64]),
            ("schedule_at", lambda v: str(v or "").strip()[:32]),
            ("release_at", lambda v: str(v or "").strip()[:32]),
        ):
            if k in payload:
                # 普通用户不能改派给/排期/实际上线 —— 服务端兜底
                if k in ("assignee", "schedule_at", "release_at") and not is_admin:
                    continue
                fields.append(f"{k}=?")
                values.append(normalizer(payload.get(k)))

        if not fields:
            return {"success": True, "suggestion": existing}

        fields.append("updated_at=?")
        values.append(_now_iso())
        values.append(sid)
        with _db._LOCK, _db._conn() as c:
            c.execute(
                f"UPDATE intent_suggestions SET {', '.join(fields)} WHERE id=?",
                values,
            )
        return {"success": True, "suggestion": self.get_suggestion(sid)}

    # ---------- 状态流转 ----------
    def transition_status(
        self,
        suggestion_id: str,
        new_status: str,
        actor: str = "",
        note: str = "",
        *,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return {"success": False, "error": "ID 非法"}
        existing = self.get_suggestion(sid)
        if not existing:
            return {"success": False, "error": "意见不存在"}
        if not is_admin:
            return {"success": False, "error": "只有管理员可以修改状态"}

        target = _normalize_status(new_status)
        if target not in SUGGESTION_STATUSES:
            return {"success": False, "error": f"非法状态: {new_status}"}

        old_status = existing.get("status") or "pending"
        if target == old_status:
            return {"success": True, "suggestion": existing, "no_change": True}

        now = _now_iso()
        # 切到 done 时自动记录实际上线时间（仅当还没填过）
        set_release = (target == "done" and not (existing.get("release_at") or "").strip())
        with _db._LOCK, _db._conn() as c:
            if set_release:
                c.execute(
                    "UPDATE intent_suggestions SET status=?, release_at=?, updated_at=? WHERE id=?",
                    (target, now, now, sid),
                )
            else:
                c.execute(
                    "UPDATE intent_suggestions SET status=?, updated_at=? WHERE id=?",
                    (target, now, sid),
                )
            # 状态流转同时写入评论轨迹
            c.execute(
                """INSERT INTO intent_suggestion_comments
                   (suggestion_id, author, content, status_from, status_to, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (sid, actor or "system",
                 (note or f"状态变更: {_STATUS_LABEL.get(old_status, old_status)} → {_STATUS_LABEL.get(target, target)}").strip(),
                 old_status, target, now),
            )
        return {"success": True, "suggestion": self.get_suggestion(sid)}

    # ---------- 分配 ----------
    def assign(
        self,
        suggestion_id: str,
        assignee: str,
        actor: str = "",
        note: str = "",
        *,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return {"success": False, "error": "ID 非法"}
        if not is_admin:
            return {"success": False, "error": "只有管理员可以分配"}
        existing = self.get_suggestion(sid)
        if not existing:
            return {"success": False, "error": "意见不存在"}

        old_assignee = existing.get("assignee") or ""
        new_assignee = (assignee or "").strip()[:64]
        if not new_assignee:
            return {"success": False, "error": "assignee 不能为空"}

        # 分配即视为从 pending 进入 assigned
        now = _now_iso()
        with _db._LOCK, _db._conn() as c:
            c.execute(
                """UPDATE intent_suggestions
                   SET assignee=?, status=CASE
                       WHEN status IN ('pending','closed','done') THEN 'assigned'
                       ELSE status END, updated_at=?
                   WHERE id=?""",
                (new_assignee, now, sid),
            )
            c.execute(
                """INSERT INTO intent_suggestion_comments
                   (suggestion_id, author, content, status_from, status_to, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (sid, actor or "system",
                 (note or f"分配: {old_assignee or '未分配'} → {new_assignee}").strip(),
                 existing.get("status") or "", existing.get("status") or "", now),
            )
        return {"success": True, "suggestion": self.get_suggestion(sid)}

    # ---------- 评论 ----------
    def add_comment(
        self,
        suggestion_id: str,
        author: str,
        content: str,
    ) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return {"success": False, "error": "ID 非法"}
        text = (content or "").strip()
        if not text:
            return {"success": False, "error": "评论内容不能为空"}
        if len(text) > 2000:
            return {"success": False, "error": "评论过长(<=2000字)"}
        if not self.get_suggestion(sid):
            return {"success": False, "error": "意见不存在"}
        now = _now_iso()
        with _db._LOCK, _db._conn() as c:
            c.execute(
                """INSERT INTO intent_suggestion_comments
                   (suggestion_id, author, content, status_from, status_to, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (sid, (author or "anonymous").strip()[:64], text, "", "", now),
            )
            c.execute(
                "UPDATE intent_suggestions SET updated_at=? WHERE id=?",
                (now, sid),
            )
        return {"success": True, "comments": self.list_comments(sid)}

    def list_comments(self, suggestion_id: str) -> list[dict[str, Any]]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return []
        with _db._LOCK, _db._conn() as c:
            rows = c.execute(
                """SELECT id, suggestion_id, author, content,
                          status_from, status_to, created_at
                   FROM intent_suggestion_comments
                   WHERE suggestion_id=?
                   ORDER BY datetime(created_at) ASC, id ASC""",
                (sid,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = _row_to_dict(r)
            if d is not None:
                out.append(d)
        return out

    # ---------- 删除 ----------
    def delete_suggestion(self, suggestion_id: str, *, is_admin: bool = False) -> dict[str, Any]:
        from . import db as _db
        _db.init_db()
        sid = _safe_id(suggestion_id)
        if not sid:
            return {"success": False, "error": "ID 非法"}
        if not is_admin:
            return {"success": False, "error": "只有管理员可以删除"}
        with _db._LOCK, _db._conn() as c:
            c.execute(
                "DELETE FROM intent_suggestion_comments WHERE suggestion_id=?",
                (sid,),
            )
            c.execute("DELETE FROM intent_suggestions WHERE id=?", (sid,))
        return {"success": True}

    # ---------- 聚合统计 ----------
    def stats(self, owner_id: str | None = None) -> dict[str, Any]:
        items = self.list_suggestions(owner_id=owner_id)
        by_status = {s: 0 for s in SUGGESTION_STATUSES}
        by_priority = {p: 0 for p in SUGGESTION_PRIORITIES}
        by_category = {c: 0 for c in SUGGESTION_CATEGORIES}
        by_assignee: dict[str, int] = {}
        for it in items:
            by_status[it.get("status") or "pending"] = by_status.get(it.get("status") or "pending", 0) + 1
            by_priority[it.get("priority") or "normal"] = by_priority.get(it.get("priority") or "normal", 0) + 1
            by_category[it.get("category") or "general"] = by_category.get(it.get("category") or "general", 0) + 1
            a = it.get("assignee") or "未分配"
            by_assignee[a] = by_assignee.get(a, 0) + 1
        return {
            "total": len(items),
            "by_status": by_status,
            "by_priority": by_priority,
            "by_category": by_category,
            "by_assignee": by_assignee,
        }


# 模块级单例
_CENTER: SuggestionCenter | None = None


def get_suggestion_center() -> SuggestionCenter:
    global _CENTER
    if _CENTER is None:
        _CENTER = SuggestionCenter()
    return _CENTER


# 暴露给前端用
def status_label(code: str) -> str:
    return _STATUS_LABEL.get((code or "").lower(), code or "")


def priority_label(code: str) -> str:
    return _PRIORITY_LABEL.get((code or "").lower(), code or "")


def constants_for_ui() -> dict[str, Any]:
    return {
        "statuses": [
            {"value": s, "label": _STATUS_LABEL[s]} for s in SUGGESTION_STATUSES
        ],
        "priorities": [
            {"value": p, "label": _PRIORITY_LABEL[p]} for p in SUGGESTION_PRIORITIES
        ],
        "categories": [
            {"value": c, "label": _CATEGORY_LABEL.get(c, c)} for c in SUGGESTION_CATEGORIES
        ],
    }
