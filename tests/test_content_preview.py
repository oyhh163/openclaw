"""内容图文预览单元测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from centers.content_preview import (  # noqa: E402
    build_image_text_slides,
    enrich_content_log_record,
    is_image_path,
    resolve_content_output_path,
)


class ContentPreviewTest(unittest.TestCase):
    def test_is_image_path(self):
        self.assertTrue(is_image_path("cover.jpg"))
        self.assertFalse(is_image_path("抖音.json"))

    def test_resolve_content_output_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "2026-07-17" / "抖音.md"
            target.parent.mkdir(parents=True)
            target.write_text("hello", encoding="utf-8")
            ok, path = resolve_content_output_path(str(target), base=str(base))
            self.assertTrue(ok)
            self.assertEqual(path, str(target.resolve()))

    def test_build_image_text_slides(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            media = out / "media" / "douyin_test001"
            media.mkdir(parents=True)
            cover = media / "cover.jpg"
            note = media / "note_01.jpg"
            cover.write_bytes(b"fake")
            note.write_bytes(b"fake")
            package = {
                "content_id": "douyin_test001",
                "product_name": "测试产品",
                "variants": [
                    {
                        "variant_id": "A",
                        "title": "测试标题",
                        "cover_text": "封面大字",
                        "script": "第一句。第二句！",
                    }
                ],
            }
            preview = build_image_text_slides(package, output_dir=out)
            self.assertEqual(len(preview["slides"]), 3)
            self.assertEqual(preview["slides"][0]["kind"], "cover")
            self.assertEqual(preview["slides"][1]["caption"], "第一句。")
            self.assertTrue(preview["slides"][0]["image_path"])

    def test_enrich_content_log_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "2026-07-17"
            media = out / "media" / "douyin_20260717120000"
            media.mkdir(parents=True)
            (media / "cover.jpg").write_bytes(b"x")
            package = {
                "content_id": "douyin_20260717120000",
                "product_name": "美的空调",
                "variants": [{"variant_id": "A", "title": "t", "script": "一句。"}],
            }
            (out / "抖音.json").write_text(
                json.dumps(package, ensure_ascii=False),
                encoding="utf-8",
            )
            rec = {"id": "douyin_20260717120000", "platform": "douyin"}
            enrich_content_log_record(rec, base=str(Path(tmp)))
            self.assertTrue(rec.get("has_image_text"))
            self.assertGreaterEqual(len(rec.get("image_paths") or []), 1)


if __name__ == "__main__":
    unittest.main()
