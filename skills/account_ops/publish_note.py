"""
小红书真实发表 —— 测试内容 / 生成文案 + CDP 上传 + 点击发布

任务 config 常用字段：
  publish_mode: test | generated | fill_only  （默认 test）
  auto_publish: true | false                  （fill_only 时默认 false）
  image_paths: ["/abs/path/cover.jpg"]        （可选，覆盖自动封面）
  title / content                             （可选，覆盖测试文案）
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys
from typing import Any, Callable

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
OUTPUT_BASE = os.path.join(WORKSPACE, "notes", "publish")
GENERATED_BASE = os.path.join(WORKSPACE, "notes", "generated-content")


def _log(ctx: dict | None, level: str, phase: str, message: str, extra: dict | None = None) -> None:
    if not ctx:
        return
    try:
        from centers.tasks.task_log import append

        cfg = ctx.get("config") or {}
        append(
            ctx.get("platform", "xiaohongshu"),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            level,
            phase,
            message,
            extra,
        )
    except Exception:
        pass


def _today_dir() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def create_test_cover(path: str, headline: str) -> str:
    """生成 3:4 竖版测试封面（Pillow）。"""
    from PIL import Image, ImageDraw, ImageFont

    w, h = 900, 1200
    img = Image.new("RGB", (w, h), color=(245, 248, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(40, 40), (w - 40, h - 40)], outline=(26, 115, 232), width=4)
    draw.rectangle([(40, 40), (w - 40, 180)], fill=(26, 115, 232))

    text = (headline or "OpenClaw 测试")[:28]
    sub = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        font_l = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 42)
        font_s = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    except Exception:
        font_l = ImageFont.load_default()
        font_s = font_l

    draw.text((60, 70), "OpenClaw 发表测试", fill=(255, 255, 255), font=font_s)
    draw.text((60, 260), text, fill=(33, 33, 33), font=font_l)
    draw.text((60, 380), sub, fill=(102, 102, 102), font=font_s)
    draw.text((60, h - 120), "自动化连通性验证 · 可删", fill=(158, 158, 158), font=font_s)

    _ensure_dir(os.path.dirname(path) or ".")
    img.save(path, format="JPEG", quality=92)
    return os.path.abspath(path)


def build_test_bundle(ctx: dict | None = None) -> dict[str, Any]:
    """固定测试标题/正文 + 自动生成封面。"""
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cfg = (ctx or {}).get("config") or {}
    title = (cfg.get("title") or "").strip() or f"[测试] OpenClaw 发表连通 {ts}"
    content = (cfg.get("content") or "").strip() or (
        f"这是 OpenClaw 自动发表测试笔记，用于验证 CDP 上传与发布流程。\n\n"
        f"时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"说明：测试内容，确认账号可见后可手动删除。\n\n"
        f"#OpenClaw测试 #自动化发表"
    )
    out_dir = _ensure_dir(os.path.join(OUTPUT_BASE, _today_dir(), "test"))
    cover = os.path.abspath(os.path.join(out_dir, f"cover_{ts}.jpg"))
    if cfg.get("image_paths"):
        images = [os.path.abspath(p) for p in cfg["image_paths"] if p and os.path.isfile(p)]
        if not images:
            images = [create_test_cover(cover, title)]
    else:
        images = [create_test_cover(cover, title)]
    return {"title": title, "content": content, "image_paths": images, "mode": "test"}


def _run_content_gen() -> bool:
    script = os.path.join(WORKSPACE, "platforms", "xiaohongshu", "tasks", "content_gen.py")
    if not os.path.isfile(script):
        return False
    proc = subprocess.run(
        ["python3", script],
        cwd=WORKSPACE,
        capture_output=True,
        text=True,
        timeout=3600,
    )
    return proc.returncode == 0


def _parse_generated_markdown(md_path: str) -> tuple[str, str]:
    """从 content_gen 产出的 小红书.md 提取第一条角度 A 的标题与正文。"""
    with open(md_path, "r", encoding="utf-8") as f:
        text = f.read()

    block = text
    m_a = re.search(r"###\s*A[\s\S]*?(?=###\s*B|\Z)", text)
    if m_a:
        block = m_a.group(0)

    title = ""
    m_title = re.search(r"\*\*标题[^：:]*[：:]\*\*\s*(.+)", block)
    if m_title:
        title = m_title.group(1).strip()

    body_lines: list[str] = []
    in_body = False
    for line in block.splitlines():
        if line.strip().startswith("**标题"):
            in_body = True
            continue
        if in_body:
            if line.strip().startswith("**封面提示词"):
                break
            if line.strip() in ("---", ""):
                if body_lines:
                    break
                continue
            if line.strip().startswith("###"):
                break
            body_lines.append(line)

    content = "\n".join(body_lines).strip()
    if not title and not content:
        raise ValueError(f"无法从 {md_path} 解析标题/正文")
    if not title:
        title = content[:20]
    return title, content


def build_generated_bundle(ctx: dict | None = None) -> dict[str, Any]:
    """先跑 content_gen，再解析 Markdown + 生成封面。"""
    _log(ctx, "info", "publish", "正在生成正式文案（content_gen）…")
    if not _run_content_gen():
        raise RuntimeError("content_gen 失败，请检查 DeepSeek 配置")

    date_dir = _today_dir()
    md_path = os.path.join(GENERATED_BASE, date_dir, "小红书.md")
    if not os.path.isfile(md_path):
        raise FileNotFoundError(f"未找到生成文件: {md_path}")

    title, content = _parse_generated_markdown(md_path)
    out_dir = _ensure_dir(os.path.join(OUTPUT_BASE, date_dir, "generated"))
    ts = datetime.datetime.now().strftime("%H%M%S")
    cover = os.path.join(out_dir, f"cover_{ts}.jpg")
    cfg = (ctx or {}).get("config") or {}
    if cfg.get("image_paths"):
        images = [os.path.abspath(p) for p in cfg["image_paths"] if p and os.path.isfile(p)]
    else:
        images = [create_test_cover(cover, title[:24])]
    return {
        "title": title,
        "content": content,
        "image_paths": images,
        "mode": "generated",
        "source_md": md_path,
    }


def publish_via_cdp(
    publisher: Any,
    *,
    title: str,
    content: str,
    image_paths: list[str],
    auto_publish: bool = True,
    log_fn: Callable[[str, str, str], None] | None = None,
) -> dict[str, Any]:
    """CDP 填表；auto_publish=True 时点击发布按钮。"""
    def _lg(phase: str, msg: str) -> None:
        if log_fn:
            log_fn("info", phase, msg)

    missing = [p for p in image_paths if not os.path.isfile(p)]
    if missing:
        raise FileNotFoundError(f"封面不存在: {missing}")

    _lg("publish", f"打开创作者中心，准备上传 {len(image_paths)} 张图…")
    if hasattr(publisher, "publish_and_submit") and auto_publish:
        note_link = publisher.publish_and_submit(title=title, content=content, image_paths=image_paths)
    else:
        publisher.publish(title=title, content=content, image_paths=image_paths)
        note_link = None
        if auto_publish:
            _lg("publish", "正在点击「发布」按钮…")
            note_link = publisher._click_publish()

    status = "published" if auto_publish else "fill_only"
    return {
        "status": status,
        "title": title,
        "image_paths": image_paths,
        "note_link": note_link,
        "content_preview": content[:120],
    }


def _creator_logged_in_passive(pub: Any) -> bool | None:
    """不跳转页面检测创作者中心是否已登录。"""
    try:
        url = pub._evaluate("window.location.href") or ""
    except Exception:
        return None
    if "creator.xiaohongshu.com" not in url:
        return None
    if "login" in url.lower() or "signin" in url.lower():
        return False
    return True


def _ensure_creator_logged_in(
    pub: Any,
    *,
    timeout: float = 90,
    stop_check=None,
    passive: bool = False,
) -> bool:
    """创作者中心 check_login 通过才算可发表。passive=True 时不刷新登录页（扫码等待中）。"""
    import time

    deadline = time.time() + max(15.0, timeout)
    while time.time() < deadline:
        if stop_check and stop_check():
            return False
        try:
            if passive:
                state = _creator_logged_in_passive(pub)
                if state is True:
                    pub._clear_login_cache()
                    if pub.check_login():
                        return True
                elif state is False:
                    pass
                else:
                    if pub.check_login():
                        return True
            elif pub.check_login():
                return True
        except Exception:
            pass
        time.sleep(8)
    return False


def run_publish(
    session: Any,
    business: dict,
    *,
    ctx: dict | None = None,
) -> dict[str, Any]:
    """
    账号中心「发表」任务入口（session 已登录且 publisher 可用）。
    """
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    if session.platform != "xiaohongshu" or not session.publisher:
        return {"success": False, "error": "需要小红书已登录 CDP 会话"}

    cfg = dict((ctx or {}).get("config") or {})
    cfg.update({k: v for k, v in (business or {}).items() if k in ("publish_mode", "auto_publish", "title", "content", "image_paths")})
    mode = (cfg.get("publish_mode") or os.environ.get("OPENCLAW_PUBLISH_MODE", "test")).strip().lower()
    auto_publish = cfg.get("auto_publish")
    if auto_publish is None:
        auto_publish = mode != "fill_only"
    else:
        auto_publish = bool(auto_publish)

    merged_ctx = dict(ctx or {})
    merged_ctx["config"] = cfg

    try:
        if mode == "generated":
            bundle = build_generated_bundle(merged_ctx)
        elif mode == "fill_only":
            bundle = build_test_bundle(merged_ctx)
        else:
            mode = "test"
            bundle = build_test_bundle(merged_ctx)

        pub = session.publisher
        if not _ensure_creator_logged_in(pub, timeout=30, stop_check=session.check_stop):
            _log(merged_ctx, "warn", "login", "创作者中心未登录，打开登录页等待扫码…")
            pub.open_login_page()
            if not _ensure_creator_logged_in(
                pub, timeout=180, stop_check=session.check_stop, passive=True
            ):
                return {"success": False, "error": "创作者中心登录超时，请扫码后重试"}
            _log(merged_ctx, "info", "login", "创作者中心已登录，继续发表")

        _log(
            merged_ctx,
            "info",
            "publish",
            f"发表模式={mode}，auto_publish={auto_publish}，标题：{bundle['title'][:40]}",
            extra={"image_paths": bundle["image_paths"], "mode": mode},
        )

        def _task_log(level: str, phase: str, message: str) -> None:
            _log(merged_ctx, level, phase, message)

        result = publish_via_cdp(
            session.publisher,
            title=bundle["title"],
            content=bundle["content"],
            image_paths=bundle["image_paths"],
            auto_publish=auto_publish,
            log_fn=_task_log,
        )

        if result["status"] == "published":
            link = result.get("note_link") or "（未捕获链接，请在创作者中心确认）"
            msg = f"笔记已发布：{bundle['title'][:30]} → {link}"
            _log(merged_ctx, "info", "publish", msg, extra=result)
            return {
                "success": True,
                "message": msg,
                "publish": result,
                "mode": mode,
            }

        msg = f"已填表待人工发布：{bundle['title'][:30]}"
        _log(merged_ctx, "info", "publish", msg, extra=result)
        return {
            "success": True,
            "message": msg,
            "publish": result,
            "mode": mode,
            "pending_manual": True,
        }
    except Exception as e:
        _log(merged_ctx, "error", "failed", f"发表失败: {e}")
        return {"success": False, "error": str(e)}


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="小红书 CDP 发表（独立调试）")
    parser.add_argument("--mode", choices=["test", "generated", "fill_only"], default="test")
    parser.add_argument("--port", type=int, default=int(os.environ.get("OPENCLAW_CDP_PORT", "9222")))
    parser.add_argument("--account", default=os.environ.get("OPENCLAW_ACCOUNT", "xiaohongshu_默认号"))
    parser.add_argument("--no-click", action="store_true", help="只填表不点发布")
    args = parser.parse_args()

    scripts = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)

    from cdp_publish import XiaohongshuPublisher

    pub = XiaohongshuPublisher(port=args.port, account_name=args.account)
    pub.connect(reuse_existing_tab=True)
    if not pub.check_login():
        print("[ERROR] 未登录，请先 login")
        return 1

    ctx = {"config": {"publish_mode": args.mode, "auto_publish": not args.no_click}}
    if args.mode == "generated":
        bundle = build_generated_bundle(ctx)
    else:
        bundle = build_test_bundle(ctx)

    result = publish_via_cdp(
        pub,
        title=bundle["title"],
        content=bundle["content"],
        image_paths=bundle["image_paths"],
        auto_publish=not args.no_click,
    )
    print(result)
    pub.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
