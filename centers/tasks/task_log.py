"""
任务执行日志
==============
记录任务从开启、排队、执行到成功/失败的每一步，供 API 与 UI 展示。

写入：优先追加 JSONL（不阻塞）；周期性合并到 JSON 供查询。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from typing import Any

_LOG_DIR = os.path.dirname(os.path.abspath(__file__))
_LOG_FILE = os.path.join(_LOG_DIR, "task_execution_log.json")
_LOG_JSONL = os.path.join(_LOG_DIR, "task_execution_log.jsonl")
_MAX_ENTRIES = 500
_MAX_EXTRA_STR = 2000
_TAIL_READ_BYTES = 512 * 1024
_lock = threading.Lock()


def _sanitize_extra(extra: dict | None) -> dict | None:
    """去掉超大字段（如 qr_base64），避免日志文件膨胀拖慢读写。"""
    if not extra:
        return extra
    clean: dict[str, Any] = {}
    for k, v in extra.items():
        if k == "qr_base64":
            continue
        if isinstance(v, str) and len(v) > _MAX_EXTRA_STR:
            clean[k] = v[:_MAX_EXTRA_STR] + "…(truncated)"
        elif isinstance(v, (dict, list)):
            try:
                raw = json.dumps(v, ensure_ascii=False)
                if len(raw) > _MAX_EXTRA_STR:
                    clean[k] = {"_truncated": True, "preview": raw[:_MAX_EXTRA_STR]}
                else:
                    clean[k] = v
            except Exception:
                clean[k] = str(v)[:_MAX_EXTRA_STR]
        else:
            clean[k] = v
    return clean


def _strip_bloat(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for e in entries:
        row = dict(e)
        extra = row.get("extra")
        if isinstance(extra, dict) and "qr_base64" in extra:
            extra = dict(extra)
            extra.pop("qr_base64", None)
            row["extra"] = extra
        out.append(row)
    return out


def _load_json() -> list[dict[str, Any]]:
    if not os.path.exists(_LOG_FILE):
        return []
    try:
        with open(_LOG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        entries = data if isinstance(data, list) else []
        return entries[-_MAX_ENTRIES:]
    except Exception:
        return []


def _load_jsonl() -> list[dict[str, Any]]:
    return _read_jsonl_tail(max_bytes=None)


def _read_jsonl_tail(*, max_bytes: int | None = _TAIL_READ_BYTES) -> list[dict[str, Any]]:
    """只读 JSONL 尾部，避免大文件全量解析（增量查询 / 轮询）。"""
    if not os.path.exists(_LOG_JSONL):
        return []
    rows: list[dict[str, Any]] = []
    try:
        with open(_LOG_JSONL, "rb") as f:
            if max_bytes is None:
                data = f.read().decode("utf-8", errors="replace")
            else:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                if size <= 0:
                    return []
                read_from = max(0, size - max_bytes)
                f.seek(read_from)
                data = f.read().decode("utf-8", errors="replace")
                if read_from > 0:
                    data = data.split("\n", 1)[-1]
        for line in data.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        return []
    return rows


def _load_merged(*, jsonl_tail_only: bool = False) -> list[dict[str, Any]]:
    json_part = _load_json()
    jsonl_part = _read_jsonl_tail() if jsonl_tail_only else _load_jsonl_full()
    merged = json_part + jsonl_part
    merged.sort(key=lambda e: e.get("ts") or "")
    return merged[-_MAX_ENTRIES:]


def _load_jsonl_full() -> list[dict[str, Any]]:
    if not os.path.exists(_LOG_JSONL):
        return []
    rows: list[dict[str, Any]] = []
    try:
        with open(_LOG_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        return []
    return rows


def _matches(
    e: dict[str, Any],
    *,
    platform: str | None,
    account_id: str | None,
    task_id: str | None,
) -> bool:
    if platform and e.get("platform") != platform:
        return False
    if account_id and e.get("account_id") != account_id:
        return False
    if task_id and e.get("task_id") != task_id:
        return False
    return True


def _save(entries: list[dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(_LOG_FILE), exist_ok=True)
    trimmed = _strip_bloat(entries[-_MAX_ENTRIES:])
    with open(_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, ensure_ascii=False, indent=2)
    try:
        if os.path.exists(_LOG_JSONL):
            os.remove(_LOG_JSONL)
    except Exception:
        pass


def compact_log_file() -> dict[str, Any]:
    """清理历史日志中的超大字段并压缩体积。"""
    with _lock:
        before = (os.path.getsize(_LOG_FILE) if os.path.exists(_LOG_FILE) else 0) + (
            os.path.getsize(_LOG_JSONL) if os.path.exists(_LOG_JSONL) else 0
        )
        entries = _load_merged()
        _save(entries)
        after = os.path.getsize(_LOG_FILE) if os.path.exists(_LOG_FILE) else 0
    return {"before_bytes": before, "after_bytes": after, "entries": len(entries)}


def append(
    platform: str,
    account_id: str,
    task_id: str,
    level: str,
    phase: str,
    message: str,
    extra: dict | None = None,
) -> dict[str, Any]:
    """追加一条任务日志。level: info | warn | error"""
    entry: dict[str, Any] = {
        "ts": datetime.now().isoformat(),
        "platform": platform,
        "account_id": account_id,
        "task_id": task_id,
        "level": level,
        "phase": phase,
        "message": message,
    }
    if extra:
        entry["extra"] = _sanitize_extra(extra)

    line = f"[task:{task_id}] [{phase}] {message}"
    print(f"[TaskLog] {line}", flush=True)

    os.makedirs(os.path.dirname(_LOG_JSONL), exist_ok=True)
    try:
        with open(_LOG_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            f.flush()
    except Exception as exc:
        print(f"[TaskLog] jsonl append failed: {exc}", flush=True)

    return entry


def query(
    platform: str | None = None,
    account_id: str | None = None,
    task_id: str | None = None,
    limit: int = 50,
    since: str | None = None,
) -> dict[str, Any]:
    """按条件查询日志。since 存在时只读 JSONL 尾部，供前端流式增量刷新。"""
    safe_limit = max(1, min(int(limit or 50), 500))

    if since:
        if _lock.acquire(timeout=0.05):
            try:
                tail_rows = _read_jsonl_tail()
            finally:
                _lock.release()
        else:
            tail_rows = _read_jsonl_tail()
        matched = [
            e
            for e in tail_rows
            if _matches(e, platform=platform, account_id=account_id, task_id=task_id)
            and (e.get("ts") or "") > since
        ]
        if not matched:
            # compact 后旧条目可能在 json 中，仅增量失败时再读 json 尾部
            json_rows = _load_json()
            matched = [
                e
                for e in json_rows
                if _matches(e, platform=platform, account_id=account_id, task_id=task_id)
                and (e.get("ts") or "") > since
            ]
        matched.sort(key=lambda e: e.get("ts") or "")
        if safe_limit > 0:
            matched = matched[-safe_limit:]
        return {"logs": matched, "count": len(matched), "incremental": True}

    if _lock.acquire(timeout=0.15):
        try:
            entries = _load_merged(jsonl_tail_only=True)
        finally:
            _lock.release()
    else:
        entries = _load_merged(jsonl_tail_only=True)

    filtered: list[dict[str, Any]] = []
    for e in reversed(entries):
        if not _matches(e, platform=platform, account_id=account_id, task_id=task_id):
            continue
        filtered.append(e)
        if len(filtered) >= safe_limit:
            break

    filtered.sort(key=lambda e: e.get("ts") or "")
    return {"logs": filtered, "count": len(filtered), "incremental": False}
