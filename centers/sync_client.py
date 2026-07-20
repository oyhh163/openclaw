"""本地采集 → 服务器意向 DB 实时同步（逐条 lead + 进度）。"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def _server_url() -> str:
    return (os.environ.get("OPENCLAW_SERVER") or "").strip().rstrip("/")


def _auth_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    token = (os.environ.get("OPENCLAW_AUTH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _post(path: str, body: dict, *, timeout: int = 12) -> dict[str, Any]:
    server = _server_url()
    if not server:
        return {"success": False, "error": "未配置 OPENCLAW_SERVER"}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{server}{path}",
        data=data,
        headers=_auth_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {"error": f"HTTP {e.code}"}
        return {"success": False, "error": payload.get("error") or f"HTTP {e.code}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def sync_lead_to_server(
    campaign_id: str,
    source_id: str,
    level: str,
    item: dict[str, Any],
) -> bool:
    """单条意向用户实时上传服务器 DB。"""
    if not campaign_id or not source_id or not level or not item:
        return False
    result = _post(
        "/api/centers/intent/campaign/sync-lead",
        {
            "campaign_id": campaign_id,
            "source_id": source_id,
            "level": level,
            "lead": item,
        },
    )
    return bool(result.get("success"))


def sync_progress_to_server(
    campaign_id: str,
    source_id: str,
    *,
    status: str = "",
    progress: dict | None = None,
) -> bool:
    """同步运行进度（不含 leads 全量）。"""
    if not campaign_id or not source_id:
        return False
    body: dict[str, Any] = {
        "campaign_id": campaign_id,
        "source_id": source_id,
    }
    if status:
        body["status"] = status
    if progress:
        body["progress"] = progress
    result = _post("/api/centers/intent/campaign/sync-progress", body)
    return bool(result.get("success"))


def sync_realtime_to_server(
    campaign_id: str,
    source_id: str,
    realtime: dict[str, Any],
) -> bool:
    """全量快照同步（兼容旧逻辑）。"""
    if not campaign_id or not source_id or not isinstance(realtime, dict):
        return False
    result = _post(
        "/api/centers/intent/campaign/sync-data",
        {
            "campaign_id": campaign_id,
            "source_id": source_id,
            "realtime": realtime,
        },
        timeout=30,
    )
    return bool(result.get("success"))
