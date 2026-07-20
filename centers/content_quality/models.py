"""内容项目输入规范化与素材路径判定。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


SUPPORTED_ASSET_TYPES = {"video", "image"}
SUPPORTED_FORMATS = {"mp4", "mov", "avi", "jpg", "jpeg", "png", "webp"}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in value.replace("，", ",").split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _extract_style_input(data: Mapping[str, Any]) -> dict[str, Any]:
    """从 project 或顶层字段提取外部 style_input。"""
    for key in ("style_input", "style", "style_config"):
        value = data.get(key)
        if isinstance(value, dict) and value:
            return dict(value)
    post_style = data.get("post_style")
    template_library = data.get("template_library") or data.get("模版库")
    if isinstance(post_style, dict) or isinstance(template_library, dict):
        payload: dict[str, Any] = {}
        if isinstance(post_style, dict):
            payload["post_style"] = post_style
        if isinstance(template_library, dict):
            payload["template_library"] = template_library
        return payload
    return {}


@dataclass
class ContentProject:
    """高质量内容生成所需的最小项目输入。"""

    vocab_id: str
    product_name: str
    business_description: str
    industry: str = "通用"
    product_category: str = "服务类"
    supplement_requirements: str = ""
    conversion_goal: str = "咨询"
    lead_target: int = 5
    customer_facts: list[str] = field(default_factory=list)
    forbidden_expressions: list[str] = field(default_factory=list)
    assets: list[dict[str, Any]] = field(default_factory=list)
    campaign_id: str | None = None
    reviewer: str = "content_reviewer"
    style_input: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ContentProject":
        business_description = _text(
            data.get("business_description") or data.get("description")
        )
        product_name = _text(data.get("product_name") or data.get("name"))
        vocab_id = _text(data.get("vocab_id") or data.get("_vocab_id"))
        if not vocab_id:
            raise ValueError("缺少 vocab_id")
        if not product_name:
            raise ValueError("缺少 product_name/词库名称")
        if len(business_description) < 10:
            raise ValueError("business_description 至少需要 10 个字")

        try:
            lead_target = max(1, int(data.get("lead_target") or 5))
        except (TypeError, ValueError):
            lead_target = 5

        assets = data.get("assets") if isinstance(data.get("assets"), list) else []
        return cls(
            vocab_id=vocab_id,
            product_name=product_name,
            business_description=business_description,
            industry=_text(data.get("industry") or data.get("business")) or "通用",
            product_category=_text(data.get("product_category")) or "服务类",
            supplement_requirements=_text(
                data.get("supplement_requirements") or data.get("extra_hints")
            ),
            conversion_goal=_text(data.get("conversion_goal")) or "咨询",
            lead_target=lead_target,
            customer_facts=_string_list(
                data.get("customer_facts") or data.get("verified_facts")
            ),
            forbidden_expressions=_string_list(data.get("forbidden_expressions")),
            assets=[dict(item) for item in assets if isinstance(item, Mapping)],
            campaign_id=_text(data.get("campaign_id")) or None,
            reviewer=_text(data.get("reviewer")) or "content_reviewer",
            style_input=_extract_style_input(data),
        )

    def source_facts_text(self) -> str:
        """供事实一致性检查使用；只有这些文本中的数字才视为已有支撑。"""
        return "\n".join(
            part
            for part in (
                self.business_description,
                self.supplement_requirements,
                *self.customer_facts,
            )
            if part
        )

    def resolved_style_config(self) -> dict[str, Any]:
        from centers.content.style_input import normalize_style_input

        return normalize_style_input(self.style_input)

    def style_rules_text(self) -> str:
        from centers.content.style_input import style_prompt_block

        return style_prompt_block(self.resolved_style_config())

    def as_prompt_context(self) -> dict[str, Any]:
        style = self.resolved_style_config()
        lib = style.get("template_library") or {}
        return {
            "vocab_id": self.vocab_id,
            "product_name": self.product_name,
            "business_description": self.business_description,
            "industry": self.industry,
            "product_category": self.product_category,
            "supplement_requirements": self.supplement_requirements,
            "conversion_goal": self.conversion_goal,
            "lead_target": self.lead_target,
            "customer_facts": self.customer_facts,
            "forbidden_expressions": self.forbidden_expressions,
            "post_style": style.get("post_style"),
            "material_trait": lib.get("material_trait"),
            "expression_style_id": (lib.get("expression_style") or {}).get("style_id"),
        }


def _asset_is_usable(asset: Mapping[str, Any]) -> bool:
    file_type = _text(asset.get("file_type")).lower()
    file_format = _text(asset.get("file_format")).lower().lstrip(".")
    if file_type not in SUPPORTED_ASSET_TYPES or file_format not in SUPPORTED_FORMATS:
        return False
    if _text(asset.get("status") or "active").lower() != "active":
        return False
    rights = asset.get("rights") if isinstance(asset.get("rights"), Mapping) else {}
    rights_status = _text(asset.get("rights_status") or rights.get("status")).lower()
    if rights_status != "valid" or not _text(
        asset.get("rights_id") or rights.get("rights_id")
    ):
        return False
    resolution = asset.get("resolution") or {}
    try:
        width = int(resolution.get("width") or 0)
        height = int(resolution.get("height") or 0)
    except (TypeError, ValueError):
        return False
    short_edge, long_edge = sorted((width, height))
    return short_edge >= 720 and long_edge >= 1280


def assess_asset_availability(
    assets: list[dict[str, Any]], estimated_shots: int = 6
) -> dict[str, Any]:
    """按文档 3.3 节统一判定素材等级、制作路径与变体 C。"""
    usable = [
        asset
        for asset in assets
        if _text(asset.get("upload_source")).lower() == "customer"
        and _asset_is_usable(asset)
    ]
    covered_shots: set[int] = set()
    for index, asset in enumerate(usable, start=1):
        raw = asset.get("covered_shots")
        if isinstance(raw, list):
            for shot in raw:
                try:
                    covered_shots.add(int(shot))
                except (TypeError, ValueError):
                    continue
        elif index <= estimated_shots:
            covered_shots.add(index)

    coverage = round(min(100.0, len(covered_shots) / max(1, estimated_shots) * 100), 1)
    if len(usable) >= 3 and coverage >= 50:
        level, path, variant_c = "sufficient", "A", "enabled"
    elif usable:
        level, path, variant_c = "partial", "C", "downgraded_illustrative"
    else:
        level, path, variant_c = "none", "B", "disabled"

    return {
        "asset_level": level,
        "variant_c_mode": variant_c,
        "routing_path": path,
        "asset_count": len(usable),
        "asset_coverage_percent": coverage,
        "usable_asset_ids": [
            _text(asset.get("asset_id")) for asset in usable if _text(asset.get("asset_id"))
        ],
    }
