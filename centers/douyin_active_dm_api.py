"""抖音主动私信的 owner 隔离 API 与 PATCH 请求支持。"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

from centers.auth.http import send_json
from centers.intent import get_intent_center
from platforms.douyin.active_dm_collector import ActiveDmCollector
from platforms.douyin.active_dm_store import ActiveDmStore
from platforms.douyin.cdp_session import BrowserOperationLease


class ActiveDmApi:
    """将主动私信 HTTP 请求转换为存储和后台任务操作。"""

    def __init__(self, handler):
        self.handler = handler
        self.owner_id = handler._auth_record_owner()
        self.store = ActiveDmStore()

    def _account(self, account_id: str) -> dict[str, Any]:
        account = self.handler._ac.get_account("douyin", account_id)
        if not account:
            raise ValueError("douyin_account_not_found")
        auth_owner = self.handler._auth_owner_id()
        account_owner = self.handler._ac.account_owner(account)
        if auth_owner is not None and account_owner != auth_owner:
            raise ValueError("douyin_account_not_owned")
        if auth_owner is None and account_owner not in ("", "admin", self.owner_id):
            raise ValueError("douyin_account_not_owned")
        return account

    def _campaign(self, campaign_id: str, project_id: str = "") -> dict[str, Any]:
        campaign = get_intent_center().get_campaign(campaign_id)
        if not campaign:
            raise ValueError("intent_campaign_not_found")
        campaign_owner = str(campaign.get("owner_id") or "admin")
        if campaign_owner != self.owner_id:
            raise ValueError("intent_campaign_not_owned")
        if project_id and str(campaign.get("project_id") or "") != project_id:
            raise ValueError("intent_campaign_project_mismatch")
        return campaign

    def _candidate(self, candidate_id: int) -> dict[str, Any]:
        candidate = self.store.get(self.owner_id, candidate_id)
        if not candidate:
            raise ValueError("candidate_not_found")
        self._account(str(candidate.get("account_id") or ""))
        self._campaign(str(candidate.get("campaign_id") or ""), str(candidate.get("project_id") or ""))
        return candidate

    @staticmethod
    def _query_value(query: dict[str, list[str]], key: str, default: str = "") -> str:
        return str((query.get(key) or [default])[0] or default)

    def _works(self, query: dict[str, list[str]]) -> dict[str, Any]:
        account_id = self._query_value(query, "account_id")
        account = self._account(account_id)
        account_info = account.get("account_info") or {}
        port = int(account_info.get("cdp_port") or 9242)
        collector = ActiveDmCollector(port)
        with BrowserOperationLease(port):
            profile, works = collector.collect_works()
        return {"success": True, "profile": profile, "works": works, "account_id": account_id}

    def _candidates(self, query: dict[str, list[str]]) -> dict[str, Any]:
        account_id = self._query_value(query, "account_id")
        campaign_id = self._query_value(query, "campaign_id")
        if account_id:
            self._account(account_id)
        if campaign_id:
            self._campaign(campaign_id)
        result = self.store.list_candidates(
            self.owner_id,
            status=self._query_value(query, "status"),
            account_id=account_id,
            campaign_id=campaign_id,
            limit=int(self._query_value(query, "limit", "100")),
            offset=int(self._query_value(query, "offset", "0")),
        )
        return {"success": True, **result}

    def _stats(self, query: dict[str, list[str]]) -> dict[str, Any]:
        account_id = self._query_value(query, "account_id")
        if account_id:
            self._account(account_id)
        return {"success": True, "stats": self.store.stats(self.owner_id, account_id)}

    def _patch_candidate(self, path_part: str, payload: dict[str, Any]) -> dict[str, Any]:
        candidate_id = int(path_part.rstrip("/").rsplit("/", 1)[-1])
        self._candidate(candidate_id)
        if "draft" not in payload:
            raise ValueError("candidate_patch_empty")
        item = self.store.update_draft(
            self.owner_id, candidate_id, str(payload.get("draft") or ""), "http_patch"
        )
        return {"success": True, "candidate": item}

    def _transition_many(
        self,
        payload: dict[str, Any],
        target_status: str,
        event_type: str,
    ) -> dict[str, Any]:
        ids = [int(value) for value in (payload.get("candidate_ids") or [])]
        if not ids:
            raise ValueError("candidate_ids_required")
        results = []
        for candidate_id in ids:
            self._candidate(candidate_id)
            try:
                item = self.store.transition(
                    self.owner_id, candidate_id, target_status, "http_review",
                    {"event": event_type},
                )
                results.append({"id": candidate_id, "success": True, "status": item.get("status")})
            except ValueError as exc:
                results.append({"id": candidate_id, "success": False, "error": str(exc)})
        return {"success": all(item.get("success") for item in results), "results": results}

    def _create_send_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        account_id = str(payload.get("account_id") or "")
        campaign_id = str(payload.get("intent_campaign_id") or payload.get("campaign_id") or "")
        project_id = str(payload.get("project_id") or "")
        candidate_ids = [int(value) for value in (payload.get("candidate_ids") or [])]
        self._account(account_id)
        self._campaign(campaign_id, project_id)
        if not candidate_ids:
            raise ValueError("candidate_ids_required")
        for candidate_id in candidate_ids:
            candidate = self._candidate(candidate_id)
            if candidate.get("status") != "approved":
                raise ValueError(f"candidate_not_approved:{candidate_id}")
            if candidate.get("account_id") != account_id or candidate.get("campaign_id") != campaign_id:
                raise ValueError(f"candidate_scope_mismatch:{candidate_id}")
        task_id = self.handler._ac.add_task("douyin", account_id, {
            "type": "active_dm_send",
            "enabled": True,
            "run_state": "running",
            "run_mode": "manual",
            "schedule": {"every": 86400},
            "config": {
                "runtime": "server", "execution_count": 1,
                "owner_id": self.owner_id, "project_id": project_id,
                "intent_campaign_id": campaign_id, "candidate_ids": candidate_ids,
                "outside_window_confirmed": payload.get("outside_window_confirmed") is True,
            },
        })
        account = self.handler._ac.get_account("douyin", account_id) or {}
        task = (account.get("tasks") or {}).get(task_id)
        from centers.tasks.runner import get_task_runner
        started, reason = get_task_runner(self.handler._ac).try_run(
            "douyin", account_id, task_id, task
        )
        return {"success": started, "task_id": task_id, "started": started, "reason": reason}

    def _resolve_uncertain(self, payload: dict[str, Any]) -> dict[str, Any]:
        candidate_id = int(payload.get("candidate_id") or 0)
        resolution = str(payload.get("resolution") or "")
        candidate = self._candidate(candidate_id)
        if candidate.get("status") != "uncertain":
            raise ValueError("candidate_not_uncertain")
        if resolution == "sent":
            target = "sent"
        elif resolution == "approved" and payload.get("confirm_not_sent") is True:
            target = "approved"
        else:
            raise ValueError("uncertain_resolution_confirmation_required")
        item = self.store.transition(
            self.owner_id, candidate_id, target, "http_resolve",
            {"manual": True, "confirm_not_sent": bool(payload.get("confirm_not_sent"))},
        )
        return {"success": True, "candidate": item}

    def dispatch(
        self,
        method: str,
        path_part: str,
        query: dict[str, list[str]],
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = payload or {}
        base = "douyin/active-dm/"
        sub_path = path_part[len(base):].strip("/") if path_part.startswith(base) else ""
        if method == "GET" and sub_path == "works":
            return self._works(query)
        if method == "GET" and sub_path == "candidates":
            return self._candidates(query)
        if method == "GET" and sub_path == "stats":
            return self._stats(query)
        if method == "PATCH" and sub_path.startswith("candidates/"):
            return self._patch_candidate(path_part, payload)
        if method == "POST" and sub_path == "approve":
            return self._transition_many(payload, "approved", "approved")
        if method == "POST" and sub_path == "reject":
            return self._transition_many(payload, "rejected", "rejected")
        if method == "POST" and sub_path == "send":
            return self._create_send_task(payload)
        if method == "POST" and sub_path == "resolve-uncertain":
            return self._resolve_uncertain(payload)
        return {"success": False, "error": f"unknown_active_dm_endpoint:{method}:{sub_path}"}


def dispatch_active_dm(handler, method: str, path_part: str, query: dict[str, list[str]]) -> dict[str, Any]:
    payload = handler._read_json_body(handler) if method in ("POST", "PATCH") else {}
    try:
        return ActiveDmApi(handler).dispatch(method, path_part, query, payload)
    except (TypeError, ValueError, RuntimeError) as exc:
        return {"success": False, "error": str(exc)}


def write_active_dm_response(handler, method: str) -> None:
    parsed = urlparse(handler.path)
    prefix = "/api/centers/"
    path_part = parsed.path[len(prefix):] if parsed.path.startswith(prefix) else ""
    result = dispatch_active_dm(handler, method, path_part, parse_qs(parsed.query))
    send_json(handler, result, 200 if result.get("success") else 400)


class ActiveDmPatchMixin:
    """在独立文件中为大型 DashboardHandler 提供 PATCH。"""

    def do_PATCH(self):
        if not self._require_auth():
            return
        if self._clean_path(self.path).startswith("/api/centers/douyin/active-dm/"):
            write_active_dm_response(self, method="PATCH")
            return
        self.send_error(404)
