"""小红书被动回复：评论/@ 与私信。回复内容默认使用测试文案。"""

from __future__ import annotations

import json
import os
import re
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
STATE_PATH = os.path.join(WORKSPACE, "centers", "tasks", "passive_reply_state.json")

DEFAULT_COMMENT_REPLY = "[测试] 感谢您的评论，我们会尽快回复～"
DEFAULT_DM_REPLY = "[测试] 您好，已收到您的私信，稍后回复您～"

# Web 私信页（站内路由）。勿与 https://im.xiaohongshu.com/ 混淆：后者是 API 网关根路径，
# 浏览器直开会返回 JSON「未获取到用户登录账号信息」，不是私信 UI。
XHS_IM_URL = "https://www.xiaohongshu.com/im"
XHS_IM_API_HOST = "https://edith.xiaohongshu.com"


def _cdp_call(session: Any, ctx: dict | None, fn: Any) -> Any:
    """执行一次 CDP 操作；断线时自动重连并重试一次。"""
    try:
        return fn()
    except Exception as exc:
        if not ctx:
            raise
        from skills.account_ops.browser_verify import is_cdp_connection_error, reconnect_xhs_session_publisher

        if not is_cdp_connection_error(exc):
            raise
        _log(ctx, "warn", "browser", f"CDP 连接异常，正在重连: {exc}")
        if reconnect_xhs_session_publisher(session, ctx):
            _log(ctx, "info", "browser", "CDP 已重连，重试本操作")
            return fn()
        raise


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


def _extract_comment_id_from_mention(item: dict[str, Any]) -> str:
    """从「评论和@」通知条目中解析被回复的目标评论 ID。"""
    comment_info = item.get("comment_info")
    if isinstance(comment_info, dict):
        for key in ("id", "comment_id", "target_comment_id"):
            value = str(comment_info.get(key) or "").strip()
            if value:
                return value

    for key in ("comment_id", "target_comment_id"):
        value = str(item.get(key) or "").strip()
        if value:
            return value

    msg_type = str(item.get("type") or item.get("msg_type") or item.get("message_type") or "").lower()
    if "comment" in msg_type:
        value = str(item.get("id") or "").strip()
        if value:
            return value
    return ""


def _parse_note_url(link: str) -> tuple[str, str]:
    """从笔记链接解析 note_id 与 xsec_token。"""
    link = (link or "").strip()
    if not link:
        return "", ""
    m_id = re.search(r"/explore/([0-9a-f]{16,24})", link, re.I)
    m_tok = re.search(r"xsec_token=([^&]+)", link, re.I)
    if m_id and m_tok:
        return m_id.group(1), m_tok.group(1)
    return "", ""


def _extract_mention_link(item: dict[str, Any]) -> str:
    """通知条目里的笔记跳转链接（含 xsec_token 时最可靠）。"""
    for blob in (item, item.get("item_info"), item.get("note_info"), item.get("comment_info")):
        if not isinstance(blob, dict):
            continue
        for key in ("link", "url", "deeplink", "jump_link", "page_link", "target_link"):
            value = str(blob.get(key) or "").strip()
            if value.startswith("http") and "/explore/" in value:
                return value
    return ""


def _extract_note_from_mention(item: dict[str, Any]) -> tuple[str, str]:
    link = _extract_mention_link(item)
    if link:
        note_id, token = _parse_note_url(link)
        if note_id and token:
            return note_id, token

    for note_key in ("note_info", "note", "target_note", "item_info"):
        note = item.get(note_key)
        if isinstance(note, dict):
            note_id = str(note.get("id") or note.get("note_id") or "").strip()
            token = str(note.get("xsec_token") or note.get("xsecToken") or "").strip()
            if note_id and token:
                return note_id, token
            nested_link = _extract_mention_link(note)
            if nested_link:
                note_id, token = _parse_note_url(nested_link)
                if note_id and token:
                    return note_id, token

    note_id = str(item.get("note_id") or item.get("target_note_id") or "").strip()
    token = str(item.get("xsec_token") or item.get("xsecToken") or "").strip()
    if note_id and token:
        return note_id, token

    note_id, token = _parse_note_url(
        str(item.get("link") or item.get("deeplink") or item.get("url") or "")
    )
    return note_id, token


def mention_key(item: dict[str, Any]) -> str:
    comment_id = _extract_comment_id_from_mention(item)
    if comment_id:
        return comment_id

    for key in ("id", "msg_id", "mention_id", "message_id"):
        value = item.get(key)
        if value:
            return str(value)

    note_id, _ = _extract_note_from_mention(item)
    user = item.get("user_info") or item.get("user") or {}
    uid = str(user.get("user_id") or user.get("id") or "").strip()
    ts = str(item.get("time") or item.get("create_time") or item.get("timestamp") or "")
    text = str(item.get("content") or item.get("desc") or item.get("title") or "")[:40]
    return f"{note_id}:{uid}:{ts}:{text}"


def dm_chat_key(chat: dict[str, Any]) -> str:
    for key in ("chat_id", "conversation_id", "id", "session_id"):
        value = chat.get(key)
        if value:
            return str(value)
    user = chat.get("user") or chat.get("user_info") or {}
    uid = str(user.get("user_id") or user.get("id") or chat.get("user_id") or "").strip()
    title = str(chat.get("title") or chat.get("nickname") or chat.get("name") or "")[:32]
    preview = str(chat.get("preview") or chat.get("last_message") or "")[:40]
    return f"{uid}:{title}:{preview}"


def _probe_page(publisher: Any) -> dict[str, Any]:
    raw = publisher._evaluate(
        """
        (() => {
            const t = (document.body && document.body.innerText) || "";
            const preview = t.replace(/\\s+/g, " ").trim().slice(0, 200);
            const broken =
                /504|Gateway Time-out/i.test(t) ||
                /504/i.test(document.title) ||
                /出错啦|页面不见了|努力抢修|你访问的页面不见了/i.test(t + document.title);
            const imApiJson =
                (location.host === "im.xiaohongshu.com" || preview.startsWith("{")) &&
                /未获取到用户登录账号信息|errorCode|操作失败/i.test(preview);
            return {
                url: location.href,
                title: document.title,
                len: t.length,
                is504: /504|Gateway Time-out/i.test(t) || /504/i.test(document.title),
                broken: broken || imApiJson,
                imApiJson,
                preview,
            };
        })()
        """
    )
    return raw if isinstance(raw, dict) else {}


def _ensure_im_page_loaded(publisher: Any) -> dict[str, Any]:
    """先从首页点进私信，避免直接打开 /im 出现 504。"""
    steps: list[dict[str, Any]] = []

    publisher._navigate("https://www.xiaohongshu.com/explore")
    publisher._sleep(3.5, minimum_seconds=2.5)
    steps.append({"phase": "explore", **_probe_page(publisher)})

    click = publisher._evaluate(
        """
        (() => {
            const tryClick = (el) => {
                if (el instanceof HTMLElement && el.offsetParent !== null) {
                    el.click();
                    return true;
                }
                return false;
            };
            for (const a of document.querySelectorAll("a[href*='/im'], a[href*='message']")) {
                if (tryClick(a)) {
                    return { via: "href", href: a.href || "" };
                }
            }
            for (const el of document.querySelectorAll("a, span, div, button")) {
                const t = (el.innerText || "").replace(/\\s+/g, "").trim();
                if (t === "消息" || t === "私信") {
                    if (tryClick(el)) {
                        return { via: "text", text: t };
                    }
                }
            }
            location.href = "https://www.xiaohongshu.com/im";
            return { via: "location" };
        })()
        """
    )
    steps.append({"phase": "click_im", "click": click})
    publisher._sleep(4.0, minimum_seconds=3.0)
    im = _probe_page(publisher)
    steps.append({"phase": "im", **im})

    last = im
    if last.get("broken") or int(last.get("len") or 0) < 80:
        publisher._evaluate("location.reload()")
        publisher._sleep(3.0, minimum_seconds=2.0)
        steps.append({"phase": "im_reload", **_probe_page(publisher)})
        last = steps[-1]

    if last.get("broken"):
        publisher._navigate(XHS_IM_URL)
        publisher._sleep(4.0, minimum_seconds=3.0)
        steps.append({"phase": "im_direct", **_probe_page(publisher)})
        last = steps[-1]

    ok = not last.get("broken") and int(last.get("len") or 0) >= 80
    return {"steps": steps, "ok": ok}


_DM_SCAN_JS = r"""
(() => {
    const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
    const debug = {
        url: location.href,
        title: document.title,
        bodyLen: norm(document.body && document.body.innerText || "").length,
        selectorHits: {},
        candidates: 0,
        matched: 0,
        tabClicked: null,
    };

    const clickTabIf = (pattern) => {
        const nodes = document.querySelectorAll("button, [role='tab'], span, div, a");
        for (const node of nodes) {
            if (!(node instanceof HTMLElement) || node.offsetParent === null) {
                continue;
            }
            const t = norm(node.innerText);
            if (!t || t.length > 12) {
                continue;
            }
            if (!pattern.test(t)) {
                continue;
            }
            node.click();
            debug.tabClicked = t;
            return true;
        }
        return false;
    };

    // 陌生人/未关注私信常在单独分组，先尝试点开
    clickTabIf(/陌生人|未关注|新消息/);

    const isRedBadge = (el) => {
        if (!(el instanceof HTMLElement) || !el.offsetParent) {
            return false;
        }
        const rect = el.getBoundingClientRect();
        if (rect.width < 4 || rect.width > 28 || rect.height < 4 || rect.height > 28) {
            return false;
        }
        const st = getComputedStyle(el);
        const bg = (st.backgroundColor || "").toLowerCase();
        if (
            bg.includes("255, 36") ||
            bg.includes("255,36") ||
            bg.includes("254, 44") ||
            bg.includes("fe2c") ||
            bg.includes("ff2442") ||
            bg.includes("rgb(255, 0")
        ) {
            return true;
        }
        const t = norm(el.innerText);
        return /^[1-9]\d{0,2}$/.test(t);
    };

    const hasUnread = (node) => {
        const text = norm(node.innerText || node.textContent || "");
        if (/\b\d{1,2}\b/.test(text) && /未读|条新|新消息/.test(text)) {
            return true;
        }
        const badges = node.querySelectorAll(
            "[class*='badge'], [class*='dot'], [class*='unread'], [class*='count'], span, i, em"
        );
        for (const badge of badges) {
            if (isRedBadge(badge)) {
                return true;
            }
        }
        // 最近一条且预览加粗（小红书 Web 常见未读样式）
        if (/(刚刚|分钟前|小时前|昨天|\d{1,2}:\d{2})/.test(text)) {
            const bold = node.querySelector(
                "[style*='font-weight: 6'], [style*='font-weight:600'], [style*='font-weight: 7'], strong, b"
            );
            if (bold && norm(bold.innerText).length > 0) {
                return true;
            }
        }
        return false;
    };

    const rowLooksLikeChat = (text) => {
        if (!text || text.length < 4 || text.length > 220) {
            return false;
        }
        if (/登录|扫码|网络|加载|暂无|开启通知/.test(text)) {
            return false;
        }
        return /(刚刚|分钟前|小时前|昨天|\d{1,2}:\d{2}|月|日)/.test(text) || text.length >= 12;
    };

    const chatSelectors = [
        "[class*='chat-list'] [class*='chat-item']",
        "[class*='conversation-list'] [class*='item']",
        "[class*='session-list'] li",
        "[class*='session-list'] [class*='item']",
        "[class*='message-list'] > div",
        "[class*='chat-item']",
        "[class*='contact-item']",
        "[class*='im-'] [class*='item']",
        "aside [class*='item']",
        "[role='listitem']",
    ];

    const seenText = new Set();
    const chats = [];

    const pushChat = (node, text, reason) => {
        const key = text.slice(0, 100);
        if (seenText.has(key)) {
            return;
        }
        seenText.add(key);
        chats.push({
            title: text.slice(0, 80),
            preview: text.slice(0, 160),
            index: chats.length,
            unread_reason: reason,
        });
    };

    for (const selector of chatSelectors) {
        const nodes = document.querySelectorAll(selector);
        debug.selectorHits[selector] = nodes.length;
        for (const node of nodes) {
            if (!(node instanceof HTMLElement) || node.offsetParent === null) {
                continue;
            }
            const text = norm(node.innerText || node.textContent || "");
            if (!rowLooksLikeChat(text)) {
                continue;
            }
            debug.candidates += 1;
            if (!hasUnread(node)) {
                continue;
            }
            pushChat(node, text, "unread_mark");
        }
    }

    // 兜底：左侧栏里找像会话的行（仅保留带未读标记的，避免误回复全部历史）
    if (chats.length === 0) {
        const panels = document.querySelectorAll("aside, [class*='list'], [class*='sidebar']");
        for (const panel of panels) {
            if (!(panel instanceof HTMLElement)) {
                continue;
            }
            const rows = panel.querySelectorAll("div, li");
            for (const row of rows) {
                if (!(row instanceof HTMLElement) || row.offsetParent === null) {
                    continue;
                }
                if (row.querySelectorAll("div, li").length > 6) {
                    continue;
                }
                const text = norm(row.innerText || "");
                if (!rowLooksLikeChat(text) || !hasUnread(row)) {
                    continue;
                }
                debug.candidates += 1;
                pushChat(row, text, "sidebar_fallback");
            }
        }
    }

    debug.matched = chats.length;
    debug.bodyPreview = norm(document.body && document.body.innerText || "").slice(0, 240);
    return { chats, debug };
})()
"""


def list_unread_dm_chats(publisher: Any, *, limit: int = 10) -> dict[str, Any]:
    """打开私信页，从 DOM 中提取未读会话（best-effort）。返回 chats + debug 供日志诊断。"""
    load = _ensure_im_page_loaded(publisher)
    debug_load = load if isinstance(load, dict) else {}
    if not debug_load.get("ok"):
        hint = (
            "小红书 Web 私信页不可用（出错啦/页面不见了/504）。"
            "请在本机 Mac 用 runtime=local 运行「回复私信」，或使用专业号「私信通」。"
        )
        for step in debug_load.get("steps") or []:
            if step.get("imApiJson"):
                hint = (
                    "请勿直接打开 im.xiaohongshu.com：那是 IM 接口域名，浏览器会显示 JSON "
                    "「未获取到用户登录账号信息」，不代表主站未登录。请使用 "
                    "https://www.xiaohongshu.com/im 或在已登录的 Chrome 里由脚本打开。"
                )
                break
        return {
            "chats": [],
            "debug": {
                "load_failed": True,
                "load": debug_load,
                "hint": hint,
            },
        }

    payload = publisher._evaluate(_DM_SCAN_JS)
    if isinstance(payload, dict):
        chats = payload.get("chats") if isinstance(payload.get("chats"), list) else []
        debug = payload.get("debug") if isinstance(payload.get("debug"), dict) else {}
    elif isinstance(payload, list):
        chats = payload
        debug = {}
    else:
        chats = []
        debug = {"evaluate_error": str(payload)[:200]}

    clean = [c for c in chats if isinstance(c, dict)][: max(1, limit)]
    if debug_load:
        debug = {**debug, "load": debug_load}
    return {"chats": clean, "debug": debug}


def send_dm_reply(publisher: Any, chat: dict[str, Any], content: str) -> dict[str, Any]:
    """点击会话并发送私信测试回复。"""
    content_literal = json.dumps(content, ensure_ascii=False)
    index = int(chat.get("index", 0))

    publisher._navigate(XHS_IM_URL)
    publisher._sleep(1.5, minimum_seconds=0.8)

    clicked = publisher._evaluate(
        f"""
        (() => {{
            const chatSelectors = [
                "[class*='chat-list'] [class*='chat-item']",
                "[class*='conversation-list'] [class*='item']",
                "[class*='message-list'] > div",
                "[class*='session-list'] li",
                "[class*='chat-item']",
            ];
            const targetIndex = {index};
            const seen = new Set();
            const nodes = [];
            for (const selector of chatSelectors) {{
                for (const node of document.querySelectorAll(selector)) {{
                    if (!(node instanceof HTMLElement) || node.offsetParent === null) {{
                        continue;
                    }}
                    if (seen.has(node)) {{
                        continue;
                    }}
                    seen.add(node);
                    const text = (node.innerText || node.textContent || "").replace(/\\s+/g, " ").trim();
                    if (!text) {{
                        continue;
                    }}
                    nodes.push(node);
                }}
            }}
            if (!nodes.length || targetIndex >= nodes.length) {{
                return {{ ok: false, reason: "chat_not_found", count: nodes.length }};
            }}
            nodes[targetIndex].click();
            return {{ ok: true, count: nodes.length }};
        }})()
        """
    )
    if not isinstance(clicked, dict) or not clicked.get("ok"):
        reason = clicked.get("reason") if isinstance(clicked, dict) else "chat_click_failed"
        return {"success": False, "error": str(reason)}

    publisher._sleep(1.0, minimum_seconds=0.5)
    sent = publisher._evaluate(
        f"""
        (() => {{
            const messageText = {content_literal};
            const inputSelectors = [
                "textarea",
                "input[type='text']",
                "[contenteditable='true']",
                "[class*='input'] textarea",
                "[class*='editor'] [contenteditable='true']",
                "[class*='chat-input'] textarea",
            ];
            let inputEl = null;
            for (const selector of inputSelectors) {{
                const node = document.querySelector(selector);
                if (!(node instanceof HTMLElement) || node.offsetParent === null) {{
                    continue;
                }}
                inputEl = node;
                break;
            }}
            if (!inputEl) {{
                return {{ ok: false, reason: "dm_input_not_found" }};
            }}

            inputEl.focus();
            if (inputEl instanceof HTMLInputElement || inputEl instanceof HTMLTextAreaElement) {{
                inputEl.value = messageText;
                inputEl.dispatchEvent(new Event("input", {{ bubbles: true }}));
            }} else {{
                inputEl.textContent = messageText;
                inputEl.dispatchEvent(new Event("input", {{ bubbles: true }}));
            }}

            const sendTexts = new Set(["发送", "回复", "Submit", "Send"]);
            const buttons = document.querySelectorAll("button");
            for (const button of buttons) {{
                if (!(button instanceof HTMLButtonElement) || button.offsetParent === null || button.disabled) {{
                    continue;
                }}
                const text = (button.textContent || "").replace(/\\s+/g, " ").trim();
                if (!sendTexts.has(text)) {{
                    continue;
                }}
                button.click();
                return {{ ok: true, length: messageText.length }};
            }}
            return {{ ok: false, reason: "dm_send_button_not_found" }};
        }})()
        """
    )
    if not isinstance(sent, dict) or not sent.get("ok"):
        reason = sent.get("reason") if isinstance(sent, dict) else "dm_send_failed"
        return {"success": False, "error": str(reason)}
    return {"success": True, "content_length": int(sent.get("length", len(content)))}


def run_reply_comment(session: Any, business: dict, ctx: dict | None = None) -> dict[str, Any]:
    publisher = session.publisher
    if not publisher:
        return {"success": False, "error": "回复评论需要小红书已登录 CDP 会话"}

    cfg = (ctx or {}).get("config") or {}
    max_replies = int(
        cfg.get("max_replies") or cfg.get("execution_count") or business.get("execution_count") or 5
    )
    max_replies = max(1, min(max_replies, 20))
    reply_text = str(cfg.get("reply_text") or DEFAULT_COMMENT_REPLY).strip()
    dry_run = bool(cfg.get("dry_run"))

    platform = getattr(session, "platform", "xiaohongshu")
    account_id = (ctx or {}).get("account_id") or cfg.get("account_id") or "acc_default"

    _log(ctx, "info", "poll", "拉取评论和@通知…")
    payload = _cdp_call(
        session,
        ctx,
        lambda: publisher.get_notification_mentions(wait_seconds=float(cfg.get("wait_seconds") or 8)),
    )
    items = payload.get("items") if isinstance(payload, dict) else []
    if not isinstance(items, list):
        items = []

    state = _load_state()
    bucket = _account_bucket(state, platform, account_id)
    replied_keys = set(bucket.get("reply_comment") or [])

    candidates: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = mention_key(item)
        if key in replied_keys:
            continue
        note_id, token = _extract_note_from_mention(item)
        comment_id = _extract_comment_id_from_mention(item)
        if not note_id or not token:
            continue
        if not comment_id:
            _log(
                ctx,
                "warn",
                "scan",
                f"跳过无评论 ID 的通知（无法楼中楼回复）: note={note_id[:8]}…",
                extra={"mention_key": key},
            )
            continue
        candidates.append(
            {
                "key": key,
                "note_id": note_id,
                "xsec_token": token,
                "comment_id": comment_id,
                "mention_link": _extract_mention_link(item),
                "raw": item,
            }
        )

    to_reply = candidates[:max_replies]
    _log(ctx, "info", "scan", f"通知 {len(items)} 条，待回复 {len(to_reply)} 条")

    if dry_run:
        return {
            "success": True,
            "message": f"dry_run：发现 {len(to_reply)} 条待回复评论/@",
            "pending": len(to_reply),
            "replied": 0,
        }

    results: list[dict[str, Any]] = []
    for entry in to_reply:
        if session.check_stop():
            break
        try:
            reply_fn = getattr(publisher, "reply_to_comment_on_feed", None)
            if not callable(reply_fn):
                raise RuntimeError(
                    "当前 cdp_publish 缺少 reply_to_comment_on_feed，请更新 skills/xiaohongshuskills"
                )

            _cdp_call(
                session,
                ctx,
                lambda e=entry: reply_fn(
                    e["note_id"],
                    e["xsec_token"],
                    e["comment_id"],
                    reply_text,
                    note_url=(e.get("mention_link") or None),
                ),
            )
            replied_keys.add(entry["key"])
            results.append(
                {
                    "key": entry["key"],
                    "note_id": entry["note_id"],
                    "comment_id": entry["comment_id"],
                    "success": True,
                }
            )
            _log(
                ctx,
                "info",
                "reply",
                f"已回复评论 {entry['comment_id'][:10]}…（笔记 {entry['note_id'][:8]}…）",
            )
        except Exception as exc:
            results.append(
                {
                    "key": entry["key"],
                    "note_id": entry["note_id"],
                    "comment_id": entry.get("comment_id"),
                    "success": False,
                    "error": str(exc),
                }
            )
            _log(
                ctx,
                "warn",
                "reply",
                f"回复评论失败 {entry.get('comment_id', '')[:10]}…: {exc}",
            )

    bucket["reply_comment"] = sorted(replied_keys)[-500:]
    _save_state(state)

    ok_count = sum(1 for r in results if r.get("success"))
    return {
        "success": ok_count > 0 or not to_reply,
        "message": f"被动回复评论完成：成功 {ok_count}/{len(to_reply)} 条",
        "replied": ok_count,
        "pending_seen": len(candidates),
        "results": results,
    }


def run_reply_dm(session: Any, business: dict, ctx: dict | None = None) -> dict[str, Any]:
    publisher = session.publisher
    if not publisher:
        return {"success": False, "error": "被动回复私信需要小红书已登录 CDP 会话"}

    cfg = (ctx or {}).get("config") or {}
    max_replies = int(
        cfg.get("max_replies") or cfg.get("execution_count") or business.get("execution_count") or 5
    )
    max_replies = max(1, min(max_replies, 20))
    reply_text = str(cfg.get("reply_text") or DEFAULT_DM_REPLY).strip()
    dry_run = bool(cfg.get("dry_run"))

    platform = getattr(session, "platform", "xiaohongshu")
    account_id = (ctx or {}).get("account_id") or cfg.get("account_id") or "acc_default"

    _log(ctx, "info", "poll", "扫描未读私信…")
    scan = _cdp_call(session, ctx, lambda: list_unread_dm_chats(publisher, limit=max_replies * 2))
    chats = scan.get("chats", []) if isinstance(scan, dict) else (scan if isinstance(scan, list) else [])
    debug = scan.get("debug", {}) if isinstance(scan, dict) else {}

    state = _load_state()
    bucket = _account_bucket(state, platform, account_id)
    replied_keys = set(bucket.get("reply_dm") or [])

    candidates: list[dict[str, Any]] = []
    for chat in chats:
        key = dm_chat_key(chat)
        if key in replied_keys:
            continue
        candidates.append({"key": key, "chat": chat})

    to_reply = candidates[:max_replies]
    _log(ctx, "info", "scan", f"未读会话 {len(chats)} 个，待回复 {len(to_reply)} 个", debug or None)
    if not chats and debug:
        if debug.get("load_failed"):
            load = debug.get("load") or {}
            last = (load.get("steps") or [{}])[-1]
            _log(
                ctx,
                "error",
                "scan",
                (
                    f"私信页不可用（{last.get('title') or last.get('preview') or '页面异常'}）。"
                    "服务器 Web 端无法读取 App 私信未读，请改用 Mac 本地运行或专业号私信通。"
                ),
                {"load": load, "hint": debug.get("hint")},
            )
        else:
            hits = debug.get("selectorHits") or {}
            hit_sum = sum(int(v) for v in hits.values() if isinstance(v, (int, float)))
            _log(
                ctx,
                "warn",
                "scan",
                "页面未识别到未读私信（DOM 选择器可能已改版，或消息无红点/未读样式）",
                {
                    "url": debug.get("url"),
                    "body_len": debug.get("bodyLen"),
                    "selector_hit_sum": hit_sum,
                    "candidates": debug.get("candidates"),
                    "body_preview": (debug.get("bodyPreview") or "")[:120],
                    "tab_clicked": debug.get("tabClicked"),
                },
            )

    if dry_run:
        return {
            "success": True,
            "message": f"dry_run：发现 {len(to_reply)} 个待回复私信",
            "pending": len(to_reply),
            "replied": 0,
        }

    results: list[dict[str, Any]] = []
    for entry in to_reply:
        if session.check_stop():
            break
        try:
            sent = _cdp_call(session, ctx, lambda: send_dm_reply(publisher, entry["chat"], reply_text))
            if not sent.get("success"):
                raise RuntimeError(sent.get("error") or "send failed")
            replied_keys.add(entry["key"])
            results.append({"key": entry["key"], "success": True})
            _log(ctx, "info", "reply", f"已回复私信：{entry['chat'].get('title', '')[:24]}")
        except Exception as exc:
            results.append({"key": entry["key"], "success": False, "error": str(exc)})
            _log(ctx, "warn", "reply", f"私信回复失败：{exc}")

    bucket["reply_dm"] = sorted(replied_keys)[-500:]
    _save_state(state)

    ok_count = sum(1 for r in results if r.get("success"))
    return {
        "success": ok_count > 0 or not to_reply,
        "message": f"被动回复私信完成：成功 {ok_count}/{len(to_reply)} 个",
        "replied": ok_count,
        "pending_seen": len(candidates),
        "results": results,
    }
