"""意向项目词库快照 — 创建/启动时写入，执行时按 campaign_id 读取。"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

# 关键: 词库快照必须写到用户可写目录 (~/.openclaw/intent/data/),
#   不能写到 app 内部 Resources 目录 (PyInstaller 打包后那个目录只读或受沙盒限制,
#   导致 persist_vocab_snapshot 静默失败, 后续 read_vocab_snapshot 永远拿不到).
_INTENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = os.environ.get("OPENCLAW_INTENT_DATA_DIR") or os.path.join(
    os.path.expanduser("~"), ".openclaw", "intent", "data"
)
_SNAPSHOT_NAME = "vocab.json"


def snapshot_path(campaign_id: str) -> str:
    cid = (campaign_id or "").strip()
    return os.path.join(_DATA_DIR, cid, _SNAPSHOT_NAME)


def _package_from_vocab(vocab_raw: dict, vocab_id: str, campaign_id: str = "") -> dict[str, Any]:
    """将词库对象规范为任务包 / 快照使用的结构。"""
    kws = vocab_raw.get("keywords") or {}
    if not isinstance(kws, dict):
        kws = {}
    ban = vocab_raw.get("ban_keywords")
    if ban is None:
        ban = kws.get("ban") or []
    return {
        "id": vocab_id,
        "vocab_id": vocab_id,
        "campaign_id": campaign_id,
        "name": vocab_raw.get("name", vocab_id),
        "description": vocab_raw.get("description", ""),
        "business": vocab_raw.get("business", ""),
        "version": vocab_raw.get("version", "1.0"),
        "search_keywords": list(vocab_raw.get("search_keywords") or []),
        "keywords": kws,
        "ban_keywords": list(ban) if isinstance(ban, list) else [],
        "title_filters": list(vocab_raw.get("title_filters") or []),
        "platform_hints": vocab_raw.get("platform_hints") or {},
    }


def write_vocab_snapshot(
    campaign_id: str,
    vocab_id: str,
    *,
    vc=None,
    source: str = "vocab_center",
) -> dict[str, Any]:
    """从词库中心加载完整词库并写入 intent/data/{campaign_id}/vocab.json。"""
    cid = (campaign_id or "").strip()
    vid = (vocab_id or "").strip()
    if not cid:
        raise ValueError("缺少 campaign_id")
    if not vid:
        raise ValueError("缺少 vocab_id")

    if vc is None:
        from centers.vocab import VocabCenter

        vc = VocabCenter()

    vocab_raw = vc.load(vid)
    pkg = _package_from_vocab(vocab_raw, vid, cid)
    snapshot = {
        **pkg,
        "snapshot_at": datetime.now().isoformat(timespec="seconds"),
        "snapshot_source": source,
    }

    out_dir = os.path.join(_DATA_DIR, cid)
    os.makedirs(out_dir, exist_ok=True)
    path = snapshot_path(cid)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

    return {
        "success": True,
        "campaign_id": cid,
        "vocab_id": vid,
        "path": path,
        "search_keywords_count": len(snapshot.get("search_keywords") or []),
    }


def persist_vocab_snapshot(campaign_id: str, snapshot: dict[str, Any]) -> str:
    """将已有词库结构写入 intent/data/{campaign_id}/vocab.json（供本地执行器落盘）。"""
    cid = (campaign_id or "").strip()
    if not cid:
        raise ValueError("缺少 campaign_id")
    data = dict(snapshot or {})
    data.setdefault("campaign_id", cid)
    data["snapshot_at"] = datetime.now().isoformat(timespec="seconds")
    out_dir = os.path.join(_DATA_DIR, cid)
    os.makedirs(out_dir, exist_ok=True)
    path = snapshot_path(cid)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def read_vocab_snapshot(campaign_id: str) -> dict[str, Any] | None:
    """读取意向项目词库快照，不存在则返回 None。"""
    path = snapshot_path((campaign_id or "").strip())
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def load_vocab_for_campaign(
    campaign_id: str,
    *,
    vocab_id_fallback: str = "",
    vc=None,
) -> dict[str, Any]:
    """
    优先从意向项目快照加载词库；无快照时回退到全局词库文件（兼容旧项目）。
    返回 task-package 使用的 vocab 结构。
    """
    cid = (campaign_id or "").strip()
    snap = read_vocab_snapshot(cid) if cid else None
    if snap and snap.get("search_keywords"):
        vid = (snap.get("vocab_id") or snap.get("id") or vocab_id_fallback or "").strip()
        return _package_from_vocab(snap, vid or vocab_id_fallback, cid)

    vid = (vocab_id_fallback or "").strip()
    if not vid:
        return {}

    if vc is None:
        from centers.vocab import VocabCenter

        vc = VocabCenter()
    try:
        vocab_raw = vc.load(vid)
        return {
            "id": vid,
            "name": vocab_raw.get("name", vid),
            "search_keywords": vc.search_keywords(vid),
            "keywords": vc.keywords(vid),
            "ban_keywords": vc.ban_keywords(vid),
            "title_filters": vc.title_filters(vid),
        }
    except Exception:
        return {}
