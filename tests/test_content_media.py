"""图文卡片与媒体生产测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content_quality.cover import render_cover_card, render_note_cards, split_script_lines  # noqa: E402
from centers.content_quality.media_producer import render_package_media  # noqa: E402


PACKAGE = {
    "content_id": "douyin_test_media",
    "product_name": "美的空调销售",
    "status": "script_reviewing",
    "assets": {},
    "variants": [
        {
            "variant_id": "A",
            "title": "买空调别只看价格",
            "cover_text": "空调别乱买",
            "script": "买空调别只看价格。先看安装和售后。再看能效和静音。评论区聊聊你的需求。",
            "script_quality_score": {"passed": True},
        }
    ],
}


class CoverRenderTests(unittest.TestCase):
    def test_split_script_lines(self):
        lines = split_script_lines("第一句。第二句！第三句？")
        self.assertEqual(len(lines), 3)

    def test_render_cover_and_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            variant = PACKAGE["variants"][0]
            with patch(
                "centers.content_quality.cover.generate_card_backgrounds",
                return_value=({"cover": "", "notes": []}, []),
            ):
                result = render_note_cards(
                    variant,
                    product_name="美的空调销售",
                    output_dir=tmp,
                    content_id="demo",
                    industry="家电/空调",
                    ai_backgrounds=False,
                )
            self.assertTrue(Path(result["cover_image_path"]).is_file())
            self.assertGreaterEqual(len(result["image_paths"]), 2)


class MediaProducerTests(unittest.TestCase):
    def test_note_cards_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch(
                "centers.content_quality.cover.generate_card_backgrounds",
                return_value=({"cover": "", "notes": []}, []),
            ):
                out = render_package_media(
                    dict(PACKAGE),
                    tmp,
                    mode="note_cards",
                    skip_tts=True,
                    ai_backgrounds=False,
                )
            self.assertTrue(out["success"])
            assets = out["package"]["assets"]
            self.assertEqual(assets["asset_status"], "note_cards_ready")
            self.assertGreaterEqual(len(assets["image_paths"]), 2)

    def test_video_mode_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("centers.content_quality.media_producer.ffmpeg_available", return_value=False):
                out = render_package_media(dict(PACKAGE), tmp, mode="video")
            self.assertFalse(out["success"])


if __name__ == "__main__":
    unittest.main()
