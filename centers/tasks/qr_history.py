"""登录扫码截图历史索引与查询。"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
QR_CACHE_DIR = os.path.join(WORKSPACE, "centers", "tasks", "qr_cache")
HISTORY_FILE = os.path.join(WORKSPACE, "centers", "tasks", "qr_history.json")
MAX_ENTRIES = 500

_lock = threading.Lock()
_fname_re = re.compile(r"^login_(?P<key>.+)_(?P<ts>\d{8}_\d{6})\.png$", re.I)


def _ensure_dirs() -> None:
    os.makedirs(QR_CACHE_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)


def _load_index() -> list[dict[str, Any]]:
    _ensure_dirs()
    if not os.path.isfile(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict) and isinstance(raw.get("entries"), list):
            return raw["entries"]
    except Exception:
        pass
    return []


def _save_index(entries: list[dict[str, Any]]) -> None:
    _ensure_dirs()
    payload = {"updated_at": datetime.now().isoformat(timespec="seconds"), "entries": entries[-MAX_ENTRIES:]}
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _parse_file_ts(filename: str) -> str:
    m = _fname_re.match(filename or "")
    if not m:
        return ""
    raw = m.group("ts")
    try:
        dt = datetime.strptime(raw, "%Y%m%d_%H%M%S")
        return dt.isoformat(timespec="seconds")
    except ValueError:
        return raw


def _file_account_key(filename: str) -> str:
    m = _fname_re.match(filename or "")
    return m.group("key") if m else ""


def record_shot(
    *,
    platform: str,
    account_id: str,
    task_id: str,
    account_key: str,
    filename: str,
    qr_detected: bool | None = None,
    url: str = "",
) -> dict[str, Any]:
    """登记一次截图（文件已写入 qr_cache）。"""
    entry = {
        "file": filename,
        "platform": platform or "",
        "account_id": account_id or "",
        "task_id": task_id or "",
        "account_key": account_key or "",
        "qr_detected": qr_detected,
        "url": url or "",
        "created_at": _parse_file_ts(filename) or datetime.now().isoformat(timespec="seconds"),
    }
    with _lock:
        entries = _load_index()
        if not any(x.get("file") == filename for x in entries):
            entries.append(entry)
        _save_index(entries)
    return entry


def _scan_files_for_account(account_key: str) -> list[dict[str, Any]]:
    if not account_key or not os.path.isdir(QR_CACHE_DIR):
        return []
    prefix = f"login_{account_key}_"
    out: list[dict[str, Any]] = []
    for fname in os.listdir(QR_CACHE_DIR):
        if not fname.startswith(prefix) or not fname.endswith(".png"):
            continue
        fpath = os.path.join(QR_CACHE_DIR, fname)
        if not os.path.isfile(fpath):
            continue
        out.append(
            {
                "file": fname,
                "account_key": account_key,
                "created_at": _parse_file_ts(fname),
                "size": os.path.getsize(fpath),
            }
        )
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out


def list_shots(
    *,
    platform: str = "",
    account_id: str = "",
    account_key: str = "",
    task_id: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """按账号返回截图历史（新→旧）。"""
    limit = max(1, min(int(limit or 30), 100))
    account_key = account_key or ""

    with _lock:
        entries = _load_index()

    matched = [
        e
        for e in entries
        if e.get("account_key") == account_key
        or (platform and e.get("platform") == platform and e.get("account_id") == account_id)
    ]

    if not matched and account_key:
        matched = _scan_files_for_account(account_key)

    if task_id:
        matched = [e for e in matched if not e.get("task_id") or e.get("task_id") == task_id]

    matched.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    shots = matched[:limit]

    for item in shots:
        fname = item.get("file", "")
        fpath = os.path.join(QR_CACHE_DIR, fname)
        item["url_path"] = f"/api/centers/account/qr?file={fname}"
        item["exists"] = os.path.isfile(fpath)
        if item.get("exists"):
            item["size"] = os.path.getsize(fpath)

    return {
        "success": True,
        "count": len(shots),
        "account_key": account_key,
        "platform": platform,
        "account_id": account_id,
        "shots": shots,
    }
