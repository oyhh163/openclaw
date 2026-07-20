"""
意向中心 · SQLite 存储
=====================
所有意向相关数据均以数据库形式落盘，取代旧的 JSON 文件。

三张表：
  intent_runs   — 每个 (campaign_id, source_id) 一条运行进度快照
  intent_leads  — 每条意向用户/评论（level: high/medium/low/possible）
  intent_logs   — 采集过程日志

对外接口：
  DB_PATH                 — 数据库文件路径
  init_db()               — 建表（幂等）
  upsert_run(...)         — 创建/更新运行快照
  set_run_status(...)     — 更新状态字段
  append_log(...)         — 追加一条采集日志
  bulk_upsert_leads(...)  — 批量 upsert 用户数据
  load_realtime(...)      — 读出与原 JSON 形态一致的 dict（聚合 leads/logs）
  list_leads(...)         — 列表查询（供前端意向数据明细）
  get_stats(...)          — 各级别统计
  delete_run(...)         — 清空某 run 全部数据
  migrate_from_json(...)  — 把旧 JSON 文件一次性迁入 DB
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

# 数据库路径：优先 OPENCLAW_WORKSPACE（桌面版写入 ~/.openclaw/workspace）
_HERE = os.path.dirname(os.path.abspath(__file__))


def db_path() -> str:
    ws = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    root = os.path.join(os.path.expanduser(ws), "centers", "intent") if ws else _HERE
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, "intent.db")


DB_PATH = db_path  # 兼容旧引用（调用 db_path() 获取实际路径）

_LOCK = threading.Lock()


@contextmanager
def _conn():
    """线程安全连接，超时 5s，WAL 模式。"""
    c = sqlite3.connect(db_path(), timeout=5, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS intent_runs (
    campaign_id     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'idle',
    high_target     INTEGER NOT NULL DEFAULT 100,
    high_count      INTEGER NOT NULL DEFAULT 0,
    medium_count    INTEGER NOT NULL DEFAULT 0,
    low_count       INTEGER NOT NULL DEFAULT 0,
    possible_count  INTEGER NOT NULL DEFAULT 0,
    feeds_scanned   INTEGER NOT NULL DEFAULT 0,
    total_comments  INTEGER NOT NULL DEFAULT 0,
    round           INTEGER NOT NULL DEFAULT 0,
    current_post    TEXT NOT NULL DEFAULT '',
    update_time     TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (campaign_id, source_id)
);

CREATE TABLE IF NOT EXISTS intent_leads (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    level           TEXT NOT NULL,           -- high / medium / low / possible
    user_id         TEXT NOT NULL DEFAULT '',
    nickname        TEXT NOT NULL DEFAULT '',
    content         TEXT NOT NULL DEFAULT '',
    score           REAL NOT NULL DEFAULT 0,
    likes           INTEGER NOT NULL DEFAULT 0,
    matched_kw_json TEXT NOT NULL DEFAULT '[]',
    source_post     TEXT NOT NULL DEFAULT '',
    note_id         TEXT NOT NULL DEFAULT '',
    search_keyword  TEXT NOT NULL DEFAULT '',
    time_text       TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (campaign_id, source_id, level, user_id, note_id)
);
CREATE INDEX IF NOT EXISTS idx_leads_cs_lvl
    ON intent_leads (campaign_id, source_id, level);

CREATE TABLE IF NOT EXISTS intent_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    ts              TEXT NOT NULL,
    message         TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_logs_cs_ts
    ON intent_logs (campaign_id, source_id, ts DESC);

-- 活动配置（替代 campaigns.json）
CREATE TABLE IF NOT EXISTS intent_campaigns (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    emoji           TEXT NOT NULL DEFAULT '',
    description     TEXT NOT NULL DEFAULT '',
    project_id      TEXT NOT NULL DEFAULT '',
    vocab_id        TEXT NOT NULL DEFAULT '',
    enabled         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT '',
    config_json     TEXT NOT NULL DEFAULT '{}',
    raw_json        TEXT NOT NULL DEFAULT '{}',
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 人工反馈（替代 record_feedback_<source>.json）
CREATE TABLE IF NOT EXISTS intent_feedback (
    campaign_id     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    record_key      TEXT NOT NULL,
    user_found      INTEGER,
    has_replied     INTEGER,
    converted       INTEGER,
    snapshot_json   TEXT NOT NULL DEFAULT '{}',
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (campaign_id, source_id, record_key)
);
CREATE INDEX IF NOT EXISTS idx_feedback_cs
    ON intent_feedback (campaign_id, source_id);

-- 抖音主动私信候选，状态与通用意向线索分离。
CREATE TABLE IF NOT EXISTS intent_outreach_candidates (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    platform        TEXT NOT NULL DEFAULT 'douyin',
    owner_id        TEXT NOT NULL,
    account_id      TEXT NOT NULL,
    campaign_id     TEXT NOT NULL,
    project_id      TEXT NOT NULL,
    task_id         TEXT NOT NULL DEFAULT '',
    work_id         TEXT NOT NULL DEFAULT '',
    work_type       TEXT NOT NULL DEFAULT '',
    work_desc       TEXT NOT NULL DEFAULT '',
    comment_id      TEXT NOT NULL DEFAULT '',
    comment_text    TEXT NOT NULL DEFAULT '',
    sec_uid         TEXT NOT NULL,
    nickname        TEXT NOT NULL DEFAULT '',
    relation_type   TEXT NOT NULL DEFAULT 'unknown',
    intent_level    TEXT NOT NULL DEFAULT 'high',
    intent_score    REAL NOT NULL DEFAULT 0,
    intent_reason   TEXT NOT NULL DEFAULT '',
    business_topic  TEXT NOT NULL DEFAULT '',
    draft           TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'pending_review',
    attempt_count   INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT NOT NULL DEFAULT '',
    risk_json       TEXT NOT NULL DEFAULT '{}',
    approved_at     TEXT NOT NULL DEFAULT '',
    sent_at         TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (owner_id, platform, account_id, sec_uid)
);
CREATE INDEX IF NOT EXISTS idx_outreach_owner_status
    ON intent_outreach_candidates (owner_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_outreach_owner_account_sent
    ON intent_outreach_candidates (owner_id, account_id, sent_at DESC);

CREATE TABLE IF NOT EXISTS intent_outreach_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id        TEXT NOT NULL,
    candidate_id    INTEGER NOT NULL,
    event_type      TEXT NOT NULL,
    task_id         TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (candidate_id) REFERENCES intent_outreach_candidates(id)
);
CREATE INDEX IF NOT EXISTS idx_outreach_events_candidate
    ON intent_outreach_events (owner_id, candidate_id, id DESC);
"""


def init_db() -> None:
    with _LOCK, _conn() as c:
        c.executescript(_SCHEMA)


# ---------- runs ----------

def upsert_run(
    campaign_id: str,
    source_id: str,
    *,
    status: str | None = None,
    high_target: int | None = None,
    high_count: int | None = None,
    medium_count: int | None = None,
    low_count: int | None = None,
    possible_count: int | None = None,
    feeds_scanned: int | None = None,
    total_comments: int | None = None,
    round: int | None = None,
    current_post: str | None = None,
    update_time: str | None = None,
) -> None:
    """按字段级 upsert —— 只更新传入的列。"""
    if not campaign_id or not source_id:
        return
    fields: list[str] = []
    values: list[Any] = []
    pairs = {
        "status": status,
        "high_target": high_target,
        "high_count": high_count,
        "medium_count": medium_count,
        "low_count": low_count,
        "possible_count": possible_count,
        "feeds_scanned": feeds_scanned,
        "total_comments": total_comments,
        "round": round,
        "current_post": current_post,
        "update_time": update_time,
    }
    for k, v in pairs.items():
        if v is not None:
            fields.append(f"{k}=?")
            values.append(v)
    if not fields:
        # 至少保证行存在
        with _conn() as c:
            c.execute(
                "INSERT OR IGNORE INTO intent_runs (campaign_id, source_id) VALUES (?,?)",
                (campaign_id, source_id),
            )
        return
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO intent_runs (campaign_id, source_id) VALUES (?,?)",
            (campaign_id, source_id),
        )
        sql = f"UPDATE intent_runs SET {', '.join(fields)} WHERE campaign_id=? AND source_id=?"
        c.execute(sql, values + [campaign_id, source_id])


def set_run_status(campaign_id: str, source_id: str, status: str) -> None:
    upsert_run(
        campaign_id,
        source_id,
        status=status,
        update_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def get_run(campaign_id: str, source_id: str) -> dict[str, Any] | None:
    with _conn() as c:
        r = c.execute(
            "SELECT * FROM intent_runs WHERE campaign_id=? AND source_id=?",
            (campaign_id, source_id),
        ).fetchone()
        return dict(r) if r else None


# ---------- logs ----------

def append_log(campaign_id: str, source_id: str, ts: str, message: str, keep_last: int = 100) -> None:
    if not campaign_id or not source_id:
        return
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO intent_logs (campaign_id, source_id, ts, message) VALUES (?,?,?,?)",
            (campaign_id, source_id, ts, message),
        )
        # 保留最近 keep_last 条
        c.execute(
            """
            DELETE FROM intent_logs
            WHERE campaign_id=? AND source_id=?
              AND id NOT IN (
                SELECT id FROM intent_logs
                WHERE campaign_id=? AND source_id=?
                ORDER BY id DESC LIMIT ?
              )
            """,
            (campaign_id, source_id, campaign_id, source_id, keep_last),
        )


def list_logs(campaign_id: str, source_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            "SELECT ts, message FROM intent_logs WHERE campaign_id=? AND source_id=? "
            "ORDER BY id DESC LIMIT ?",
            (campaign_id, source_id, limit),
        ).fetchall()
        return [dict(r) for r in rows][::-1]


# ---------- leads ----------

def upsert_lead(
    campaign_id: str,
    source_id: str,
    level: str,
    item: dict[str, Any],
) -> None:
    """单条 lead 实时 upsert。"""
    if not campaign_id or not source_id or not item:
        return
    bulk_upsert_leads(campaign_id, source_id, level, [item])


def sync_realtime_snapshot(campaign_id: str, source_id: str, data: dict[str, Any]) -> None:
    """把 realtime 快照增量写入 DB（run 进度 + 各级别 leads）。"""
    if not campaign_id or not source_id or not isinstance(data, dict):
        return
    init_db()
    prog = data.get("progress") or {}
    upsert_run(
        campaign_id,
        source_id,
        status=str(data.get("status") or "running"),
        high_target=int(prog.get("highTarget") or 100),
        high_count=int(prog.get("highCount") or len(data.get("high") or [])),
        medium_count=int(prog.get("mediumCount") or len(data.get("medium") or [])),
        low_count=int(prog.get("lowCount") or len(data.get("low") or [])),
        possible_count=int(prog.get("possibleCount") or len(data.get("possible") or [])),
        feeds_scanned=int(prog.get("feedsScanned") or 0),
        total_comments=int(prog.get("totalComments") or 0),
        round=int(prog.get("round") or 0),
        current_post=str(prog.get("currentPost") or ""),
        update_time=str(data.get("updateTime") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    for level in ("high", "medium", "low", "possible", "scanned"):
        items = data.get(level) or []
        if items:
            bulk_upsert_leads(campaign_id, source_id, level, items)


def bulk_upsert_leads(
    campaign_id: str,
    source_id: str,
    level: str,
    items: Iterable[dict[str, Any]],
) -> int:
    """把一组 leads 写入 DB。返回写入条数。已存在则替换。"""
    rows = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for it in items or []:
        rows.append(
            (
                campaign_id,
                source_id,
                level,
                str(it.get("user_id") or ""),
                str(it.get("nickname") or ""),
                str(it.get("content") or ""),
                float(it.get("score") or 0),
                int(it.get("likes") or 0),
                json.dumps(it.get("matched_keywords") or [], ensure_ascii=False),
                str(it.get("source_post") or ""),
                str(it.get("note_id") or ""),
                str(it.get("search_keyword") or ""),
                str(it.get("time") or ""),
            )
        )
    if not rows:
        return 0
    with _LOCK, _conn() as c:
        c.executemany(
            """
            INSERT INTO intent_leads
              (campaign_id, source_id, level, user_id, nickname, content, score, likes,
               matched_kw_json, source_post, note_id, search_keyword, time_text)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(campaign_id, source_id, level, user_id, note_id) DO UPDATE SET
              nickname=excluded.nickname,
              content=excluded.content,
              score=excluded.score,
              likes=excluded.likes,
              matched_kw_json=excluded.matched_kw_json,
              source_post=excluded.source_post,
              search_keyword=excluded.search_keyword,
              time_text=excluded.time_text
            """,
            rows,
        )
        # 同步 run 计数
        counts = c.execute(
            "SELECT level, COUNT(*) AS n FROM intent_leads WHERE campaign_id=? AND source_id=? GROUP BY level",
            (campaign_id, source_id),
        ).fetchall()
        m = {r["level"]: r["n"] for r in counts}
        c.execute(
            """
            UPDATE intent_runs SET
              high_count=?, medium_count=?, low_count=?, possible_count=?,
              update_time=?
            WHERE campaign_id=? AND source_id=?
            """,
            (
                m.get("high", 0),
                m.get("medium", 0),
                m.get("low", 0),
                m.get("possible", 0),
                now,
                campaign_id,
                source_id,
            ),
        )
    return len(rows)


def replace_leads(
    campaign_id: str,
    source_id: str,
    level: str,
    items: Iterable[dict[str, Any]],
) -> int:
    """整组替换某 level 的 leads（先清后写）。用于 sync-data 全量同步。"""
    with _LOCK, _conn() as c:
        c.execute(
            "DELETE FROM intent_leads WHERE campaign_id=? AND source_id=? AND level=?",
            (campaign_id, source_id, level),
        )
    return bulk_upsert_leads(campaign_id, source_id, level, items)


def list_leads(
    campaign_id: str,
    source_id: str = "",
    level: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """分页查询 leads。返回 {items, total, limit, offset}"""
    where = ["campaign_id=?"]
    args: list[Any] = [campaign_id]
    if source_id:
        where.append("source_id=?")
        args.append(source_id)
    if level:
        where.append("level=?")
        args.append(level)
    where_sql = " AND ".join(where)
    with _conn() as c:
        total = c.execute(f"SELECT COUNT(*) AS n FROM intent_leads WHERE {where_sql}", args).fetchone()["n"]
        rows = c.execute(
            f"SELECT * FROM intent_leads WHERE {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
            args + [int(limit), int(offset)],
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            try:
                d["matched_keywords"] = json.loads(d.pop("matched_kw_json") or "[]")
            except Exception:
                d["matched_keywords"] = []
            d["time"] = d.pop("time_text", "")
            items.append(d)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# ---------- 聚合快照（替代原 _load_json_file） ----------

def load_realtime(campaign_id: str, source_id: str, high_target: int = 100) -> dict[str, Any] | None:
    """返回与旧 JSON dict 形态一致的聚合数据。"""
    run = get_run(campaign_id, source_id)
    if not run and not _has_any_data(campaign_id, source_id):
        return None
    logs = list_logs(campaign_id, source_id, limit=100)
    if not run:
        run = {
            "campaign_id": campaign_id,
            "source_id": source_id,
            "status": "empty",
            "high_target": high_target,
            "high_count": 0,
            "medium_count": 0,
            "low_count": 0,
            "possible_count": 0,
            "feeds_scanned": 0,
            "total_comments": 0,
            "round": 0,
            "current_post": "",
            "update_time": "",
        }
    high = list_leads(campaign_id, source_id, level="high", limit=10000)["items"]
    medium = list_leads(campaign_id, source_id, level="medium", limit=10000)["items"]
    low = list_leads(campaign_id, source_id, level="low", limit=10000)["items"]
    possible = list_leads(campaign_id, source_id, level="possible", limit=10000)["items"]
    scanned = list_leads(campaign_id, source_id, level="scanned", limit=10000)["items"]
    return {
        "status": run.get("status") or "idle",
        "updateTime": run.get("update_time") or "",
        "high": high,
        "medium": medium,
        "low": low,
        "possible": possible,
        "scanned": scanned,
        "logs": logs,
        "progress": {
            "round": run.get("round") or 0,
            "highTarget": run.get("high_target") or high_target,
            "highCount": run.get("high_count") or 0,
            "mediumCount": run.get("medium_count") or 0,
            "lowCount": run.get("low_count") or 0,
            "possibleCount": run.get("possible_count") or 0,
            "scannedCount": len(scanned),
            "feedsScanned": run.get("feeds_scanned") or 0,
            "totalComments": run.get("total_comments") or 0,
            "currentPost": run.get("current_post") or "",
        },
    }


def _has_any_data(campaign_id: str, source_id: str) -> bool:
    with _conn() as c:
        n = c.execute(
            "SELECT 1 FROM intent_leads WHERE campaign_id=? AND source_id=? LIMIT 1",
            (campaign_id, source_id),
        ).fetchone()
        return n is not None


def get_stats(campaign_id: str, source_id: str = "") -> dict[str, Any]:
    """按 source 聚合各级别 count。"""
    where = ["campaign_id=?"]
    args: list[Any] = [campaign_id]
    if source_id:
        where.append("source_id=?")
        args.append(source_id)
    with _conn() as c:
        rows = c.execute(
            f"SELECT source_id, level, COUNT(*) AS n FROM intent_leads "
            f"WHERE {' AND '.join(where)} GROUP BY source_id, level",
            args,
        ).fetchall()
    by_src: dict[str, dict[str, int]] = {}
    for r in rows:
        d = by_src.setdefault(r["source_id"], {"high": 0, "medium": 0, "low": 0, "possible": 0, "total": 0})
        d[r["level"]] = r["n"]
        d["total"] += r["n"]
    return by_src


# ---------- 维护 ----------

def delete_run(campaign_id: str, source_id: str = "") -> None:
    """清空某 run 全部数据（可选仅 source_id）。"""
    with _LOCK, _conn() as c:
        if source_id:
            c.execute("DELETE FROM intent_runs WHERE campaign_id=? AND source_id=?", (campaign_id, source_id))
            c.execute("DELETE FROM intent_leads WHERE campaign_id=? AND source_id=?", (campaign_id, source_id))
            c.execute("DELETE FROM intent_logs WHERE campaign_id=? AND source_id=?", (campaign_id, source_id))
        else:
            c.execute("DELETE FROM intent_runs WHERE campaign_id=?", (campaign_id,))
            c.execute("DELETE FROM intent_leads WHERE campaign_id=?", (campaign_id,))
            c.execute("DELETE FROM intent_logs WHERE campaign_id=?", (campaign_id,))


# ---------- campaigns（替代 campaigns.json） ----------

def upsert_campaign(campaign: dict[str, Any]) -> None:
    cid = campaign.get("id")
    if not cid:
        return
    raw = json.dumps(campaign, ensure_ascii=False, default=str)
    with _LOCK, _conn() as c:
        c.execute(
            """
            INSERT INTO intent_campaigns
                (id, name, emoji, description, project_id, vocab_id, enabled,
                 created_at, config_json, raw_json, updated_at, owner_id)
            VALUES (?,?,?,?,?,?,?,?,?,?, datetime('now','localtime'), ?)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              emoji=excluded.emoji,
              description=excluded.description,
              project_id=excluded.project_id,
              vocab_id=excluded.vocab_id,
              enabled=excluded.enabled,
              config_json=excluded.config_json,
              raw_json=excluded.raw_json,
              updated_at=datetime('now','localtime')
            """,
            (
                cid,
                str(campaign.get("name") or ""),
                str(campaign.get("emoji") or ""),
                str(campaign.get("description") or ""),
                str(campaign.get("project_id") or ""),
                str(campaign.get("vocab_id") or ""),
                1 if campaign.get("enabled", True) else 0,
                str(campaign.get("created_at") or ""),
                json.dumps(campaign.get("config") or {}, ensure_ascii=False, default=str),
                raw,
                str(campaign.get("owner_id") or "admin"),
            ),
        )


def delete_campaign(campaign_id: str) -> None:
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM intent_campaigns WHERE id=?", (campaign_id,))


def list_campaigns(owner_id: str | None = None) -> list[dict[str, Any]]:
    with _conn() as c:
        if owner_id:
            rows = c.execute("SELECT raw_json FROM intent_campaigns WHERE owner_id=? ORDER BY created_at", (owner_id,)).fetchall()
        else:
            rows = c.execute("SELECT raw_json FROM intent_campaigns ORDER BY created_at").fetchall()
    out = []
    for r in rows:
        try:
            d = json.loads(r["raw_json"])
            if isinstance(d, dict):
                out.append(d)
        except Exception:
            pass
    return out


def get_campaign(campaign_id: str) -> dict[str, Any] | None:
    with _conn() as c:
        r = c.execute("SELECT raw_json FROM intent_campaigns WHERE id=?", (campaign_id,)).fetchone()
    if not r:
        return None
    try:
        d = json.loads(r["raw_json"])
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def migrate_campaigns_json(path: str) -> int:
    """从 campaigns.json 导入所有 campaign。返回导入条数。"""
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return 0
    items = (data or {}).get("campaigns") or []
    if not isinstance(items, list):
        return 0
    init_db()
    n = 0
    for it in items:
        if isinstance(it, dict) and it.get("id"):
            upsert_campaign(it)
            n += 1
    return n


# ---------- feedback（替代 record_feedback_<source>.json） ----------

def _b2i(v: Any) -> int | None:
    if v is None:
        return None
    return 1 if v else 0


def _i2b(v: Any) -> bool | None:
    if v is None:
        return None
    return bool(v)


def upsert_feedback(
    campaign_id: str,
    source_id: str,
    record_key: str,
    *,
    user_found: Any = None,
    has_replied: Any = None,
    converted: Any = None,
    snapshot: dict[str, Any] | None = None,
    updated_at: str = "",
) -> None:
    if not campaign_id or not source_id or not record_key:
        return
    with _LOCK, _conn() as c:
        c.execute(
            """
            INSERT INTO intent_feedback
                (campaign_id, source_id, record_key, user_found, has_replied, converted, snapshot_json, updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(campaign_id, source_id, record_key) DO UPDATE SET
              user_found=COALESCE(excluded.user_found, intent_feedback.user_found),
              has_replied=COALESCE(excluded.has_replied, intent_feedback.has_replied),
              converted=COALESCE(excluded.converted, intent_feedback.converted),
              snapshot_json=excluded.snapshot_json,
              updated_at=excluded.updated_at
            """,
            (
                campaign_id,
                source_id,
                record_key,
                _b2i(user_found) if user_found is not None else None,
                _b2i(has_replied) if has_replied is not None else None,
                _b2i(converted) if converted is not None else None,
                json.dumps(snapshot or {}, ensure_ascii=False, default=str),
                updated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )


def list_feedback(campaign_id: str, source_id: str = "") -> dict[str, dict[str, Any]]:
    where = ["campaign_id=?"]
    args: list[Any] = [campaign_id]
    if source_id:
        where.append("source_id=?")
        args.append(source_id)
    with _conn() as c:
        rows = c.execute(
            f"SELECT record_key, source_id, user_found, has_replied, converted, snapshot_json, updated_at "
            f"FROM intent_feedback WHERE {' AND '.join(where)}",
            args,
        ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        try:
            snap = json.loads(r["snapshot_json"] or "{}")
        except Exception:
            snap = {}
        out[r["record_key"]] = {
            "user_found": _i2b(r["user_found"]),
            "has_replied": _i2b(r["has_replied"]),
            "converted": _i2b(r["converted"]),
            "snapshot": snap,
            "updated_at": r["updated_at"] or "",
            "source_id": r["source_id"],
        }
    return out


def delete_feedback(campaign_id: str, source_id: str = "", record_key: str = "") -> None:
    where = ["campaign_id=?"]
    args: list[Any] = [campaign_id]
    if source_id:
        where.append("source_id=?")
        args.append(source_id)
    if record_key:
        where.append("record_key=?")
        args.append(record_key)
    with _LOCK, _conn() as c:
        c.execute(f"DELETE FROM intent_feedback WHERE {' AND '.join(where)}", args)


def migrate_feedback_json(path: str, campaign_id: str, source_id: str) -> int:
    """从 record_feedback_*.json 导入。"""
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return 0
    records = (data or {}).get("records") or {}
    if not isinstance(records, dict):
        return 0
    init_db()
    for k, v in records.items():
        if not isinstance(v, dict):
            continue
        upsert_feedback(
            campaign_id,
            source_id,
            str(k),
            user_found=v.get("user_found"),
            has_replied=v.get("has_replied"),
            converted=v.get("converted"),
            snapshot=v.get("snapshot") or {},
            updated_at=str(v.get("updated_at") or ""),
        )
    return len(records)


def migrate_from_json(json_path: str, campaign_id: str, source_id: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0

    init_db()
    prog = data.get("progress") or {}
    upsert_run(
        campaign_id,
        source_id,
        status=data.get("status") or "idle",
        high_target=int(prog.get("highTarget") or 100),
        high_count=int(prog.get("highCount") or len(data.get("high") or [])),
        medium_count=int(prog.get("mediumCount") or len(data.get("medium") or [])),
        low_count=int(prog.get("lowCount") or len(data.get("low") or [])),
        possible_count=int(prog.get("possibleCount") or len(data.get("possible") or [])),
        feeds_scanned=int(prog.get("feedsScanned") or 0),
        total_comments=int(prog.get("totalComments") or 0),
        round=int(prog.get("round") or 0),
        current_post=str(prog.get("currentPost") or ""),
        update_time=str(data.get("updateTime") or ""),
    )
    n = 0
    for level in ("high", "medium", "low", "possible", "scanned"):
        items = data.get(level) or []
        if items:
            n += replace_leads(campaign_id, source_id, level, items)
    for line in data.get("logs") or []:
        # 旧格式 "[HH:MM:SS] msg"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msg = str(line)
        if len(msg) >= 11 and msg.startswith("[") and "]" in msg:
            ts_short = msg[1:9]  # HH:MM:SS
            today = datetime.now().strftime("%Y-%m-%d")
            ts = f"{today} {ts_short}:00"
            msg = msg.split("]", 1)[1].strip()
        append_log(campaign_id, source_id, ts, msg)
    return n
