"""外部下游 style_input 解析与生成入参测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content.style_input import (  # noqa: E402
    DEBUG_STYLE_SAMPLES,
    normalize_style_input,
    resolve_style_input,
    style_prompt_block,
)
from centers.content_generate_api import _extract_style_from_payload, _resolve_media_mode, _resolve_project  # noqa: E402
from centers.content_quality.models import ContentProject  # noqa: E402


class StyleInputTests(unittest.TestCase):
    def test_debug_samples_use_downstream_shape(self):
        sample = DEBUG_STYLE_SAMPLES["sample_local_service"]
        self.assertEqual(sample.get("code"), 0)
        self.assertIn("content", sample["data"])

    def test_normalize_downstream_response(self):
        normalized = normalize_style_input(DEBUG_STYLE_SAMPLES["sample_home_appliance"])
        self.assertEqual(normalized["strategy_id"], "strategy_home_appliance")
        self.assertEqual(normalized["post_style"]["name"], "对比测评")
        self.assertEqual(normalized["post_style"]["trigger_pain_point"], "发热")
        lib = normalized["template_library"]
        self.assertEqual(lib["material_trait"], "video")
        self.assertEqual(lib["expression_style"]["style_id"], "contrast")
        self.assertTrue(lib["tag_library"]["categories"])
        self.assertTrue(normalized["platform_template"]["title_rule"])

    def test_structure_template_hook_body_ending(self):
        normalized = normalize_style_input(DEBUG_STYLE_SAMPLES["sample_local_service"])
        tpl = normalized["template_library"]["structure_templates"][0]
        self.assertEqual(tpl["name"], "痛点提问_问题解决方案_提问式")
        self.assertIn("钩子", tpl["sections"][0])

    def test_tag_library_array_grouping(self):
        normalized = normalize_style_input(DEBUG_STYLE_SAMPLES["sample_local_service"])
        categories = normalized["template_library"]["tag_library"]["categories"]
        names = {cat["name"] for cat in categories}
        self.assertIn("region", names)

    def test_style_prompt_includes_platform_template(self):
        text = style_prompt_block(resolve_style_input(debug_style_sample="sample_local_service"))
        self.assertIn("平台模版", text)
        self.assertIn("strategy_local_service", text)

    def test_payload_accepts_full_downstream_body(self):
        project = _resolve_project(
            {
                "style_input": DEBUG_STYLE_SAMPLES["sample_home_appliance"],
                "project": {
                    "vocab_id": "demo",
                    "product_name": "测试产品",
                    "business_description": "面向西安本地用户提供流程清晰的测试咨询服务",
                },
            }
        )
        cfg = project.resolved_style_config()
        self.assertEqual(cfg["strategy_id"], "strategy_home_appliance")
        self.assertEqual(cfg["template_library"]["material_trait"], "video")

    def test_extract_from_code_data_wrapper(self):
        style = _extract_style_from_payload(
            {"style_input": DEBUG_STYLE_SAMPLES["sample_local_service"]}
        )
        self.assertEqual(style["template_library"]["material_trait"], "image_text")

    def test_media_mode_from_platform_content_type(self):
        project = ContentProject.from_mapping(
            {
                "vocab_id": "demo",
                "product_name": "测试",
                "business_description": "面向西安本地用户提供流程清晰的测试咨询服务",
                "style_input": DEBUG_STYLE_SAMPLES["sample_home_appliance"],
            }
        )
        self.assertEqual(_resolve_media_mode({}, project), "auto")


if __name__ == "__main__":
    unittest.main()
