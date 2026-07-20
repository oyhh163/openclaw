#!/usr/bin/env python3
"""
dy-build-package：把 content_gen 生成的文案打包成标准 JSON 发布包

用法：
    # 从已生成的抖音.md 打包所有三段
    python3 build_publish_package.py --date 2026-05-27

    # 从标准输入传入 JSON 手动打包
    python3 build_publish_package.py --input package.json

输出 JSON 格式（每个 angle 一个包）：
    {
      "title": "断缴3个月，他看病花了20万",
      "body": "...",
      "tags": ["社保", "医保", "西安", "干货分享"],
      "cover_desc": "深底亮字，关键数字放大",
      "angle": "A",
      "source_date": "2026-05-27",
      "kind": "douyin-image",
      "status": "pending_review",
      "created_at": "2026-05-27T22:00:00"
    }
"""

import argparse, json, os, re, sys
from datetime import datetime


OUTPUT_BASE = os.path.expanduser("~/Desktop/销售话术")
WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
PENDING_DIR = os.path.join(WORKSPACE, ".openclaw", "pending-douyin")


def normalize_tags(tags):
    if isinstance(tags, str):
        items = [part.strip() for part in tags.replace("，", ",").split(",")]
    elif isinstance(tags, list):
        items = [str(p).strip() for p in tags]
    else:
        items = []
    return [t for t in items if t]


def find_content(date_str):
    paths = [
        os.path.join(OUTPUT_BASE, date_str, "抖音.md"),
        os.path.join(WORKSPACE, "notes", "generated-content", date_str, "抖音.md"),
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def parse_sections(content):
    """解析三段角度 + 提取标题/正文/封面"""
    sections = []
    current = None
    for line in content.split("\n"):
        if line.startswith("### A ") or line.startswith("### B ") or line.startswith("### C "):
            if current:
                sections.append(current)
            current = {"angle": line[4], "title": "", "body": "", "cover_desc": ""}
        elif line.startswith("**标题") and current:
            current["title"] = re.sub(r"^.*?[：:]\s*", "", line).strip()
        elif line.startswith("**封面") or "封面提示词" in line:
            if current:
                current["cover_desc"] = re.sub(r"^.*?[：:]\s*", "", line).strip()
        elif line.strip() and not line.startswith("#") and not line.startswith("---") and not line.startswith("**") and current:
            current["body"] += line.strip() + " "
    if current:
        sections.append(current)
    return sections


def build_package_from_content(date_str, angle=None, kind="douyin-image"):
    """从文案文件构建发布包"""
    path = find_content(date_str)
    if not path:
        print(f"[dy-build-package] ❌ 未找到 {date_str} 的抖音文案")
        return None

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    sections = parse_sections(content)
    if not sections:
        print(f"[dy-build-package] ❌ 文案中未解析到任何角度内容")
        return None

    # 全部打包或指定角度
    result = []
    for sec in sections:
        if angle and sec["angle"] != angle:
            continue
        pkg = {
            "title": sec.get("title", "").strip(),
            "body": sec.get("body", "").strip(),
            "tags": ["社保", "医保", "西安", "干货分享"],
            "cover_desc": sec.get("cover_desc", "").strip(),
            "angle": sec["angle"],
            "source_date": date_str,
            "kind": kind,
            "status": "pending_review",
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        result.append(pkg)
    return result


def save_packages(packages, date_str):
    """保存发布包到待审目录"""
    os.makedirs(PENDING_DIR, exist_ok=True)
    saved = []
    for pkg in packages:
        angle = pkg["angle"]
        title_slug = re.sub(r"[^\w\u4e00-\u9fff-]", "_", pkg["title"][:20])
        filename = f"{date_str}-{angle}-{title_slug}.json"
        filepath = os.path.join(PENDING_DIR, filename)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(pkg, f, ensure_ascii=False, indent=2)
        saved.append(filepath)
        print(f"[dy-build-package] ✅ 已保存: {filepath}")
    return saved


def load_payload(path_arg):
    if path_arg:
        return json.loads(open(path_arg, "r", encoding="utf-8"))
    if not sys.stdin.isatty():
        return json.loads(sys.stdin.read())
    raise SystemExit("Provide --input <json-file> or pipe JSON via stdin.")


def render_markdown(pkg):
    """把发布包渲染为可读的 markdown 预览"""
    tags = normalize_tags(pkg.get("tags", []))
    tag_line = " ".join(t if t.startswith("#") else f"#{t}" for t in tags)
    lines = [
        "# 抖音发布包预览",
        "",
        f"- 角度: {pkg.get('angle', '?')}",
        f"- 标题: {pkg.get('title', '').strip()}",
        f"- 类型: {pkg.get('kind', 'image')}",
        f"- 封面: {pkg.get('cover_desc', '').strip()}",
        "",
        "## 正文",
        "",
        pkg.get("body", "").strip(),
        "",
        "## 话题标签",
        "",
        tag_line,
        "",
        "## 说明",
        "",
        "待你确认后发布。",
    ]
    return "\n".join(lines).strip() + "\n"


def main():
    parser = argparse.ArgumentParser(description="抖音发布包构建工具")
    parser.add_argument("--input", help="输入 JSON 文件（手工打包模式）")
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"), help="文案日期")
    parser.add_argument("--angle", choices=["A", "B", "C"], help="指定角度（不指定则全部打包）")
    parser.add_argument("--kind", default="douyin-image", choices=["douyin-image", "douyin-video"], help="发布类型")
    parser.add_argument("--output", help="输出 markdown 预览文件路径")
    parser.add_argument("--save", action="store_true", help="保存到待审目录")
    parser.add_argument("--preview", action="store_true", help="输出 markdown 预览到 stdout")
    args = parser.parse_args()

    # 手工 JSON 输入
    if args.input:
        payload = load_payload(args.input)
        if args.output:
            md = render_markdown(payload)
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(md)
            print(f"[dy-build-package] ✅ 预览已输出: {args.output}")
        else:
            print(render_markdown(payload))
        return

    # 从文案文件打包
    packages = build_package_from_content(args.date, args.angle, args.kind)
    if not packages:
        sys.exit(1)

    if args.save:
        save_packages(packages, args.date)

    if args.preview:
        for pkg in packages:
            print(render_markdown(pkg))
            print("---\n")
    elif not args.save:
        # 默认输出 JSON
        print(json.dumps(packages, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
