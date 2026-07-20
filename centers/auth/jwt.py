"""
JWT 工具 — 纯 Python HMAC-SHA256，无外部依赖
"""
import os
import json
import time
import hashlib
import hmac
import base64

_SECRET_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "secret.key")


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64_decode(s: str) -> bytes:
    s = s.encode() if isinstance(s, str) else s
    padding = 4 - len(s) % 4
    if padding != 4:
        s += b"=" * padding
    return base64.urlsafe_b64decode(s)


def _get_secret() -> bytes:
    if os.path.isfile(_SECRET_FILE):
        with open(_SECRET_FILE, "rb") as f:
            return f.read().strip()
    secret = os.urandom(64)
    with open(_SECRET_FILE, "wb") as f:
        f.write(secret)
    os.chmod(_SECRET_FILE, 0o600)
    return secret


def sign(payload: dict, expires_in: int = 86400) -> str:
    """签发 JWT，默认 24h 过期"""
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    payload = {**payload, "iat": now, "exp": now + expires_in}

    header_b64 = _b64_encode(json.dumps(header, separators=(",", ":")).encode())
    payload_b64 = _b64_encode(json.dumps(payload, separators=(",", ":")).encode())

    secret = _get_secret()
    signature = hmac.new(secret, f"{header_b64}.{payload_b64}".encode(), hashlib.sha256).digest()
    sig_b64 = _b64_encode(signature)

    return f"{header_b64}.{payload_b64}.{sig_b64}"


def verify(token: str):
    # type: (str) -> dict | None
    """验证 JWT，返回 payload（含 exp/iat）；无效返回 None"""
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None

        header_b64, payload_b64, sig_b64 = parts

        # 验证签名
        secret = _get_secret()
        expected_sig = hmac.new(secret, f"{header_b64}.{payload_b64}".encode(), hashlib.sha256).digest()
        actual_sig = _b64_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None

        payload = json.loads(_b64_decode(payload_b64))
        now = int(time.time())
        if now > payload.get("exp", 0):
            return None  # 过期

        return payload
    except Exception:
        return None
