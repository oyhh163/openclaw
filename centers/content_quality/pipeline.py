"""抖音高质量脚本生成、质量门与发布包输出。"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .models import ContentProject, assess_asset_availability
from .quality import evaluate_script


LlmCall = Callable[[str, int], str]

VARIANT_TYPES = {
    "A": "痛点解决型",
    "B": "对比避坑型",
    "C": "真实场景/案例型",
}


def _strip_model_thinking(text: str) -> str:
    cleaned = text
    patterns = [
        r"<\s*think\s*>[\s\S]*?<\s*/\s*think\s*>",
        r"<think>[\s\S]*?(?:</think>|$)",
    ]
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    return cleaned.strip()


def _extract_json(text: str) -> dict[str, Any]:
    if not text:
        raise ValueError("模型未返回内容")
    source = _strip_model_thinking(text.strip())
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", source)
    if fenced:
        source = fenced.group(1).strip()
    start, end = source.find("{"), source.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型返回内容不包含 JSON 对象")
    try:
        parsed = json.loads(source[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"模型返回 JSON 解析失败: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("模型返回 JSON 必须是对象")
    return parsed


def _clean_list(value: Any, limit: int = 20) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))[:limit]


def project_from_vocab(vocab_id: str) -> ContentProject:
    """兼容旧按钮：从词库构造最小内容项目。"""
    from centers.vocab import VocabCenter

    vocab = VocabCenter().load(vocab_id)
    description = str(vocab.get("business_description") or vocab.get("description") or "")
    facts = _clean_list(vocab.get("customer_facts") or vocab.get("verified_facts"))
    return ContentProject.from_mapping(
        {
            "vocab_id": vocab_id,
            "product_name": vocab.get("name") or vocab_id,
            "business_description": description,
            "industry": vocab.get("business") or "通用",
            "supplement_requirements": (
                (vocab.get("platform_hints") or {}).get("douyin") or {}
            ).get("note", ""),
            "customer_facts": facts,
            "lead_target": vocab.get("lead_target") or 5,
            "assets": vocab.get("assets") or [],
        }
    )


class DouyinQualityPipeline:
    """生成结构化抖音脚本，并用确定性规则执行发布前质量门。"""

    def __init__(self, llm_call: LlmCall, *, max_rewrites: int = 2):
        self.llm_call = llm_call
        self.max_rewrites = max(0, min(2, int(max_rewrites)))

    def generate(self, project: ContentProject) -> dict[str, Any]:
        availability = assess_asset_availability(project.assets)
        prompt = self._build_generation_prompt(project, availability)
        raw = self.llm_call(prompt, 8192)
        generated = _extract_json(raw)
        package = self._normalize_package(generated, project, availability)

        quality_round = 1
        for index, variant in enumerate(package["variants"]):
            score = evaluate_script(variant, project, round_no=quality_round)
            variant["script_quality_score"] = score
            rewrite_count = 0
            while score["rewrite_required"] and rewrite_count < self.max_rewrites:
                rewrite_count += 1
                quality_round = rewrite_count + 1
                rewritten = self._rewrite_variant(project, availability, variant, score)
                variant.update(rewritten)
                score = evaluate_script(variant, project, round_no=quality_round)
                variant["script_quality_score"] = score
            package["variants"][index] = variant

        failed = [item for item in package["variants"] if not item["script_quality_score"]["passed"]]
        passed_count = len(package["variants"]) - len(failed)
        has_veto = any(item["script_quality_score"]["veto_items"] for item in failed)
        if passed_count:
            package["status"] = "script_reviewing"
        elif has_veto:
            package["status"] = "rejected"
        else:
            package["status"] = "script_rewrite_required"
        package["quality_summary"] = {
            "passed_variants": passed_count,
            "failed_variants": len(failed),
            "manual_review_required": True,
            "review_role": "content_reviewer",
        }
        package["status_history"].append(
            {
                "from": "script_generating",
                "to": package["status"],
                "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "actor": "system",
                "reason": "AI 生成及确定性质量门执行完成",
            }
        )
        return package

    def write_outputs(
        self,
        package: dict[str, Any],
        output_dir: str | os.PathLike[str],
    ) -> dict[str, str]:
        target = Path(output_dir).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        json_path = target / "抖音.json"
        markdown_path = target / "抖音.md"
        json_path.write_text(
            json.dumps(package, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        markdown_path.write_text(self.render_markdown(package), encoding="utf-8")
        paths = {"json": str(json_path), "markdown": str(markdown_path)}
        self._register_content_log(package, paths)
        return paths

    @staticmethod
    def _register_content_log(
        package: dict[str, Any], paths: dict[str, str]
    ) -> None:
        """登记到当前工程内容看板；部署到 workspace 后路径保持一致。"""
        log_path = Path(__file__).resolve().parents[1] / "content_log.json"
        records: list[dict[str, Any]] = []
        try:
            loaded = json.loads(log_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                records = [item for item in loaded if isinstance(item, dict)]
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            records = []

        content_id = str(package.get("content_id") or "")
        records = [item for item in records if item.get("id") != content_id]
        output_files = [os.path.abspath(path) for path in paths.values()]
        records.insert(
            0,
            {
                "id": content_id,
                "platform": "douyin",
                "trigger_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "status": "completed",
                "script": "centers.content_quality.pipeline",
                "output_files": output_files,
                "summary": (
                    f"高质量内容待审：{package.get('product_name', '')}，"
                    f"{len(package.get('variants') or [])} 个变体"
                ),
            },
        )
        tmp_path = log_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, log_path)

    def _build_generation_prompt(
        self, project: ContentProject, availability: dict[str, Any]
    ) -> str:
        allowed_variants = ["A", "B"] + (
            ["C"] if availability["variant_c_mode"] == "enabled" else []
        )
        title_count = 18 if len(allowed_variants) == 3 else 12
        facts = json.dumps(project.as_prompt_context(), ensure_ascii=False, indent=2)
        routing = json.dumps(availability, ensure_ascii=False, indent=2)
        style_rules = project.style_rules_text()
        style_section = f"\n内容风格与模版库规则：\n{style_rules}\n" if style_rules else "\n"
        return f"""你是 OpenClaw 抖音高质量内容生成器。只输出合法 JSON，不要 markdown 包裹或解释。

客户已确认资料（唯一事实来源）：
{facts}

素材综合判定：
{routing}
{style_section}
硬规则：
1. 仅生成 15-40 秒竖版短视频口播稿；每个脚本 150-300 字，每句尽量不超过15字。
2. 前3秒使用直接提问、反常识、情绪共鸣之一；没有客户资料支撑时禁止创造百分比、金额、时长、人数、销量、效果数字。
3. 禁止伪造案例、资质、评价、成交、实拍效果。禁止微信、QQ、手机号、二维码和外链；CTA 仅限抖音主页、私信、官方表单、购物车。
4. 允许变体仅为 {allowed_variants}。A=痛点解决型，B=对比避坑型，C=真实场景/案例型。
5. 每个变体生成6个不同角度标题，总标题数应为 {title_count}。标题同样不得使用无依据数字。
6. 不得选择变体或标题；selected_variant_id 和 selected_titles 留给人工。
7. 内容要像真人说话，避免“综上所述、首先其次最后、建议您”等 AI 腔。
8. pinned_comment 只能作为品牌号官方补充说明，不得伪装普通用户。

输出 JSON 结构：
{{
  "target_user": {{
    "labels": ["标签"],
    "core_pain_points": ["痛点"],
    "conversion_blockers": ["阻力"]
  }},
  "selling_points": {{
    "functional": ["有资料支撑的功能卖点"],
    "emotional": ["情感卖点"],
    "price_or_efficiency": ["不得编造数字"],
    "competitive": ["有资料支撑的差异点"]
  }},
  "variants": [
    {{
      "variant_id": "A",
      "variant_type": "痛点解决型",
      "target_user": "明确人群",
      "pain_point": "明确痛点",
      "main_selling_point": "核心卖点",
      "titles": ["标题1", "标题2", "标题3", "标题4", "标题5", "标题6"],
      "script": "150-300字口播稿",
      "cover_text": "封面大字",
      "hashtags": ["#热门或行业标签", "#精准标签", "#品牌或地域标签"],
      "hashtag_hotness_verified": false,
      "pinned_comment": "官方补充说明",
      "call_to_action": "抖音站内转化动作"
    }}
  ]
}}"""

    def _rewrite_variant(
        self,
        project: ContentProject,
        availability: dict[str, Any],
        variant: dict[str, Any],
        score: dict[str, Any],
    ) -> dict[str, Any]:
        prompt = f"""你是抖音脚本改写器。只输出单个合法 JSON 对象，不要解释。
客户事实：
{json.dumps(project.as_prompt_context(), ensure_ascii=False)}
内容风格与模版库：
{project.style_rules_text()}
素材判定：
{json.dumps(availability, ensure_ascii=False)}
原变体：
{json.dumps(variant, ensure_ascii=False)}
质量问题：
{json.dumps(score, ensure_ascii=False)}

在不创造新事实和数字的前提下修复所有扣分项。保持 variant_id 不变。
输出字段：variant_id, variant_type, target_user, pain_point, main_selling_point, titles（6条）, script, cover_text, hashtags（至少3条）, hashtag_hotness_verified, pinned_comment, call_to_action。"""
        return self._normalize_variant(_extract_json(self.llm_call(prompt, 4096)), variant["variant_id"])

    def _normalize_package(
        self,
        raw: dict[str, Any],
        project: ContentProject,
        availability: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = ["A", "B"] + (
            ["C"] if availability["variant_c_mode"] == "enabled" else []
        )
        by_id: dict[str, dict[str, Any]] = {}
        for item in raw.get("variants") or []:
            if not isinstance(item, dict):
                continue
            variant_id = str(item.get("variant_id") or "").upper()
            if variant_id in allowed and variant_id not in by_id:
                by_id[variant_id] = self._normalize_variant(item, variant_id)
        missing = [variant_id for variant_id in allowed if variant_id not in by_id]
        if missing:
            raise ValueError("模型缺少必要变体：" + ", ".join(missing))

        variants = [by_id[variant_id] for variant_id in allowed]
        title_candidates = [
            {"variant_id": variant["variant_id"], "title": title}
            for variant in variants
            for title in variant["titles"]
        ]
        now = datetime.now().astimezone()
        content_id = f"douyin_{now.strftime('%Y%m%d%H%M%S')}"
        source_assets = []
        for asset in project.assets:
            asset_id = str(asset.get("asset_id") or "").strip()
            if not asset_id:
                continue
            source_assets.append(
                {
                    "asset_id": asset_id,
                    "shot_no": None,
                    "origin": "customer_asset",
                    "file_path": str(asset.get("file_path") or ""),
                    "rights_id": str(asset.get("rights_id") or ""),
                    "note": "脚本阶段登记；成片前必须绑定具体镜头",
                }
            )

        target_user = raw.get("target_user") if isinstance(raw.get("target_user"), dict) else {}
        selling_points = (
            raw.get("selling_points") if isinstance(raw.get("selling_points"), dict) else {}
        )
        return {
            "content_id": content_id,
            "content_version": "1.0",
            "vocab_id": project.vocab_id,
            "campaign_id": project.campaign_id,
            "status": "script_generating",
            "status_history": [
                {
                    "from": "asset_availability_check",
                    "to": "script_generating",
                    "at": now.isoformat(timespec="seconds"),
                    "actor": "system",
                    "reason": "素材路径判定完成，生成可用内容变体",
                }
            ],
            "platform": "douyin",
            "product_category": project.product_category,
            "industry": project.industry,
            "product_name": project.product_name,
            "conversion_goal": project.conversion_goal,
            "routing_path": availability["routing_path"],
            "asset_availability": availability,
            "target_user": {
                "labels": _clean_list(target_user.get("labels"), 10),
                "core_pain_points": _clean_list(target_user.get("core_pain_points"), 10),
                "conversion_blockers": _clean_list(
                    target_user.get("conversion_blockers"), 10
                ),
            },
            "selling_points": {
                "functional": _clean_list(selling_points.get("functional"), 10),
                "emotional": _clean_list(selling_points.get("emotional"), 10),
                "price_or_efficiency": _clean_list(
                    selling_points.get("price_or_efficiency"), 10
                ),
                "competitive": _clean_list(selling_points.get("competitive"), 10),
            },
            "title_candidates": title_candidates,
            "variants": variants,
            "selected_variant_id": None,
            "selected_titles": {"primary": "", "backups": []},
            "storyboard": [],
            "assets": {
                "video_path": "",
                "cover_image_path": "",
                "subtitle_path": "",
                "image_paths": [],
                "asset_status": "not_started",
                "rights_verified": False,
                "rights_records": [],
                "slideshow_mode": False,
                "routing_path": availability["routing_path"],
                "source": source_assets,
            },
            "lead_target": {
                "window_days": 7,
                "valid_leads_target": project.lead_target,
                "source": "content_project",
                "vocab_default_applied": False,
            },
            "style_input": project.resolved_style_config(),
        "strategy_id": project.resolved_style_config().get("strategy_id"),
            "final_publish_score": {
                "total": 0,
                "passed": False,
                "status": "pending_assets",
                "dimensions": {},
                "veto_items": [],
                "manual_review_comments": [],
            },
            "manual_edits": [],
            "approval_records": [],
            "workflow_warnings": [
                "competitor_review 需由 content_reviewer 确认或命中7天复用",
                "selected_variant_id 与 selected_titles 需人工选择",
                "脚本通过不代表成片或发布已获批准",
            ],
            "publish_feedback": {
                "published_at": "",
                "platform_item_id": "",
                "platform_url": "",
                "play_count": 0,
                "completion_rate": None,
                "like_rate": None,
                "comment_rate": None,
                "share_rate": None,
                "valid_leads": 0,
                "next_action": "",
            },
        }

    @staticmethod
    def _normalize_variant(raw: dict[str, Any], variant_id: str) -> dict[str, Any]:
        titles = _clean_list(raw.get("titles"), 6)
        fallback_title = str(raw.get("title") or "").strip()
        if fallback_title and fallback_title not in titles:
            titles.insert(0, fallback_title)
        if len(titles) < 6:
            raise ValueError(f"变体 {variant_id} 需要 6 个候选标题，实际 {len(titles)} 个")
        return {
            "variant_id": variant_id,
            "variant_type": VARIANT_TYPES[variant_id],
            "target_user": str(raw.get("target_user") or "").strip(),
            "pain_point": str(raw.get("pain_point") or "").strip(),
            "main_selling_point": str(raw.get("main_selling_point") or "").strip(),
            "titles": titles[:6],
            "title": titles[0],
            "script": str(raw.get("script") or "").strip(),
            "cover_text": str(raw.get("cover_text") or "").strip(),
            "hashtags": _clean_list(raw.get("hashtags"), 8),
            "hashtag_hotness_verified": bool(raw.get("hashtag_hotness_verified", False)),
            "pinned_comment": str(raw.get("pinned_comment") or "").strip(),
            "call_to_action": str(raw.get("call_to_action") or "").strip(),
        }

    @staticmethod
    def render_markdown(package: dict[str, Any]) -> str:
        """同时满足完整发布包展示和旧 parse_angle_from_markdown 解析器。"""
        lines = [
            f"# 内容发布包：{package['product_name']} - 抖音 - {datetime.now():%Y-%m-%d}",
            "",
            f"- 内容ID：`{package['content_id']}`",
            f"- 版本：`{package['content_version']}`",
            f"- 状态：`{package['status']}`",
            f"- 素材路径：Path {package['routing_path']}",
            "- 发布方式：人工审核后手动发布",
            "",
            "## 1. 客户产品摘要",
            "",
            f"- 行业：{package['industry']}",
            f"- 产品分类：{package['product_category']}",
            f"- 转化目标：{package['conversion_goal']}",
            "",
            "## 2. 目标人群与核心痛点",
            "",
            "- 人群：" + "、".join(package["target_user"]["labels"]),
            "- 痛点：" + "、".join(package["target_user"]["core_pain_points"]),
            "- 转化阻力：" + "、".join(package["target_user"]["conversion_blockers"]),
            "",
            "## 3. 内容变体（待单人审核）",
            "",
        ]
        for variant in package["variants"]:
            score = variant["script_quality_score"]
            lines.extend(
                [
                    f"### {variant['variant_id']} {variant['variant_type']}",
                    "",
                    f"**标题（候选1）：** {variant['title']}",
                    "",
                    variant["script"],
                    "",
                    f"**封面提示词：** 抖音9:16竖版封面，大字「{variant['cover_text']}」，画面不得伪造客户实拍或案例",
                    "",
                    "**候选标题：**",
                    *[f"- {title}" for title in variant["titles"]],
                    "",
                    f"**话题标签：** {' '.join(variant['hashtags'])}",
                    "",
                    f"**官方置顶评论：** {variant['pinned_comment']}",
                    "",
                    f"**站内转化：** {variant['call_to_action']}",
                    "",
                    f"**脚本质量评分：** {score['total']}/100；"
                    + ("通过，待人工复核" if score["passed"] else "未通过"),
                    "",
                    "---",
                    "",
                ]
            )
        lines.extend(
            [
                "## 4. 人工选择区",
                "",
                "- [ ] 先选择一个 `selected_variant_id`",
                "- [ ] 再只为该变体选择 1 个主标题 + 2 个备用标题",
                "- [ ] 内容评审人确认事实、品牌调性与发布风险",
                "",
                "## 5. 素材授权摘要",
                "",
                f"- 素材等级：`{package['asset_availability']['asset_level']}`",
                f"- 变体 C：`{package['asset_availability']['variant_c_mode']}`",
                f"- 已登记 source：{len(package['assets']['source'])} 项",
                "",
                "> AI 评分通过不等于允许发布。成片、素材授权、标题及人工审核均完成后方可手动发布。",
                "",
            ]
        )
        return "\n".join(lines)


def load_project_file(path: str | os.PathLike[str]) -> ContentProject:
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("内容项目文件必须是 JSON 对象")
    return ContentProject.from_mapping(data)


def default_vocab_id() -> str:
    return os.environ.get("OPENCLAW_CONTENT_VOCAB_ID", "social_security").strip()


def generation_output_dir(base: str | None = None) -> str:
    root = Path(base or os.environ.get("OPENCLAW_CONTENT_OUTPUT", "~/Desktop/销售话术"))
    return str(root.expanduser() / time.strftime("%Y-%m-%d"))
