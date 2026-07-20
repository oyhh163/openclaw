"""内容生成 API 单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content_generate_api import generate_content  # noqa: E402


MOCK_PACKAGE = {
    "content_id": "douyin_test001",
    "content_version": "v1",
    "status": "script_reviewing",
    "routing_path": "B",
    "product_name": "测试产品",
    "vocab_id": "demo",
    "variants": [{"variant_id": "A"}, {"variant_id": "B"}],
    "quality_summary": {"passed_variants": 2, "total_variants": 2},
}


class ContentGenerateApiTest(unittest.TestCase):
    def test_missing_api_key(self):
        with patch(
            "platforms.content_gen_unified.resolve_llm_config",
            return_value={"provider": "minimax", "api_key": "", "api_url": "", "model": ""},
        ):
            result = generate_content({"platform": "douyin", "project": {"product_name": "x"}})
        self.assertFalse(result["success"])
        self.assertIn("MINIMAX_API_KEY", result["error"])

    def test_unsupported_platform(self):
        result = generate_content({"platform": "xiaohongshu"})
        self.assertFalse(result["success"])
        self.assertIn("仅支持", result["error"])

    def test_success_flow(self):
        def fake_llm(prompt, max_tokens=4096, *, system_prompt=None, temperature=0.65):
            return "{}"

        class FakePipeline:
            def __init__(self, llm_call, max_rewrites=2):
                pass

            def generate(self, project):
                return dict(MOCK_PACKAGE)

            def write_outputs(self, package, output_dir):
                return {"json": f"{output_dir}/抖音.json", "markdown": f"{output_dir}/抖音.md"}

        with patch(
            "platforms.content_gen_unified.resolve_llm_config",
            return_value={
                "provider": "minimax",
                "api_key": "test",
                "api_url": "https://api.minimaxi.com/v1/chat/completions",
                "model": "MiniMax-M3",
            },
        ):
            with patch("centers.content_generate_api.DouyinQualityPipeline", FakePipeline):
                result = generate_content(
                    {
                        "platform": "douyin",
                        "project": {
                            "vocab_id": "demo",
                            "product_name": "测试产品",
                            "business_description": "面向本地用户提供流程清晰的测试咨询服务",
                        },
                    }
                )
        self.assertTrue(result["success"])
        self.assertEqual(result["content_id"], "douyin_test001")
        self.assertEqual(result["variants_count"], 2)


if __name__ == "__main__":
    unittest.main()
