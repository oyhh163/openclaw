"""词库中心 · SQLite 存储"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.Lock()


def db_path() -> str:
    custom = os.environ.get("OPENCLAW_VOCAB_DB", "").strip()
    if custom:
        root = os.path.dirname(custom)
        if root:
            os.makedirs(root, exist_ok=True)
        return custom
    data_root = os.environ.get(
        "OPENCLAW_DATA_DIR", os.path.expanduser("~/.openclaw/data")
    )
    os.makedirs(data_root, exist_ok=True)
    return os.path.join(data_root, "vocab.db")


DB_PATH = db_path


@contextmanager
def _conn():
    c = sqlite3.connect(db_path(), timeout=10, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS vocabs (
    id              TEXT PRIMARY KEY,
    raw_json        TEXT NOT NULL,
    owner           TEXT NOT NULL DEFAULT '',
    account_id      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS vocab_audit (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    time            TEXT NOT NULL,
    action          TEXT NOT NULL,
    vocab_id        TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT '',
    note            TEXT NOT NULL DEFAULT '',
    old_data_json   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_vocab_audit_vid ON vocab_audit(vocab_id, id DESC);
CREATE TABLE IF NOT EXISTS vocab_meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL DEFAULT ''
);
"""


def _meta_get(key: str, default: str = "") -> str:
    with _conn() as c:
        row = c.execute("SELECT value FROM vocab_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _meta_set(key: str, value: str) -> None:
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO vocab_meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def init_db() -> None:
    with _LOCK, _conn() as c:
        c.executescript(_SCHEMA)


def list_vocab_ids() -> list[str]:
    init_db()
    with _conn() as c:
        rows = c.execute("SELECT id FROM vocabs ORDER BY id").fetchall()
    return [r["id"] for r in rows]


def vocab_exists(vocab_id: str) -> bool:
    init_db()
    with _conn() as c:
        row = c.execute("SELECT 1 FROM vocabs WHERE id=?", (vocab_id,)).fetchone()
    return row is not None


def get_vocab(vocab_id: str) -> dict[str, Any] | None:
    init_db()
    with _conn() as c:
        row = c.execute("SELECT raw_json FROM vocabs WHERE id=?", (vocab_id,)).fetchone()
    if not row:
        return None
    try:
        data = json.loads(row["raw_json"])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def upsert_vocab(
    vocab_id: str,
    data: dict[str, Any],
    *,
    owner: str = "",
    account_id: str = "",
    overwrite: bool = False,
) -> bool:
    """写入词库，返回是否新建。"""
    init_db()
    vid = (vocab_id or "").strip()
    if not vid:
        raise ValueError("词库 ID 不能为空")
    body = dict(data or {})
    owner = (owner or body.get("owner") or "").strip()
    account_id = (account_id or body.get("account_id") or "").strip()
    if owner:
        body["owner"] = owner
    if account_id:
        body["account_id"] = account_id
    raw = json.dumps(body, ensure_ascii=False)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK, _conn() as c:
        exists = c.execute("SELECT 1 FROM vocabs WHERE id=?", (vid,)).fetchone()
        if exists and not overwrite:
            raise ValueError(f"词库已存在: {vid}")
        if exists:
            c.execute(
                "UPDATE vocabs SET raw_json=?, owner=?, account_id=?, updated_at=? WHERE id=?",
                (raw, owner, account_id, now, vid),
            )
            return False
        c.execute(
            "INSERT INTO vocabs(id,raw_json,owner,account_id,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (vid, raw, owner, account_id, now, now),
        )
        return True


def delete_vocab(vocab_id: str) -> dict[str, Any] | None:
    init_db()
    old = get_vocab(vocab_id)
    if old is None:
        return None
    with _LOCK, _conn() as c:
        c.execute("DELETE FROM vocabs WHERE id=?", (vocab_id,))
    return old


def append_audit(
    action: str,
    vocab_id: str,
    *,
    source: str = "",
    note: str = "",
    old_data: dict | None = None,
) -> None:
    init_db()
    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")
    old_json = json.dumps(old_data, ensure_ascii=False) if old_data else ""
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO vocab_audit(time,action,vocab_id,source,note,old_data_json) "
            "VALUES(?,?,?,?,?,?)",
            (now, action, vocab_id, source or "unknown", note or "", old_json),
        )


def list_audit(vocab_id: str | None = None) -> list[dict[str, Any]]:
    init_db()
    with _conn() as c:
        if vocab_id:
            rows = c.execute(
                "SELECT * FROM vocab_audit WHERE vocab_id IN (?, '__all__') ORDER BY id",
                (vocab_id,),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM vocab_audit ORDER BY id").fetchall()
    out = []
    for r in rows:
        item = dict(r)
        if item.get("old_data_json"):
            try:
                item["old_data"] = json.loads(item["old_data_json"])
            except Exception:
                item["old_data"] = None
        out.append(item)
    return out


def get_recover_data(vocab_id: str) -> dict[str, Any] | None:
    init_db()
    with _conn() as c:
        rows = c.execute(
            "SELECT old_data_json FROM vocab_audit "
            "WHERE vocab_id=? AND old_data_json != '' ORDER BY id DESC LIMIT 20",
            (vocab_id,),
        ).fetchall()
    for r in rows:
        try:
            data = json.loads(r["old_data_json"])
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


def _import_json_file(path: str, vocab_id: str) -> bool:
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False
        owner = (data.get("owner") or "").strip()
        account_id = (data.get("account_id") or "").strip()
        upsert_vocab(
            vocab_id,
            data,
            owner=owner,
            account_id=account_id,
            overwrite=vocab_exists(vocab_id),
        )
        return True
    except Exception:
        return False


def migrate_from_directories(*dirs: str) -> int:
    """从 JSON 目录导入词库（幂等，已存在则更新）。"""
    init_db()
    count = 0
    seen: set[str] = set()
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json") or fn.startswith("_"):
                continue
            if fn == "vocab_log.json":
                continue
            vid = fn[:-5]
            if vid in seen:
                continue
            seen.add(vid)
            if _import_json_file(os.path.join(d, fn), vid):
                count += 1
    return count


def migrate_audit_log(log_path: str) -> int:
    init_db()
    if not os.path.isfile(log_path):
        return 0
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            log = json.load(f)
    except Exception:
        return 0
    n = 0
    for e in log.get("entries") or []:
        if not isinstance(e, dict):
            continue
        old_data = e.get("old_data")
        append_audit(
            e.get("action") or "unknown",
            e.get("vocab_id") or "",
            source=e.get("source") or "",
            note=e.get("note") or "",
            old_data=old_data if isinstance(old_data, dict) else None,
        )
        n += 1
    return n


def auto_migrate_legacy() -> dict[str, int]:
    """首次启动时从 JSON 文件目录迁移到 SQLite。"""
    init_db()
    if _meta_get("json_migrated") == "1":
        return {"vocabs": 0, "audit": 0, "skipped": True}
    legacy_code = os.path.join(_HERE)
    legacy_data = os.path.expanduser("~/.openclaw/data/vocab")
    n = migrate_from_directories(legacy_data, legacy_code)
    audit_n = 0
    for lp in (
        os.path.join(legacy_data, "vocab_log.json"),
        os.path.join(legacy_code, "vocab_log.json"),
    ):
        if os.path.isfile(lp):
            audit_n += migrate_audit_log(lp)
            break
    _meta_set("json_migrated", "1")
    _meta_set("migrated_at", datetime.now().isoformat())
    return {"vocabs": n, "audit": audit_n, "skipped": False}
