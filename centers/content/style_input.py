"""解析外部下游「风格/模版库」接口返回，供内容生成使用。

下游典型结构::

    {
      "code": 0,
      "data": {
        "strategy_id": "strategy_xxx",
        "strategy_type": "template",
        "generated_at": "...",
        "content": {
          "recommended_styles": [...],
          "template_library": {
            "tag_library": [...],
            "structure_templates": [...],
            "material_features": [...],
            "expression_styles": [...]
          }
        },
        "platform_template": {...}
      }
    }

调用方把上述 JSON 原样传入 ``style_input``；本模块只做解析，不调用下游。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

MATERIAL_TRAITS = {
    "text_only": "纯文字",
    "image_text": "图文",
    "video": "视频",
    "image": "图片",
}

MATERIAL_TRAIT_ALIASES = {
    "纯文字": "text_only",
    "文字": "text_only",
    "text_only": "text_only",
    "text": "text_only",
    "图文": "image_text",
    "图文笔记": "image_text",
    "image_text": "image_text",
    "image-text": "image_text",
    "视频": "video",
    "短视频": "video",
    "video": "video",
    "图片": "image",
    "image": "image",
}

EXPRESSION_STYLES = {
    "plain": "平铺直叙",
    "fun": "趣味",
    "contrast": "对立",
    "empathetic": "共情",
    "professional": "专业克制",
}

EXPRESSION_ALIASES = {
    "平铺直叙": "plain",
    "plain": "plain",
    "趣味": "fun",
    "fun": "fun",
    "对立": "contrast",
    "对比": "contrast",
    "对比测评": "contrast",
    "contrast": "contrast",
    "共情": "empathetic",
    "empathetic": "empathetic",
    "专业": "professional",
    "professional": "professional",
}


def _unwrap_downstream_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    """解析 code/data 包装，合并 content + platform_template。"""
    root = dict(raw)

    # { code, data: { content, platform_template, strategy_id } }
    if isinstance(raw.get("data"), dict):
        data = dict(raw["data"])
        content = data.get("content") if isinstance(data.get("content"), dict) else {}
        merged: dict[str, Any] = {
            "strategy_id": data.get("strategy_id"),
            "strategy_type": data.get("strategy_type"),
            "generated_at": data.get("generated_at"),
            "recommended_styles": content.get("recommended_styles") or [],
            "template_library": content.get("template_library") or {},
            "platform_template": data.get("platform_template") or {},
        }
        # 兼容旧版扁平字段
        if data.get("post_style"):
            merged["post_style"] = data["post_style"]
        if data.get("template_library") and not content.get("template_library"):
            merged["template_library"] = data["template_library"]
        return merged

    # 直接传 data 层（无 code）
    if raw.get("content") and isinstance(raw.get("content"), dict):
        content = dict(raw["content"])
        return {
            "strategy_id": raw.get("strategy_id"),
            "strategy_type": raw.get("strategy_type"),
            "generated_at": raw.get("generated_at"),
            "recommended_styles": content.get("recommended_styles") or [],
            "template_library": content.get("template_library") or {},
            "platform_template": raw.get("platform_template") or {},
            "post_style": raw.get("post_style"),
        }

    return root


def _normalize_material_trait(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "image_text"
    if text in MATERIAL_TRAIT_ALIASES:
        return MATERIAL_TRAIT_ALIASES[text]
    lowered = text.lower().replace(" ", "_")
    return MATERIAL_TRAIT_ALIASES.get(lowered, lowered if lowered in MATERIAL_TRAITS else "image_text")


def _pick_material_trait(
    material_features: Any,
    platform_template: Mapping[str, Any] | None = None,
) -> str:
    content_type = str((platform_template or {}).get("content_type") or "").strip()
    if content_type:
        mapped = _normalize_material_trait(content_type)
        if mapped:
            return mapped

    if isinstance(material_features, list) and material_features:
        first = material_features[0]
        if isinstance(first, dict):
            return _normalize_material_trait(first.get("material_type"))
        return _normalize_material_trait(first)

    if isinstance(material_features, str):
        return _normalize_material_trait(material_features)
    return "image_text"


def _normalize_expression_style(value: Any) -> dict[str, Any]:
    if isinstance(value, list) and value:
        return _normalize_expression_style(value[0])
    if isinstance(value, dict):
        name = str(
            value.get("style_name")
            or value.get("name")
            or value.get("style")
            or "平铺直叙"
        ).strip()
        style_id = str(
            value.get("style_id")
            or EXPRESSION_ALIASES.get(name, "")
            or EXPRESSION_ALIASES.get(str(value.get("style") or "").strip(), "")
            or "plain"
        ).strip()
        rules: list[str] = []
        tone = str(value.get("tone") or "").strip()
        if tone:
            rules.append(f"语气：{tone}")
        desc = str(value.get("description") or "").strip()
        if desc:
            rules.append(desc)
        example = str(value.get("example") or "").strip()
        if example:
            rules.append(f"示例：{example}")
        suitable = value.get("suitable") or value.get("suitable_styles") or []
        if isinstance(suitable, list) and suitable:
            rules.append("适用场景：" + "、".join(str(x) for x in suitable))
        extra = value.get("writing_rules") or value.get("rules") or []
        if isinstance(extra, list):
            rules.extend(str(item).strip() for item in extra if str(item).strip())
        return {
            "style_id": style_id,
            "name": name or EXPRESSION_STYLES.get(style_id, style_id),
            "writing_rules": rules,
            "source": value.get("source"),
        }
    text = str(value or "平铺直叙").strip()
    style_id = EXPRESSION_ALIASES.get(text, "plain")
    return {
        "style_id": style_id,
        "name": EXPRESSION_STYLES.get(style_id, text or "平铺直叙"),
        "writing_rules": [],
    }


def _normalize_tag_library(value: Any) -> dict[str, Any]:
    """兼容数组 tag_library（tag_name/tag_type）与旧 categories 结构。"""
    if isinstance(value, list):
        grouped: dict[str, list[str]] = {}
        flat: list[str] = []
        for item in value:
            if isinstance(item, dict):
                tag_name = str(item.get("tag_name") or item.get("name") or "").strip()
                tag_type = str(item.get("tag_type") or item.get("type") or "默认").strip()
                if tag_name:
                    grouped.setdefault(tag_type, []).append(
                        tag_name if tag_name.startswith("#") else f"#{tag_name}"
                    )
            elif str(item).strip():
                flat.append(str(item).strip())
        categories = [
            {"name": name, "tags": tags, "items": tags}
            for name, tags in grouped.items()
        ]
        if not categories and flat:
            categories = [{"name": "默认", "tags": flat}]
        return {
            "categories": categories,
            "raw_tags": value,
            "pick_rule": "优先使用 tag_type=pain_point 的标签作痛点，hashtags 从标签库转化",
        }

    if isinstance(value, dict):
        categories = value.get("categories")
        if isinstance(categories, list):
            return {
                "categories": categories,
                "pick_rule": str(value.get("pick_rule") or value.get("rule") or "").strip(),
            }
        tags = value.get("tags")
        if isinstance(tags, list):
            return {"categories": [{"name": "默认", "tags": tags}], "pick_rule": ""}
        return dict(value)
    return {"categories": [], "pick_rule": ""}


def _normalize_structure_templates(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    out: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        sections = [
            str(sec).strip()
            for sec in (item.get("sections") or item.get("steps") or [])
            if str(sec).strip()
        ]
        if not sections:
            for key, label in (
                ("hook_type", "钩子"),
                ("body_type", "正文"),
                ("ending_type", "结尾"),
            ):
                part = str(item.get(key) or "").strip()
                if part:
                    sections.append(f"{label}：{part}")
        name = str(
            item.get("template_name")
            or item.get("name")
            or item.get("title")
            or "结构模版"
        ).strip()
        out.append(
            {
                "template_id": str(item.get("template_id") or item.get("id") or name).strip(),
                "name": name,
                "hook_type": item.get("hook_type"),
                "body_type": item.get("body_type"),
                "ending_type": item.get("ending_type"),
                "sections": sections,
            }
        )
    return out


def _post_style_from_recommended(
    recommended_styles: Any,
    platform_template: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    platform = platform_template or {}
    if isinstance(recommended_styles, list) and recommended_styles:
        first = recommended_styles[0]
        if isinstance(first, dict):
            style_name = str(first.get("style") or first.get("name") or "推荐风格").strip()
            tone = str(first.get("tone") or "").strip()
            pain = str(first.get("trigger_pain_point") or "").strip()
            summary_parts = [part for part in (tone, pain and f"触发痛点：{pain}") if part]
            return {
                "name": style_name,
                "summary": "；".join(summary_parts) or style_name,
                "tone_keywords": [w for w in tone.replace("+", "、").split("、") if w],
                "trigger_pain_point": pain,
                "recommended_styles": recommended_styles,
            }

    post_style = platform.get("post_style") if isinstance(platform.get("post_style"), dict) else {}
    if post_style:
        return dict(post_style)
    return {
        "name": str(platform.get("content_type") or "平台推荐风格"),
        "summary": str(platform.get("body_structure") or ""),
    }


def _generation_hints_from_platform(platform_template: Mapping[str, Any] | None) -> dict[str, Any]:
    platform = platform_template or {}
    hints = {
        k: str(v)
        for k, v in platform.items()
        if k in ("content_type", "title_rule", "cover_rule", "body_structure", "length")
        and v not in (None, "")
    }
    return hints


def normalize_style_input(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """将下游接口 JSON 规范化为内部规则结构。"""
    if not isinstance(raw, Mapping) or not raw:
        return {}

    source = _unwrap_downstream_payload(raw)
    platform_template = source.get("platform_template") or {}
    if not isinstance(platform_template, dict):
        platform_template = {}

    template_library = source.get("template_library") or {}
    if not isinstance(template_library, dict):
        template_library = {}

    post_style = source.get("post_style") or _post_style_from_recommended(
        source.get("recommended_styles"),
        platform_template,
    )
    if not isinstance(post_style, dict):
        post_style = {"name": str(post_style)}

    material_trait = _pick_material_trait(
        template_library.get("material_features")
        or template_library.get("material_trait")
        or template_library.get("素材特征"),
        platform_template,
    )
    expression_raw = (
        template_library.get("expression_styles")
        or template_library.get("expression_style")
        or template_library.get("表述风格")
    )
    if not expression_raw and isinstance(source.get("recommended_styles"), list):
        first = source["recommended_styles"][0] if source["recommended_styles"] else {}
        if isinstance(first, dict) and first.get("style"):
            expression_raw = {"style_name": first.get("style"), "tone": first.get("tone")}
    expression_style = _normalize_expression_style(expression_raw)

    normalized_library = {
        "tag_library": _normalize_tag_library(
            template_library.get("tag_library") or template_library.get("标签库")
        ),
        "structure_templates": _normalize_structure_templates(
            template_library.get("structure_templates")
            or template_library.get("文章结构模版")
        ),
        "material_features": template_library.get("material_features") or [],
        "material_trait": material_trait,
        "material_trait_label": MATERIAL_TRAITS.get(material_trait, material_trait),
        "expression_styles": (
            template_library.get("expression_styles")
            if isinstance(template_library.get("expression_styles"), list)
            else []
        ),
        "expression_style": expression_style,
    }

    return {
        "source": "downstream",
        "strategy_id": source.get("strategy_id"),
        "strategy_type": source.get("strategy_type"),
        "generated_at": source.get("generated_at"),
        "post_style": post_style,
        "template_library": normalized_library,
        "platform_template": platform_template,
        "generation_hints": _generation_hints_from_platform(platform_template),
        "recommended_styles": source.get("recommended_styles") or [],
    }


# 调试样例：模拟下游接口完整返回（code + data）
DEBUG_STYLE_SAMPLES: dict[str, dict[str, Any]] = {
    "sample_local_service": {
        "code": 0,
        "data": {
            "strategy_id": "strategy_local_service",
            "strategy_type": "template",
            "generated_at": "2026-07-17T08:40:41",
            "content": {
                "recommended_styles": [
                    {
                        "style": "平铺直叙",
                        "trigger_pain_point": "流程不清",
                        "tone": "客观+清晰",
                    }
                ],
                "template_library": {
                    "tag_library": [
                        {"tag_name": "西安", "tag_type": "region", "usage_count": 0},
                        {"tag_name": "办事指南", "tag_type": "scene", "usage_count": 0},
                        {"tag_name": "咨询", "tag_type": "cta", "usage_count": 0},
                    ],
                    "structure_templates": [
                        {
                            "template_name": "痛点提问_问题解决方案_提问式",
                            "hook_type": "痛点提问",
                            "body_type": "问题解决方案",
                            "ending_type": "提问式",
                        }
                    ],
                    "material_features": [
                        {
                            "material_type": "图文",
                            "description": "适合本地服务科普",
                            "suitable_styles": ["平铺直叙"],
                        }
                    ],
                    "expression_styles": [
                        {
                            "style_name": "平铺直叙",
                            "description": "客观清晰，不夸大",
                            "tone": "客观、清晰、简洁",
                            "suitable": ["科普客观"],
                            "example": "很多人以为交上就行，其实还要关注连续时长",
                            "source": "standard",
                        }
                    ],
                },
            },
            "platform_template": {
                "content_type": "图文笔记",
                "title_rule": "18字以内，含本地场景",
                "cover_rule": "9:16竖图",
                "body_structure": "痛点引入 -> 流程说明 -> 轻引导",
                "length": "150-300字",
            },
        },
    },
    "sample_home_appliance": {
        "code": 0,
        "data": {
            "strategy_id": "strategy_home_appliance",
            "strategy_type": "template",
            "generated_at": "2026-07-17T09:15:00",
            "content": {
                "recommended_styles": [
                    {
                        "style": "对比测评",
                        "trigger_pain_point": "发热",
                        "tone": "理性+数据支撑",
                    }
                ],
                "template_library": {
                    "tag_library": [
                        {"tag_name": "空调", "tag_type": "category", "usage_count": 0},
                        {"tag_name": "避坑指南", "tag_type": "scene", "usage_count": 0},
                    ],
                    "structure_templates": [
                        {
                            "template_name": "对立钩子_对比说明_评论引导",
                            "hook_type": "反常识",
                            "body_type": "对比避坑",
                            "ending_type": "评论引导",
                        }
                    ],
                    "material_features": [
                        {
                            "material_type": "视频",
                            "description": "口播+分镜卡片",
                            "suitable_styles": ["对比测评", "对立"],
                        }
                    ],
                    "expression_styles": [
                        {
                            "style_name": "对立",
                            "description": "别只看价格，还要看安装售后",
                            "tone": "对比、避坑",
                            "suitable": ["对比测评"],
                            "example": "别只看价格，安装和售后才是坑",
                            "source": "standard",
                        }
                    ],
                },
            },
            "platform_template": {
                "content_type": "短视频",
                "title_rule": "16字以内，对比型标题",
                "cover_rule": "9:16竖图，大字封面",
                "body_structure": "钩子 -> 误区 -> 正确思路 -> 评论引导",
                "length": "150-300字",
            },
        },
    },
}


def get_debug_style_sample(sample_id: str) -> dict[str, Any] | None:
    sample = DEBUG_STYLE_SAMPLES.get(str(sample_id or "").strip())
    return deepcopy(sample) if sample else None


def resolve_style_input(
    *,
    style_input: Mapping[str, Any] | None = None,
    debug_style_sample: str | None = None,
) -> dict[str, Any]:
    if isinstance(style_input, Mapping) and style_input:
        return normalize_style_input(style_input)
    sample_id = str(debug_style_sample or "").strip()
    if sample_id:
        sample = get_debug_style_sample(sample_id)
        if sample:
            return normalize_style_input(sample)
    return {}


def style_prompt_block(style: Mapping[str, Any]) -> str:
    if not style:
        return ""
    lib = style.get("template_library") or {}
    post_style = style.get("post_style") or {}
    expr = lib.get("expression_style") or {}
    tags = lib.get("tag_library") or {}
    structures = lib.get("structure_templates") or []
    hints = style.get("generation_hints") or {}
    platform = style.get("platform_template") or {}

    lines = [
        "【下游风格/模版库规则 — 必须遵守】",
    ]
    if style.get("strategy_id"):
        lines.append(f"策略ID：{style.get('strategy_id')}（{style.get('strategy_type') or ''}）")
    lines.extend(
        [
            f"推荐帖子风格：{post_style.get('name')} — {post_style.get('summary', '')}".strip(" —"),
            f"触发痛点：{post_style.get('trigger_pain_point') or '按资料推断'}",
            f"素材特征：{lib.get('material_trait_label') or lib.get('material_trait')}",
            f"表述风格：{expr.get('name')}（{expr.get('style_id')}）",
        ]
    )
    rules = expr.get("writing_rules") or []
    if rules:
        lines.append("表述规则：")
        lines.extend(f"- {rule}" for rule in rules)
    pick_rule = tags.get("pick_rule")
    if pick_rule:
        lines.append(f"标签选用：{pick_rule}")
    if tags.get("categories"):
        lines.append("标签库：")
        for cat in tags["categories"]:
            name = cat.get("name", "")
            tag_list = ", ".join(cat.get("tags") or cat.get("items") or [])
            lines.append(f"  · {name}：{tag_list}")
    if structures:
        lines.append("结构模版（口播稿按其一组织）：")
        for tpl in structures:
            sec = " → ".join(tpl.get("sections") or [])
            lines.append(f"  · {tpl.get('name')}：{sec}")
    if platform:
        lines.append("平台模版：")
        for key in ("content_type", "title_rule", "cover_rule", "body_structure", "length"):
            val = platform.get(key)
            if val:
                lines.append(f"  · {key}：{val}")
    if hints and not platform:
        lines.append("生成提示：" + "；".join(f"{k}={v}" for k, v in hints.items()))
    return "\n".join(line for line in lines if line)


def default_media_mode_for_trait(material_trait: str) -> str:
    mapping = {
        "text_only": "cover_only",
        "image": "cover_only",
        "image_text": "note_cards",
        "video": "auto",
    }
    return mapping.get(str(material_trait or "").strip(), "auto")
