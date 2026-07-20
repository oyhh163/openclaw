"""内容生产日志 · SQLite 存储"""
from __future__ import annotations

import json
import os
from typing import Any

from centers.common.db import connect, db_file, lock_for

_PATH = db_file("content")
_LOCK = lock_for(_PATH)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS content_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_json        TEXT NOT NULL
);
"""


def init_db() -> None:
    with _LOCK, connect(_PATH) as c:
        c.executescript(_SCHEMA)


def load_records() -> list[dict[str, Any]]:
    init_db()
    out: list[dict[str, Any]] = []
    with connect(_PATH) as c:
        rows = c.execute("SELECT raw_json FROM content_log ORDER BY id").fetchall()
    for row in rows:
        try:
            item = json.loads(row["raw_json"])
            if isinstance(item, dict):
                out.append(item)
        except Exception:
            continue
    return out


def save_records(records: list[dict[str, Any]]) -> None:
    init_db()
    with _LOCK, connect(_PATH) as c:
        c.execute("DELETE FROM content_log")
        for item in records or []:
            if isinstance(item, dict):
                c.execute(
                    "INSERT INTO content_log(raw_json) VALUES(?)",
                    (json.dumps(item, ensure_ascii=False),),
                )


def migrate_from_json(json_path: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    with open(json_path, "r", encoding="utf-8") as f:
        records = json.load(f)
    if not isinstance(records, list):
        return 0
    save_records(records)
    return len(records)
