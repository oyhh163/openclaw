"""OpenClaw 本地密钥加载器。

优先级：已加载 secrets 文件 > 进程环境变量。
Linux 部署默认读 ``/etc/openclaw/secrets.env``；本地开发读 ``~/.openclaw/secrets.env``。
"""

from __future__ import annotations

import os
from pathlib import Path

_CACHE: dict[str, str] = {}
_LOADED = False


def _candidate_paths() -> list[Path]:
    paths: list[Path] = []
    custom = os.environ.get("OPENCLAW_SECRETS_FILE", "").strip()
    if custom:
        paths.append(Path(custom).expanduser())
    paths.extend(
        [
            Path("/etc/openclaw/secrets.env"),
            Path.home() / ".openclaw" / "secrets.env",
        ]
    )
    return paths


def _load() -> None:
    global _LOADED
    if _LOADED:
        return
    for path in _candidate_paths():
        if not path.is_file():
            continue
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                key, _, value = stripped.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key:
                    _CACHE[key] = value
        except OSError:
            continue
    _LOADED = True


def get(key: str, default: str | None = None) -> str | None:
    """读取密钥或配置项。"""
    _load()
    cached = _CACHE.get(key)
    if cached not in (None, ""):
        return cached
    env_value = os.environ.get(key)
    if env_value not in (None, ""):
        return env_value
    return default


def reload() -> None:
    """重新加载 secrets 文件（测试或热更新用）。"""
    global _LOADED
    _CACHE.clear()
    _LOADED = False
    _load()
