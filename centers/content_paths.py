"""内容生成产出路径（与 content_gen_unified / 内容生产页一致）。"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any

PLATFORM_MD_FILES = {
    "xiaohongshu": "小红书.md",
    "pengyouquan": "朋友圈.md",
    "douyin": "抖音.md",
    "gongzhonghao": "公众号.md",
}


def content_output_base() -> str:
    return os.environ.get(
        "OPENCLAW_CONTENT_OUTPUT",
        os.path.expanduser("~/Desktop/销售话术"),
    )


def _normalize_date(value: str | None) -> str | None:
    if not value:
        return None
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def date_from_content_gen_id(content_gen_id: str | None) -> str | None:
    """xiaohongshu_20260521221505 → 2026-05-21"""
    if not content_gen_id:
        return None
    parts = str(content_gen_id).split("_")
    if len(parts) < 2:
        return None
    return _normalize_date(parts[1][:8])


def platform_md_filename(platform: str) -> str:
    return PLATFORM_MD_FILES.get(platform, "小红书.md")


def list_content_dates(base: str | None = None) -> list[str]:
    root = base or content_output_base()
    if not os.path.isdir(root):
        return []
    dates = []
    for name in os.listdir(root):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", name):
            dates.append(name)
    return sorted(dates, reverse=True)


def find_latest_platform_md(platform: str, base: str | None = None) -> str | None:
    fname = platform_md_filename(platform)
    root = base or content_output_base()
    for date_dir in list_content_dates(root):
        path = os.path.join(root, date_dir, fname)
        if os.path.isfile(path) and os.path.getsize(path) > 200:
            return path
    return None


def resolve_platform_md_path(
    platform: str,
    *,
    content_date: str | None = None,
    content_gen_id: str | None = None,
    content_source_md: str | None = None,
    prefer_today: bool = True,
) -> str | None:
    """解析平台文案 Markdown 路径。"""
    if content_source_md:
        path = os.path.expanduser(content_source_md)
        if os.path.isfile(path):
            return os.path.abspath(path)

    base = content_output_base()
    fname = platform_md_filename(platform)
    candidates: list[str] = []

    for raw in (content_date, date_from_content_gen_id(content_gen_id)):
        norm = _normalize_date(raw)
        if norm:
            candidates.append(os.path.join(base, norm, fname))

    if prefer_today:
        today = datetime.now().strftime("%Y-%m-%d")
        candidates.append(os.path.join(base, today, fname))

    seen: set[str] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if os.path.isfile(path) and os.path.getsize(path) > 200:
            return os.path.abspath(path)

    return find_latest_platform_md(platform, base)


def parse_angle_from_markdown(md_path: str, angle: str = "A") -> tuple[str, str, str | None]:
    """
    从内容生成 Markdown 解析指定角度。
    返回 (title, content, cover_hint)
    """
    with open(md_path, "r", encoding="utf-8") as f:
        text = f.read()

    angle = (angle or "A").strip().upper()
    if angle not in ("A", "B", "C"):
        angle = "A"

    pattern = rf"###\s*{re.escape(angle)}\b[\s\S]*?(?=\n###\s*[ABC]\b|\Z)"
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"未在 {md_path} 中找到角度 {angle} 的文案")

    block = match.group(0)
    title = ""
    m_title = re.search(r"\*\*标题[^：:]*[：:]\*\*\s*(.+)", block)
    if m_title:
        title = m_title.group(1).strip()

    cover_hint = None
    m_cover = re.search(r"\*\*封面提示词[：:]\*\*\s*(.+)", block)
    if m_cover:
        cover_hint = m_cover.group(1).strip()

    body_lines: list[str] = []
    in_body = False
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("**标题"):
            in_body = True
            continue
        if stripped.startswith("**文案正文"):
            in_body = True
            continue
        if not in_body:
            continue
        if stripped.startswith("**封面提示词"):
            break
        if stripped == "---":
            if body_lines:
                break
            continue
        if stripped.startswith("###"):
            break
        body_lines.append(line)

    content = "\n".join(body_lines).strip()
    if not content and title:
        # 角度 A 等：标题下一行起即为正文
        after_title = False
        for line in block.splitlines():
            if line.strip().startswith("**标题"):
                after_title = True
                continue
            if not after_title:
                continue
            if line.strip().startswith("**封面提示词"):
                break
            if line.strip() == "---":
                if body_lines:
                    break
                continue
            if line.strip().startswith("###"):
                break
            body_lines.append(line)
        content = "\n".join(body_lines).strip()

    if not title and not content:
        raise ValueError(f"角度 {angle} 文案为空")
    if not title:
        title = content[:24].replace("\n", " ")
    return title, content, cover_hint
