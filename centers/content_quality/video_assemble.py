"""FFmpeg 视频合成与字幕处理。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Any


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _run(cmd: list[str], *, timeout: int = 600) -> None:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-1200:]
        raise RuntimeError(f"ffmpeg 失败: {tail}")


def probe_duration_seconds(path: str | Path) -> float:
    if not shutil.which("ffprobe"):
        return 0.0
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        data = json.loads(proc.stdout or "{}")
        return float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0.0


def build_srt_from_script(script: str, total_seconds: float) -> str:
    """按句子均分时长生成简易 SRT。"""
    lines = [line.strip() for line in re.split(r"(?<=[。！？!?])", script or "") if line.strip()]
    if not lines:
        lines = textwrap.wrap(re.sub(r"\s+", "", script or ""), width=18) or ["内容预览"]
    chunk = max(total_seconds / max(len(lines), 1), 1.5)
    blocks: list[str] = []
    cursor = 0.0
    for idx, line in enumerate(lines, start=1):
        start = cursor
        end = min(total_seconds, start + chunk)
        blocks.extend(
            [
                str(idx),
                f"{_fmt_ts(start)} --> {_fmt_ts(end)}",
                line,
                "",
            ]
        )
        cursor = end
    return "\n".join(blocks)


def _fmt_ts(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _escape_filter_path(path: Path) -> str:
    text = str(path.resolve()).replace("\\", "/")
    return text.replace(":", "\\:")


def assemble_slideshow_video(
    *,
    image_paths: list[str],
    audio_path: str,
    out_path: str | Path,
    subtitle_path: str | Path | None = None,
) -> str:
    """图片轮播 + 配音 + 可选字幕 → MP4。"""
    if not ffmpeg_available():
        raise RuntimeError("未检测到 ffmpeg，请先安装并加入 PATH")

    images = [Path(p) for p in image_paths if p and Path(p).is_file()]
    if not images:
        raise ValueError("没有可用图片")
    audio = Path(audio_path)
    if not audio.is_file():
        raise ValueError(f"音频不存在: {audio}")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    duration = max(probe_duration_seconds(audio), len(images) * 2.5)
    per_image = max(duration / len(images), 2.0)

    list_file = target.with_suffix(".txt")
    lines: list[str] = []
    for img in images[:-1]:
        lines.append(f"file '{img.as_posix()}'")
        lines.append(f"duration {per_image:.3f}")
    lines.append(f"file '{images[-1].as_posix()}'")
    list_file.write_text("\n".join(lines), encoding="utf-8")

    temp_video = target.with_name(target.stem + "_temp.mp4")
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x121216",
            "-r",
            "30",
            "-pix_fmt",
            "yuv420p",
            str(temp_video),
        ]
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(temp_video),
        "-i",
        str(audio),
    ]
    if subtitle_path and Path(subtitle_path).is_file():
        sub = _escape_filter_path(Path(subtitle_path))
        cmd.extend(
            [
                "-vf",
                f"subtitles='{sub}':force_style='FontSize=24,PrimaryColour=&HFFFFFF,Outline=1,Shadow=1'",
            ]
        )
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(target),
        ]
    )
    _run(cmd)

    if temp_video.exists():
        temp_video.unlink(missing_ok=True)
    list_file.unlink(missing_ok=True)
    return str(target.resolve())


def download_subtitle_file(url: str, out_path: str | Path, *, timeout: int = 60) -> str | None:
    if not url:
        return None
    import requests

    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(resp.content)
    return str(target.resolve())
