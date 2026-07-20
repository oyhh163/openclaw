"""OpenClaw 桌面客户端 · 统一运行时路径（内置模式 / 旧版兼容）."""
from __future__ import annotations

import os
from pathlib import Path


def is_embedded() -> bool:
    return os.environ.get("OPENCLAW_EMBEDDED", "").strip() in ("1", "true", "yes")


def data_dir() -> Path:
    """可写数据根目录。内置模式: Application Support / AppData；旧版: ~/.openclaw"""
    env = os.environ.get("OPENCLAW_DATA_DIR", "").strip()
    if env:
        p = Path(os.path.expanduser(env))
    elif is_embedded():
        if os.name == "nt":
            base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or str(Path.home())
            p = Path(base) / "智客源AI获客系统"
        else:
            p = Path.home() / "Library" / "Application Support" / "智客源AI获客系统"
    else:
        p = Path.home() / ".openclaw"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "launcher_config.json"


def log_path() -> Path:
    return data_dir() / "launcher.log"


def engine_workspace_dir() -> Path:
    """可写引擎工作区（数据库、采集数据）；代码优先从 bundled 加载。"""
    p = data_dir() / "engine" / "workspace"
    p.mkdir(parents=True, exist_ok=True)
    return p


def bundled_workspace_dir() -> Path | None:
    raw = os.environ.get("OPENCLAW_BUNDLED_WORKSPACE", "").strip()
    if raw:
        p = Path(raw)
        if p.is_dir():
            return p
    if getattr(__import__("sys"), "frozen", False):
        meipass = Path(getattr(__import__("sys"), "_MEIPASS", ""))
        for candidate in (meipass / "workspace", meipass):
            if candidate.is_dir():
                return candidate
    return None


def chrome_data_dir(platform: str) -> Path:
    p = data_dir() / "chrome_data" / platform
    p.mkdir(parents=True, exist_ok=True)
    return p


def legacy_chrome_user_data() -> Path:
    p = data_dir() / "browser" / "openclaw" / "user-data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resolve_workspace() -> str:
    """PYTHONPATH 工作区：内置模式优先 bundled 代码，数据写入 engine/workspace。"""
    env = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    if env:
        return os.path.expanduser(env)
    if is_embedded():
        os.environ.setdefault("OPENCLAW_WORKSPACE", str(engine_workspace_dir()))
        return str(engine_workspace_dir())
    legacy = Path.home() / ".openclaw" / "workspace"
    legacy.mkdir(parents=True, exist_ok=True)
    return str(legacy)


def launcher_config_json_path() -> str:
    return str(config_path())
