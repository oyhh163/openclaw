"""内容图文预览：解析 package / 产出目录，构建图片+文案 slides。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from centers.content_paths import _normalize_date, content_output_base
from centers.content_quality.cover import split_script_lines
from centers.content_quality.media_producer import pick_variant

_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def content_log_path() -> Path:
    return Path(__file__).resolve().parent / "content_log.json"


def resolve_content_output_path(
    file_path: str,
    *,
    base: str | None = None,
) -> tuple[bool, str]:
    """校验并解析内容产出路径，必须在 OPENCLAW_CONTENT_OUTPUT 根目录下。"""
    base_dir = os.path.abspath(base or content_output_base())
    raw = str(file_path or "").strip()
    if not raw:
        return False, ""
    if raw.startswith("~"):
        abs_path = os.path.abspath(os.path.expanduser(raw))
    elif os.path.isabs(raw):
        abs_path = os.path.abspath(raw)
    else:
        abs_path = os.path.abspath(os.path.join(base_dir, raw))
    try:
        in_allowed_dir = os.path.commonpath([base_dir, abs_path]) == base_dir
    except ValueError:
        in_allowed_dir = False
    if not in_allowed_dir or not os.path.isfile(abs_path):
        return False, abs_path
    return True, abs_path


def is_image_path(path: str) -> bool:
    return Path(path).suffix.lower() in _IMAGE_SUFFIXES


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _scan_media_images(media_dir: Path) -> list[str]:
    if not media_dir.is_dir():
        return []
    paths: list[str] = []
    cover = media_dir / "cover.jpg"
    if cover.is_file():
        paths.append(str(cover.resolve()))
    note_files = sorted(
        p for p in media_dir.glob("note_*.jpg") if p.is_file()
    )
    paths.extend(str(p.resolve()) for p in note_files)
    return paths


def _resolve_image_paths(package: dict[str, Any], output_dir: Path) -> list[str]:
    assets = package.get("assets") or {}
    image_paths = [
        str(Path(p).resolve())
        for p in (assets.get("image_paths") or [])
        if p and Path(p).is_file()
    ]
    if image_paths:
        return image_paths
    content_id = str(package.get("content_id") or "")
    if content_id:
        scanned = _scan_media_images(output_dir / "media" / content_id)
        if scanned:
            return scanned
    return []


def build_image_text_slides(
    package: dict[str, Any],
    *,
    output_dir: str | Path | None = None,
    variant_id: str | None = None,
) -> dict[str, Any]:
    """从 package 构建图文 slides（封面 + 分句卡片 + 对应文案）。"""
    variant = pick_variant(package, variant_id)
    out = Path(output_dir) if output_dir else None
    image_paths = _resolve_image_paths(package, out) if out else [
        str(Path(p).resolve())
        for p in ((package.get("assets") or {}).get("image_paths") or [])
        if p and Path(p).is_file()
    ]

    title = str(variant.get("title") or package.get("product_name") or "")
    cover_text = str(variant.get("cover_text") or title)
    script = str(variant.get("script") or "")
    script_lines = split_script_lines(script)
    if not script_lines and title:
        script_lines = [title]

    slides: list[dict[str, Any]] = []
    if image_paths:
        slides.append(
            {
                "kind": "cover",
                "label": "封面",
                "image_path": image_paths[0],
                "caption": cover_text,
                "subtitle": title,
            }
        )
        note_images = image_paths[1:]
        for idx, line in enumerate(script_lines, start=1):
            image_path = note_images[idx - 1] if idx - 1 < len(note_images) else ""
            slides.append(
                {
                    "kind": "note",
                    "label": f"第 {idx}/{max(len(script_lines), len(note_images))} 页",
                    "index": idx,
                    "total": max(len(script_lines), len(note_images)),
                    "image_path": image_path,
                    "caption": line,
                }
            )
        # 若图片比文案多，补空文案页
        for extra_idx in range(len(script_lines) + 1, len(note_images) + 1):
            slides.append(
                {
                    "kind": "note",
                    "label": f"第 {extra_idx}/{len(note_images)} 页",
                    "index": extra_idx,
                    "total": len(note_images),
                    "image_path": note_images[extra_idx - 1],
                    "caption": "",
                }
            )
    else:
        slides.append(
            {
                "kind": "text",
                "label": "文案",
                "image_path": "",
                "caption": script or title,
                "subtitle": title,
            }
        )

    return {
        "content_id": package.get("content_id"),
        "product_name": package.get("product_name"),
        "variant_id": variant.get("variant_id"),
        "variant_type": variant.get("variant_type"),
        "title": title,
        "cover_text": cover_text,
        "script": script,
        "hashtags": variant.get("hashtags") or [],
        "pinned_comment": variant.get("pinned_comment") or "",
        "call_to_action": variant.get("call_to_action") or "",
        "image_paths": image_paths,
        "slides": slides,
    }


def find_package_json(content_id: str, *, base: str | None = None) -> str | None:
    """按 content_id 在产出目录中定位 抖音.json。"""
    cid = str(content_id or "").strip()
    if not cid:
        return None
    root = Path(base or content_output_base())
    if not root.is_dir():
        return None
    parts = cid.split("_")
    date_dir = _normalize_date(parts[1][:8]) if len(parts) >= 2 and len(parts[1]) >= 8 else None
    candidates: list[Path] = []
    if date_dir:
        candidates.append(root / date_dir / "抖音.json")
    for date_name in sorted(
        (p.name for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)),
        reverse=True,
    ):
        candidates.append(root / date_name / "抖音.json")
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        package = _load_json(path)
        if package and str(package.get("content_id") or "") == cid:
            return str(path.resolve())
    return None


def load_preview_for_content_id(
    content_id: str,
    *,
    variant_id: str | None = None,
) -> dict[str, Any]:
    json_path = find_package_json(content_id)
    if not json_path:
        return {"success": False, "error": f"未找到内容包: {content_id}"}
    package = _load_json(Path(json_path))
    if not package:
        return {"success": False, "error": "内容包 JSON 解析失败"}
    output_dir = Path(json_path).parent
    preview = build_image_text_slides(
        package,
        output_dir=output_dir,
        variant_id=variant_id,
    )
    preview["json_path"] = json_path
    preview["output_dir"] = str(output_dir.resolve())
    preview["success"] = True
    return preview


def enrich_content_log_record(rec: dict[str, Any], *, base: str | None = None) -> None:
    """为 content_log 记录补充 image_paths / has_image_text 等字段。"""
    cid = str(rec.get("id") or "")
    if not cid:
        return
    json_path = find_package_json(cid, base=base)
    if not json_path:
        return
    package = _load_json(Path(json_path))
    if not package:
        return
    output_dir = Path(json_path).parent
    image_paths = _resolve_image_paths(package, output_dir)
    if image_paths:
        rec["image_paths"] = image_paths
        rec["has_image_text"] = True
        rec["media_dir"] = str((output_dir / "media" / cid).resolve())
        rec.setdefault("output_dir", str(output_dir.resolve()))
    rec.setdefault("product_name", package.get("product_name"))


def upsert_content_log_media(
    package: dict[str, Any],
    *,
    output_dir: str | Path,
    text_paths: dict[str, str] | None = None,
    media_result: dict[str, Any] | None = None,
) -> None:
    """生成完成后更新 content_log（含图文路径）。"""
    content_id = str(package.get("content_id") or "")
    if not content_id:
        return

    out = Path(output_dir)
    image_paths = _resolve_image_paths(package, out)
    media_dir = ""
    files = media_result.get("files") if isinstance(media_result, dict) else {}
    if isinstance(files, dict):
        media_dir = str(files.get("media_dir") or "")
    if not media_dir and image_paths:
        media_dir = str((out / "media" / content_id).resolve())

    log_path = content_log_path()
    records: list[dict[str, Any]] = []
    try:
        loaded = json.loads(log_path.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            records = [item for item in loaded if isinstance(item, dict)]
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        records = []

    output_files = [os.path.abspath(p) for p in (text_paths or {}).values()]
    output_files.extend(image_paths)

    summary = (
        f"高质量内容待审：{package.get('product_name', '')}，"
        f"{len(package.get('variants') or [])} 个变体"
    )
    if image_paths:
        summary += f"，{len(image_paths)} 张图文"

    entry = {
        "id": content_id,
        "platform": "douyin",
        "trigger_time": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "completed",
        "script": "centers.content_quality.pipeline",
        "output_files": output_files,
        "output_dir": str(out.resolve()),
        "summary": summary,
        "product_name": package.get("product_name"),
        "has_image_text": bool(image_paths),
        "image_paths": image_paths,
        "media_dir": media_dir,
    }

    records = [item for item in records if item.get("id") != content_id]
    records.insert(0, entry)
    tmp = log_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, log_path)
