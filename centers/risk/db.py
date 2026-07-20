"""风控规则 · SQLite 存储

统一包格式 (schema_version=1.0):
{
  "schema_version": "1.0",
  "platform": "xiaohongshu",
  "label": "小红书",
  "version": "1.1",
  "browser": {...},
  "comment": {...},
  "interaction": {...},
  "cooldown_map": {
    "<code>": {
      "type": "ban|block|mild",
      "desc": "说明",
      "cooldown_hours": 1.0,
      "cooldown_seconds": 3600,
      "name": "展示名",
      "level": "轻度|中度|重度"
    }
  },
  "api_quota": {...},
  "time_windows": {...},
  "rate_limit": {...}
}
"""
from __future__ import annotations

import importlib
import json
import os
from copy import deepcopy
from datetime import datetime
from typing import Any

from centers.common.db import connect, db_file, lock_for

_PATH = db_file("risk")
_LOCK = lock_for(_PATH)
SCHEMA_VERSION = "1.0"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_platform_rules (
    platform        TEXT PRIMARY KEY,
    label           TEXT NOT NULL DEFAULT '',
    schema_version  TEXT NOT NULL DEFAULT '1.0',
    version         TEXT NOT NULL DEFAULT '1.0',
    package_json    TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'db',
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS risk_meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL DEFAULT ''
);
"""

_PLATFORM_LABELS = {
    "xiaohongshu": "小红书",
    "douyin": "抖音",
}


def init_db() -> None:
    with _LOCK, connect(_PATH) as c:
        c.executescript(_SCHEMA)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_cooldown_entry(code: str, raw: dict[str, Any]) -> dict[str, Any]:
    item = dict(raw or {})
    if "seconds" in item and "cooldown_seconds" not in item:
        item["cooldown_seconds"] = int(item["seconds"])
    if "cooldown_hours" in item and "cooldown_seconds" not in item:
        try:
            h = float(item["cooldown_hours"])
            item["cooldown_seconds"] = -1 if h < 0 or item.get("type") == "ban" else int(h * 3600)
        except (TypeError, ValueError):
            pass
    if "cooldown" in item and "cooldown_seconds" not in item:
        try:
            item["cooldown_seconds"] = int(item["cooldown"])
        except (TypeError, ValueError):
            pass
    if "cooldown_seconds" in item and "cooldown_hours" not in item:
        sec = int(item["cooldown_seconds"])
        item["cooldown_hours"] = -1 if sec < 0 else round(sec / 3600.0, 4)
    item.setdefault("type", "mild")
    item.setdefault("desc", item.get("name") or str(code))
    item.setdefault("name", item.get("desc") or str(code))
    item.setdefault("level", item.get("level") or "")
    return item


def normalize_cooldown_map(raw: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for code, val in (raw or {}).items():
        if isinstance(val, dict):
            out[str(code)] = normalize_cooldown_entry(str(code), val)
    return out


def build_package(
    platform: str,
    *,
    label: str = "",
    version: str = "1.0",
    browser: dict | None = None,
    comment: dict | None = None,
    interaction: dict | None = None,
    cooldown_map: dict | None = None,
    api_quota: dict | None = None,
    time_windows: dict | None = None,
    rate_limit: dict | None = None,
    source: str = "db",
) -> dict[str, Any]:
    plat = (platform or "").strip().lower()
    return {
        "schema_version": SCHEMA_VERSION,
        "platform": plat,
        "label": label or _PLATFORM_LABELS.get(plat, plat),
        "version": str(version or "1.0"),
        "browser": dict(browser or {}),
        "comment": dict(comment or {}),
        "interaction": dict(interaction or {}),
        "cooldown_map": normalize_cooldown_map(cooldown_map),
        "api_quota": dict(api_quota or {}),
        "time_windows": dict(time_windows or {}),
        "rate_limit": dict(rate_limit or {}),
        "source": source,
        "updated_at": _now(),
    }


def merge_packages(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for key in ("browser", "comment", "interaction", "api_quota", "time_windows", "rate_limit"):
        if overlay.get(key):
            merged = dict(out.get(key) or {})
            merged.update(overlay[key])
            out[key] = merged
    if overlay.get("cooldown_map"):
        cm = dict(out.get("cooldown_map") or {})
        cm.update(normalize_cooldown_map(overlay["cooldown_map"]))
        out["cooldown_map"] = cm
    for k in ("label", "version", "source"):
        if overlay.get(k):
            out[k] = overlay[k]
    out["updated_at"] = _now()
    return out


def save_package(platform: str, package: dict[str, Any], *, source: str = "db") -> None:
    init_db()
    plat = (platform or package.get("platform") or "").strip().lower()
    if not plat:
        raise ValueError("缺少 platform")
    pkg = build_package(
        plat,
        label=str(package.get("label") or ""),
        version=str(package.get("version") or "1.0"),
        browser=package.get("browser"),
        comment=package.get("comment"),
        interaction=package.get("interaction"),
        cooldown_map=package.get("cooldown_map"),
        api_quota=package.get("api_quota"),
        time_windows=package.get("time_windows"),
        rate_limit=package.get("rate_limit"),
        source=source or str(package.get("source") or "db"),
    )
    raw = json.dumps(pkg, ensure_ascii=False)
    now = _now()
    with _LOCK, connect(_PATH) as c:
        c.execute(
            "INSERT INTO risk_platform_rules(platform,label,schema_version,version,package_json,source,updated_at) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(platform) DO UPDATE SET "
            "label=excluded.label, schema_version=excluded.schema_version, version=excluded.version, "
            "package_json=excluded.package_json, source=excluded.source, updated_at=excluded.updated_at",
            (plat, pkg["label"], SCHEMA_VERSION, pkg["version"], raw, pkg["source"], now),
        )


def get_package(platform: str) -> dict[str, Any] | None:
    init_db()
    plat = (platform or "").strip().lower()
    with connect(_PATH) as c:
        row = c.execute(
            "SELECT package_json FROM risk_platform_rules WHERE platform=?", (plat,)
        ).fetchone()
    if not row:
        return None
    try:
        data = json.loads(row["package_json"])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def list_platforms() -> list[str]:
    init_db()
    with connect(_PATH) as c:
        rows = c.execute("SELECT platform FROM risk_platform_rules ORDER BY platform").fetchall()
    return [r["platform"] for r in rows]


def get_account_rules(platform: str) -> dict[str, Any] | None:
    """返回 AccountCenter 兼容形态。"""
    pkg = get_package(platform)
    if not pkg:
        return None
    return {
        "browser": pkg.get("browser") or {},
        "comment": pkg.get("comment") or {},
        "interaction": pkg.get("interaction") or {},
        "cooldown_map": pkg.get("cooldown_map") or {},
        "api_quota": pkg.get("api_quota") or {},
        "time_windows": pkg.get("time_windows") or {},
        "version": pkg.get("version") or "0",
    }


def get_cooldown_api_payload(platform: str) -> dict[str, Any]:
    """风控中心 /api/centers/cooldown/rules 响应格式。"""
    pkg = get_package(platform)
    if not pkg:
        return {"error": f"平台 {platform} 风控规则未入库"}
    rules: dict[str, Any] = {}
    for code, item in (pkg.get("cooldown_map") or {}).items():
        if not isinstance(item, dict):
            continue
        sec = item.get("cooldown_seconds")
        if sec is None and item.get("cooldown_hours") is not None:
            h = float(item["cooldown_hours"])
            sec = -1 if h < 0 else int(h * 3600)
        rules[str(code)] = {
            "seconds": sec if sec is not None else 3600,
            "name": item.get("name") or item.get("desc") or str(code),
            "level": item.get("level") or item.get("type") or "",
            "desc": item.get("desc") or "",
            "type": item.get("type") or "",
            "cooldown_hours": item.get("cooldown_hours"),
        }
    return {
        "_format_version": "2.0",
        "_platform": platform,
        "_label": pkg.get("label") or platform,
        "_schema_version": pkg.get("schema_version") or SCHEMA_VERSION,
        "rules": rules,
        "rate_limit": pkg.get("rate_limit") or pkg.get("api_quota") or {},
        "time_windows": pkg.get("time_windows") or {},
        "browser": pkg.get("browser") or {},
        "comment": pkg.get("comment") or {},
        "interaction": pkg.get("interaction") or {},
        "_all_platforms": list_platforms(),
    }


def get_cooldown_api_all() -> dict[str, Any]:
    plats = list_platforms()
    return {
        "_format_version": "2.0",
        "_schema_version": SCHEMA_VERSION,
        "platforms": {p: get_cooldown_api_payload(p) for p in plats},
    }


def _load_from_module(platform: str) -> dict[str, Any] | None:
    try:
        mod = importlib.import_module(f"centers.accounts.platforms.{platform}")
    except ModuleNotFoundError:
        return None
    return build_package(
        platform,
        label=getattr(mod, "PLATFORM", platform),
        version=getattr(mod, "VERSION", "1.0"),
        browser=getattr(mod, "BROWSER", {}),
        comment=getattr(mod, "COMMENT", {}),
        interaction=getattr(mod, "INTERACTION", {}),
        cooldown_map=getattr(mod, "COOLDOWN_MAP", {}),
        api_quota=getattr(mod, "API_QUOTA", {}),
        time_windows=getattr(mod, "TIME_WINDOWS", {}),
        source="module",
    )


def _overlay_config(platform: str, pkg: dict[str, Any]) -> dict[str, Any]:
    try:
        from centers.config import CONFIG_HUB
        cfg = CONFIG_HUB.register(platform)
    except Exception:
        return pkg
    overlay: dict[str, Any] = {}
    if cfg.get("cooldown_map"):
        overlay["cooldown_map"] = cfg.get("cooldown_map")
    rc = cfg.get("risk_control") or {}
    if rc:
        overlay.update({
            k: rc.get(k)
            for k in ("browser", "comment", "interaction", "time_windows")
            if rc.get(k)
        })
        if rc.get("api"):
            overlay["api_quota"] = rc.get("api")
    if overlay:
        pkg = merge_packages(pkg, overlay)
        pkg["source"] = "module+config"
    return pkg


def migrate_platform(platform: str) -> bool:
    pkg = _load_from_module(platform)
    if not pkg:
        return False
    pkg = _overlay_config(platform, pkg)
    save_package(platform, pkg, source=pkg.get("source") or "module")
    return True


def migrate_from_cooldown_json(json_path: str) -> int:
    if not os.path.isfile(json_path):
        return 0
    with open(json_path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    n = 0
    platforms = (raw.get("platforms") or {}) if isinstance(raw, dict) else {}
    for plat, block in platforms.items():
        if not isinstance(block, dict):
            continue
        existing = get_package(plat) or _load_from_module(plat) or build_package(plat)
        cm = normalize_cooldown_map(block.get("rules") or {})
        merged = merge_packages(existing, {
            "cooldown_map": cm,
            "rate_limit": block.get("rate_limit") or {},
            "time_windows": block.get("time_windows") or existing.get("time_windows"),
            "label": block.get("label") or existing.get("label"),
            "version": block.get("version") or existing.get("version"),
            "source": "cooldown_json",
        })
        save_package(plat, merged, source=merged.get("source") or "cooldown_json")
        n += 1
    return n


def migrate_all(workspace: str | None = None) -> dict[str, int]:
    ws = workspace or os.environ.get("OPENCLAW_WORKSPACE", os.path.expanduser("~/.openclaw/workspace"))
    counts = {"platforms": 0, "cooldown_json": 0}
    for plat in ("xiaohongshu", "douyin"):
        if migrate_platform(plat):
            counts["platforms"] += 1
    cj = os.path.join(ws, "xhs_ops", "cooldown_rules.json")
    counts["cooldown_json"] = migrate_from_cooldown_json(cj)
    return counts
