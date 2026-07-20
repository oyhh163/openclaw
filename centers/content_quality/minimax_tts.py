"""MiniMax 同步语音合成（T2A v2）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

MINIMAX_TTS_URL_CN = "https://api.minimaxi.com/v1/t2a_v2"
MINIMAX_TTS_MODEL = "speech-2.8-hd"
MINIMAX_VOICE_ID = "male-qn-qingse"


def _read_secret(name: str, default: str = "") -> str:
    try:
        import openclaw_secrets

        value = openclaw_secrets.get(name, default=None)
        if value not in (None, ""):
            return str(value)
    except (ImportError, OSError, ValueError):
        pass
    return str(os.environ.get(name, default) or default)


def resolve_tts_config() -> dict[str, str]:
    base = _read_secret("MINIMAX_BASE_URL", "https://api.minimaxi.com/v1").rstrip("/")
    return {
        "api_key": _read_secret("MINIMAX_API_KEY", ""),
        "api_url": _read_secret("MINIMAX_TTS_URL", f"{base}/t2a_v2"),
        "model": _read_secret("MINIMAX_TTS_MODEL", MINIMAX_TTS_MODEL),
        "voice_id": _read_secret("MINIMAX_VOICE_ID", MINIMAX_VOICE_ID),
    }


def synthesize_speech(text: str, out_path: str | Path, *, timeout: int = 180) -> dict[str, Any]:
    """调用 MiniMax TTS，写入 mp3 文件。"""
    cfg = resolve_tts_config()
    if not cfg["api_key"]:
        raise RuntimeError("MINIMAX_API_KEY 未设置，无法合成配音")
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("配音文本为空")

    payload = {
        "model": cfg["model"],
        "text": cleaned[:5000],
        "stream": False,
        "language_boost": "Chinese",
        "output_format": "hex",
        "voice_setting": {
            "voice_id": cfg["voice_id"],
            "speed": float(_read_secret("MINIMAX_TTS_SPEED", "1.0") or "1.0"),
            "vol": float(_read_secret("MINIMAX_TTS_VOL", "1.0") or "1.0"),
            "pitch": int(_read_secret("MINIMAX_TTS_PITCH", "0") or "0"),
        },
        "audio_setting": {
            "sample_rate": 32000,
            "bitrate": 128000,
            "format": "mp3",
            "channel": 1,
        },
        "subtitle_enable": True,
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
            f"MiniMax TTS 失败 [{base_resp.get('status_code')}]: {base_resp.get('status_msg')}"
        )

    audio_hex = (data.get("data") or {}).get("audio") or ""
    if not audio_hex:
        raise RuntimeError("MiniMax TTS 未返回音频数据")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes.fromhex(audio_hex))

    subtitle_url = (data.get("data") or {}).get("subtitle_file") or ""
    extra_info = data.get("extra_info") or {}
    return {
        "audio_path": str(target.resolve()),
        "subtitle_url": subtitle_url,
        "audio_length_ms": extra_info.get("audio_length"),
        "usage_characters": extra_info.get("usage_characters"),
    }
