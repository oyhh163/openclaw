"""意向客户获取中心 · 活动管理、数据聚合、验证导入"""

from __future__ import annotations

import json
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime
from typing import Any
from urllib.parse import unquote

try:
    from ops.paths import industry, WORKSPACE
except ImportError:
    WORKSPACE = os.path.expanduser("~/.openclaw/workspace")

    def industry(*parts):
        return os.path.join(os.path.expanduser("~/Desktop/销售话术"), *parts)


_INTENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)))
_CAMPAIGNS_FILE = os.path.join(_INTENT_DIR, "campaigns.json")
_IMPORTS_DIR = os.path.join(_INTENT_DIR, "imports")
_DATA_DIR = os.path.join(_INTENT_DIR, "data")

INTENT_PLATFORMS: dict[str, str] = {
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "pengyouquan": "朋友圈",
    "gongzhonghao": "公众号",
}

# 数据优化 / 样本提交仅针对高意向明细
OPTIMIZE_SAMPLE_TIER = "high"

_EMPTY_REALTIME: dict[str, Any] = {
    "status": "empty",
    "high": [],
    "medium": [],
    "low": [],
    "possible": [],
    "logs": [],
    "updateTime": "",
}

# 活动 data_url → 磁盘路径（与 server.py 实时数据路由一致）
_DATA_URL_TO_PATH = {
    "/实时数据.json": lambda: industry("中央空调", "实时数据.json"),
    "/社保/实时数据.json": lambda: industry("社保", "实时数据.json"),
    "/社保/实时数据_北京.json": lambda: industry("社保", "实时数据_北京.json"),
    "/企业/实时数据.json": lambda: industry("企业社保", "实时数据_企业.json"),
}


def _now_iso() -> str:
    return datetime.now().isoformat()


def _resolve_data_path(data_url: str, campaign_id: str = "") -> str:
    if data_url.startswith("/api/centers/intent/data/"):
        rest = unquote(data_url[len("/api/centers/intent/data/") :]).replace(".json", "")
        parts = [p for p in rest.split("/") if p]
        if len(parts) >= 2:
            cid, platform = parts[0], parts[1]
            return os.path.join(_DATA_DIR, cid, f"实时数据_{platform}.json")
        if len(parts) == 1:
            return os.path.join(_DATA_DIR, parts[0], "实时数据.json")
    if data_url in _DATA_URL_TO_PATH:
        return _DATA_URL_TO_PATH[data_url]()
    if data_url.startswith("/intent-data/"):
        rel = unquote(data_url[len("/intent-data/") :])
        return os.path.join(_DATA_DIR, rel)
    if campaign_id:
        custom = os.path.join(_DATA_DIR, campaign_id, "实时数据.json")
        if os.path.isfile(custom):
            return custom
    return ""


def _normalize_platforms(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    platforms = [str(p).strip().lower() for p in (raw or []) if str(p).strip()]
    if not platforms:
        platforms = ["xiaohongshu"]
    valid = [p for p in platforms if p in INTENT_PLATFORMS]
    if not valid:
        raise ValueError(f"请选择有效平台: {', '.join(INTENT_PLATFORMS)}")
    # 去重且保持顺序
    seen: set[str] = set()
    out: list[str] = []
    for p in platforms:
        if p in valid and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _build_data_sources(campaign_id: str, platforms: list[str]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    for p in platforms:
        sources.append(
            {
                "id": p,
                "label": INTENT_PLATFORMS[p],
                "platform": p,
                "data_url": f"/api/centers/intent/data/{campaign_id}/{p}.json",
            }
        )
    return sources


def _init_platform_data_files(campaign_id: str, platforms: list[str]) -> None:
    """sqlite 模式下不再写空 JSON 文件，仅保证 DB 表已建好。"""
    try:
        from centers.intent import db as _db
        _db.init_db()
    except Exception:
        pass


def _load_json_file(path: str, high_target: int = 100) -> dict[str, Any] | None:
    """兼容旧接口：把 path 解析成 (campaign_id, source_id) 后从 sqlite 读聚合。
    path 形如 .../data/<campaign_id>/实时数据_<source>.json"""
    try:
        from centers.intent import db as _db
        m = re.search(r"/data/([^/]+)/实时数据_([^/]+)\.json$", path or "")
        if m:
            cid, sid = m.group(1), m.group(2)
            _db.init_db()
            return _db.load_realtime(cid, sid, high_target=high_target)
    except Exception:
        pass
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _summarize_realtime(data: dict[str, Any] | None, high_target: int = 100) -> dict[str, Any]:
    if not data:
        return {
            "status": "empty",
            "high": 0,
            "medium": 0,
            "low": 0,
            "possible": 0,
            "total": 0,
            "high_target": high_target,
            "progress_pct": 0,
            "update_time": "",
        }
    prog = data.get("progress") or {}
    high = len(data.get("high") or [])
    medium = len(data.get("medium") or [])
    low = len(data.get("low") or [])
    possible = len(data.get("possible") or [])
    target = prog.get("highTarget") or high_target
    return {
        "status": data.get("status") or "idle",
        "high": high,
        "medium": medium,
        "low": low,
        "possible": possible,
        "total": high + medium + low + possible,
        "high_target": target,
        "progress_pct": min(100, int((high / max(1, target)) * 100)),
        "update_time": data.get("updateTime") or "",
        "feeds_scanned": prog.get("feedsScanned", 0),
        "total_comments": prog.get("totalComments", 0),
    }


class IntentCenter:
    def __init__(self, vocab_center=None):
        self._vc = vocab_center
        os.makedirs(_IMPORTS_DIR, exist_ok=True)
        os.makedirs(_DATA_DIR, exist_ok=True)

    def _load_store(self, owner_id: str | None = None) -> dict[str, Any]:
        from centers.intent import db as _db
        _db.init_db()
        return {"version": 1, "campaigns": _db.list_campaigns(owner_id=owner_id)}

    def _save_store(self, store: dict[str, Any]) -> None:
        from centers.intent import db as _db
        _db.init_db()
        items = store.get("campaigns") or []
        if not isinstance(items, list):
            return
        existing = {c.get("id") for c in _db.list_campaigns() if c.get("id")}
        for it in items:
            if isinstance(it, dict) and it.get("id"):
                _db.upsert_campaign(it)
                existing.discard(it["id"])
        for stale in existing:
            _db.delete_campaign(stale)

    def list_campaigns(self, owner_id: str | None = None) -> list[dict[str, Any]]:
        from centers.intent import db as _db
        _db.init_db()
        return _db.list_campaigns(owner_id=owner_id)

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        for c in self.list_campaigns():
            if c.get("id") == campaign_id:
                return deepcopy(c)
        return None

    def campaign_with_stats(self, campaign: dict[str, Any]) -> dict[str, Any]:
        out = deepcopy(campaign)
        cfg = out.get("config") or {}
        high_target = cfg.get("high_target", 100)
        sources_stats = []
        agg = {"high": 0, "medium": 0, "low": 0, "possible": 0, "total": 0}
        for src in cfg.get("data_sources") or []:
            path = _resolve_data_path(src.get("data_url", ""), out.get("id", ""))
            raw = _load_json_file(path, high_target=high_target)
            stats = _summarize_realtime(raw, high_target)
            stats["source_id"] = src.get("id")
            stats["label"] = src.get("label")
            stats["platform"] = src.get("platform") or src.get("id")
            stats["data_path"] = path
            stats["data_exists"] = bool(raw)
            from centers.intent.detail_url import intent_data_detail_url

            stats["detail_board"] = intent_data_detail_url(
                out.get("id", ""), src.get("id") or "main"
            )
            sources_stats.append(stats)
            for k in ("high", "medium", "low", "possible", "total"):
                agg[k] += stats.get(k, 0)
        out["sources_stats"] = sources_stats
        out["stats"] = agg
        out["stats"]["high_target"] = high_target
        out["stats"]["progress_pct"] = min(
            100, int((agg["high"] / max(1, high_target)) * 100)
        )
        # 词库摘要
        vid = out.get("vocab_id")
        if vid and self._vc:
            try:
                v = self._vc.load(vid)
                out["vocab_summary"] = {
                    "name": v.get("name", vid),
                    "search_keywords_count": len(v.get("search_keywords") or []),
                    "keywords_count": {
                        tier: len((v.get("keywords") or {}).get(tier) or {})
                        if tier != "ban"
                        else len((v.get("keywords") or {}).get("ban") or [])
                        for tier in ("high", "medium", "low", "ban")
                    },
                }
            except Exception as e:
                out["vocab_summary"] = {"error": str(e)}
        imports = self.list_imports(out.get("id", ""))
        out["import_count"] = len(imports)
        return out

    def list_campaigns_by_account(self, account_id: str = "", owner_id: str | None = None) -> list[dict[str, Any]]:
        """列出指定账号关联的活动"""
        all_campaigns = self.list_campaigns(owner_id=owner_id)
        if not account_id:
            return all_campaigns
        return [c for c in all_campaigns if c.get("account_id") == account_id]

    def overview(self, owner_id: str | None = None) -> dict[str, Any]:
        campaigns = []
        for c in self.list_campaigns(owner_id=owner_id):
            campaigns.append(self.campaign_with_stats(c))
        return {
            "campaigns": campaigns,
            "count": len(campaigns),
            "enabled_count": sum(1 for c in campaigns if c.get("enabled")),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def add_campaign(self, payload: dict[str, Any], owner_id: str | None = None) -> dict[str, Any]:
        store = self._load_store(owner_id=None)
        name = (payload.get("name") or "").strip()
        if not name:
            raise ValueError("请填写活动名称")
        vocab_id = (payload.get("vocab_id") or "").strip()
        if not vocab_id:
            raise ValueError("请选择关联词库")
        cid = payload.get("id") or f"camp_{uuid.uuid4().hex[:8]}"
        cfg = dict(payload.get("config") or {})
        platforms = _normalize_platforms(payload.get("platforms") or cfg.get("platforms"))
        cfg["platforms"] = platforms
        ht_raw = payload.get("high_target")
        if ht_raw is not None and str(ht_raw).strip() != "":
            cfg["high_target"] = max(1, int(ht_raw))
        else:
            cfg.setdefault("high_target", 100)
        if not cfg.get("data_sources"):
            cfg["data_sources"] = _build_data_sources(cid, platforms)
        cfg.setdefault(
            "task",
            {
                "platform": platforms[0],
                "platforms": platforms,
                "type": "acquisition",
                "sub_task_id": "acquisition",
            },
        )
        account_id = (payload.get("account_id") or "").strip()
        campaign = {
            "id": cid,
            "name": name,
            "emoji": payload.get("emoji") or "🎯",
            "description": payload.get("description") or "",
            "vocab_id": vocab_id,
            "project_id": payload.get("project_id") or "central-ac",
            "enabled": bool(payload.get("enabled", True)),
            "created_at": _now_iso(),
            "config": cfg,
            "owner_id": owner_id or "admin",
            "account_id": account_id,
        }
        store.setdefault("campaigns", []).append(campaign)
        self._save_store(store)
        _init_platform_data_files(cid, platforms)
        try:
            from centers.intent import db as _db
            _ht = int(cfg.get("high_target") or 100)
            for src in cfg.get("data_sources") or []:
                sid = str(src.get("id") or "main")
                _db.upsert_run(cid, sid, status="idle", high_target=_ht)
        except Exception:
            pass
        # Log campaign creation
        try:
            _ac = get_account_center()
            _ac.record_operation("_system", "campaign_create", count=1, details={
                "campaign_id": cid,
                "campaign_name": name,
                "owner_id": owner_id or "admin",
                "vocab_id": vocab_id,
                "platforms": ",".join(platforms),
                "status": "ok",
            })
        except Exception:
            pass
        return {"success": True, "campaign": campaign}

    def update_campaign(self, campaign_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        store = self._load_store()
        for c in store.get("campaigns") or []:
            if c.get("id") != campaign_id:
                continue
            for key in ("name", "emoji", "description", "vocab_id", "project_id", "enabled"):
                if key in updates:
                    c[key] = updates[key]
            if "config" in updates and isinstance(updates["config"], dict):
                c.setdefault("config", {}).update(updates["config"])
            c["updated_at"] = _now_iso()
            self._save_store(store)
            return {"success": True, "campaign": c}
        raise ValueError(f"活动不存在: {campaign_id}")

    def get_realtime_data(self, campaign_id: str, source_id: str = "") -> dict[str, Any]:
        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        sources = (camp.get("config") or {}).get("data_sources") or []
        if source_id:
            sources = [s for s in sources if str(s.get("id") or "") == source_id]
        if not sources:
            raise ValueError("无数据源")
        src = sources[0]
        sid = str(source_id or src.get("id") or "main")
        high_target = max(1, int((camp.get("config") or {}).get("high_target") or 100))
        try:
            from centers.intent import db as _db
            _db.init_db()
            data = _db.load_realtime(campaign_id, sid, high_target=high_target)
            if data and (
                data.get("high")
                or data.get("medium")
                or data.get("low")
                or data.get("scanned")
                or data.get("possible")
                or (data.get("progress") or {}).get("feedsScanned")
            ):
                return data
        except Exception:
            pass
        path = _resolve_data_path(src.get("data_url", ""), campaign_id)
        data = _load_json_file(path, high_target=high_target)
        if data is None:
            return {
                "status": "empty",
                "high": [],
                "medium": [],
                "low": [],
                "possible": [],
                "scanned": [],
                "logs": [],
                "updateTime": "",
                "progress": {
                    "round": 0,
                    "highTarget": high_target,
                    "highCount": 0,
                    "mediumCount": 0,
                    "lowCount": 0,
                    "scannedCount": 0,
                    "feedsScanned": 0,
                    "totalComments": 0,
                },
            }
        return data

    def _campaign_sources(self, camp: dict[str, Any]) -> list[dict[str, Any]]:
        return list((camp.get("config") or {}).get("data_sources") or [])

    def _resolve_source_platform(self, camp: dict[str, Any], source: dict[str, Any]) -> str:
        plat = str(source.get("platform") or "").strip().lower()
        if plat in INTENT_PLATFORMS:
            return plat
        sid = str(source.get("id") or "main").strip().lower()
        if sid in INTENT_PLATFORMS:
            return sid
        plats = (camp.get("config") or {}).get("platforms") or []
        norm = [str(p).strip().lower() for p in plats if str(p).strip()]
        if len(norm) == 1 and norm[0] in INTENT_PLATFORMS:
            return norm[0]
        return ""

    def _campaign_source_ids(self, camp: dict[str, Any]) -> list[str]:
        sources = self._campaign_sources(camp)
        if not sources:
            return ["main"]
        return [str(s.get("id") or "main") for s in sources]

    def _campaign_source_labels(self, camp: dict[str, Any]) -> dict[str, str]:
        labels: dict[str, str] = {}
        for s in (camp.get("config") or {}).get("data_sources") or []:
            sid = str(s.get("id") or "main")
            labels[sid] = str(s.get("label") or sid)
        return labels

    def compute_campaign_marking(
        self, campaign_id: str, *, tier: str | None = OPTIMIZE_SAMPLE_TIER
    ) -> dict[str, Any]:
        from .record_feedback import compute_marking_progress, load_feedback

        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        tier_key = (tier or OPTIMIZE_SAMPLE_TIER).strip() or OPTIMIZE_SAMPLE_TIER
        labels = self._campaign_source_labels(camp)
        sources_cfg = self._campaign_sources(camp)
        by_source: dict[str, dict[str, Any]] = {}
        by_platform: dict[str, dict[str, Any]] = {}
        total = 0
        marked_complete = 0
        for src in sources_cfg:
            sid = str(src.get("id") or "main")
            try:
                realtime = self.get_realtime_data(campaign_id, sid)
            except ValueError:
                continue
            feedback = load_feedback(campaign_id, sid)
            progress = compute_marking_progress(realtime, feedback, tier=tier_key)
            progress["source_id"] = sid
            progress["label"] = labels.get(sid, sid)
            plat = self._resolve_source_platform(camp, src)
            progress["platform"] = plat
            progress["kind"] = "platform" if plat and sid == plat else ("platform" if plat and str(src.get("platform") or "") else "region")
            by_source[sid] = progress
            total += progress.get("total") or 0
            marked_complete += progress.get("marked_complete") or 0
            if plat:
                bucket = by_platform.setdefault(
                    plat,
                    {
                        "platform": plat,
                        "label": INTENT_PLATFORMS.get(plat, plat),
                        "total": 0,
                        "marked_complete": 0,
                    },
                )
                bucket["total"] += progress.get("total") or 0
                bucket["marked_complete"] += progress.get("marked_complete") or 0
        for plat, bucket in by_platform.items():
            bucket["unmarked"] = max(0, bucket["total"] - bucket["marked_complete"])
            bucket["progress_pct"] = (
                round(bucket["marked_complete"] / bucket["total"] * 100, 1) if bucket["total"] else 0
            )
            bucket["ready"] = bucket["total"] > 0 and bucket["unmarked"] == 0
        unmarked = max(0, total - marked_complete)
        return {
            "tier": tier_key,
            "total": total,
            "marked_complete": marked_complete,
            "unmarked": unmarked,
            "progress_pct": round(marked_complete / total * 100, 1) if total else 0,
            "ready": total > 0 and unmarked == 0,
            "by_source": by_source,
            "by_platform": by_platform,
        }

    def collect_campaign_feedback_samples(
        self, campaign_id: str, *, tier: str | None = OPTIMIZE_SAMPLE_TIER
    ) -> list[dict[str, Any]]:
        from .record_feedback import collect_feedback_samples, load_feedback

        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        tier_key = (tier or OPTIMIZE_SAMPLE_TIER).strip() or OPTIMIZE_SAMPLE_TIER
        records: list[dict[str, Any]] = []
        for sid in self._campaign_source_ids(camp):
            try:
                realtime = self.get_realtime_data(campaign_id, sid)
            except ValueError:
                continue
            feedback = load_feedback(campaign_id, sid)
            batch = collect_feedback_samples(
                realtime, feedback, only_complete=True, tier=tier_key
            )
            for row in batch:
                row["data_source_id"] = sid
            records.extend(batch)
        return records

    def save_import(self, campaign_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")

        from centers.intent.csv_import import normalize_feedback_record, parse_feedback_csv

        records: list[dict[str, Any]]
        import_format = (payload.get("format") or "").strip().lower()
        csv_text = payload.get("csv_text") or payload.get("csv") or ""

        if import_format == "csv" or (csv_text and not payload.get("records")):
            records = parse_feedback_csv(str(csv_text))
        else:
            raw = payload.get("records") or payload.get("verified") or []
            if not isinstance(raw, list) or not raw:
                raise ValueError("导入数据需包含 records 数组，或 format=csv 且提供 csv_text")
            records = [normalize_feedback_record(r) for r in raw]
        import_id = f"imp_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        doc = {
            "import_id": import_id,
            "campaign_id": campaign_id,
            "vocab_id": camp.get("vocab_id"),
            "imported_at": _now_iso(),
            "note": payload.get("note") or "",
            "source": payload.get("source") or ("csv" if csv_text else "manual"),
            "format": import_format or ("csv" if csv_text else "json"),
            "record_count": len(records),
            "records": records,
            "funnel_preview": self._import_funnel_preview(records),
        }
        path = os.path.join(_IMPORTS_DIR, f"{import_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        return {"success": True, "import_id": import_id, "record_count": len(records), "funnel_preview": doc["funnel_preview"]}

    @staticmethod
    def _import_funnel_preview(records: list[dict[str, Any]]) -> dict[str, Any]:
        total = len(records)
        if not total:
            return {}
        replied = sum(1 for r in records if r.get("has_replied") is True)
        intent = sum(1 for r in records if r.get("has_intent") is True)
        converted = sum(1 for r in records if r.get("converted") is True)
        found = sum(1 for r in records if r.get("user_found") is True)
        return {
            "total": total,
            "user_found": found,
            "replied": replied,
            "has_intent": intent,
            "converted": converted,
            "user_found_rate": round(found / total, 3),
            "reply_rate": round(replied / total, 3),
            "intent_rate": round(intent / total, 3),
            "convert_rate": round(converted / total, 3),
        }

    def list_imports(self, campaign_id: str = "") -> list[dict[str, Any]]:
        out = []
        if not os.path.isdir(_IMPORTS_DIR):
            return out
        for fn in sorted(os.listdir(_IMPORTS_DIR), reverse=True):
            if not fn.endswith(".json"):
                continue
            path = os.path.join(_IMPORTS_DIR, fn)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    doc = json.load(f)
                if campaign_id and doc.get("campaign_id") != campaign_id:
                    continue
                out.append(
                    {
                        "import_id": doc.get("import_id", fn.replace(".json", "")),
                        "campaign_id": doc.get("campaign_id"),
                        "imported_at": doc.get("imported_at"),
                        "record_count": doc.get("record_count", 0),
                        "note": doc.get("note", ""),
                    }
                )
            except Exception:
                continue
        return out

    def get_import(self, import_id: str) -> dict[str, Any]:
        path = os.path.join(_IMPORTS_DIR, f"{import_id}.json")
        if not os.path.isfile(path):
            path = os.path.join(_IMPORTS_DIR, import_id)
            if not os.path.isfile(path):
                raise FileNotFoundError(f"导入记录不存在: {import_id}")
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def optimize_vocab(self, import_id: str, *, apply: bool = False) -> dict[str, Any]:
        from centers.intent.vocab_optimizer import analyze_verification_import

        doc = self.get_import(import_id)
        campaign_id = doc.get("campaign_id")
        if apply and doc.get("source") == "detail_feedback" and campaign_id:
            progress = self.compute_campaign_marking(campaign_id)
            if not progress.get("ready"):
                raise ValueError(
                    f"尚有 {progress.get('unmarked', 0)} 条高意向未完成标记，无法应用优化（需标记：是否搜到、是否回复、是否成单）"
                )
        camp = self.get_campaign(campaign_id) if campaign_id else None
        vocab_id = doc.get("vocab_id") or (camp or {}).get("vocab_id")
        if not vocab_id or not self._vc:
            raise ValueError("无法确定词库")
        vocab = self._vc.load(vocab_id)
        report = analyze_verification_import(doc, vocab)
        report["import_id"] = import_id
        report["campaign_id"] = campaign_id
        report["vocab_id"] = vocab_id
        if apply and report.get("patch"):
            vocab_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "vocab",
                f"{vocab_id}.json",
            )
            patched = deepcopy(vocab)
            patch = report["patch"]
            kws = patched.setdefault("keywords", {})
            for word in patch.get("add_ban", []):
                ban = kws.setdefault("ban", [])
                if word not in ban:
                    ban.append(word)
            for word, weight in patch.get("add_high", {}).items():
                kws.setdefault("high", {})[word] = weight
            for word, weight in patch.get("add_medium", {}).items():
                kws.setdefault("medium", {})[word] = weight
            for kw in patch.get("add_search", []):
                sk = patched.setdefault("search_keywords", [])
                if kw not in sk:
                    sk.append(kw)
            patched["last_updated"] = datetime.now().strftime("%Y-%m-%d")
            patched["version"] = str(float(patched.get("version", "1.0")) + 0.1)[:3]
            with open(vocab_path, "w", encoding="utf-8") as f:
                json.dump(patched, f, ensure_ascii=False, indent=2)
            report["applied"] = True
            report["vocab_path"] = vocab_path
        else:
            report["applied"] = False
        report_path = os.path.join(_IMPORTS_DIR, f"{import_id}_optimize_report.json")
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        return report

    def get_feedback_bundle(
        self, campaign_id: str, source_id: str, tier: str = ""
    ) -> dict[str, Any]:
        from .record_feedback import (
            collect_feedback_samples,
            compute_feedback_stats,
            compute_marking_progress,
            load_feedback,
        )

        feedback = load_feedback(campaign_id, source_id)
        realtime = self.get_realtime_data(campaign_id, source_id)
        tier_key = (tier or "").strip() or None
        stats = {
            "all": compute_feedback_stats(realtime, feedback, tier=None),
        }
        if tier_key:
            stats["tier"] = compute_feedback_stats(realtime, feedback, tier=tier_key)
        marking = {
            "all": compute_marking_progress(realtime, feedback, tier=None),
        }
        if tier_key:
            marking["tier"] = compute_marking_progress(realtime, feedback, tier=tier_key)
        marking["campaign"] = self.compute_campaign_marking(campaign_id)
        from .record_feedback import make_record_key

        keys_by_tier = {
            t: [make_record_key(r, t) for r in (realtime.get(t) or [])]
            for t in ("high", "medium", "low", "possible")
        }
        sample_count = len(
            collect_feedback_samples(realtime, feedback, only_complete=True, tier=tier_key)
        )
        return {
            "feedback": feedback,
            "stats": stats,
            "marking": marking,
            "sample_ready_count": sample_count,
            "keys_by_tier": keys_by_tier,
        }

    def update_record_feedback(self, payload: dict[str, Any]) -> dict[str, Any]:
        from .record_feedback import _UNSET, make_record_key, update_record_feedback as _update

        campaign_id = (payload.get("campaign_id") or "").strip()
        if not campaign_id:
            raise ValueError("缺少 campaign_id")
        record_key = (payload.get("record_key") or "").strip()
        tier = (payload.get("tier") or "").strip()
        record = payload.get("record") or payload.get("snapshot")
        if not record_key and isinstance(record, dict):
            record_key = make_record_key(record, tier)
        if not record_key:
            raise ValueError("缺少 record_key")

        user_found = payload["user_found"] if "user_found" in payload else _UNSET
        has_replied = payload["has_replied"] if "has_replied" in payload else _UNSET
        converted = payload["converted"] if "converted" in payload else _UNSET
        entry = _update(
            campaign_id,
            record_key,
            source_id=(payload.get("source_id") or payload.get("source") or "main"),
            user_found=user_found,
            has_replied=has_replied,
            converted=converted,
            snapshot=record if isinstance(record, dict) else None,
        )
        return {"success": True, "record_key": record_key, "entry": entry}

    def submit_feedback_samples(
        self, campaign_id: str, source_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        progress = self.compute_campaign_marking(campaign_id)
        if not progress.get("ready"):
            raise ValueError(
                f"尚有 {progress.get('unmarked', 0)} 条高意向未完成标记，无法提交样本（需完成高意向全部标记：是否搜到、是否回复、是否成单）"
            )
        records = self.collect_campaign_feedback_samples(campaign_id)
        if not records:
            raise ValueError("无可用高意向样本，请先完成高意向数据的标记")
        note = (payload.get("note") or "").strip() or f"明细页高意向样本 · {_now_iso()[:10]}"
        saved = self.save_import(
            campaign_id,
            {
                "records": records,
                "note": note,
                "source": "detail_feedback",
                "format": "json",
            },
        )
        import_id = saved["import_id"]
        result: dict[str, Any] = {
            "success": True,
            "import_id": import_id,
            "record_count": len(records),
            "marking_progress": progress,
            "funnel_preview": saved.get("funnel_preview") or {},
        }
        if payload.get("optimize", True):
            apply = payload.get("apply") in (True, "true", 1, "1")
            result["optimize"] = self.optimize_vocab(import_id, apply=apply)
        return result

    def _find_acquisition_task(
        self, platform: str, campaign_id: str | None = None
    ) -> tuple[str, str, dict[str, Any]] | tuple[None, None, None]:
        from centers.accounts.center import get_account_center

        ac = get_account_center()
        ac.reload_from_disk()
        ac.ensure_platform(platform)
        accounts = ac.list_accounts(platform) or {}
        candidates: list[tuple[int, str, str, dict[str, Any]]] = []
        for account_id, acc in accounts.items():
            tasks = acc.get("tasks") or {}
            for task_id, task in tasks.items():
                if task.get("type") not in ("search", "acquisition"):
                    continue
                cfg = task.get("config") or {}
                task_cid = str(
                    cfg.get("campaign_id") or cfg.get("intent_campaign_id") or ""
                ).strip()
                if campaign_id:
                    if task_cid and task_cid != campaign_id:
                        continue
                score = 0
                if task_cid == campaign_id:
                    score += 8
                if task.get("enabled"):
                    score += 2
                if str(task.get("run_state") or "").lower() == "running":
                    score += 3
                if acc.get("status") == "active":
                    score += 1
                # 优先选 runtime=local 的任务
                if cfg.get("runtime") == "local":
                    score += 5
                candidates.append((score, account_id, task_id, task))
        if not candidates:
            return None, None, None
        candidates.sort(key=lambda x: -x[0])
        _, account_id, task_id, task = candidates[0]
        return account_id, task_id, task

    def _set_realtime_status(self, campaign_id: str, source_id: str, status: str) -> None:
        camp = self.get_campaign(campaign_id)
        if not camp:
            return
        from centers.intent import db as _db
        _db.init_db()
        sources = self._campaign_sources(camp)
        if source_id:
            sources = [s for s in sources if str(s.get("id") or "main") == source_id]
        for src in sources:
            sid = str(src.get("id") or "main")
            _db.set_run_status(campaign_id, sid, status)

    def start_campaign_acquisition(
        self, campaign_id: str, source_id: str = "", payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """创建/激活搜索采集任务（runtime=local）。

        服务器只负责写入 account_states.json，实际执行由本地 Mac 的
        local_runner.py 拾取并用本地 Chrome 完成。采集到的数据由本地
        引擎通过 sync-data API 回写到服务器。
        """
        from centers.accounts.center import get_account_center
        from skills.library.loader import attach_skill_defaults

        payload = payload or {}
        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        cfg = camp.get("config") or {}
        platforms = cfg.get("platforms") or ["xiaohongshu"]
        platform = str(payload.get("platform") or platforms[0] or "xiaohongshu").lower()
        sid = (source_id or payload.get("source_id") or payload.get("source") or "main").strip() or "main"
        high_target = max(1, int(cfg.get("high_target") or 100))
        project_id = (camp.get("project_id") or "central-ac").strip()
        task_meta = cfg.get("task") or {}

        account_id, task_id, task = self._find_acquisition_task(platform, campaign_id=campaign_id)

        created = False
        owner_id = (camp.get("owner_id") or "admin").strip() or "admin"
        if not task_id:
            ac = get_account_center()
            ac.reload_from_disk()
            ac.ensure_platform(platform)
            account_id = ac.resolve_account_for_owner(platform, owner_id)
            task_id = ac.add_task(
                platform,
                account_id,
                {
                    "type": "acquisition",
                    "enabled": True,
                    "run_mode": "manual",
                    "run_state": "running",
                    "schedule": {"every": 3600},
                    "config": attach_skill_defaults(
                        platform,
                        "acquisition",
                        {
                        "name": f"意向采集 · {camp.get('name') or campaign_id}",
                        "desc": f"自动创建：{camp.get('description') or ''}",
                        "project_id": project_id,
                        "sub_task_id": task_meta.get("sub_task_id") or "acquisition",
                        "sub_task_name": "意向用户采集",
                        "campaign_id": campaign_id,
                        "intent_campaign_id": campaign_id,
                        "vocab_id": camp.get("vocab_id") or "",
                        "source_id": sid,
                        "high_target": high_target,
                        "runtime": "local",
                        "skill_id": "acquisition",
                        "owner_id": camp.get("owner_id") or "admin",
                        },
                    ),
                },
            )
            task = (ac.get_account(platform, account_id) or {}).get("tasks", {}).get(task_id) or {}
            created = True
        else:
            # 已有任务 → 确保 runtime=local 并激活
            ac = get_account_center()
            task_cfg = dict(task.get("config") or {})
            task_cfg["runtime"] = "local"
            task_cfg.update(
                attach_skill_defaults(
                    platform,
                    "acquisition",
                    {
                    "project_id": project_id,
                    "project_name": camp.get("name") or project_id,
                    "sub_task_id": task_meta.get("sub_task_id") or "acquisition",
                    "sub_task_name": "意向用户采集",
                    "campaign_id": campaign_id,
                    "intent_campaign_id": campaign_id,
                    "vocab_id": camp.get("vocab_id") or "",
                    "source_id": sid,
                    "high_target": high_target,
                    "skill_id": "acquisition",
                    "owner_id": camp.get("owner_id") or "admin",
                    },
                )
            )
            ac.update_task_config(platform, account_id, task_id, task_cfg)
            ac.toggle_task(platform, account_id, task_id, True)
            ac.set_task_run_state(platform, account_id, task_id, "running")

        # 服务器只写 account_states.json，不执行任务
        # local_runner.py 会自动拾取 runtime=local + run_state=running 的任务
        self._set_realtime_status(campaign_id, sid, "running")
        return {
            "success": True,
            "started": True,
            "created_task": created,
            "reason": "任务已就绪，等待本地 Mac 拾取执行",
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "campaign_id": campaign_id,
            "source_id": sid,
            "runtime": "local",
        }

    def pause_campaign_acquisition(
        self, campaign_id: str, source_id: str = "", payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """暂停意向采集：停止任务轮询并更新实时数据状态。"""
        from centers.accounts.center import get_account_center

        payload = payload or {}
        camp = self.get_campaign(campaign_id)
        if not camp:
            raise ValueError(f"活动不存在: {campaign_id}")
        cfg = camp.get("config") or {}
        platforms = cfg.get("platforms") or ["xiaohongshu"]
        platform = str(payload.get("platform") or platforms[0] or "xiaohongshu").lower()
        sid = (source_id or payload.get("source_id") or payload.get("source") or "main").strip() or "main"

        account_id, task_id, task = self._find_acquisition_task(platform, campaign_id=campaign_id)
        task_paused = False
        if task_id:
            ac = get_account_center()
            ac.reload_from_disk()
            ac.toggle_task(platform, account_id, task_id, False)
            ac.set_task_run_state(platform, account_id, task_id, "paused")
            task_paused = True

        self._set_realtime_status(campaign_id, sid, "paused")
        return {
            "success": True,
            "paused": True,
            "task_paused": task_paused,
            "reason": "采集已暂停" if task_paused else "未找到关联任务，已更新采集状态",
            "platform": platform,
            "account_id": account_id,
            "task_id": task_id,
            "campaign_id": campaign_id,
            "source_id": sid,
        }

    def create_from_vocab(self, payload: dict[str, Any]) -> dict[str, Any]:
        """根据词库一键创建意向获取活动。"""
        vocab_id = (payload.get("vocab_id") or "").strip()
        if not vocab_id:
            raise ValueError("缺少 vocab_id")
        try:
            vocab = self._vc.load(vocab_id)
        except FileNotFoundError:
            raise ValueError(f"词库不存在: {vocab_id}")

        name = (payload.get("name") or "").strip() or f"{vocab.get('name') or vocab_id} · 意向获取"
        description = (payload.get("description") or "").strip() or vocab.get("description") or ""
        high_target = int(payload.get("high_target") or 100)
        platforms = payload.get("platforms") or ["xiaohongshu"]
        if isinstance(platforms, str):
            platforms = [platforms]

        project_id = payload.get("project_id") or vocab_id.replace("_", "-")
        result = self.add_campaign(
            {
                "name": name,
                "vocab_id": vocab_id,
                "description": description,
                "high_target": high_target,
                "platforms": platforms,
                "project_id": project_id,
                "emoji": payload.get("emoji") or "🎯",
            },
            owner_id=payload.get("owner_id"),
        )
        result["vocab_summary"] = self._vc.to_dict().get(vocab_id, {})
        return result


_CENTER: IntentCenter | None = None


def get_intent_center(vocab_center=None) -> IntentCenter:
    global _CENTER
    if _CENTER is None:
        _CENTER = IntentCenter(vocab_center=vocab_center)
    elif vocab_center is not None:
        _CENTER._vc = vocab_center
    return _CENTER
