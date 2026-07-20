"""内容生成 REST API 业务逻辑。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from centers.content.style_input import resolve_style_input
from centers.content_quality.models import ContentProject
from centers.content_quality.pipeline import (
    DouyinQualityPipeline,
    default_vocab_id,
    generation_output_dir,
    load_project_file,
    project_from_vocab,
)


SUPPORTED_QUALITY_PLATFORMS = {"douyin"}


def _media_summary_lines(media_result: dict[str, Any]) -> str:
    if not media_result:
        return ""
    files = media_result.get("files") or {}
    lines = ["## 6. 媒体预览文件", ""]
    mapping = [
        ("封面", files.get("cover_image_path")),
        ("图文卡片目录", files.get("media_dir")),
        ("配音", files.get("audio_path")),
        ("字幕", files.get("subtitle_path")),
        ("预览视频", files.get("video_path")),
    ]
    for label, path in mapping:
        if path:
            lines.append(f"- {label}：`{path}`")
    for warning in media_result.get("warnings") or []:
        lines.append(f"- ⚠️ {warning}")
    return "\n".join(lines) + "\n" if len(lines) > 2 else ""


def _extract_style_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """从生成接口入参提取外部前置接口返回体。"""
    style_input = payload.get("style_input")
    if isinstance(style_input, dict) and style_input:
        return resolve_style_input(style_input=style_input)

    debug_sample = str(payload.get("debug_style_sample") or "").strip()
    if debug_sample:
        return resolve_style_input(debug_style_sample=debug_sample)

    # 兼容：style_input 平铺在顶层
    if isinstance(payload.get("post_style"), dict) or isinstance(
        payload.get("template_library"), dict
    ):
        return resolve_style_input(
            style_input={
                "post_style": payload.get("post_style"),
                "template_library": payload.get("template_library"),
            }
        )
    return {}


def _resolve_project(payload: dict[str, Any]) -> ContentProject:
    style_normalized = _extract_style_from_payload(payload)

    def _merge_style(data: dict[str, Any]) -> dict[str, Any]:
        merged = dict(data)
        if style_normalized and not _extract_style_input(merged):
            merged["style_input"] = style_normalized
        return merged

    project_data = payload.get("project")
    if isinstance(project_data, dict) and project_data:
        return ContentProject.from_mapping(_merge_style(project_data))

    project_path = str(payload.get("project_path") or "").strip()
    if project_path:
        project = load_project_file(project_path)
        if style_normalized:
            return ContentProject.from_mapping(
                _merge_style(
                    {
                        "vocab_id": project.vocab_id,
                        "product_name": project.product_name,
                        "business_description": project.business_description,
                        "industry": project.industry,
                        "product_category": project.product_category,
                        "supplement_requirements": project.supplement_requirements,
                        "conversion_goal": project.conversion_goal,
                        "lead_target": project.lead_target,
                        "customer_facts": project.customer_facts,
                        "forbidden_expressions": project.forbidden_expressions,
                        "assets": project.assets,
                        "style_input": style_normalized,
                    }
                )
            )
        return project

    vocab_id = str(payload.get("vocab_id") or default_vocab_id()).strip()
    project = project_from_vocab(vocab_id)
    if style_normalized:
        return ContentProject.from_mapping(
            _merge_style(
                {
                    "vocab_id": project.vocab_id,
                    "product_name": project.product_name,
                    "business_description": project.business_description,
                    "industry": project.industry,
                    "product_category": project.product_category,
                    "supplement_requirements": project.supplement_requirements,
                    "conversion_goal": project.conversion_goal,
                    "lead_target": project.lead_target,
                    "customer_facts": project.customer_facts,
                    "forbidden_expressions": project.forbidden_expressions,
                    "assets": project.assets,
                }
            )
        )
    return project


def _extract_style_input(data: dict[str, Any]) -> dict[str, Any]:
    from centers.content_quality.models import _extract_style_input as extract

    return extract(data)


def _resolve_media_mode(payload: dict[str, Any], project: ContentProject) -> str:
    explicit = str(payload.get("media_mode") or "").strip()
    if explicit:
        return explicit
    from centers.content.style_input import default_media_mode_for_trait

    trait = (project.resolved_style_config().get("template_library") or {}).get(
        "material_trait"
    )
    return default_media_mode_for_trait(str(trait or ""))


def _ai_backgrounds_enabled(payload: dict[str, Any]) -> bool:
    value = payload.get("ai_backgrounds", True)
    if value is False:
        return False
    return str(value).lower() not in ("0", "false", "no")


def generate_content(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """同步执行高质量内容生成，返回结构化结果。"""
    payload = payload if isinstance(payload, dict) else {}
    platform = str(payload.get("platform") or "douyin").strip().lower()

    if platform not in SUPPORTED_QUALITY_PLATFORMS:
        return {
            "success": False,
            "error": (
                f"高质量内容生成当前仅支持 {', '.join(sorted(SUPPORTED_QUALITY_PLATFORMS))}，"
                f"收到: {platform or '(空)'}"
            ),
        }

    from platforms.content_gen_unified import call_llm_for_json, resolve_llm_config

    cfg = resolve_llm_config()
    if not cfg.get("api_key"):
        key_name = "MINIMAX_API_KEY" if cfg.get("provider") == "minimax" else "DEEPSEEK_API_KEY"
        return {
            "success": False,
            "error": f"{key_name} 未设置，请配置 ~/.openclaw/secrets.env 后重启服务",
        }

    try:
        project = _resolve_project(payload)
    except (ValueError, FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return {"success": False, "error": f"内容项目解析失败: {exc}"}

    max_rewrites = payload.get("max_rewrites", 2)
    try:
        max_rewrites = max(0, min(2, int(max_rewrites)))
    except (TypeError, ValueError):
        max_rewrites = 2

    pipeline = DouyinQualityPipeline(call_llm_for_json, max_rewrites=max_rewrites)
    try:
        package = pipeline.generate(project)
    except Exception as exc:
        return {"success": False, "error": f"内容生成失败: {exc}"}

    output_dir = generation_output_dir(payload.get("output_base"))
    paths = pipeline.write_outputs(package, output_dir)
    quality = package.get("quality_summary") or {}

    media_result: dict[str, Any] = {}
    render_media = payload.get("render_media", True)
    if render_media is not False and str(render_media).lower() not in ("0", "false", "no"):
        from centers.content_quality.media_producer import persist_package, render_package_media

        media_result = render_package_media(
            package,
            output_dir,
            mode=_resolve_media_mode(payload, project),
            variant_id=str(payload.get("variant_id") or "").strip() or None,
            skip_tts=bool(payload.get("skip_tts")),
            ai_backgrounds=_ai_backgrounds_enabled(payload),
        )
        package = media_result.get("package") or package
        persist_package(package, paths["json"])
        md_path = Path(paths["markdown"])
        media_lines = _media_summary_lines(media_result)
        if media_lines and md_path.is_file():
            md_path.write_text(
                md_path.read_text(encoding="utf-8") + "\n" + media_lines,
                encoding="utf-8",
            )

    from centers.content_preview import upsert_content_log_media

    upsert_content_log_media(
        package,
        output_dir=output_dir,
        text_paths=paths,
        media_result=media_result,
    )

    style_applied = project.resolved_style_config()
    response = {
        "success": True,
        "platform": platform,
        "content_id": package.get("content_id"),
        "content_version": package.get("content_version"),
        "status": package.get("status"),
        "routing_path": package.get("routing_path"),
        "product_name": package.get("product_name"),
        "vocab_id": package.get("vocab_id"),
        "output_dir": output_dir,
        "output_files": paths,
        "quality_summary": quality,
        "variants_count": len(package.get("variants") or []),
        "passed_variants": quality.get("passed_variants", 0),
        "style_input": style_applied,
        "strategy_id": style_applied.get("strategy_id"),
        "package": package,
        "media": media_result,
    }
    assets = package.get("assets") or {}
    if assets.get("cover_image_path"):
        response["cover_image_path"] = assets.get("cover_image_path")
    if assets.get("video_path"):
        response["video_path"] = assets.get("video_path")
    if assets.get("image_paths"):
        response["image_paths"] = assets.get("image_paths")
    return response
