"""
Auth HTTP handlers — 供 centers/server.py 调用
"""
from __future__ import annotations

import json
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

from .jwt import sign
from .sdk_template import get_sdk_js
from .users import (
    ROLE_ADMIN,
    change_password,
    create_user,
    delete_user,
    get_user_by_id,
    list_users,
    login_token,
    set_user_status,
    token_to_user,
    update_user,
)


def _clean_path(path: str) -> str:
    return unquote((path or "").split("?", 1)[0], encoding="utf-8", errors="replace")


def _extract_token(handler) -> Optional[str]:
    auth = handler.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    for part in (handler.headers.get("Cookie", "") or "").split(";"):
        part = part.strip()
        if part.startswith("auth_token="):
            return part.split("=", 1)[1].strip()
    return None


def check_auth(handler):
    token = _extract_token(handler)
    if not token:
        return None
    return token_to_user(token)


def _read_json_body(handler) -> dict:
    n = int(handler.headers.get("Content-Length", 0) or 0)
    if n <= 0:
        return {}
    try:
        return json.loads(handler.rfile.read(n).decode("utf-8"))
    except Exception:
        return {}


def send_json(handler, data: dict, status: int = 200) -> None:
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _find_user_id_by_username(username: str) -> Optional[str]:
    for u in list_users():
        if u.get("username") == username:
            return u.get("id")
    return None


def _log_auth_event(handler, op: str, details: dict) -> None:
    try:
        ac = getattr(handler, "_ac", None)
        if ac:
            ac.record_operation("_system", op, count=1, details=details)
    except Exception:
        pass


def handle_auth_get(handler, path: str, *, head_only: bool = False) -> bool:
    clean = _clean_path(path)
    if not clean.startswith("/api/auth/"):
        return False

    if clean == "/api/auth/sdk.js":
        handler.send_response(200)
        handler.send_header("Content-Type", "application/javascript; charset=utf-8")
        handler.send_header("Access-Control-Allow-Origin", "*")
        if not head_only:
            body = get_sdk_js().encode("utf-8")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
        else:
            handler.end_headers()
        return True

    if clean == "/api/auth/check":
        user = check_auth(handler)
        if not user:
            send_json(handler, {"success": False, "error": "未登录"}, 401)
            return True
        send_json(handler, {"success": True, "user": user})
        return True

    if clean == "/api/auth/users":
        user = check_auth(handler)
        if not user or user.get("role") != ROLE_ADMIN:
            send_json(handler, {"success": False, "error": "需要管理员权限"}, 403)
            return True
        send_json(handler, {"success": True, "users": list_users()})
        return True

    if clean.startswith("/api/auth/user-logs"):
        user = check_auth(handler)
        if not user or user.get("role") != ROLE_ADMIN:
            send_json(handler, {"success": False, "error": "需要管理员权限"}, 403)
            return True
        qs = parse_qs(urlparse(handler.path).query)
        username = (qs.get("username") or [""])[0].strip()
        if not username:
            send_json(handler, {"success": False, "error": "缺少 username"}, 400)
            return True
        try:
            page = max(1, int((qs.get("page") or ["1"])[0] or 1))
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = max(1, min(200, int((qs.get("page_size") or ["50"])[0] or 50)))
        except (TypeError, ValueError):
            page_size = 50
        date_to = (qs.get("date_to") or [None])[0]
        if date_to and len(date_to) <= 10:
            date_to = date_to + "T23:59:59"
        ac = getattr(handler, "_ac", None)
        if not ac:
            send_json(handler, {"success": False, "error": "服务未就绪"}, 500)
            return True
        data = ac.query_user_operations_log(
            username=username,
            op_type=(qs.get("type") or [None])[0],
            date_from=(qs.get("date_from") or [None])[0],
            date_to=date_to,
            keyword=(qs.get("keyword") or [None])[0],
            page=page,
            page_size=page_size,
        )
        send_json(handler, {"success": True, "username": username, **data})
        return True

    send_json(handler, {"success": False, "error": "not found"}, 404)
    return True


def handle_auth_post(handler, path: str) -> bool:
    clean = _clean_path(path)
    if not clean.startswith("/api/auth/"):
        return False

    payload = _read_json_body(handler)
    status = 200
    result: dict = {"success": False, "error": "not found"}

    if clean == "/api/auth/login":
        username = (payload.get("username") or "").strip()
        password = payload.get("password") or ""
        token = login_token(username, password)
        if token:
            result = {"success": True, "token": token}
            _log_auth_event(handler, "user_login", {
                "username": username,
                "status": "ok",
                "ip": handler.client_address[0] if handler.client_address else "",
            })
        else:
            status = 401
            result = {"success": False, "error": "用户名或密码错误"}
            _log_auth_event(handler, "user_login", {
                "username": username,
                "status": "failed",
                "error": "用户名或密码错误",
                "ip": handler.client_address[0] if handler.client_address else "",
            })

    elif clean == "/api/auth/logout":
        user = check_auth(handler)
        result = {"success": True}
        if user:
            _log_auth_event(handler, "user_logout", {
                "username": user.get("username", ""),
                "status": "ok",
            })

    elif clean == "/api/auth/change-password":
        user = check_auth(handler)
        if not user:
            status = 401
            result = {"success": False, "error": "未登录"}
        else:
            ok, msg = change_password(
                user["username"],
                payload.get("old_password") or "",
                payload.get("new_password") or "",
            )
            if ok:
                result = {"success": True, "message": msg}
                _log_auth_event(handler, "password_change", {
                    "username": user.get("username", ""),
                    "status": "ok",
                })
            else:
                status = 400
                result = {"success": False, "error": msg}

    elif clean.startswith("/api/auth/impersonate/"):
        sub = clean[len("/api/auth/impersonate/"):].strip("/")
        actor = check_auth(handler)
        if not actor:
            status = 401
            result = {"success": False, "error": "未登录"}
        elif sub == "stop":
            admin_name = actor.get("impersonating")
            if not admin_name:
                status = 400
                result = {"success": False, "error": "当前未处于切换身份状态"}
            else:
                admin_id = _find_user_id_by_username(admin_name)
                admin = get_user_by_id(admin_id) if admin_id else None
                if not admin:
                    status = 404
                    result = {"success": False, "error": "管理员用户不存在"}
                else:
                    token = sign({
                        "sub": admin_id,
                        "role": admin["role"],
                        "username": admin["username"],
                    })
                    result = {"success": True, "token": token}
        else:
            if actor.get("role") != ROLE_ADMIN and not actor.get("impersonating"):
                status = 403
                result = {"success": False, "error": "需要管理员权限"}
            else:
                target_id = _find_user_id_by_username(sub)
                target = get_user_by_id(target_id) if target_id else None
                if not target:
                    status = 404
                    result = {"success": False, "error": "用户不存在"}
                else:
                    admin_name = actor.get("impersonating") or actor.get("username")
                    token = sign({
                        "sub": target_id,
                        "role": target["role"],
                        "username": target["username"],
                        "impersonating": admin_name,
                    })
                    result = {"success": True, "token": token}

    elif clean == "/api/auth/users":
        user = check_auth(handler)
        if not user or user.get("role") != ROLE_ADMIN:
            status = 403
            result = {"success": False, "error": "需要管理员权限"}
        else:
            action = (payload.get("action") or "").strip()
            if not action and payload.get("username") and payload.get("password"):
                action = "create"

            if action == "create":
                new_username = (payload.get("username") or "").strip()
                ok, info = create_user(
                    new_username,
                    payload.get("password") or "",
                    payload.get("display_name") or "",
                    payload.get("role") or "user",
                )
                if ok:
                    result = {"success": True, "user": info}
                    _log_auth_event(handler, "user_create", {
                        "username": new_username,
                        "operator": user.get("username", ""),
                        "display_name": payload.get("display_name") or new_username,
                        "role": payload.get("role") or "user",
                        "status": "ok",
                    })
                else:
                    status = 400
                    result = {"success": False, "error": info}
            elif action == "update":
                target_username = (payload.get("username") or "").strip()
                uid = payload.get("id") or _find_user_id_by_username(target_username) or ""
                updates = dict(payload.get("updates") or {})
                for key in ("display_name", "password", "role", "status"):
                    if key in payload and key not in updates:
                        updates[key] = payload[key]
                if uid and update_user(uid, updates):
                    result = {"success": True}
                    _log_auth_event(handler, "user_update", {
                        "username": target_username,
                        "operator": user.get("username", ""),
                        "updates": ",".join(sorted(updates.keys())),
                        "status": "ok",
                    })
                else:
                    status = 400
                    result = {"success": False, "error": "更新失败"}
            elif action == "delete":
                target_username = (payload.get("username") or "").strip()
                uid = payload.get("id") or _find_user_id_by_username(target_username) or ""
                if uid and delete_user(uid):
                    result = {"success": True}
                    _log_auth_event(handler, "user_delete", {
                        "username": target_username,
                        "operator": user.get("username", ""),
                        "status": "ok",
                    })
                else:
                    status = 400
                    result = {"success": False, "error": "删除失败"}
            elif action == "freeze":
                target_username = (payload.get("username") or "").strip()
                uid = _find_user_id_by_username(target_username)
                if uid and set_user_status(uid, "frozen"):
                    result = {"success": True}
                    _log_auth_event(handler, "user_freeze", {
                        "username": target_username,
                        "operator": user.get("username", ""),
                        "status": "ok",
                    })
                else:
                    status = 400
                    result = {"success": False, "error": "冻结失败"}
            elif action == "unfreeze":
                target_username = (payload.get("username") or "").strip()
                uid = _find_user_id_by_username(target_username)
                if uid and set_user_status(uid, "active"):
                    result = {"success": True}
                    _log_auth_event(handler, "user_unfreeze", {
                        "username": target_username,
                        "operator": user.get("username", ""),
                        "status": "ok",
                    })
                else:
                    status = 400
                    result = {"success": False, "error": "解冻失败"}
            else:
                result = {"success": True, "users": list_users()}

    send_json(handler, result, status)
    return True
