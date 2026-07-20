"""用户认证 · SQLite 存储"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from centers.common.db import connect, db_file, lock_for

_PATH = db_file("auth")
_LOCK = lock_for(_PATH)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              TEXT PRIMARY KEY,
    username        TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'user',
    display_name    TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL DEFAULT '',
    last_login      TEXT
);
CREATE TABLE IF NOT EXISTS auth_meta (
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
        row = c.execute("SELECT value FROM auth_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _meta_set(key: str, value: str) -> None:
    init_db()
    with _LOCK, connect(_PATH) as c:
        c.execute(
            "INSERT INTO auth_meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def is_init_done() -> bool:
    return _meta_get("init_done") == "1"


def set_init_done() -> None:
    _meta_set("init_done", "1")


def load_all() -> dict[str, dict[str, Any]]:
    init_db()
    out: dict[str, dict[str, Any]] = {}
    with connect(_PATH) as c:
        rows = c.execute("SELECT * FROM users").fetchall()
    for row in rows:
        out[row["id"]] = {
            "username": row["username"],
            "password_hash": row["password_hash"],
            "role": row["role"],
            "display_name": row["display_name"],
            "status": row["status"],
            "created_at": row["created_at"],
            "last_login": row["last_login"],
        }
    return out


def upsert_user(uid: str, user: dict[str, Any]) -> None:
    init_db()
    with _LOCK, connect(_PATH) as c:
        c.execute(
            "INSERT INTO users(id,username,password_hash,role,display_name,status,created_at,last_login) "
            "VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "username=excluded.username, password_hash=excluded.password_hash, role=excluded.role, "
            "display_name=excluded.display_name, status=excluded.status, "
            "created_at=excluded.created_at, last_login=excluded.last_login",
            (
                uid,
                user.get("username") or "",
                user.get("password_hash") or "",
                user.get("role") or "user",
                user.get("display_name") or "",
                user.get("status") or "active",
                user.get("created_at") or datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                user.get("last_login"),
            ),
        )


def delete_user(uid: str) -> None:
    init_db()
    with _LOCK, connect(_PATH) as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))


def migrate_from_json(json_path: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    users = data.get("users") or {}
    if not isinstance(users, dict):
        return 0
    for uid, user in users.items():
        if isinstance(user, dict):
            upsert_user(uid, user)
    if data.get("init_done"):
        set_init_done()
    return len(users)
