"""意向中心 API 客户端（对应 Mac ServerClient.swift）。"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from credential_store import delete as cred_delete
from credential_store import load as cred_load
from credential_store import save as cred_save


@dataclass
class CampaignItem:
    id: str
    name: str
    status: str = ""
    acquisition_status: str = ""
    vocab_name: str = ""
    platform: str = "xiaohongshu"
    source_id: str = ""
    vocab_id: str = ""
    high_target: int = 100
    keyword_count: int = 0

    @property
    def status_label(self) -> str:
        return self.acquisition_status or self.status or "—"

    def to_task_params(self, server_url: str) -> dict:
        return {
            "campaign_id": self.id,
            "source_id": self.source_id or self.id,
            "platform": self.platform or "xiaohongshu",
            "campaign_name": self.name,
            "vocab_id": self.vocab_id,
            "vocab_name": self.vocab_name,
            "high_target": self.high_target,
            "keyword_count": self.keyword_count,
            "server_url": server_url.rstrip("/"),
        }


class ServerClient:
    def __init__(self) -> None:
        self.server_url = cred_load("serverURL") or "http://streage.cn:8890"
        self.username = cred_load("username") or ""
        self._token = cred_load("authToken")
        self.last_error = ""

    @property
    def is_logged_in(self) -> bool:
        return bool(self._token)

    @property
    def token(self) -> str | None:
        return self._token

    @token.setter
    def token(self, value: str | None) -> None:
        self._token = value
        if value:
            cred_save(value, "authToken")
        else:
            cred_delete("authToken")

    def logout(self) -> None:
        self.token = None

    def save_password(self, password: str) -> None:
        cred_save(password, "password")

    def saved_password(self) -> str | None:
        return cred_load("password")

    def persist_fields(self) -> None:
        cred_save(self.server_url, "serverURL")
        cred_save(self.username, "username")

    def login(self, password: str) -> None:
        data = self._request("/api/auth/login", "POST", {"username": self.username, "password": password}, auth=False)
        if not data.get("success") or not data.get("token"):
            raise RuntimeError(data.get("error") or "登录失败")
        self.token = str(data["token"])
        self.save_password(password)
        self.last_error = ""

    def fetch_campaigns(self) -> list[CampaignItem]:
        raw = self._request("/api/intent/overview", "GET")
        if isinstance(raw, list):
            rows = raw
        elif isinstance(raw, dict):
            rows = raw.get("campaigns") or raw.get("items") or raw.get("data") or []
        else:
            rows = []
        items: list[CampaignItem] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            cid = str(row.get("id") or row.get("campaign_id") or "")
            if not cid:
                continue
            cfg = row.get("config") if isinstance(row.get("config"), dict) else {}
            vocab = row.get("vocab_summary") if isinstance(row.get("vocab_summary"), dict) else {}
            stats = row.get("stats") if isinstance(row.get("stats"), dict) else {}
            sources = row.get("sources_stats") if isinstance(row.get("sources_stats"), list) else []
            first_source = sources[0] if sources and isinstance(sources[0], dict) else {}
            platforms = cfg.get("platforms")
            if not isinstance(platforms, list) or not platforms:
                task_cfg = cfg.get("task") if isinstance(cfg.get("task"), dict) else {}
                platforms = task_cfg.get("platforms") if isinstance(task_cfg.get("platforms"), list) else ["xiaohongshu"]
            platform = str(platforms[0]) if platforms else "xiaohongshu"
            high_target = int(stats.get("high_target") or cfg.get("high_target") or 100)
            items.append(
                CampaignItem(
                    id=cid,
                    name=str(row.get("name") or row.get("campaign_name") or "未命名"),
                    status=str(row.get("status") or ""),
                    acquisition_status=str(row.get("acquisition_status") or row.get("status") or ""),
                    vocab_name=str(vocab.get("name") or ""),
                    platform=platform,
                    source_id=str(first_source.get("source_id") or row.get("source_id") or cid),
                    vocab_id=str(row.get("vocab_id") or cfg.get("vocab_id") or ""),
                    high_target=high_target,
                    keyword_count=int(vocab.get("search_keywords_count") or 0),
                )
            )
        return items

    def fetch_version(self) -> dict:
        return self._request("/api/version", "GET", auth=False)

    def start_campaign(self, task: dict) -> None:
        body = {
            "campaign_id": task.get("campaign_id", ""),
            "source_id": task.get("source_id", ""),
            "platform": task.get("platform", "xiaohongshu"),
        }
        data = self._request("/api/intent/campaign/start", "POST", body)
        if data.get("success") is False:
            raise RuntimeError(data.get("error") or data.get("reason") or "启动任务失败")

    def pause_campaign(self, task: dict) -> None:
        body = {
            "campaign_id": task.get("campaign_id", ""),
            "source_id": task.get("source_id", ""),
            "platform": task.get("platform", "xiaohongshu"),
        }
        data = self._request("/api/intent/campaign/pause", "POST", body)
        if data.get("success") is False:
            raise RuntimeError(data.get("error") or data.get("reason") or "暂停任务失败")

    def enrich_task(self, task: dict) -> dict:
        enriched = dict(task)
        cid = urllib.parse.quote(str(task.get("campaign_id") or ""))
        campaign = self._request(f"/api/intent/campaign?id={cid}", "GET")
        if isinstance(campaign, dict):
            if campaign.get("name"):
                enriched["campaign_name"] = campaign["name"]
            if not enriched.get("vocab_id") and campaign.get("vocab_id"):
                enriched["vocab_id"] = campaign["vocab_id"]
            cfg = campaign.get("config") if isinstance(campaign.get("config"), dict) else {}
            if not enriched.get("high_target"):
                enriched["high_target"] = int(cfg.get("high_target") or 100)
            if isinstance(cfg.get("platforms"), list) and cfg["platforms"]:
                enriched["platform"] = str(cfg["platforms"][0])
            vocab = campaign.get("vocab_summary") if isinstance(campaign.get("vocab_summary"), dict) else {}
            if vocab.get("name"):
                enriched["vocab_name"] = vocab["name"]
            if vocab.get("search_keywords_count"):
                enriched["keyword_count"] = int(vocab["search_keywords_count"])
        vid = enriched.get("vocab_id") or ""
        if vid:
            q = urllib.parse.quote(str(vid))
            vocab_data = self._request(f"/api/intent/vocab/get?name={q}", "GET")
            vocab_obj = vocab_data.get("vocab") if isinstance(vocab_data.get("vocab"), dict) else vocab_data
            if isinstance(vocab_obj, dict):
                if vocab_obj.get("name"):
                    enriched["vocab_name"] = vocab_obj["name"]
                keywords = vocab_obj.get("search_keywords")
                if isinstance(keywords, list) and keywords:
                    enriched["keyword_count"] = len(keywords)
                    enriched["keywords_preview"] = keywords[:8]
        return enriched

    def _request(
        self,
        path: str,
        method: str,
        body: dict | None = None,
        *,
        auth: bool = True,
    ) -> dict | list:
        base = self.server_url.rstrip("/")
        url = base + path
        headers = {"Accept": "application/json"}
        data_bytes = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data_bytes = json.dumps(body).encode("utf-8")
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
                if not raw:
                    return {}
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 401 and auth:
                self.token = None
                raise RuntimeError("登录已过期，请重新登录") from e
            try:
                payload = json.loads(e.read().decode("utf-8"))
                msg = payload.get("error") or payload.get("message") or str(e)
            except Exception:
                msg = str(e)
            raise RuntimeError(msg) from e
