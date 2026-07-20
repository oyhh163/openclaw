"""账号中心 · SQLite 存储"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import datetime
from typing import Any

from centers.common.db import connect, db_file, lock_for

_PATH = db_file("accounts")
_LOCK = lock_for(_PATH)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_platforms (
    platform        TEXT PRIMARY KEY,
    raw_json        TEXT NOT NULL,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS account_meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL DEFAULT ''
);
"""


def init_db() -> None:
    with _LOCK, connect(_PATH) as c:
        c.executescript(_SCHEMA)


def _meta_get(key: str, default: str = "") -> str:
    init_db()
    with connect(_PATH) as c:
        row = c.execute("SELECT value FROM account_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _meta_set(key: str, value: str) -> None:
    init_db()
    with _LOCK, connect(_PATH) as c:
        c.execute(
            "INSERT INTO account_meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def load_states() -> dict[str, Any]:
    init_db()
    out: dict[str, Any] = {}
    with connect(_PATH) as c:
        rows = c.execute("SELECT platform, raw_json FROM account_platforms").fetchall()
    for row in rows:
        try:
            data = json.loads(row["raw_json"])
            if isinstance(data, dict):
                out[row["platform"]] = data
        except Exception:
            continue
    return out


def save_states(states: dict[str, Any]) -> None:
    init_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK, connect(_PATH) as c:
        for platform, data in (states or {}).items():
            if not isinstance(data, dict):
                continue
            raw = json.dumps(data, ensure_ascii=False)
            c.execute(
                "INSERT INTO account_platforms(platform,raw_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(platform) DO UPDATE SET raw_json=excluded.raw_json, updated_at=excluded.updated_at",
                (platform, raw, now),
            )


def get_operation_stats() -> dict[str, Any] | None:
    raw = _meta_get("operation_stats")
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_operation_stats(stats: dict[str, Any]) -> None:
    _meta_set("operation_stats", json.dumps(stats, ensure_ascii=False))


def migrate_from_json(json_path: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    with open(json_path, "r", encoding="utf-8") as f:
        states = json.load(f)
    if not isinstance(states, dict):
        return 0
    save_states(states)
    return len(states)


def migrate_operation_stats_from_json(json_path: str) -> bool:
    if not os.path.isfile(json_path):
        return False
    with open(json_path, "r", encoding="utf-8") as f:
        stats = json.load(f)
    if not isinstance(stats, dict):
        return False
    save_operation_stats(stats)
    return True
