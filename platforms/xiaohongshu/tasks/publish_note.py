"""
小红书真实发表 —— 对接内容生成文案 + CDP 上传 + 点击发布

任务 config 常用字段：
  publish_mode: generated | test | fill_only  （默认 generated）
  content_angle: A | B | C                     （默认 A，对应内容生成角度）
  content_date: YYYY-MM-DD                     （可选，指定日期目录）
  content_gen_id: xiaohongshu_20260521221505   （可选，关联内容生产任务）
  content_source_md: /abs/path/小红书.md       （可选，直接指定文件）
  regenerate_content: true | false             （无文案时是否先跑 content_gen）
  auto_publish: true | false
  image_paths / title / content                （可选覆盖）
"""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
from typing import Any, Callable

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
OUTPUT_BASE = os.path.join(WORKSPACE, "notes", "publish")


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
    """生成 3:4 竖版封面（Pillow）。"""
    from PIL import Image, ImageDraw, ImageFont

    w, h = 900, 1200
    img = Image.new("RGB", (w, h), color=(245, 248, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(40, 40), (w - 40, h - 40)], outline=(26, 115, 232), width=4)
    draw.rectangle([(40, 40), (w - 40, 180)], fill=(26, 115, 232))

    text = (headline or "OpenClaw")[:28]
    sub = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        font_l = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 42)
        font_s = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    except Exception:
        font_l = ImageFont.load_default()
        font_s = font_l

    draw.text((60, 70), "内容生成发表", fill=(255, 255, 255), font=font_s)
    draw.text((60, 260), text, fill=(33, 33, 33), font=font_l)
    draw.text((60, 380), sub, fill=(102, 102, 102), font=font_s)

    _ensure_dir(os.path.dirname(path) or ".")
    img.save(path, format="JPEG", quality=92)
    return os.path.abspath(path)


def build_test_bundle(ctx: dict | None = None) -> dict[str, Any]:
    """调试/兜底测试文案。"""
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cfg = (ctx or {}).get("config") or {}
    title = (cfg.get("title") or "").strip() or f"[测试] OpenClaw 发表连通 {ts}"
    content = (cfg.get("content") or "").strip() or (
        f"这是 OpenClaw 自动发表测试笔记。\n时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"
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
    env = os.environ.copy()
    env.setdefault(
        "OPENCLAW_CONTENT_OUTPUT",
        os.path.expanduser("~/Desktop/销售话术"),
    )
    proc = subprocess.run(
        ["python3", script],
        cwd=WORKSPACE,
        capture_output=True,
        text=True,
        timeout=3600,
        env=env,
    )
    return proc.returncode == 0


def _resolve_generated_md(cfg: dict) -> str:
    from centers.content_paths import resolve_platform_md_path

    path = resolve_platform_md_path(
        "xiaohongshu",
        content_date=cfg.get("content_date"),
        content_gen_id=cfg.get("content_gen_id"),
        content_source_md=cfg.get("content_source_md"),
        prefer_today=True,
    )
    if path:
        return path

    if cfg.get("regenerate_content", True):
        return ""

    raise FileNotFoundError(
        "未找到内容生成文案。请先在「内容生产」生成小红书文案，"
        "或设置 regenerate_content=true 自动触发生成。"
    )


def build_generated_bundle(ctx: dict | None = None) -> dict[str, Any]:
    """读取内容生成产出（或按需触发生成）。"""
    cfg = (ctx or {}).get("config") or {}
    angle = str(cfg.get("content_angle") or "A").strip().upper()

    md_path = _resolve_generated_md(cfg)
    if not md_path:
        _log(ctx, "info", "publish", "未找到当日文案，正在运行内容生成…")
        if not _run_content_gen():
            raise RuntimeError("content_gen 失败，请检查 DeepSeek 配置或在「内容生产」手动生成")
        md_path = _resolve_generated_md({**cfg, "regenerate_content": False})
        if not md_path:
            raise FileNotFoundError("内容生成完成但未找到 小红书.md")

    from centers.content_paths import parse_angle_from_markdown

    title, content, cover_hint = parse_angle_from_markdown(md_path, angle=angle)
    if (cfg.get("title") or "").strip():
        title = cfg["title"].strip()
    if (cfg.get("content") or "").strip():
        content = cfg["content"].strip()

    out_dir = _ensure_dir(os.path.join(OUTPUT_BASE, _today_dir(), "generated"))
    ts = datetime.datetime.now().strftime("%H%M%S")
    cover = os.path.join(out_dir, f"cover_{ts}.jpg")
    if cfg.get("image_paths"):
        images = [os.path.abspath(p) for p in cfg["image_paths"] if p and os.path.isfile(p)]
    else:
        images = [create_test_cover(cover, (cover_hint or title)[:24])]

    _log(
        ctx,
        "info",
        "publish",
        f"已加载内容生成文案：角度 {angle}，来源 {md_path}",
        extra={"source_md": md_path, "content_angle": angle},
    )
    return {
        "title": title,
        "content": content,
        "image_paths": images,
        "mode": "generated",
        "source_md": md_path,
        "content_angle": angle,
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

    published = False
    if auto_publish:
        try:
            url = publisher._evaluate("window.location.href") or ""
        except Exception:
            url = ""
        published = "/publish/success" in url or bool(note_link)
        if not published:
            try:
                body = publisher._evaluate("(document.body && document.body.innerText) || ''") or ""
                published = "发布成功" in body
            except Exception:
                pass

    status = "published" if (auto_publish and published) else ("fill_only" if not auto_publish else "failed")
    return {
        "status": status,
        "title": title,
        "image_paths": image_paths,
        "note_link": note_link,
        "content_preview": content[:120],
    }


def _creator_logged_in_passive(pub: Any) -> bool | None:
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
    """账号中心「发表」任务入口。"""
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    if session.platform != "xiaohongshu" or not session.publisher:
        return {"success": False, "error": "需要小红书已登录 CDP 会话"}

    cfg = dict((ctx or {}).get("config") or {})
    cfg.update({
        k: v
        for k, v in (business or {}).items()
        if k
        in (
            "publish_mode",
            "auto_publish",
            "title",
            "content",
            "image_paths",
            "content_angle",
            "content_date",
            "content_gen_id",
            "content_source_md",
            "regenerate_content",
        )
    })
    mode = (cfg.get("publish_mode") or os.environ.get("OPENCLAW_PUBLISH_MODE", "generated")).strip().lower()
    auto_publish = cfg.get("auto_publish")
    if auto_publish is None:
        auto_publish = mode != "fill_only"
    else:
        auto_publish = bool(auto_publish)

    merged_ctx = dict(ctx or {})
    merged_ctx["config"] = cfg

    try:
        if mode == "test":
            bundle = build_test_bundle(merged_ctx)
        elif mode == "fill_only":
            bundle = build_generated_bundle(merged_ctx)
            mode = "generated"
            auto_publish = False
        else:
            mode = "generated"
            bundle = build_generated_bundle(merged_ctx)

        if mode == "generated" and bundle.get("source_md"):
            try:
                from centers.content_publish_link import persist_publish_content_link

                gen_id = persist_publish_content_link(merged_ctx, bundle)
                if gen_id:
                    cfg["content_gen_id"] = gen_id
                    merged_ctx["config"] = cfg
            except Exception:
                pass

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
            extra={
                "image_paths": bundle["image_paths"],
                "mode": mode,
                "source_md": bundle.get("source_md"),
                "content_angle": bundle.get("content_angle"),
            },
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

        if result["status"] == "failed":
            msg = "发表失败：未进入发布成功页，请在创作者中心确认是否已点发布"
            _log(merged_ctx, "error", "publish", msg, extra=result)
            return {
                "success": False,
                "error": msg,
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
    parser.add_argument("--mode", choices=["test", "generated", "fill_only"], default="generated")
    parser.add_argument("--angle", default="A")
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

    ctx = {
        "config": {
            "publish_mode": args.mode,
            "auto_publish": not args.no_click,
            "content_angle": args.angle,
        }
    }
    if args.mode == "test":
        bundle = build_test_bundle(ctx)
    else:
        bundle = build_generated_bundle(ctx)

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
