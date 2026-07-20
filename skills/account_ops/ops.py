"""各 Skill 业务操作：在 browser_session 就绪后执行，并关联项目业务。"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")


def _biz_label(business: dict) -> str:
    name = business.get("project_name") or business.get("project_id") or "未关联项目"
    sub = business.get("sub_task_name") or business.get("sub_task_id") or ""
    return f"{name}" + (f" · {sub}" if sub else "")


def _ensure_paths() -> None:
    for p in [WORKSPACE, os.path.join(WORKSPACE, "xhs_ops"), os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")]:
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def execute_comment(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    _ensure_paths()
    max_ops = int(business.get("execution_count") or 1)
    label = _biz_label(business)

    if session.platform == "xiaohongshu":
        if business.get("project_id") == "comment-ops" or business.get("sub_task_id") == "comment_ops":
            from xhs_operator import run_daily_task

            run_daily_task(max_comments=max(1, min(max_ops, 30)))
            return {
                "success": True,
                "message": f"【{label}】评论引流完成（账号 {session.account_nickname}，本轮 {max_ops} 条）",
                "business": label,
                "account": session.account_key,
            }
        return {"success": False, "error": f"评论任务需关联项目「小红书评论获客」: 当前 {label}"}

    # ========== 抖音评论引流 ==========
    if session.platform == "douyin":
        cdp_port = int(session.meta.get("cdp_port", 9242))

        def _task_log(level, phase, msg):
            try:
                from centers.tasks.task_log import append as _append
                _append(ctx.get("platform", ""), ctx.get("account_id", ""), ctx.get("task_id", ""), level, "comment", msg)
            except Exception:
                pass

        from platforms.douyin.tasks.comment_poster import run_comment_poster
        result = run_comment_poster(port=cdp_port, max_comments=max(1, min(max_ops, 10)), log_fn=_task_log)
        if result.get("success"):
            posted = result.get("posted", 0)
            skipped = result.get("skipped", 0)
            failed = result.get("failed", 0)
            return {
                "success": True,
                "message": f"【{label}】抖音评论引流完成（{session.account_nickname}，成功 {posted} 条，跳过 {skipped} 条，失败 {failed} 条）",
                "business": label,
                "account": session.account_key,
                "posted": posted,
                "skipped": skipped,
                "failed": failed,
            }
        return {"success": False, "error": result.get("error") or "抖音评论引流失败"}

    # ========== 未匹配平台 ==========
    return {"success": False, "error": f"平台 {session.platform} 评论 Skill 待扩展"}


def execute_reply(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    label = _biz_label(business)

    if session.platform == "xiaohongshu" and session.publisher:
        payload = session.publisher.get_notification_mentions(wait_seconds=8)
        count = payload.get("count", 0) if isinstance(payload, dict) else 0
        if isinstance(payload, list):
            count = len(payload)
        return {
            "success": True,
            "message": f"【{label}】已拉取 {count} 条评论/@（账号 {session.account_nickname}）",
            "mentions": count,
            "business": label,
        }
    return {"success": False, "error": "回复 Skill 需要小红书已登录会话"}


def execute_reply_comment(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    label = _biz_label(business)

    if session.platform == "douyin":
        from platforms.douyin.passive_reply import run_reply_comment
        result = run_reply_comment(session, business, ctx)
        if result.get("success"):
            result.setdefault("business", label)
            result.setdefault("account", session.account_key)
            result.setdefault(
                "message",
                f"【{label}】被动回复评论完成（{session.account_nickname}，成功 {result.get('replied', 0)} 条）",
            )
        return result

    if session.platform != "xiaohongshu":
        return {"success": False, "error": f"平台 {session.platform} 被动回复评论 Skill 待扩展"}

    from platforms.xiaohongshu.passive_reply import run_reply_comment

    result = run_reply_comment(session, business, ctx)
    if result.get("success"):
        result.setdefault("business", label)
        result.setdefault("account", session.account_key)
        result.setdefault(
            "message",
            f"【{label}】被动回复评论完成（{session.account_nickname}，成功 {result.get('replied', 0)} 条）",
        )
    return result


def execute_reply_dm(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    label = _biz_label(business)

    if session.platform == "douyin":
        from platforms.douyin.passive_reply import run_reply_dm
        result = run_reply_dm(session, business, ctx)
        if result.get("success"):
            result.setdefault("business", label)
            result.setdefault("account", session.account_key)
            result.setdefault(
                "message",
                f"【{label}】被动回复私信完成（{session.account_nickname}，成功 {result.get('replied', 0)} 个）",
            )
        return result

    if session.platform != "xiaohongshu":
        return {"success": False, "error": f"平台 {session.platform} 被动回复私信 Skill 待扩展"}

    from platforms.xiaohongshu.passive_reply import run_reply_dm

    result = run_reply_dm(session, business, ctx)
    if result.get("success"):
        result.setdefault("business", label)
        result.setdefault("account", session.account_key)
        result.setdefault(
            "message",
            f"【{label}】被动回复私信完成（{session.account_nickname}，成功 {result.get('replied', 0)} 个）",
        )
    return result


def execute_active_dm_scan(ctx: dict, session, business: dict) -> dict[str, Any]:
    """扫描自有作品评论并生成待审核主动私信候选。"""
    if session.platform != "douyin":
        return {"success": False, "error": "主动私信采集仅支持抖音"}
    from platforms.douyin.tasks.active_dm import run_scan
    return run_scan(session, business, ctx)


def execute_active_dm_send(ctx: dict, session, business: dict) -> dict[str, Any]:
    """发送已人工审核通过的主动私信候选。"""
    if session.platform != "douyin":
        return {"success": False, "error": "主动私信发送仅支持抖音"}
    from platforms.douyin.tasks.active_dm import run_send
    return run_send(session, business, ctx)


def execute_search(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    _ensure_paths()
    label = _biz_label(business)
    pid = business.get("project_id")

    if session.platform == "xiaohongshu":
        if pid == "central-ac" or business.get("sub_task_id") == "acquisition":
            from platforms.xiaohongshu.tasks.acquisition import run_analysis

            run_analysis()
            return {"success": True, "message": f"【{label}】意向用户采集完成", "business": label}

        if session.publisher:
            kw = (ctx.get("config") or {}).get("keyword") or "社保"
            feeds = session.publisher.search_feeds(keyword=kw, sort_by="最新", note_type="图文")
            n = len(feeds) if isinstance(feeds, list) else 0
            return {"success": True, "message": f"【{label}】搜索「{kw}」完成，{n} 条笔记", "count": n}

    if session.platform == "douyin" and pid == "central-ac":
        script = os.path.join(WORKSPACE, "platforms", "douyin", "tasks", "acquisition.py")
        if os.path.isfile(script):
            proc = subprocess.run(["python3", script], cwd=WORKSPACE, capture_output=True, text=True, timeout=600)
            if proc.returncode == 0:
                return {"success": True, "message": f"【{label}】抖音采集完成", "business": label}
            return {"success": False, "error": proc.stderr[-500:] or "抖音采集失败"}

    # 朋友圈搜索 — 仅本地浏览器
    if session.platform == "pengyouquan":
        kw = (ctx.get("config") or {}).get("keyword") or ""
        if not kw:
            return {"success": False, "error": "朋友圈搜索需在 config.keyword 中配置搜索词"}
        if session.publisher:
            feeds = session.publisher.search_feeds(keyword=kw) if hasattr(session.publisher, "search_feeds") else []
            n = len(feeds) if isinstance(feeds, list) else 0
            return {"success": True, "message": f"【{label}】朋友圈搜索「{kw}」完成，{n} 条结果", "count": n}
        # 无 publisher 时，通过 CDP 直接操作
        return {"success": True, "message": f"【{label}】朋友圈搜索「{kw}」已派发到本地浏览器执行", "business": label}

    # 公众号搜索 — 仅本地浏览器
    if session.platform == "gongzhonghao":
        kw = (ctx.get("config") or {}).get("keyword") or ""
        if not kw:
            return {"success": False, "error": "公众号搜索需在 config.keyword 中配置搜索词"}
        if session.publisher:
            feeds = session.publisher.search_feeds(keyword=kw) if hasattr(session.publisher, "search_feeds") else []
            n = len(feeds) if isinstance(feeds, list) else 0
            return {"success": True, "message": f"【{label}】公众号搜索「{kw}」完成，{n} 条结果", "count": n}
        # 无 publisher 时，通过 CDP 直接操作
        return {"success": True, "message": f"【{label}】公众号搜索「{kw}」已派发到本地浏览器执行", "business": label}

    return {"success": False, "error": f"搜索 Skill 需关联业务项目（如 central-ac）: 当前 {label}"}


def execute_publish(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.check_stop():
        return {"success": False, "error": "任务已停止"}
    label = _biz_label(business)
    platform = session.platform

    if platform == "xiaohongshu":
        if business.get("project_id") != "content-creation" and not business.get("script"):
            return {"success": False, "error": f"发表任务需关联「观徼科技推广内容创作」: 当前 {label}"}
        from platforms.xiaohongshu.tasks.publish_note import run_publish

        result = run_publish(session, business, ctx=ctx)
        if result.get("success"):
            result.setdefault("business", label)
            result.setdefault("account", session.account_key)
            result.setdefault("steps", ["open_browser", "login", "publish"])
            mode = result.get("mode", "test")
            if result.get("pending_manual"):
                result["message"] = f"【{label}】已填表待人工发布（{session.account_nickname}，模式 {mode}）"
            else:
                result["message"] = result.get("message") or f"【{label}】笔记已发布（{session.account_nickname}，模式 {mode}）"
        return result

    if platform == "douyin":
        # 抖音图文发布：生成文案 → 读取文案 → 调用独立发布器（对标小红书）
        import datetime as _dt, time as _time
        from skills.account_ops.browser_login import _douyin_get_logged_in_user

        cdp_port = int(session.meta.get("cdp_port", 9242))

        def _task_log(level, phase, msg):
            try:
                from centers.tasks.task_log import append as _append
                _append(ctx.get("platform", ""), ctx.get("account_id", ""), ctx.get("task_id", ""), level, "publish", msg)
            except Exception:
                pass

        # 账号身份校验
        try:
            _lu = _douyin_get_logged_in_user(cdp_port)
        except Exception:
            _lu = None
        _target_nick = session.account_nickname or session.account_key or ""
        if _lu:
            _actual_nick = _lu.get("nickname") or ""
            if _actual_nick and _target_nick:
                _match = (_actual_nick == _target_nick or _target_nick in _actual_nick or _actual_nick in _target_nick)
                if not _match:
                    _msg = f"账号不匹配: Chrome登录「{_actual_nick}」，任务需要「{_target_nick}」，已中止发布"
                    _task_log("error", _msg)
                    return {"success": False, "error": _msg}
            _task_log("info", f"账号校验通过: {_lu.get('nickname', '?')}")
        else:
            _task_log("warn", f"无法读取登录账号信息（端口{cdp_port}），继续发布")

        # Step 1: 生成文案（content_gen 产出 抖音.md）
        _task_log("info", "正在生成抖音文案...")
        gen_script = os.path.join(WORKSPACE, "platforms/douyin/tasks/content_gen.py")
        env = os.environ.copy()
        env["OPENCLAW_ACCOUNT"] = session.account_key
        env["OPENCLAW_PROJECT"] = business.get("project_id", "")
        _secrets_path = "/etc/openclaw/secrets.env"
        if os.path.exists(_secrets_path):
            with open(_secrets_path) as _sf:
                for _line in _sf:
                    _line = _line.strip()
                    if _line and not _line.startswith("#") and "=" in _line:
                        _k, _v = _line.split("=", 1)
                        _k, _v = _k.strip(), _v.strip().strip("'\"")
                        if _k and _v and _k not in env:
                            env[_k] = _v
        proc = subprocess.run(["python3.9", gen_script], cwd=WORKSPACE, capture_output=True, text=True, timeout=600, env=env)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[-2000:]
            _task_log("error", f"文案生成失败: {err}")
            return {"success": False, "error": err or f"内容生成失败(退出码{proc.returncode})"}
        _task_log("info", "文案生成完成")

        # Step 2: 读取 抖音.md 文案（从 A/B/C 三种角度中随机选一种）
        date_str = _dt.date.today().strftime("%Y-%m-%d")
        md_path = os.path.join(os.path.expanduser("~/Desktop/销售话术"), date_str, "抖音.md")
        title, body = "", ""

        def _parse_douyin_md_lines(filepath):
            """解析抖音文案文件，从 A/B/C 三种角度中随机选一种返回标题和正文。"""
            import re
            try:
                with open(filepath, encoding="utf-8") as f:
                    content = f.read()
            except Exception:
                return "", ""
            # 匹配 A/B/C 三种角度块：### A xxx 或 ### B xxx 或 ### C xxx
            sections = re.split(r'^### [ABC] ', content, flags=re.MULTILINE)
            if not sections:
                return "", ""
            # 第一个是文件头（# 日期标题等），跳过
            default_title = "社保不断缴方案分享"
            default_body = default_title
            if len(sections) > 1:
                # 去掉第一个元素（文件头），其余是 A/B/C 角度
                import random
                chosen = random.choice(sections[1:])
                # 提取标题：`**标题（xxx）：** xxx` 或 `**标题：** xxx`
                title_match = re.search(r'\*\*标题[^：]*?：\*\*\s*(.+)', chosen)
                if title_match:
                    title = title_match.group(1).strip()[:30]
                else:
                    title = default_title
                # 提取正文：用简单方式——找 **...：** 行，标题行之后到 --- 之前的内容
                lines = chosen.split('\n')
                body_lines = []
                in_body = False
                for line in lines:
                    if re.match(r'\*\*标题', line):
                        in_body = True
                        continue
                    if re.match(r'^---$', line):
                        break
                    if in_body:
                        body_lines.append(line)
                body = '\n'.join(body_lines).strip()
                if not body:
                    body = title
            else:
                title, body = default_title, default_body
            return title, body

        if os.path.isfile(md_path):
            title, body = _parse_douyin_md_lines(md_path)
        if not title:
            title = "社保不断缴方案分享"
        if not body:
            body = title
        _task_log("info", f"已读取文案，标题: {title}")

        # Step 3: 调用独立抖音发布器
        from platforms.douyin.tasks.douyin_publish_note import run_publish as _dy_run_publish
        result = _dy_run_publish(title=title, body=body, image_paths=None,
                                 port=cdp_port, auto_publish=True,
                                 log_fn=lambda lv, ph, m: _task_log(lv, m))
        if result.get("success"):
            _task_log("info", "抖音发布流程完成: " + title)
            return {"success": True, "message": f"【{label}】抖音发布完成: {title}（{session.account_nickname}）", "business": label, "publish": result.get("publish")}
        return {"success": False, "error": result.get("error") or "抖音发布失败", "publish": result.get("publish")}
    
    script_map = {
        "gongzhonghao": "platforms/gongzhonghao/tasks/content_gen.py",
        "pengyouquan": "platforms/pengyouquan/tasks/content_gen.py",
    }
    rel = business.get("script") or script_map.get(platform, "")
    script = rel if os.path.isabs(rel) else os.path.join(WORKSPACE, rel)

    if business.get("project_id") != "content-creation" and not rel:
        return {"success": False, "error": f"发表任务需关联「观徼科技推广内容创作」: 当前 {label}"}

    if not os.path.isfile(script):
        return {"success": False, "error": f"内容脚本不存在: {script}"}

    env = os.environ.copy()
    env["OPENCLAW_ACCOUNT"] = session.account_key
    env["OPENCLAW_PROJECT"] = business.get("project_id", "")
    proc = subprocess.run(["python3", script], cwd=WORKSPACE, capture_output=True, text=True, timeout=600, env=env)
    if proc.returncode == 0:
        return {"success": True, "message": f"【{label}】内容生成/发表流程完成（{session.account_nickname}）", "business": label}
    err_tail = (proc.stderr or proc.stdout or "").strip()
    if err_tail:
        err_tail = err_tail[-2000:]
    return {"success": False, "error": err_tail or f"发表脚本退出码 {proc.returncode}"}


def execute_like(ctx: dict, session, business: dict) -> dict[str, Any]:
    cfg = ctx.get("config") or {}
    feed_id, token = cfg.get("feed_id"), cfg.get("xsec_token")
    if not (feed_id and token and session.publisher):
        return {"success": False, "error": "点赞需在任务 config 中配置 feed_id 与 xsec_token，并关联目标帖子业务"}
    session.publisher.get_feed_detail(feed_id, token)
    if hasattr(session.publisher, "_like_note"):
        session.publisher._like_note()
        return {"success": True, "message": f"【{_biz_label(business)}】点赞完成", "feed_id": feed_id}
    return {"success": False, "error": "Publisher 不支持点赞操作"}


def execute_collect(ctx: dict, session, business: dict) -> dict[str, Any]:
    cfg = ctx.get("config") or {}
    feed_id, token = cfg.get("feed_id"), cfg.get("xsec_token")
    if not (feed_id and token and session.publisher):
        return {"success": False, "error": "收藏需在 config 中配置 feed_id 与 xsec_token"}
    session.publisher.get_feed_detail(feed_id, token)
    if hasattr(session.publisher, "_collect_note"):
        session.publisher._collect_note()
        return {"success": True, "message": f"【{_biz_label(business)}】收藏完成", "feed_id": feed_id}
    return {"success": False, "error": "Publisher 不支持收藏操作"}


def execute_follow(ctx: dict, session, business: dict) -> dict[str, Any]:
    return {"success": False, "error": "关注 Skill 需 config.target_user_id（待接 CDP 接口）"}


def execute_page_view(ctx: dict, session, business: dict) -> dict[str, Any]:
    cfg = ctx.get("config") or {}
    feed_id, token = cfg.get("feed_id"), cfg.get("xsec_token")
    if not (feed_id and token and session.publisher):
        return {"success": False, "error": "浏览需在 config 中配置 feed_id 与 xsec_token"}
    detail = session.publisher.get_feed_detail(feed_id, token)
    title = (detail or {}).get("title", "") if isinstance(detail, dict) else ""
    return {"success": True, "message": f"【{_biz_label(business)}】浏览完成: {title}", "title": title}


EXECUTORS = {
    "comment": execute_comment,
    "reply": execute_reply,
    "reply_comment": execute_reply_comment,
    "reply_dm": execute_reply_dm,
    "search": execute_search,
    "publish": execute_publish,
    "like": execute_like,
    "collect": execute_collect,
    "follow": execute_follow,
    "page_view": execute_page_view,
    "active_dm_scan": execute_active_dm_scan,
    "active_dm_send": execute_active_dm_send,
}
