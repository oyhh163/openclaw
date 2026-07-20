"""AI 背景与主题解析测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content_quality.background_gen import (  # noqa: E402
    build_cover_background_prompt,
    resolve_card_theme,
)
from centers.content_quality.cover import split_script_lines  # noqa: E402


class BackgroundGenTest(unittest.TestCase):
    def test_resolve_home_appliance_theme(self):
        self.assertEqual(
            resolve_card_theme(industry="家电/空调", product_name="美的空调销售"),
            "home_appliance",
        )

    def test_cover_prompt_contains_product(self):
        prompt = build_cover_background_prompt(
            product_name="美的空调销售",
            cover_text="别乱选空调",
            title="夏天降温",
        )
        self.assertIn("美的空调销售", prompt)
        self.assertIn("no text", prompt.lower())

    def test_split_ignores_placeholder_script(self):
        self.assertEqual(split_script_lines("..."), [])


if __name__ == "__main__":
    unittest.main()
