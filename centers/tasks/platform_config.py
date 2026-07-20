"""平台配置中心
================

集中读 `~/.openclaw/launcher_config.json` 的 `platforms` 段,
为 `installer/mac/launcher.py`、`centers/tasks/local_engine.py`、
`centers/tasks/local_runner.py` 等提供统一的配置查询接口.

设计目标:
  - 向后兼容: 旧配置 (无 `platforms` 字段) 仍能工作 (等价于只启用 xiaohongshu)
  - 单一职责: 不做 Chrome 启动、不做租约管理, 只读配置
  - 无副作用: 函数均为纯读操作 (除了 set_*, 它们显式写 PID)

向后兼容策略:
  若 `platforms` 字段缺失, 函数返回的字典包含一个 `xiaohongshu` 条目:
    {
      "enabled": True,
      "cdp_port": <config.cdp_port> (默认 9222),
      "user_data_dir": ~/.openclaw/browser/openclaw/user-data (与旧版一致)
    }
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any


# 平台默认配置: 每个平台的默认 CDP 端口和 user-data-dir
# 这些值用户可在 launcher_config.json 里覆盖
# 关键: user_data_dir 必须是绝对路径, ~ 必须在模块加载时一次性 expanduser,
# 否则会传到 platform_chrome.launch_chrome() 里的 Path(user_data_dir).mkdir(parents=True)
# 把字面 "~" 当目录名 → FileNotFoundError / OSError: Read-only file system
_HOME = os.path.expanduser("~")
PLATFORM_DEFAULTS: dict[str, dict[str, Any]] = {
    "xiaohongshu": {
        "cdp_port": 18800,
        "user_data_dir": f"{_HOME}/.openclaw/chrome_data/xiaohongshu",
    },
    "douyin": {
        "cdp_port": 18801,
        "user_data_dir": f"{_HOME}/.openclaw/chrome_data/douyin",
    },
    "gongzhonghao": {
        "cdp_port": 18802,
        "user_data_dir": f"{_HOME}/.openclaw/chrome_data/gongzhonghao",
    },
    "pengyouquan": {
        "cdp_port": 18803,
        "user_data_dir": f"{_HOME}/.openclaw/chrome_data/pengyouquan",
    },
}

# 向后兼容: 旧配置 (无 platforms 字段) 时使用的单 Chrome 路径
_LEGACY_USER_DATA_DIR = f"{_HOME}/.openclaw/browser/openclaw/user-data"

_LOCK = threading.Lock()


def _config_path() -> str:
    """延迟求值: 每次调用读最新的 $HOME, 便于测试时 monkey-patch."""
    return os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")


def _read_config() -> dict[str, Any]:
    """读取 launcher_config.json, 失败返回空字典."""
    try:
        with open(_config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_config(cfg: dict[str, Any]) -> None:
    """写 launcher_config.json (调用方需自行处理并发)."""
    p = _config_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _resolve_legacy(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """旧配置 (无 platforms 字段) → 转为标准格式, 等价于只启用 xiaohongshu."""
    return {
        "xiaohongshu": {
            "enabled": True,
            "cdp_port": int(cfg.get("cdp_port", 9222)),
            "user_data_dir": str(cfg.get("user_data_dir") or _LEGACY_USER_DATA_DIR),
            "chrome_pid": int(cfg.get("last_chrome_pid") or 0),
        }
    }


def get_enabled_platforms() -> dict[str, dict[str, Any]]:
    """返回所有启用平台及其配置 (platform → config dict).

    若用户没配 platforms 段, 返回 _resolve_legacy() 结果, 向后兼容.
    任何 platforms.{plat} 缺 cdp_port/user_data_dir 时用 PLATFORM_DEFAULTS 兜底.
    """
    cfg = _read_config()
    user_platforms = cfg.get("platforms")
    if not user_platforms or not isinstance(user_platforms, dict):
        return _resolve_legacy(cfg)

    out: dict[str, dict[str, Any]] = {}
    for plat, defaults in PLATFORM_DEFAULTS.items():
        user_cfg = user_platforms.get(plat) or {}
        if not isinstance(user_cfg, dict):
            user_cfg = {}
        merged = {**defaults, **user_cfg}
        out[plat] = {
            "enabled": bool(merged.get("enabled", False)),
            "cdp_port": int(merged.get("cdp_port", defaults["cdp_port"])),
            "user_data_dir": str(merged.get("user_data_dir", defaults["user_data_dir"])),
            "chrome_pid": int(merged.get("chrome_pid") or 0),
        }
    return out


def get_platform_cdp(platform: str) -> int:
    """返回指定平台的 CDP 端口. 0 = 不可用 (未启用或缺失)."""
    plats = get_enabled_platforms()
    pcfg = plats.get(platform) or {}
    return int(pcfg.get("cdp_port") or 0) if pcfg.get("enabled") else 0


def get_platform_user_data_dir(platform: str) -> str:
    """返回指定平台的 user-data-dir 绝对路径."""
    plats = get_enabled_platforms()
    pcfg = plats.get(platform) or {}
    return os.path.expanduser(str(pcfg.get("user_data_dir") or ""))


def get_platform_chrome_pid(platform: str) -> int:
    """返回指定平台上次启动的 Chrome PID. 0 = 未知 / 未启动."""
    plats = get_enabled_platforms()
    pcfg = plats.get(platform) or {}
    return int(pcfg.get("chrome_pid") or 0)


def set_platform_chrome_pid(platform: str, pid: int) -> None:
    """Chrome 启动后回写 PID, 供任务租约使用. 线程安全."""
    if not platform or not pid:
        return
    with _LOCK:
        cfg = _read_config()
        platforms = cfg.setdefault("platforms", {})
        if not isinstance(platforms, dict):
            platforms = {}
            cfg["platforms"] = platforms
        if platform in platforms and isinstance(platforms[platform], dict):
            platforms[platform]["chrome_pid"] = int(pid)
            _write_config(cfg)


def validate_no_port_conflict() -> list[str]:
    """校验启用平台的 CDP 端口无冲突. 返回冲突描述列表 (空 = 没问题)."""
    plats = get_enabled_platforms()
    seen: dict[int, str] = {}
    conflicts: list[str] = []
    for plat, pcfg in plats.items():
        if not pcfg.get("enabled"):
            continue
        port = int(pcfg.get("cdp_port") or 0)
        if not port:
            continue
        if port in seen:
            conflicts.append(
                f"端口冲突: {port} 同时被 [{seen[port]}] 和 [{plat}] 占用"
            )
        else:
            seen[port] = plat
    return conflicts


def all_platforms() -> list[str]:
    """返回所有支持平台名 (含未启用), 用于 UI 展示."""
    return list(PLATFORM_DEFAULTS.keys())


def platform_label(platform: str) -> str:
    """返回平台显示名 (中文). 找不到返回 platform 原名."""
    labels = {
        "xiaohongshu": "小红书",
        "douyin": "抖音",
        "gongzhonghao": "公众号",
        "pengyouquan": "朋友圈",
    }
    return labels.get(platform, platform)
