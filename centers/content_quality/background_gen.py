"""图文卡片 AI 背景生成与 prompt 构建。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .minimax_image import generate_image


def resolve_card_theme(*, industry: str = "", product_name: str = "") -> str:
    blob = f"{industry} {product_name}".lower()
    keys = ("家电", "空调", "冰箱", "洗衣机", "美的", "格力", "海尔", "appliance")
    if any(k in blob for k in keys):
        return "home_appliance"
    return "modern_blue"


def build_cover_background_prompt(
    *,
    product_name: str,
    cover_text: str,
    title: str = "",
) -> str:
    hook = (cover_text or title or product_name or "空调选购")[:40]
    return (
        "Professional social media background, vertical 9:16, modern Chinese home living room, "
        f"wall-mounted air conditioner in elegant apartment, cool blue ambient lighting, "
        f"summer comfort mood, clean minimalist interior, soft natural light, "
        f"no text, no watermark, no logo, no people faces, photorealistic, high-end appliance marketing, "
        f"theme related to: {hook}, {product_name}"
    )


def build_note_background_prompt(
    *,
    product_name: str,
    body_line: str,
    index: int,
) -> str:
    moods = [
        "bright modern living room with sleek air conditioner, cozy family home, soft daylight",
        "close-up minimalist white air conditioner on light wall, premium home appliance aesthetic",
        "abstract cool blue gradient with subtle home interior bokeh, fresh summer atmosphere",
    ]
    mood = moods[(max(index, 1) - 1) % len(moods)]
    snippet = (body_line or product_name or "home comfort")[:60]
    return (
        f"Vertical 9:16 background for short video slide, {mood}, "
        f"leave center area clean for text overlay, no text, no watermark, no logo, "
        f"photorealistic, subtle and not busy, topic: {snippet}, brand context: {product_name}"
    )


def generate_card_backgrounds(
    *,
    media_dir: Path,
    product_name: str,
    cover_text: str,
    title: str,
    script_lines: list[str],
    enabled: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """
    生成封面 + 内页背景（最多 3 张内页背景循环复用）。
    返回 ({"cover": path, "notes": [path,...]}, warnings)
    """
    warnings: list[str] = []
    result: dict[str, Any] = {"cover": "", "notes": []}
    if not enabled:
        return result, warnings

    bg_dir = media_dir / "bg"
    bg_dir.mkdir(parents=True, exist_ok=True)

    cover_bg = bg_dir / "cover_bg.jpg"
    if cover_bg.is_file() and cover_bg.stat().st_size > 1000:
        result["cover"] = str(cover_bg.resolve())
    else:
        try:
            generate_image(
                build_cover_background_prompt(
                    product_name=product_name,
                    cover_text=cover_text,
                    title=title,
                ),
                cover_bg,
            )
            result["cover"] = str(cover_bg.resolve())
        except Exception as exc:
            warnings.append(f"封面 AI 背景失败，已使用渐变模板: {exc}")

    note_paths: list[str] = []
    line_count = max(len(script_lines), 1)
    note_slots = min(max(line_count, 1), 3)
    for slot in range(1, note_slots + 1):
        note_bg = bg_dir / f"note_bg_{slot:02d}.jpg"
        line = script_lines[slot - 1] if slot - 1 < len(script_lines) else script_lines[0]
        if note_bg.is_file() and note_bg.stat().st_size > 1000:
            note_paths.append(str(note_bg.resolve()))
            continue
        try:
            generate_image(
                build_note_background_prompt(
                    product_name=product_name,
                    body_line=line,
                    index=slot,
                ),
                note_bg,
            )
            note_paths.append(str(note_bg.resolve()))
        except Exception as exc:
            warnings.append(f"内页 AI 背景 {slot} 失败，已使用渐变模板: {exc}")
            break

    result["notes"] = note_paths
    return result, warnings
