"""抖音 9:16 封面与图文卡片渲染（主题模板 + AI 背景合成）。"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .background_gen import generate_card_backgrounds, resolve_card_theme
from .fonts import load_font


DOUYIN_SIZE = (1080, 1920)

THEMES: dict[str, dict[str, Any]] = {
    "home_appliance": {
        "accent": (0, 160, 233),
        "accent_soft": (120, 210, 255),
        "gradient_top": (12, 28, 48),
        "gradient_bottom": (0, 96, 160),
        "note_card": (255, 255, 255),
        "note_text": (24, 32, 44),
        "note_muted": (88, 98, 112),
        "badge_bg": (0, 120, 200),
    },
    "modern_blue": {
        "accent": (26, 115, 232),
        "accent_soft": (130, 180, 255),
        "gradient_top": (16, 24, 42),
        "gradient_bottom": (36, 72, 140),
        "note_card": (255, 255, 255),
        "note_text": (22, 28, 36),
        "note_muted": (96, 104, 118),
        "badge_bg": (26, 115, 232),
    },
}


def split_script_lines(script: str, *, max_lines: int = 6) -> list[str]:
    """把口播稿拆成适合图文卡片展示的短句。"""
    raw = re.sub(r"\s+", "", script or "")
    if not raw or raw in ("...", "…"):
        return []
    parts = re.split(r"(?<=[。！？!?])", raw)
    lines = [part.strip() for part in parts if part.strip()]
    if not lines:
        lines = textwrap.wrap(raw, width=18)[:max_lines]
    return lines[:max_lines]


def _theme(name: str) -> dict[str, Any]:
    return THEMES.get(name) or THEMES["modern_blue"]


def _vertical_gradient(size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, top)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        draw.line([(0, y), (w, y)], fill=color)
    return img


def _load_background(size: tuple[int, int], path: str | None, fallback: Image.Image) -> Image.Image:
    if not path or not Path(path).is_file():
        return fallback.copy()
    try:
        photo = Image.open(path).convert("RGB")
        return ImageOps.fit(photo, size, method=Image.Resampling.LANCZOS)
    except OSError:
        return fallback.copy()


def _apply_scrim(base: Image.Image, *, top_alpha: float = 0.15, bottom_alpha: float = 0.72) -> Image.Image:
    w, h = base.size
    scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(scrim)
    for y in range(h):
        t = y / max(h - 1, 1)
        alpha = int(255 * (top_alpha + (bottom_alpha - top_alpha) * (t**1.35)))
        draw.line([(0, y), (w, y)], fill=(8, 16, 32, alpha))
    merged = Image.alpha_composite(base.convert("RGBA"), scrim)
    return merged.convert("RGB")


def _rounded_rect(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    radius: int,
    fill,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill=fill)


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    *,
    y: int,
    width: int,
    font,
    fill,
    max_width: int,
    line_spacing: int = 16,
    shadow: bool = False,
) -> int:
    wrapped = textwrap.wrap(text, width=max_width) or [text]
    bbox = draw.textbbox((0, 0), "测", font=font)
    line_h = bbox[3] - bbox[1] + line_spacing
    cursor = y
    for line in wrapped:
        box = draw.textbbox((0, 0), line, font=font)
        tw = box[2] - box[0]
        x = (width - tw) // 2
        if shadow:
            draw.text((x + 3, cursor + 3), line, font=font, fill=(0, 0, 0))
        draw.text((x, cursor), line, font=font, fill=fill)
        cursor += line_h
    return cursor


def _draw_badge(draw: ImageDraw.ImageDraw, text: str, *, x: int, y: int, theme: dict[str, Any]) -> None:
    font = load_font(30, bold=True)
    box = draw.textbbox((0, 0), text, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    pad_x, pad_y = 22, 12
    _rounded_rect(
        draw,
        (x, y, x + tw + pad_x * 2, y + th + pad_y * 2),
        18,
        theme["badge_bg"],
    )
    draw.text((x + pad_x, y + pad_y - 2), text, font=font, fill=(255, 255, 255))


def render_cover_card(
    *,
    headline: str,
    subtitle: str = "",
    product_name: str = "",
    out_path: str | Path,
    theme_name: str = "home_appliance",
    background_path: str | None = None,
) -> str:
    """生成 9:16 封面图（AI 背景 + 渐变遮罩 + 大标题）。"""
    w, h = DOUYIN_SIZE
    theme = _theme(theme_name)
    fallback = _vertical_gradient(DOUYIN_SIZE, theme["gradient_top"], theme["gradient_bottom"])
    base = _load_background(DOUYIN_SIZE, background_path, fallback)
    base = _apply_scrim(base, top_alpha=0.2, bottom_alpha=0.78)
    img = base.convert("RGBA")
    draw = ImageDraw.Draw(img)

    _draw_badge(draw, (product_name or "精选内容")[:16], x=64, y=96, theme=theme)

    font_head = load_font(108, bold=True)
    font_sub = load_font(46, bold=False)

    headline_text = (headline or product_name or "内容预览")[:14]
    subtitle_text = (subtitle or "")[:28]

    _draw_centered_text(
        draw,
        headline_text,
        y=h // 2 - 80,
        width=w,
        font=font_head,
        fill=(255, 255, 255),
        max_width=7,
        line_spacing=18,
        shadow=True,
    )
    if subtitle_text:
        _draw_centered_text(
            draw,
            subtitle_text,
            y=h // 2 + 200,
            width=w,
            font=font_sub,
            fill=theme["accent_soft"],
            max_width=14,
            line_spacing=14,
        )

    accent_bar = Image.new("RGBA", (w, 10), theme["accent"] + (255,))
    img.paste(accent_bar, (0, h - 10), accent_bar)
    draw = ImageDraw.Draw(img)
    draw.text((64, h - 72), "抖音图文 · 审核预览", font=load_font(28, bold=False), fill=(200, 210, 220))

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(target, format="JPEG", quality=93)
    return str(target.resolve())


def render_note_card(
    *,
    headline: str,
    body: str,
    product_name: str,
    index: int,
    total: int,
    out_path: str | Path,
    theme_name: str = "home_appliance",
    background_path: str | None = None,
) -> str:
    """生成单张图文卡片（AI 背景 + 毛玻璃内容区）。"""
    w, h = DOUYIN_SIZE
    theme = _theme(theme_name)
    fallback = _vertical_gradient(DOUYIN_SIZE, (232, 238, 246), (210, 222, 238))
    base = _load_background(DOUYIN_SIZE, background_path, fallback)
    if background_path:
        base = base.filter(ImageFilter.GaussianBlur(radius=2))
    base = _apply_scrim(base, top_alpha=0.08, bottom_alpha=0.55)
    img = base.convert("RGBA")
    draw = ImageDraw.Draw(img)

    card_margin = 56
    card_top = 260
    card_bottom = h - 180
    glass = Image.new("RGBA", (w - card_margin * 2, card_bottom - card_top), (255, 255, 255, 215))
    img.paste(glass, (card_margin, card_top), glass)
    draw = ImageDraw.Draw(img)

    _draw_badge(draw, (product_name or "内容")[:14], x=card_margin + 24, y=card_top + 24, theme=theme)
    badge_font = load_font(32, bold=True)
    page_label = f"{index}/{total}"
    box = draw.textbbox((0, 0), page_label, font=badge_font)
    tw = box[2] - box[0]
    draw.text((w - card_margin - tw - 24, card_top + 30), page_label, font=badge_font, fill=theme["accent"])

    font_head = load_font(64, bold=True)
    font_body = load_font(52, bold=False)
    font_footer = load_font(26, bold=False)

    head_text = (headline or body)[:16]
    body_text = (body or headline or "")[:140]

    _draw_centered_text(
        draw,
        head_text,
        y=card_top + 120,
        width=w,
        font=font_head,
        fill=theme["note_text"],
        max_width=9,
        line_spacing=14,
    )
    _draw_centered_text(
        draw,
        body_text,
        y=card_top + 340,
        width=w,
        font=font_body,
        fill=theme["note_muted"],
        max_width=12,
        line_spacing=24,
    )
    draw.text(
        (card_margin + 24, h - 88),
        "仅供审核 · 未授权素材不得对外发布",
        font=font_footer,
        fill=(130, 138, 150),
    )

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(target, format="JPEG", quality=93)
    return str(target.resolve())


def render_note_cards(
    variant: dict[str, Any],
    *,
    product_name: str,
    output_dir: str | Path,
    content_id: str,
    industry: str = "",
    ai_backgrounds: bool = True,
) -> dict[str, Any]:
    """生成封面 + 图文轮播卡片。"""
    output = Path(output_dir)
    media_dir = output / "media" / content_id
    media_dir.mkdir(parents=True, exist_ok=True)

    theme_name = resolve_card_theme(industry=industry, product_name=product_name)
    cover_text = str(variant.get("cover_text") or variant.get("title") or "")
    title = str(variant.get("title") or "")
    lines = split_script_lines(str(variant.get("script") or ""))
    if not lines:
        lines = [title or product_name or "欢迎咨询"]

    backgrounds, bg_warnings = generate_card_backgrounds(
        media_dir=media_dir,
        product_name=product_name,
        cover_text=cover_text,
        title=title,
        script_lines=lines,
        enabled=ai_backgrounds,
    )

    note_bgs: list[str] = backgrounds.get("notes") or []
    cover_bg = backgrounds.get("cover") or ""

    cover_path = render_cover_card(
        headline=cover_text,
        subtitle=title,
        product_name=product_name,
        out_path=media_dir / "cover.jpg",
        theme_name=theme_name,
        background_path=cover_bg or None,
    )
    card_paths: list[str] = [cover_path]
    for idx, line in enumerate(lines, start=1):
        note_bg = ""
        if note_bgs:
            note_bg = note_bgs[(idx - 1) % len(note_bgs)]
        card_paths.append(
            render_note_card(
                headline=cover_text[:16],
                body=line,
                product_name=product_name,
                index=idx,
                total=len(lines),
                out_path=media_dir / f"note_{idx:02d}.jpg",
                theme_name=theme_name,
                background_path=note_bg or None,
            )
        )

    return {
        "cover_image_path": cover_path,
        "image_paths": card_paths,
        "slideshow_mode": len(card_paths) > 1,
        "media_dir": str(media_dir.resolve()),
        "card_theme": theme_name,
        "ai_backgrounds": bool(ai_backgrounds),
        "background_warnings": bg_warnings,
    }
