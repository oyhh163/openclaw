"""
用户管理 — CRUD + 持久化
"""
import os
import json
import time

from .hash import hash_password, verify_password
from .jwt import sign, verify as jwt_verify

_USERS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.json")

# 角色
ROLE_ADMIN = "admin"
ROLE_USER = "user"

# 状态
STATUS_ACTIVE = "active"
STATUS_FROZEN = "frozen"


def _load():
    try:
        from centers.auth import db as _udb
        _udb.init_db()
        users = _udb.load_all()
        return {"users": users, "init_done": _udb.is_init_done()}
    except Exception:
        pass
    if not os.path.isfile(_USERS_FILE):
        return {"users": {}, "init_done": False}
    with open(_USERS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data: dict):
    from centers.auth import db as _udb
    _udb.init_db()
    users = data.get("users") or {}
    existing = _udb.load_all()
    for uid in set(existing) - set(users):
        _udb.delete_user(uid)
    for uid, user in users.items():
        if isinstance(user, dict):
            _udb.upsert_user(uid, user)
    if data.get("init_done"):
        _udb.set_init_done()


def _gen_id():
    return "u_" + os.urandom(4).hex()


def init_users(admin_password: str, test_password: str):
    """初始化 admin 和 test 用户（仅首次）"""
    data = _load()
    if data.get("init_done"):
        return False, "已初始化"

    # admin
    admin_id = _gen_id()
    data["users"][admin_id] = {
        "username": "admin",
        "password_hash": hash_password(admin_password),
        "role": ROLE_ADMIN,
        "display_name": "管理员",
        "status": STATUS_ACTIVE,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "last_login": None,
    }

    # test
    test_id = _gen_id()
    data["users"][test_id] = {
        "username": "test",
        "password_hash": hash_password(test_password),
        "role": ROLE_USER,
        "display_name": "测试用户",
        "status": STATUS_ACTIVE,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "last_login": None,
    }

    data["init_done"] = True
    _save(data)

    return True, {"admin_id": admin_id, "test_id": test_id, "admin_password": admin_password, "test_password": test_password}


def authenticate(username: str, password: str):
    """验证用户名密码，成功返回用户信息（不含密码），失败返回 None"""
    data = _load()
    for uid, u in data.get("users", {}).items():
        if u["username"] == username:
            if u["status"] != STATUS_ACTIVE:
                return None
            if verify_password(password, u["password_hash"]):
                # 更新最后登录
                u["last_login"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                _save(data)
                return {"id": uid, "username": u["username"], "role": u["role"],
                        "display_name": u["display_name"], "status": u["status"]}
    return None


def get_user(username: str):
    """按用户名获取用户信息"""
    data = _load()
    for u in data.get("users", {}).values():
        if u["username"] == username:
            return {k: v for k, v in u.items() if k != "password_hash"}
    return None


def get_user_by_id(uid: str):
    """按 ID 获取用户"""
    data = _load()
    u = data.get("users", {}).get(uid)
    if not u:
        return None
    return {k: v for k, v in u.items() if k != "password_hash"}


def list_users() -> list[dict]:
    """列出所有用户（不含密码）"""
    data = _load()
    result = []
    for uid, u in data.get("users", {}).items():
        info = {k: v for k, v in u.items() if k != "password_hash"}
        info["id"] = uid
        result.append(info)
    return result


def create_user(username: str, password: str, display_name: str = "",
                role: str = ROLE_USER):
    """创建用户"""
    data = _load()
    # 检查重名
    for u in data.get("users", {}).values():
        if u["username"] == username:
            return False, "用户名已存在"

    uid = _gen_id()
    data["users"][uid] = {
        "username": username,
        "password_hash": hash_password(password),
        "role": role,
        "display_name": display_name or username,
        "status": STATUS_ACTIVE,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "last_login": None,
    }
    _save(data)
    return True, {"id": uid, "username": username, "role": role, "display_name": display_name}


def update_user(uid: str, updates: dict) -> bool:
    """修改用户信息"""
    data = _load()
    if uid not in data.get("users", {}):
        return False
    user = data["users"][uid]
    for k in ("display_name", "role", "status"):
        if k in updates:
            user[k] = updates[k]
    if "password" in updates and updates["password"]:
        user["password_hash"] = hash_password(updates["password"])
    _save(data)
    return True


def set_user_status(uid: str, status: str) -> bool:
    """冻结/解冻用户"""
    return update_user(uid, {"status": status})


def delete_user(uid: str) -> bool:
    """删除用户"""
    data = _load()
    if uid not in data.get("users", {}):
        return False
    # 不允许删除 admin
    if data["users"][uid]["username"] == "admin":
        return False
    del data["users"][uid]
    _save(data)
    return True


def change_password(username: str, old_password: str, new_password: str):
    """验证旧密码并修改为新密码，供用户自助修改密码。
    返回 (success: bool, message: str)
    """
    if not new_password or len(new_password) < 4:
        return False, "新密码至少4位"
    user = authenticate(username, old_password)
    if not user:
        return False, "当前密码不正确"
    data = _load()
    for uid, u in data.get("users", {}).items():
        if u["username"] == username:
            u["password_hash"] = hash_password(new_password)
            _save(data)
            return True, "密码修改成功"
    return False, "用户不存在"


def login_token(username: str, password: str):
    """登录并签发 JWT"""
    user = authenticate(username, password)
    if not user:
        return None
    return sign({"sub": user["id"], "role": user["role"], "username": user["username"]})


def token_to_user(token: str):
    """从 JWT 解析用户信息"""
    payload = jwt_verify(token)
    if not payload:
        return None
    user = get_user_by_id(payload.get("sub", ""))
    if not user:
        return None
    # 注入 token 信息
    user["impersonating"] = payload.get("impersonating")
    return user
