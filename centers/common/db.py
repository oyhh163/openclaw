"""OpenClaw 共享 SQLite 工具"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

_LOCKS: dict[str, threading.Lock] = {}


def data_dir() -> str:
    root = os.environ.get("OPENCLAW_DATA_DIR", "").strip()
    if not root:
        root = os.path.expanduser("~/.openclaw/data")
    os.makedirs(root, exist_ok=True)
    return root


def db_file(name: str) -> str:
    if not name.endswith(".db"):
        name = f"{name}.db"
    return os.path.join(data_dir(), name)


def lock_for(path: str) -> threading.Lock:
    return _LOCKS.setdefault(path, threading.Lock())


@contextmanager
def connect(path: str, *, timeout: float = 10) -> Iterator[sqlite3.Connection]:
    root = os.path.dirname(path)
    if root:
        os.makedirs(root, exist_ok=True)
    c = sqlite3.connect(path, timeout=timeout, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()
