"""抖音主动私信候选存储、状态机、配额与审计事件。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

from centers.intent.db import db_path, init_db


ALLOWED_TRANSITIONS = {
    "pending_review": {"approved", "rejected"},
    "approved": {"sending", "blocked"},
    "sending": {"sent", "failed", "uncertain", "blocked"},
    "failed": {"approved"},
    "rejected": {"pending_review"},
    "uncertain": {"sent", "approved"},
    "blocked": {"approved"},
    "sent": set(),
}

UPSERT_FIELDS = (
    "owner_id", "platform", "account_id", "campaign_id", "project_id", "task_id",
    "work_id", "work_type", "work_desc", "comment_id", "comment_text", "sec_uid",
    "nickname", "relation_type", "intent_level", "intent_score", "intent_reason",
    "business_topic", "draft",
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class ActiveDmStore:
    """按 owner 隔离主动私信数据。"""

    def __init__(self, path: str | None = None):
        init_db()
        self.path = path or db_path()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _normalize_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
        data = {field: candidate.get(field) for field in UPSERT_FIELDS}
        for field in UPSERT_FIELDS:
            if field == "intent_score":
                data[field] = float(data[field] or 0)
            elif field == "platform":
                data[field] = str(data[field] or "douyin")
            elif field == "relation_type":
                data[field] = str(data[field] or "unknown")
            elif field == "intent_level":
                data[field] = str(data[field] or "high")
            else:
                data[field] = str(data[field] or "")
        required = ("owner_id", "account_id", "campaign_id", "project_id", "sec_uid")
        missing = [field for field in required if not data[field]]
        if missing:
            raise ValueError(f"candidate_missing_fields:{','.join(missing)}")
        return data

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        try:
            item["risk"] = json.loads(item.pop("risk_json") or "{}")
        except (TypeError, ValueError):
            item["risk"] = {}
        return item

    def upsert_candidate(self, candidate: dict[str, Any]) -> int:
        """写入候选；仅待审核记录允许被后续扫描刷新。"""
        data = self._normalize_candidate(candidate)
        columns = ", ".join(UPSERT_FIELDS)
        placeholders = ", ".join("?" for _ in UPSERT_FIELDS)
        mutable = [field for field in UPSERT_FIELDS if field not in {
            "owner_id", "platform", "account_id", "sec_uid"
        }]
        updates = ",\n".join(
            f"{field}=CASE WHEN status='pending_review' THEN excluded.{field} ELSE {field} END"
            for field in mutable
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                f"""
                INSERT INTO intent_outreach_candidates ({columns})
                VALUES ({placeholders})
                ON CONFLICT(owner_id, platform, account_id, sec_uid) DO UPDATE SET
                    {updates},
                    updated_at=CASE WHEN status='pending_review'
                        THEN datetime('now','localtime') ELSE updated_at END
                """,
                [data[field] for field in UPSERT_FIELDS],
            )
            row = connection.execute(
                """
                SELECT id FROM intent_outreach_candidates
                WHERE owner_id=? AND platform=? AND account_id=? AND sec_uid=?
                """,
                (data["owner_id"], data["platform"], data["account_id"], data["sec_uid"]),
            ).fetchone()
            connection.commit()
        return int(row["id"])

    def get(self, owner_id: str, candidate_id: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM intent_outreach_candidates WHERE owner_id=? AND id=?",
                (owner_id, int(candidate_id)),
            ).fetchone()
        return self._row(row)

    def list_candidates(
        self,
        owner_id: str,
        status: str = "",
        account_id: str = "",
        campaign_id: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        where = ["owner_id=?"]
        args: list[Any] = [owner_id]
        for field, value in (("status", status), ("account_id", account_id), ("campaign_id", campaign_id)):
            if value:
                where.append(f"{field}=?")
                args.append(value)
        where_sql = " AND ".join(where)
        limit = max(1, min(int(limit), 500))
        offset = max(0, int(offset))
        with self._connection() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) AS count FROM intent_outreach_candidates WHERE {where_sql}", args
            ).fetchone()["count"]
            rows = connection.execute(
                f"""SELECT * FROM intent_outreach_candidates WHERE {where_sql}
                ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?""",
                args + [limit, offset],
            ).fetchall()
        return {"items": [self._row(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    def stats(self, owner_id: str, account_id: str = "") -> dict[str, int]:
        where = ["owner_id=?"]
        args: list[Any] = [owner_id]
        if account_id:
            where.append("account_id=?")
            args.append(account_id)
        with self._connection() as connection:
            rows = connection.execute(
                f"""SELECT status, COUNT(*) AS count FROM intent_outreach_candidates
                WHERE {' AND '.join(where)} GROUP BY status""",
                args,
            ).fetchall()
        result = {status: 0 for status in ALLOWED_TRANSITIONS}
        result.update({str(row["status"]): int(row["count"]) for row in rows})
        result["total"] = sum(int(row["count"]) for row in rows)
        return result

    def update_draft(self, owner_id: str, candidate_id: int, draft: str, task_id: str = "") -> dict[str, Any]:
        draft = str(draft or "").strip()
        if not draft or len(draft) > 80:
            raise ValueError("draft_length_invalid")
        with self._connection() as connection:
            cursor = connection.execute(
                """UPDATE intent_outreach_candidates SET draft=?, updated_at=?
                WHERE owner_id=? AND id=? AND status IN ('pending_review','approved')""",
                (draft, _now(), owner_id, int(candidate_id)),
            )
            if cursor.rowcount != 1:
                raise ValueError("candidate_not_editable")
        self.append_event(owner_id, candidate_id, "draft_updated", task_id, {"draft": draft})
        return self.get(owner_id, candidate_id) or {}

    def transition(
        self,
        owner_id: str,
        candidate_id: int,
        target_status: str,
        task_id: str = "",
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        detail = detail or {}
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM intent_outreach_candidates WHERE owner_id=? AND id=?",
                (owner_id, int(candidate_id)),
            ).fetchone()
            if not row:
                connection.rollback()
                raise ValueError("candidate_not_found")
            current = str(row["status"])
            if target_status not in ALLOWED_TRANSITIONS.get(current, set()):
                connection.rollback()
                raise ValueError(f"invalid_transition:{current}->{target_status}")
            approved_at = _now() if target_status == "approved" else None
            sent_at = _now() if target_status == "sent" else None
            error = str(detail.get("error") or "")
            risk_json = json.dumps(detail.get("risk") or {}, ensure_ascii=False)
            connection.execute(
                """UPDATE intent_outreach_candidates SET status=?, last_error=?, risk_json=?,
                approved_at=COALESCE(?, approved_at), sent_at=COALESCE(?, sent_at),
                attempt_count=attempt_count + CASE WHEN ?='sending' THEN 1 ELSE 0 END,
                updated_at=? WHERE owner_id=? AND id=?""",
                (target_status, error, risk_json, approved_at, sent_at, target_status,
                 _now(), owner_id, int(candidate_id)),
            )
            connection.commit()
        self.append_event(owner_id, candidate_id, target_status, task_id, detail)
        return self.get(owner_id, candidate_id) or {}

    def claim_approved(
        self,
        owner_id: str,
        candidate_ids: Iterable[int],
        task_id: str = "",
    ) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(int(value) for value in candidate_ids))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                f"""SELECT * FROM intent_outreach_candidates
                WHERE owner_id=? AND id IN ({placeholders}) AND status='approved'
                ORDER BY id""",
                [owner_id] + ids,
            ).fetchall()
            claimed_ids = [int(row["id"]) for row in rows]
            if claimed_ids:
                claimed_marks = ",".join("?" for _ in claimed_ids)
                connection.execute(
                    f"""UPDATE intent_outreach_candidates SET status='sending',
                    attempt_count=attempt_count+1, updated_at=?
                    WHERE owner_id=? AND id IN ({claimed_marks}) AND status='approved'""",
                    [_now(), owner_id] + claimed_ids,
                )
            connection.commit()
        for candidate_id in claimed_ids:
            self.append_event(owner_id, candidate_id, "sending", task_id, {})
        claimed = [self.get(owner_id, candidate_id) for candidate_id in claimed_ids]
        return [item for item in claimed if item]

    def sent_today(self, owner_id: str, account_id: str) -> int:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT COUNT(*) AS count FROM intent_outreach_candidates
                WHERE owner_id=? AND account_id=? AND status='sent'
                AND date(sent_at)=date('now','localtime')""",
                (owner_id, account_id),
            ).fetchone()
        return int(row["count"])

    def append_event(
        self,
        owner_id: str,
        candidate_id: int,
        event_type: str,
        task_id: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO intent_outreach_events
                (owner_id, candidate_id, event_type, task_id, detail_json)
                VALUES (?,?,?,?,?)""",
                (owner_id, int(candidate_id), event_type, task_id,
                 json.dumps(detail or {}, ensure_ascii=False, default=str)),
            )
