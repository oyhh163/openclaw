"""MiniMax image-01 文生图（抖音 9:16 背景）。"""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

import requests

MINIMAX_IMAGE_MODEL = "image-01"
MINIMAX_IMAGE_URL_CN = "https://api.minimaxi.com/v1/image_generation"


def _read_secret(name: str, default: str = "") -> str:
    try:
        import openclaw_secrets

        value = openclaw_secrets.get(name, default=None)
        if value not in (None, ""):
            return str(value)
    except (ImportError, OSError, ValueError):
        pass
    return str(os.environ.get(name, default) or default)


def resolve_image_config() -> dict[str, str]:
    base = _read_secret("MINIMAX_BASE_URL", "https://api.minimaxi.com/v1").rstrip("/")
    root = base.rsplit("/v1", 1)[0] if base.endswith("/v1") else base
    return {
        "api_key": _read_secret("MINIMAX_API_KEY", ""),
        "api_url": _read_secret("MINIMAX_IMAGE_URL", f"{root}/v1/image_generation"),
        "model": _read_secret("MINIMAX_IMAGE_MODEL", MINIMAX_IMAGE_MODEL),
    }


def generate_image(
    prompt: str,
    out_path: str | Path,
    *,
    aspect_ratio: str = "9:16",
    timeout: int = 120,
) -> dict[str, Any]:
    """调用 MiniMax 文生图，写入 JPEG 文件。"""
    cfg = resolve_image_config()
    if not cfg["api_key"]:
        raise RuntimeError("MINIMAX_API_KEY 未设置，无法生成 AI 背景图")

    cleaned = (prompt or "").strip()
    if not cleaned:
        raise ValueError("文生图 prompt 为空")

    payload = {
        "model": cfg["model"],
        "prompt": cleaned[:1500],
        "aspect_ratio": aspect_ratio,
        "n": 1,
        "response_format": "base64",
    }

    resp = requests.post(
        cfg["api_url"],
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    base_resp = data.get("base_resp") or {}
    if base_resp.get("status_code") not in (0, None):
        raise RuntimeError(
            f"MiniMax 文生图失败 [{base_resp.get('status_code')}]: {base_resp.get('status_msg')}"
        )

    raw_images = (data.get("data") or {}).get("image_base64") or []
    if isinstance(raw_images, str):
        raw_images = [raw_images]
    if not raw_images:
        raise RuntimeError("MiniMax 文生图未返回图片数据")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(base64.b64decode(raw_images[0]))
    return {"image_path": str(target.resolve()), "prompt": cleaned}
