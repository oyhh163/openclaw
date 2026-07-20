"""
密码哈希 — PBKDF2-HMAC-SHA256 (无需 bcrypt 外部依赖)
"""
import os
import hashlib
import base64

ALGO = "pbkdf2_sha256"
ITERATIONS = 600000
SALT_LENGTH = 16
DK_LENGTH = 32


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode().strip()


def hash_password(password: str) -> str:
    """返回格式: pbkdf2_sha256$iterations$salt$hash"""
    salt = os.urandom(SALT_LENGTH)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS, dklen=DK_LENGTH)
    return f"{ALGO}${ITERATIONS}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    """验证密码"""
    try:
        parts = stored.split("$")
        if parts[0] != ALGO:
            return False
        iterations = int(parts[1])
        salt = base64.b64decode(parts[2])
        expected_hash = base64.b64decode(parts[3])
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=len(expected_hash))
        return dk == expected_hash
    except Exception:
        return False
