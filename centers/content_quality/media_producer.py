"""脚本发布包 → 图文卡片 / 口播视频。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .cover import render_cover_card, render_note_cards
from .minimax_tts import synthesize_speech
from .video_assemble import (
    assemble_slideshow_video,
    build_srt_from_script,
    ffmpeg_available,
    probe_duration_seconds,
)


def pick_variant(package: dict[str, Any], variant_id: str | None = None) -> dict[str, Any]:
    variants = package.get("variants") or []
    if not variants:
        raise ValueError("发布包中没有可用变体")
    if variant_id:
        for item in variants:
            if str(item.get("variant_id") or "").upper() == variant_id.strip().upper():
                return item
        raise ValueError(f"未找到变体: {variant_id}")

    passed = [
        item
        for item in variants
        if (item.get("script_quality_score") or {}).get("passed")
    ]
    return passed[0] if passed else variants[0]


def render_package_media(
    package: dict[str, Any],
    output_dir: str | Path,
    *,
    mode: str = "auto",
    variant_id: str | None = None,
    skip_tts: bool = False,
    ai_backgrounds: bool = True,
) -> dict[str, Any]:
    """
    为发布包生成媒体文件并回写 assets 字段。

    mode:
      - auto: 图文卡片 + 有 ffmpeg 且 TTS 成功时合成视频
      - note_cards: 仅封面/图文
      - video: 图文 + 配音 + 视频（失败则 success=False）
      - cover_only: 仅封面
    """
    output_dir = Path(output_dir)
    content_id = str(package.get("content_id") or "content")
    product_name = str(package.get("product_name") or "")
    industry = str(package.get("industry") or "")
    variant = pick_variant(package, variant_id)
    media_mode = (mode or "auto").strip().lower()

    result: dict[str, Any] = {
        "success": True,
        "variant_id": variant.get("variant_id"),
        "media_mode": media_mode,
        "warnings": [],
        "files": {},
    }
    assets = package.setdefault("assets", {})
    media_dir = output_dir / "media" / content_id
    media_dir.mkdir(parents=True, exist_ok=True)

    if media_mode == "cover_only":
        from .background_gen import generate_card_backgrounds, resolve_card_theme

        theme_name = resolve_card_theme(industry=industry, product_name=product_name)
        cover_text = str(variant.get("cover_text") or variant.get("title") or "")
        backgrounds, bg_warnings = generate_card_backgrounds(
            media_dir=media_dir,
            product_name=product_name,
            cover_text=cover_text,
            title=str(variant.get("title") or ""),
            script_lines=[cover_text or product_name],
            enabled=ai_backgrounds,
        )
        if bg_warnings:
            result["warnings"].extend(bg_warnings)
        cover_path = render_cover_card(
            headline=cover_text,
            subtitle=str(variant.get("title") or ""),
            product_name=product_name,
            out_path=media_dir / "cover.jpg",
            theme_name=theme_name,
            background_path=backgrounds.get("cover") or None,
        )
        assets.update(
            {
                "cover_image_path": cover_path,
                "image_paths": [cover_path],
                "slideshow_mode": False,
                "asset_status": "cover_ready",
            }
        )
        result["files"] = {
            "cover_image_path": cover_path,
            "image_paths": [cover_path],
            "media_dir": str(media_dir.resolve()),
        }
        result["package"] = package
        return result

    cards = render_note_cards(
        variant,
        product_name=product_name,
        output_dir=output_dir,
        content_id=content_id,
        industry=industry,
        ai_backgrounds=ai_backgrounds,
    )
    if cards.get("background_warnings"):
        result["warnings"].extend(cards["background_warnings"])
    assets["card_theme"] = cards.get("card_theme")
    assets["ai_backgrounds"] = cards.get("ai_backgrounds")
    assets["cover_image_path"] = cards["cover_image_path"]
    assets["image_paths"] = cards["image_paths"]
    assets["slideshow_mode"] = cards["slideshow_mode"]
    assets["asset_status"] = "note_cards_ready"
    result["files"].update(cards)

    if media_mode == "note_cards":
        result["package"] = package
        return result

    if not ffmpeg_available():
        result["warnings"].append("未安装 ffmpeg，已跳过视频合成")
        if media_mode == "video":
            result["success"] = False
            result["error"] = "未安装 ffmpeg"
        result["package"] = package
        return result

    if skip_tts:
        result["warnings"].append("skip_tts=True，未生成视频")
        result["package"] = package
        return result

    script_text = str(variant.get("script") or "")
    audio_path = media_dir / "narration.mp3"
    subtitle_path = media_dir / "subtitles.srt"
    video_path = media_dir / "preview.mp4"

    try:
        tts_info = synthesize_speech(script_text, audio_path)
        result["files"]["audio_path"] = tts_info["audio_path"]
        assets["audio_path"] = tts_info["audio_path"]

        duration = probe_duration_seconds(audio_path)
        if duration <= 0:
            duration = max(len(cards["image_paths"]) * 3.0, 12.0)
        subtitle_path.write_text(
            build_srt_from_script(script_text, duration),
            encoding="utf-8",
        )
        assets["subtitle_path"] = str(subtitle_path.resolve())
        result["files"]["subtitle_path"] = assets["subtitle_path"]

        assets["video_path"] = assemble_slideshow_video(
            image_paths=cards["image_paths"],
            audio_path=str(audio_path),
            out_path=video_path,
            subtitle_path=subtitle_path,
        )
        result["files"]["video_path"] = assets["video_path"]
        assets["asset_status"] = "video_preview_ready"
        package.setdefault("workflow_warnings", []).append(
            "已生成预览视频，仍需 content_reviewer 审核后再手动发布"
        )
    except Exception as exc:
        result["warnings"].append(f"视频合成失败: {exc}")
        if media_mode == "video":
            result["success"] = False
            result["error"] = str(exc)

    result["package"] = package
    return result


def persist_package(package: dict[str, Any], json_path: str | Path) -> None:
    path = Path(json_path)
    path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
