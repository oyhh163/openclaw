#!/usr/bin/env python3
"""
dy-save-package：保存抖音发布包到待审目录
与小红书 publish-assist 模式一致：先打包保存，审核后再发布。

用法：
    python3 save_publish_package.py --input package.json
    # 或
    python3 build_publish_package.py --date 2026-05-27 --save
"""

import argparse, json, os, re, sys
from datetime import datetime
from pathlib import Path


PENDING_DIR = Path(os.path.expanduser("~/.openclaw/workspace/.openclaw/pending-douyin"))


def slugify(text):
    text = re.sub(r"\s+", "-", text.strip().lower())
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff_-]", "", text)
    return text[:48] or "draft"


def load_payload(path_arg):
    if path_arg:
        return json.loads(Path(path_arg).read_text(encoding="utf-8"))
    if not sys.stdin.isatty():
        return json.loads(sys.stdin.read())
    raise SystemExit("Provide --input <json-file> or pipe JSON via stdin.")


def main():
    parser = argparse.ArgumentParser(description="抖音发布包保存")
    parser.add_argument("--input", help="输入 JSON 文件")
    parser.add_argument("--kind", default="douyin-image", choices=["douyin-image", "douyin-video"])
    args = parser.parse_args()

    payload = load_payload(args.input)
    title = str(payload.get("title", "")).strip()
    if not title:
        raise SystemExit("Payload must include a non-empty title.")

    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    angle = payload.get("angle", "X")
    kind = payload.get("kind", args.kind)
    path = PENDING_DIR / f"{stamp}-{kind}-angle{angle}-{slugify(title)}.json"

    enriched = dict(payload)
    enriched.setdefault("status", "pending_review")
    enriched.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))
    enriched.setdefault("kind", kind)

    path.write_text(json.dumps(enriched, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[dy-save-package] ✅ 已保存: {path}")
    print(path)


if __name__ == "__main__":
    main()
