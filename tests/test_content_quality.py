"""抖音高质量内容生成核心能力测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content_quality.models import (  # noqa: E402
    ContentProject,
    assess_asset_availability,
)
from centers.content_quality.pipeline import DouyinQualityPipeline  # noqa: E402
from centers.content_quality.quality import evaluate_script  # noqa: E402


def _project(**overrides):
    data = {
        "vocab_id": "demo",
        "product_name": "测试服务",
        "business_description": "面向西安本地用户提供流程清晰的咨询服务",
        "customer_facts": [],
        "assets": [],
    }
    data.update(overrides)
    return ContentProject.from_mapping(data)


def _asset(asset_id: str, **overrides):
    data = {
        "asset_id": asset_id,
        "upload_source": "customer",
        "file_type": "image",
        "file_format": "jpg",
        "resolution": {"width": 1080, "height": 1920},
        "status": "active",
        "rights_status": "valid",
        "rights_id": f"rights_{asset_id}",
    }
    data.update(overrides)
    return data


def _script():
    lines = [
        "你还在担心选择吗",
        "先别急着看价格",
        "很多人忽略了流程",
        "结果沟通反复来回",
        "真正省心的关键",
        "是每一步都能看懂",
        "先确认你的实际需求",
        "再对照服务的范围",
        "费用和流程都问清",
        "遇到问题有人回应",
        "这些细节看似普通",
        "却会影响整个体验",
        "选择前多问一句",
        "后续就少一分焦虑",
        "如果你也拿不准",
        "可以先查看官方主页",
        "把自己的问题列出来",
        "再决定是否进一步咨询",
        "别让模糊承诺替你决定",
        "清楚透明才更安心",
    ]
    return "\n".join(lines)


def _variant(variant_id: str):
    return {
        "variant_id": variant_id,
        "variant_type": "痛点解决型",
        "target_user": "西安本地用户",
        "pain_point": "担心流程不透明",
        "main_selling_point": "流程清晰并有专人回应",
        "titles": [f"选择服务前先看清这件事{i}" for i in range(1, 7)],
        "title": "选择服务前先看清这件事",
        "script": _script(),
        "cover_text": "先看流程",
        "hashtags": ["#行业知识", "#西安本地", "#服务避坑"],
        "hashtag_hotness_verified": False,
        "pinned_comment": "官方补充：可先了解服务流程",
        "call_to_action": "查看抖音主页了解流程",
    }


class AssetAvailabilityTests(unittest.TestCase):
    def test_no_asset_routes_to_b(self):
        result = assess_asset_availability([])
        self.assertEqual(result["asset_level"], "none")
        self.assertEqual(result["routing_path"], "B")
        self.assertEqual(result["variant_c_mode"], "disabled")

    def test_partial_asset_routes_to_c(self):
        result = assess_asset_availability([_asset("a1")])
        self.assertEqual(result["asset_level"], "partial")
        self.assertEqual(result["routing_path"], "C")
        self.assertEqual(result["variant_c_mode"], "downgraded_illustrative")

    def test_three_assets_enable_variant_c(self):
        result = assess_asset_availability([_asset("a1"), _asset("a2"), _asset("a3")])
        self.assertEqual(result["asset_level"], "sufficient")
        self.assertEqual(result["routing_path"], "A")
        self.assertEqual(result["variant_c_mode"], "enabled")

    def test_asset_without_rights_is_not_usable(self):
        result = assess_asset_availability([_asset("a1", rights_status="expired")])
        self.assertEqual(result["asset_level"], "none")


class QualityGateTests(unittest.TestCase):
    def test_clean_script_passes(self):
        score = evaluate_script(_variant("A"), _project())
        self.assertTrue(score["passed"])
        self.assertGreaterEqual(score["total"], 80)

    def test_unsupported_number_is_vetoed(self):
        variant = _variant("A")
        variant["title"] = "这项服务能帮你节省20%成本"
        score = evaluate_script(variant, _project())
        self.assertIn("unsupported_numeric_claim", score["veto_items"])
        self.assertFalse(score["passed"])

    def test_supported_number_is_allowed(self):
        variant = _variant("A")
        variant["title"] = "客户资料确认可节省20%成本"
        project = _project(customer_facts=["客户书面确认可节省20%成本"])
        score = evaluate_script(variant, project)
        self.assertNotIn("unsupported_numeric_claim", score["veto_items"])

    def test_off_platform_contact_is_vetoed(self):
        variant = _variant("A")
        variant["call_to_action"] = "加微信继续沟通"
        score = evaluate_script(variant, _project())
        self.assertIn("off_platform_diversion", score["veto_items"])


class PipelineTests(unittest.TestCase):
    def test_pipeline_writes_json_and_compatible_markdown(self):
        response = {
            "target_user": {
                "labels": ["西安本地用户"],
                "core_pain_points": ["流程不透明"],
                "conversion_blockers": ["担心不靠谱"],
            },
            "selling_points": {
                "functional": ["流程清晰"],
                "emotional": ["减少焦虑"],
                "price_or_efficiency": ["减少重复沟通"],
                "competitive": ["专人回应"],
            },
            "variants": [_variant("A"), _variant("B")],
        }

        def fake_llm(_prompt: str, _max_tokens: int) -> str:
            return json.dumps(response, ensure_ascii=False)

        pipeline = DouyinQualityPipeline(fake_llm)
        package = pipeline.generate(_project())
        self.assertEqual(package["status"], "script_reviewing")
        self.assertEqual(len(package["variants"]), 2)
        self.assertIsNone(package["selected_variant_id"])
        self.assertEqual(package["routing_path"], "B")

        with tempfile.TemporaryDirectory() as tmp:
            paths = pipeline.write_outputs(package, tmp)
            markdown = Path(paths["markdown"]).read_text(encoding="utf-8")
            saved = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
            self.assertIn("### A 痛点解决型", markdown)
            self.assertIn("### B 对比避坑型", markdown)
            self.assertEqual(saved["content_id"], package["content_id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
