"""抖音被动回复：评论与私信。回复内容使用智能生成或默认文案。"""

from __future__ import annotations

import json
import os
import re
from functools import wraps
from typing import Any

from platforms.douyin.cdp_session import BrowserOperationLease, DouyinCDPSession

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
STATE_PATH = os.path.join(WORKSPACE, "centers", "tasks", "douyin_passive_reply_state.json")

DEFAULT_COMMENT_REPLY = "感谢您的评论，稍后回复您~"
DEFAULT_DM_REPLY = "您好，已收到您的消息，稍后回复您~"

# 抖音创作者后台相关 URL
DOUYIN_CREATOR_HOME = "https://creator.douyin.com/creator-micro/home"
DOUYIN_COMMENT_URL = "https://creator.douyin.com/creator-micro/interactive/comment"
DOUYIN_IM_URL = "https://creator.douyin.com/creator-micro/data/following/chat"


def _log(ctx: dict | None, level: str, phase: str, message: str, extra: dict | None = None) -> None:
    """写入任务日志"""
    if not ctx:
        return
    try:
        from centers.tasks.task_log import append
        cfg = ctx.get("config") or {}
        append(
            ctx.get("platform", "douyin"),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            level,
            phase,
            message,
            extra,
        )
    except Exception:
        pass


def _load_state() -> dict[str, Any]:
    if not os.path.isfile(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _account_bucket(state: dict[str, Any], platform: str, account_id: str) -> dict[str, list[str]]:
    plat = state.setdefault(platform, {})
    bucket = plat.setdefault(account_id, {})
    bucket.setdefault("reply_comment", [])
    bucket.setdefault("reply_dm", [])
    return bucket


def _get_cdp_port(session: Any) -> int | None:
    if not session:
        return None
    meta = getattr(session, "meta", None)
    if meta:
        return meta.get("cdp_port")
    return None


def _cdp_evaluate(port: int, expression: str) -> Any:
    cdp = DouyinCDPSession(port)
    return cdp.evaluate(cdp.get_target("creator"), expression)


def _cdp_navigate(port: int, url: str) -> dict | None:
    cdp = DouyinCDPSession(port)
    return cdp.navigate(cdp.get_target("creator"), url)


def _creator_operation(func):
    """将一次 creator 页面导航与操作限制在同一浏览器租约内。"""
    @wraps(func)
    def wrapped(port: int, *args, **kwargs):
        with BrowserOperationLease(port):
            return func(port, *args, **kwargs)
    return wrapped


def _generate_reply_content(session: Any, original_text: str, reply_type: str = "comment") -> str:
    try:
        from platforms.douyin.smart_reply import generate_smart_reply
        reply = generate_smart_reply(original_text)
        if reply and reply.strip():
            _log(None, "info", "reply", f"智能生成回复: {reply[:50]}")
            return reply.strip()
    except Exception as e:
        _log(None, "warn", "reply", f"智能回复生成失败: {e}")
    if reply_type == "dm":
        return DEFAULT_DM_REPLY
    return DEFAULT_COMMENT_REPLY


@_creator_operation
def _scan_comment_page(port: int) -> dict[str, Any]:
    """
    扫描抖音创作者后台评论页面，提取待回复的评论。

    页面结构（2026-07 实测）：
    - URL: https://creator.douyin.com/creator-micro/interactive/comment
    - 评论项: .item-M3fSkJ (文本包含"回复"按钮)
    - 每条评论显示: 用户名、时间、浏览量、评论数、"回复"/"删除"/"举报"按钮
    - 有回复的评论下方有"查看X条回复"按钮
    """
    try:
        _cdp_navigate(port, DOUYIN_COMMENT_URL)
        import time
        time.sleep(3.0)

        js_code = r'''(() => {
            const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
            const debug = { url: location.href, title: document.title };

            const comments = [];
            const seen = new Set();

            // 查找评论容器
            const containers = document.querySelectorAll('.container-sXKyMs');

            for (const container of containers) {
                // 检查是否有操作按钮
                const operations = container.querySelector('.operations-WFV7Am');
                if (!operations) continue;

                const replyBtn = Array.from(operations.querySelectorAll('*')).find(e => e.innerText === '回复');
                if (!replyBtn) continue;

                // 获取评论文本
                const text = norm(container.innerText || '');
                if (!text || text.length < 5) continue;

                // 检查是否有回复（查看X条回复）
                const hasReplies = text.match(/查看\d+条回复/);

                // 生成唯一ID
                const id = text.slice(0, 60);

                if (seen.has(id)) continue;
                seen.add(id);

                // 提取用户名
                const lines = text.split('\n').filter(l => l.trim());
                const user = lines[0] || '';

                // 提取评论内容（排除操作按钮和时间）
                let commentContent = text
                    .replace(/回复|删除|举报|查看\d+条回复/g, '')
                    .replace(/\d{1,2}[天:\.月年分钟前]/g, '')
                    .replace(/\d{4}-\d{2}-\d{2}/g, '')
                    .replace(/[^一-龥a-zA-Z0-9\s@#]/g, ' ')
                    .trim();

                comments.push({
                    id,
                    user,
                    content: commentContent.slice(0, 200),
                    text: text.slice(0, 200),
                    hasReplies: !!hasReplies,
                    index: comments.length
                });
            }

            debug.matched = comments.length;
            debug.bodyPreview = norm(document.body && document.body.innerText || "").slice(0, 300);

            return { comments, debug };
        })()'''

        result = _cdp_evaluate(port, js_code)
        return result if isinstance(result, dict) else {"comments": [], "debug": {}}
    except Exception as e:
        return {"comments": [], "debug": {"error": str(e)}}


@_creator_operation
def _send_comment_reply(port: int, comment_id: str, content: str) -> dict[str, Any]:
    """
    对评论发送回复（嵌套在原评论下方）。

    基于实测DOM选择器（2026-07）：
    1. 点击"查看X条回复"展开回复列表
    2. 在回复列表中点击"回复"按钮
    3. 输入框 placeholder="回复 @用户名："
    4. 点击发送
    """
    try:
        import time
        # 展开回复列表并点击回复按钮
        expand_and_click_js = '''(() => {
            // React 组件需要完整 PointerEvent + MouseEvent 序列（实测2026-07）
            const clickEl = (el) => {
                if (!el) return;
                const rect = el.getBoundingClientRect();
                const x = rect.left + rect.width / 2;
                const y = rect.top + rect.height / 2;
                el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: x, clientY: y, button: 0 }));
                el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, clientX: x, clientY: y, button: 0 }));
                el.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: x, clientY: y, button: 0 }));
                el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, clientX: x, clientY: y, button: 0 }));
                el.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: x, clientY: y, button: 0 }));
            };

            // 查找评论容器
            const containers = document.querySelectorAll('.container-sXKyMs');

            for (const container of containers) {
                const text = (container.innerText || '').replace(/\s+/g, ' ');

                const commentId = _INJECTED_CID_;

                // 精确匹配目标评论
                if (!text.includes(commentId)) continue;

                // 检查是否有"查看X条回复"
                const hasReplies = text.match(/查看\d+条回复/);

                // 找到操作按钮容器
                const operations = container.querySelector('.operations-WFV7Am');
                if (!operations) continue;

                // 找回复按钮
                const replyBtn = Array.from(operations.querySelectorAll('*')).find(e => e.innerText === '回复');
                if (!replyBtn) continue;

                if (hasReplies) {
                    // 有回复，点击"查看X条回复"展开
                    const loadMore = container.querySelector('.load-more-pDyh1o');
                    if (loadMore) {
                        clickEl(loadMore);
                        return { ok: true, action: 'expanded', text: text.slice(0, 50) };
                    }
                }

                // 直接点击回复按钮（原生 .click()，isTrusted=true，React 17+ 接受）
                replyBtn.click();
                return { ok: true, action: 'clicked_reply', text: text.slice(0, 50) };
            }

            return { ok: false, reason: 'comment_not_found' };
        })()'''

        # 注入 comment_id（用 repr 去掉 Python 单引号，直接拼入 JS 字符串）
        _cid_str = repr(comment_id).strip("'")  # '👀~作者...' -> 👀~作者...
        expand_and_click_js = expand_and_click_js.replace('_INJECTED_CID_', "'" + _cid_str + "'")
        expand_result = _cdp_evaluate(port, expand_and_click_js)
        if not isinstance(expand_result, dict) or not expand_result.get("ok"):
            return {"success": False, "error": expand_result.get("reason", "expand_failed") if isinstance(expand_result, dict) else "expand_failed"}

        time.sleep(1.5)

        # 如果需要，展开回复列表
        if expand_result.get("action") == "clicked_first_reply" or expand_result.get("action") == "clicked_reply":
            # 已经是回复输入框，不需要额外操作
            time.sleep(1.0)
        else:
            # 需要先展开回复列表
            expand_js = r'''(() => {
                const loadMore = document.querySelector('.load-more-pDyh1o');
                if (loadMore) {
                    clickEl(loadMore);
                    return { ok: true };
                }
                return { ok: false, reason: 'load_more_not_found' };
            })()'''
            exp_result = _cdp_evaluate(port, expand_js)
            if not isinstance(exp_result, dict) or not exp_result.get("ok"):
                return {"success": False, "error": "failed_to_expand"}
            time.sleep(1.5)

            # 展开后在回复列表中点击回复按钮
            click_reply_js = r'''(() => {
                const replyList = document.querySelector('.reply-list-QwXCb_');
                if (!replyList) return { ok: false, reason: 'reply_list_not_found' };

                const replyBtn = replyList.querySelector('.item-M3fSkJ');
                if (replyBtn && replyBtn.innerText === '回复') {
                    clickEl(replyBtn);
                    return { ok: true };
                }
                return { ok: false, reason: 'reply_button_not_found_in_list' };
            })()'''
            click_result = _cdp_evaluate(port, click_reply_js)
            if not isinstance(click_result, dict) or not click_result.get("ok"):
                return {"success": False, "error": click_result.get("reason", "click_failed")}
            time.sleep(1.0)

        # Step 4a: 填值（focus + textContent + Event 触发 React state，v6 实测有效）
        fill_js = f'''(() => {{
            const messageText = {json.dumps(content, ensure_ascii=False)};

            const inputEl = document.querySelector('[placeholder*="回复"]');
            if (!inputEl) return {{ ok: false, reason: "reply_input_not_found" }};

            inputEl.focus();
            inputEl.textContent = messageText;
            inputEl.dispatchEvent(new Event('input', {{ bubbles: true }}));

            return {{ ok: true, value: inputEl.textContent }};
        }})()'''

        fill_result = _cdp_evaluate(port, fill_js)
        if not isinstance(fill_result, dict) or not fill_result.get("ok"):
            return {"success": False, "error": fill_result.get("reason", "fill_failed") if isinstance(fill_result, dict) else "fill_failed"}

        # 等 React 重新渲染（按钮 disabled 状态更新）
        time.sleep(0.5)

        # Step 4b: 祖先链找嵌套回复的"发送"按钮（enabled）+ 完整事件点击
        click_js = f'''(() => {{
            const inputEl = document.querySelector('[placeholder*="回复"]');
            if (!inputEl) return {{ ok: false, reason: "input_disappeared" }};

            let pickedBtn = null;
            let ancestor = inputEl.parentElement;
            while (ancestor && ancestor !== document.body) {{
                const localBtns = ancestor.querySelectorAll('button');
                for (const btn of localBtns) {{
                    if (btn.disabled) continue;
                    const t = (btn.textContent || '').replace(/\s+/g, ' ').trim();
                    if (t === '发送') {{
                        pickedBtn = btn;
                        break;
                    }}
                }}
                if (pickedBtn) break;
                ancestor = ancestor.parentElement;
            }}

            if (!pickedBtn) {{
                // 备选：全页面找第一个 enabled 的"发送"
                const allBtns = document.querySelectorAll('button');
                for (const btn of allBtns) {{
                    if (btn.disabled) continue;
                    const t = (btn.textContent || '').replace(/\s+/g, ' ').trim();
                    if (t === '发送') {{
                        pickedBtn = btn;
                        break;
                    }}
                }}
            }}

            if (!pickedBtn) return {{ ok: false, reason: 'send_button_not_found_or_disabled' }};

            // 直接 .click() 调用（创建 isTrusted=true 事件，React 17+ 委托能识别）
            pickedBtn.click();

            return {{ ok: true, action: 'clicked_send' }};;
        }})()'''

        click_result = _cdp_evaluate(port, click_js)
        if not isinstance(click_result, dict) or not click_result.get("ok"):
            return {"success": False, "error": click_result.get("reason", "click_send_failed") if isinstance(click_result, dict) else "click_send_failed"}


        return {"success": True, "content_length": len(content)}
    except Exception as e:
        return {"success": False, "error": str(e)}


@_creator_operation
def _scan_dm_page(port: int) -> dict[str, Any]:
    """
    扫描抖音私信页面。

    URL: https://creator.douyin.com/creator-micro/data/following/chat
    """
    try:
        _cdp_navigate(port, DOUYIN_IM_URL)
        import time
        time.sleep(3.0)

        # 检查页面是否正常加载
        check_js = r'''(() => {
            const body = document.body && document.body.innerText || "";
            return {
                is404: body.includes("404") && body.length < 500,
                url: location.href,
                title: document.title,
                bodyLen: body.length
            };
        })()'''

        check_result = _cdp_evaluate(port, check_js)
        if isinstance(check_result, dict) and check_result.get("is404"):
            return {"chats": [], "debug": {"error": "私信页面不可用（404）", "url": DOUYIN_IM_URL}}

        js_code = r'''(() => {
            const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
            const debug = { url: location.href, title: document.title };

            const chats = [];
            const seen = new Set();

            // 查找私信会话项
            const selectors = [
                "[class*=session-item]",
                "[class*=chat-item]",
                "[class*=conversation]",
                "[class*=message-list]"
            ];

            for (const selector of selectors) {
                const nodes = document.querySelectorAll(selector);
                for (const node of nodes) {
                    if (!(node instanceof HTMLElement) || node.offsetParent === null) continue;
                    const text = norm(node.innerText || node.textContent || "");
                    if (!text || text.length < 4 || text.length > 300) continue;
                    if (seen.has(text.slice(0, 60))) continue;
                    seen.add(text.slice(0, 60));
                    chats.push({
                        title: text.slice(0, 80),
                        preview: text.slice(0, 160),
                        index: chats.length
                    });
                }
            }

            debug.matched = chats.length;
            debug.bodyPreview = norm(document.body && document.body.innerText || "").slice(0, 240);

            return { chats, debug };
        })()'''

        result = _cdp_evaluate(port, js_code)
        return result if isinstance(result, dict) else {"chats": [], "debug": {}}
    except Exception as e:
        return {"chats": [], "debug": {"error": str(e)}}


@_creator_operation
def _send_dm_reply(port: int, chat_key: str, content: str) -> dict[str, Any]:
    """
    发送私信回复。

    基于实测DOM选择器（2026-07）：
    - 私信页面: https://creator.douyin.com/creator-micro/data/following/chat
    - 输入框: [contenteditable="true"] (class包含chat-input-nSWBco)
    - 发送按钮: button 文本="发送"
    """
    try:
        import time

        # 点击私信会话（通过用户名查找）
        click_js = f'''(() => {{
            const chatKey = `{chat_key}`;

            // 查找所有包含用户名的可点击元素
            const all = document.querySelectorAll('div, a, span');
            for (const el of all) {{
                if (el.offsetParent === null) continue;
                const t = el.innerText || '';
                if (t.includes(chatKey) && t.trim() === chatKey) {{
                    // 找到父级可点击元素并点击
                    let parent = el.parentElement;
                    while (parent && parent.offsetParent === null) {{
                        parent = parent.parentElement;
                    }}
                    if (parent && parent.click) {{
                        parent.click();
                        return {{ ok: true, action: 'clicked_parent' }};
                    }}
                }}
            }}

            // 备选：直接点击元素本身
            for (const el of all) {{
                if (el.offsetParent === null) continue;
                const t = el.innerText || '';
                if (t.includes(chatKey) && t.trim().length < 50) {{
                    if (el.click) {{
                        el.click();
                        return {{ ok: true, action: 'clicked_direct' }};
                    }}
                }}
            }}

            return {{ ok: false, reason: 'chat_not_found' }};
        }})()'''

        click_result = _cdp_evaluate(port, click_js)
        if not isinstance(click_result, dict) or not click_result.get("ok"):
            return {"success": False, "error": click_result.get("reason", "click_failed")}

        time.sleep(2.0)

        # 填写并发送私信
        send_js = f'''(() => {{
            const messageText = {json.dumps(content, ensure_ascii=False)};

            // 查找输入框 - 使用contenteditable
            let inputEl = null;
            const editableEls = document.querySelectorAll('[contenteditable="true"]');
            for (const el of editableEls) {{
                if (el.offsetParent !== null && el.textContent.length < 200) {{
                    inputEl = el;
                    break;
                }}
            }}

            if (!inputEl) return {{ ok: false, reason: "dm_input_not_found" }};

            // 填写内容
            inputEl.textContent = messageText;
            inputEl.dispatchEvent(new Event('input', {{ bubbles: true }}));
            inputEl.dispatchEvent(new Event('change', {{ bubbles: true }}));

            // 同步查找并点击发送按钮
            var sent = false;
            var btns = document.querySelectorAll('button');
            for (var btn of btns) {{
                if (btn.disabled) continue;
                var txt = (btn.textContent || '').replace(/\\s+/g, ' ').trim();
                if (txt === '发送') {{
                    btn.click();
                    sent = true;
                    break;
                }}
            }}

            return {{ ok: sent, reason: sent ? undefined : 'send_button_not_found' }};
        }})()'''

        send_result = _cdp_evaluate(port, send_js)
        if not isinstance(send_result, dict) or not send_result.get("ok"):
            return {"success": False, "error": send_result.get("reason", "send_failed")}

        return {"success": True, "content_length": len(content)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def run_reply_comment(session: Any, business: dict, ctx: dict | None = None) -> dict[str, Any]:
    """
    回复抖音评论（嵌套回复）。

    流程：
    1. 扫描评论列表，找到有回复的评论
    2. 展开回复列表
    3. 点击评论下方的"回复"按钮
    4. 填写回复内容并发送
    """
    port = _get_cdp_port(session)
    if not port:
        return {"success": False, "error": "抖音 CDP 会话未初始化", "replied": 0, "pending": 0}

    cfg = (ctx or {}).get("config") or {}
    max_replies = int(cfg.get("max_replies") or cfg.get("execution_count") or business.get("execution_count") or 5)
    max_replies = max(1, min(max_replies, 20))
    dry_run = bool(cfg.get("dry_run"))

    platform = getattr(session, "platform", "douyin")
    account_id = (ctx or {}).get("account_id") or cfg.get("account_id") or "acc_default"

    _log(ctx, "info", "poll", "扫描抖音评论列表...")

    scan = _scan_comment_page(port)
    comments = scan.get("comments") if isinstance(scan, dict) else []
    debug = scan.get("debug") if isinstance(scan, dict) else {}

    state = _load_state()
    bucket = _account_bucket(state, platform, account_id)
    replied_keys = set(bucket.get("reply_comment", []))

    candidates = [c for c in comments if isinstance(c, dict) and c.get("id", "") not in replied_keys]
    to_reply = candidates[:max_replies]

    _log(ctx, "info", "scan", f"发现评论 {len(comments)} 条，待回复 {len(to_reply)} 条", debug or None)

    if dry_run:
        return {"success": True, "message": f"dry_run: 发现 {len(to_reply)} 条待回复评论", "pending": len(to_reply), "replied": 0}

    results = []
    for entry in to_reply:
        if session.check_stop():
            break
        try:
            comment_id = entry.get("id", "")
            original_text = entry.get("content", "") or entry.get("text", "")
            reply_text = _generate_reply_content(session, original_text, "comment")

            sent = _send_comment_reply(port, comment_id, reply_text)
            if not sent.get("success"):
                raise RuntimeError(sent.get("error", "send_failed"))

            replied_keys.add(comment_id)
            results.append({"id": comment_id, "success": True})
            _log(ctx, "info", "reply", f"已回复评论: {comment_id[:30]}...")

            import time
            time.sleep(2)

        except Exception as exc:
            results.append({"id": entry.get("id", ""), "success": False, "error": str(exc)})
            _log(ctx, "warn", "reply", f"评论回复失败: {exc}")

    bucket["reply_comment"] = sorted(replied_keys)[-500:]
    _save_state(state)

    ok_count = sum(1 for r in results if r.get("success"))
    return {
        "success": ok_count > 0 or not to_reply,
        "message": f"被动回复评论完成: 成功 {ok_count}/{len(to_reply)} 条",
        "replied": ok_count,
        "pending": len(candidates) - len(to_reply),
        "results": results
    }


def run_reply_dm(session: Any, business: dict, ctx: dict | None = None) -> dict[str, Any]:
    """
    回复抖音私信。
    """
    port = _get_cdp_port(session)
    if not port:
        return {"success": False, "error": "抖音 CDP 会话未初始化", "replied": 0}

    cfg = (ctx or {}).get("config") or {}
    max_replies = int(cfg.get("max_replies") or cfg.get("execution_count") or business.get("execution_count") or 5)
    max_replies = max(1, min(max_replies, 20))
    dry_run = bool(cfg.get("dry_run"))

    platform = getattr(session, "platform", "douyin")
    account_id = (ctx or {}).get("account_id") or cfg.get("account_id") or "acc_default"

    _log(ctx, "info", "poll", "扫描抖音私信列表...")

    scan = _scan_dm_page(port)
    chats = scan.get("chats") if isinstance(scan, dict) else []
    debug = scan.get("debug") if isinstance(scan, dict) else {}

    if "error" in debug and "404" in debug["error"]:
        _log(ctx, "warn", "scan", "抖音网页版私信功能不可用（返回404），建议使用APP管理私信")
        return {
            "success": False,
            "error": "抖音网页版私信功能不可用",
            "replied": 0,
            "pending": 0,
            "message": "私信功能受限，请使用抖音APP进行私信管理"
        }

    state = _load_state()
    bucket = _account_bucket(state, platform, account_id)
    replied_keys = set(bucket.get("reply_dm", []))

    candidates = []
    for chat in chats:
        key = chat.get("title", "") or chat.get("preview", "") or str(chat.get("index", ""))
        if key not in replied_keys:
            candidates.append({"key": key, "chat": chat})

    to_reply = candidates[:max_replies]

    _log(ctx, "info", "scan", f"发现私信 {len(chats)} 条，待回复 {len(to_reply)} 条", debug or None)

    if dry_run:
        return {"success": True, "message": f"dry_run: 发现 {len(to_reply)} 条待回复私信", "pending": len(to_reply), "replied": 0}

    results = []
    for entry in to_reply:
        if session.check_stop():
            break
        try:
            # 使用用户名作为key来查找会话
            chat_key = entry["key"]
            preview = entry["chat"].get("preview", "") or entry["chat"].get("title", "")
            reply_text = _generate_reply_content(session, preview, "dm")

            sent = _send_dm_reply(port, chat_key, reply_text)
            if not sent.get("success"):
                raise RuntimeError(sent.get("error", "send_failed"))

            replied_keys.add(entry["key"])
            results.append({"key": entry["key"], "success": True})
            _log(ctx, "info", "reply", f"已回复私信: {entry['key'][:30]}...")

            import time
            time.sleep(2)

        except Exception as exc:
            results.append({"key": entry.get("key", ""), "success": False, "error": str(exc)})
            _log(ctx, "warn", "reply", f"私信回复失败: {exc}")

    bucket["reply_dm"] = sorted(replied_keys)[-500:]
    _save_state(state)

    ok_count = sum(1 for r in results if r.get("success"))
    return {
        "success": ok_count > 0 or not to_reply,
        "message": f"被动回复私信完成: 成功 {ok_count}/{len(to_reply)} 条",
        "replied": ok_count,
        "pending": len(candidates) - len(to_reply),
        "results": results
    }
