"""项目中心 · SQLite 存储"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from centers.common.db import connect, db_file, lock_for

_PATH = db_file("projects")
_LOCK = lock_for(_PATH)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id              TEXT PRIMARY KEY,
    raw_json        TEXT NOT NULL,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""


def init_db() -> None:
    with _LOCK, connect(_PATH) as c:
        c.executescript(_SCHEMA)


def load_all() -> dict[str, Any]:
    init_db()
    out: dict[str, Any] = {}
    with connect(_PATH) as c:
        rows = c.execute("SELECT id, raw_json FROM projects").fetchall()
    for row in rows:
        try:
            data = json.loads(row["raw_json"])
            if isinstance(data, dict):
                out[row["id"]] = data
        except Exception:
            continue
    return out


def save_all(projects: dict[str, Any]) -> None:
    init_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK, connect(_PATH) as c:
        existing = {r["id"] for r in c.execute("SELECT id FROM projects").fetchall()}
        incoming = set(projects or {})
        for pid in existing - incoming:
            c.execute("DELETE FROM projects WHERE id=?", (pid,))
        for pid, data in (projects or {}).items():
            if not isinstance(data, dict):
                continue
            raw = json.dumps(data, ensure_ascii=False)
            c.execute(
                "INSERT INTO projects(id,raw_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET raw_json=excluded.raw_json, updated_at=excluded.updated_at",
                (pid, raw, now),
            )


def migrate_from_json(json_path: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    with open(json_path, "r", encoding="utf-8") as f:
        projects = json.load(f)
    if not isinstance(projects, dict):
        return 0
    save_all(projects)
    return len(projects)
