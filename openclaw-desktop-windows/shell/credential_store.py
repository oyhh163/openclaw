"""本地凭据存储（~/.openclaw/desktop_client_secrets.json），与 Mac 客户端一致。"""
from __future__ import annotations

import json
import os
from pathlib import Path

_ACCOUNTS = ("serverURL", "username", "authToken", "password")
_cache: dict[str, str] | None = None


def _file_path() -> Path:
    d = Path.home() / ".openclaw"
    d.mkdir(parents=True, exist_ok=True)
    return d / "desktop_client_secrets.json"


def _read_all() -> dict[str, str]:
    global _cache
    if _cache is not None:
        return _cache
    path = _file_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _cache = {k: str(v) for k, v in data.items()} if isinstance(data, dict) else {}
            return _cache
        except Exception:
            pass
    _cache = {}
    return _cache


def _write_all(data: dict[str, str]) -> None:
    global _cache
    _cache = dict(data)
    path = _file_path()
    path.write_text(json.dumps(_cache, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save(value: str, account: str) -> None:
    all_data = _read_all()
    all_data[account] = value
    _write_all(all_data)


def load(account: str) -> str | None:
    return _read_all().get(account)


def delete(account: str) -> None:
    all_data = _read_all()
    all_data.pop(account, None)
    _write_all(all_data)
