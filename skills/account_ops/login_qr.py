"""登录页二维码捕获 → 写入任务日志；云服务器任务可阻塞等待扫码完成。"""

from __future__ import annotations

import base64
import os
import re
import sys
import threading
import time
from datetime import datetime
from typing import Any

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SKILL_SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
QR_CACHE_DIR = os.path.join(WORKSPACE, "centers", "tasks", "qr_cache")

DEFAULT_LOGIN_WAIT_SEC = float(os.environ.get("OPENCLAW_LOGIN_WAIT_SEC", "300"))
LOGIN_POLL_SEC = float(os.environ.get("OPENCLAW_LOGIN_POLL_SEC", "30"))
LOGIN_QR_REFRESH_SEC = float(os.environ.get("OPENCLAW_LOGIN_QR_REFRESH_SEC", "90"))
XHS_WWW_LOGIN_URL = "https://www.xiaohongshu.com/login"
XHS_CREATOR_LOGIN_URL = "https://creator.xiaohongshu.com/login"


def _ensure_paths() -> None:
    for p in [WORKSPACE, SKILL_SCRIPTS]:
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


def _login_prefer_creator(ctx: dict) -> bool:
    """发表任务需创作者中心登录；其余任务默认主页登录。"""
    if (ctx.get("task_type") or "") == "publish":
        return True
    cfg = ctx.get("config") or {}
    return bool(cfg.get("prefer_creator_login"))


def _log_step(ctx: dict, level: str, phase: str, message: str, extra: dict | None = None) -> None:
    try:
        from centers.tasks.task_log import append

        cfg = ctx.get("config") or {}
        append(
            ctx.get("platform", ""),
            ctx.get("account_id", ""),
            ctx.get("task_id") or cfg.get("task_id", ""),
            level,
            phase,
            message,
            extra,
        )
    except Exception:
        pass


def _stopped(stop_event: threading.Event | None) -> bool:
    return bool(stop_event and stop_event.is_set())


def _log_browser_probe(ctx: dict, probe: dict[str, Any], message: str, level: str = "info") -> None:
    from skills.account_ops.browser_verify import format_browser_hint

    extra = {"browser_probe": probe}
    _log_step(ctx, level, "browser", f"{message}（{format_browser_hint(probe)}）", extra=extra)


def _check_login_on_current_page(pub: Any) -> bool | None:
    """在当前标签页检测登录状态，不跳转页面（避免打断扫码界面）。"""
    try:
        result = pub._evaluate(
            """
(() => {
  const url = window.location.href || '';
  const hasA1 = document.cookie.indexOf('a1=') >= 0;
  const onLogin = /\\/login/i.test(url) || /signin/i.test(url);
  if (hasA1 && !onLogin) return true;
  if (onLogin) return false;
  if (hasA1) return true;
  return null;
})()
"""
        )
        if result is True:
            return True
        if result is False:
            return False
        return None
    except Exception:
        return None


def _format_wait_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total}秒"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}分{secs}秒" if secs else f"{minutes}分"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}小时{minutes}分" if minutes else f"{hours}小时"


def _wait_extra(elapsed_sec: float, **fields: Any) -> dict[str, Any]:
    extra = {
        "wait_seconds": round(elapsed_sec, 1),
        "wait_duration": _format_wait_duration(elapsed_sec),
    }
    extra.update(fields)
    return extra


_QR_PAGE_DETECT_JS = r"""
(() => {
  const normalize = (t) => (t || "").replace(/\s+/g, " ").trim();
  const bodyText = normalize((document.body && document.body.innerText) || "");
  const url = window.location.href || "";
  const title = document.title || "";

  const isVisible = (node) => {
    if (!(node instanceof HTMLElement)) return false;
    const style = window.getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }
    const rect = node.getBoundingClientRect();
    return rect.width >= 72 && rect.height >= 72;
  };

  let qr_element = null;
  let qr_size = 0;
  for (const canvas of document.querySelectorAll("canvas")) {
    if (!isVisible(canvas)) continue;
    const w = canvas.width || canvas.clientWidth;
    const h = canvas.height || canvas.clientHeight;
    if (w >= 80 && h >= 80) {
      qr_element = "canvas";
      qr_size = Math.min(w, h);
      break;
    }
  }
  if (!qr_element) {
    for (const img of document.querySelectorAll("img")) {
      if (!isVisible(img)) continue;
      const rect = img.getBoundingClientRect();
      if (rect.width < 96 || rect.height < 96) continue;
      const nearSquare = Math.abs(rect.width - rect.height) <= 48;
      const hint = ((img.className || "") + (img.alt || "") + (img.src || "")).toLowerCase();
      if (nearSquare || hint.includes("qr") || hint.includes("code")) {
        qr_element = "img";
        qr_size = Math.min(rect.width, rect.height);
        break;
      }
    }
  }

  const login_url = /\/login/i.test(url)
    || (/creator\.xiaohongshu\.com/i.test(url) && /login|signin/i.test(url));
  const qr_texts = [
    "扫码登录", "扫描二维码", "APP扫码", "App扫码",
    "小红书App", "小红书 App", "请使用小红书",
    "可用 小红书 或 微信 扫码", "微信 扫码",
  ];
  const has_qr_text = qr_texts.some(
    (k) => bodyText.includes(k.replace(/\s/g, "")) || bodyText.includes(k),
  );
  const phone_texts = ["手机号登录", "验证码登录", "密码登录", "短信登录"];
  const has_phone_text = phone_texts.some((k) => bodyText.includes(k));
  const blocking_texts = [
    "网络异常", "加载失败", "404", "页面不存在",
    "访问过于频繁", "安全验证", "滑动验证", "请完成验证",
  ];
  const has_blocking = blocking_texts.some((k) => bodyText.includes(k));
  const logged_in_texts = ["发布笔记", "上传图文", "创作者中心", "数据看板"];
  const seems_logged_in = logged_in_texts.some((k) => bodyText.includes(k))
    && !has_qr_text && !qr_element;

  const signals = [];
  if (login_url) signals.push("login_url");
  if (has_qr_text) signals.push("qr_text");
  if (qr_element) signals.push("qr_element:" + qr_element);
  if (has_phone_text) signals.push("phone_login_text");
  if (seems_logged_in) signals.push("logged_in_ui");
  if (has_blocking) signals.push("blocking_page");

  let page_type = "unknown";
  if (seems_logged_in) page_type = "logged_in";
  else if (has_blocking) page_type = "blocked";
  else if (qr_element && (has_qr_text || login_url)) page_type = "qr_login";
  else if (qr_element) page_type = "qr_login";
  else if (has_qr_text && !qr_element) page_type = "loading";
  else if (has_phone_text && !qr_element) page_type = "phone_login";
  else if (login_url && !qr_element) page_type = "loading";

  const is_qr_login_page = page_type === "qr_login";

  return {
    url, title, page_type, is_qr_login_page, qr_element, qr_size,
    has_qr_text, has_phone_text, login_url, seems_logged_in, has_blocking, signals,
  };
})()
"""

_SWITCH_TO_QR_LOGIN_JS = r"""
(() => {
  const isVisible = (el) => {
    if (!(el instanceof HTMLElement)) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  const clickEl = (el, method) => {
    if (!el || !isVisible(el)) return null;
    el.click();
    return { switched: true, method };
  };

  const tabLabels = ["扫码登录", "二维码登录", "App扫码登录", "扫码"];
  const tabNodes = Array.from(document.querySelectorAll("div, span, button, a, li, p, label"));
  for (const label of tabLabels) {
    const compact = label.replace(/\s/g, "");
    for (const node of tabNodes) {
      const text = (node.textContent || "").replace(/\s+/g, "").trim();
      if (text !== compact && !text.includes(compact)) continue;
      if (text.length > 20) continue;
      const hit = clickEl(node, "tab:" + label);
      if (hit) return hit;
    }
  }

  for (const img of document.querySelectorAll("img")) {
    const rect = img.getBoundingClientRect();
    if (rect.width < 36 || rect.height < 36 || rect.width > 96 || rect.height > 96) continue;
    if (rect.x < 620 || rect.y > 260) continue;
    const src = (img.src || "").toLowerCase();
    if (src.startsWith("data:image") || src.includes("qr") || src.includes("code")) {
      const hit = clickEl(img, "creator_qr_icon");
      if (hit) return hit;
    }
    const hit = clickEl(img, "creator_login_icon");
    if (hit) return hit;
  }

  for (const el of document.querySelectorAll("[class*='qr'], [class*='scan'], [class*='code'], svg")) {
    const rect = el.getBoundingClientRect();
    if (rect.width < 24 || rect.height < 24) continue;
    if (rect.x < 500) continue;
    const hit = clickEl(el, "qr_class_icon");
    if (hit) return hit;
  }

  return { switched: false, method: null };
})()
"""

_QR_CLIP_JS = r"""
(() => {
  const isVisible = (node) => {
    if (!(node instanceof HTMLElement)) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      return false;
    }
    const rect = node.getBoundingClientRect();
    return rect.width >= 72 && rect.height >= 72;
  };

  let qr_el = null;
  for (const canvas of document.querySelectorAll("canvas")) {
    if (!isVisible(canvas)) continue;
    const w = canvas.width || canvas.clientWidth;
    const h = canvas.height || canvas.clientHeight;
    if (w >= 80 && h >= 80) { qr_el = canvas; break; }
  }
  if (!qr_el) {
    for (const img of document.querySelectorAll("img")) {
      if (!isVisible(img)) continue;
      const rect = img.getBoundingClientRect();
      if (rect.width < 96 || rect.height < 96) continue;
      const nearSquare = Math.abs(rect.width - rect.height) <= 48;
      const hint = ((img.className || '') + (img.alt || '') + (img.src || '')).toLowerCase();
      if (nearSquare || hint.includes('qr') || hint.includes('code')) { qr_el = img; break; }
    }
  }
  if (!qr_el) return null;

  const rect = qr_el.getBoundingClientRect();
  const pad = 24;
  return {
    x: Math.max(0, Math.round(rect.x - pad)),
    y: Math.max(0, Math.round(rect.y - pad)),
    width: Math.round(rect.width + pad * 2),
    height: Math.round(rect.height + pad * 2),
    scale: window.devicePixelRatio || 2,
  };
})()
"""

def _detect_qr_login_page(pub: Any) -> dict[str, Any]:
    """通过 URL、文案与二维码 DOM 判断当前是否为扫码登录页。"""
    try:
        raw = pub._evaluate(_QR_PAGE_DETECT_JS)
    except Exception as e:
        return {
            "is_qr_login_page": False,
            "page_type": "error",
            "url": "",
            "issues": [f"页面检测失败: {e}"],
            "signals": [],
        }
    if not isinstance(raw, dict):
        return {
            "is_qr_login_page": False,
            "page_type": "unknown",
            "url": "",
            "issues": ["无法读取页面状态"],
            "signals": [],
        }
    raw.setdefault("issues", [])
    return raw


def _switch_to_qr_login_mode(pub: Any) -> dict[str, Any]:
    """非二维码区域时，尝试切换到扫码登录模式。"""
    try:
        raw = pub._evaluate(_SWITCH_TO_QR_LOGIN_JS)
    except Exception as e:
        return {"switched": False, "method": None, "error": str(e)}
    if isinstance(raw, dict):
        return raw
    return {"switched": bool(raw), "method": "legacy"}


def _wait_for_login_page_ready(pub: Any, timeout: float = 10.0) -> dict[str, Any]:
    """等待登录页渲染完成或出现二维码/登录表单。"""
    deadline = time.time() + max(2.0, timeout)
    last: dict[str, Any] = {}
    while time.time() < deadline:
        last = _detect_qr_login_page(pub)
        if last.get("is_qr_login_page"):
            return last
        pt = last.get("page_type", "unknown")
        if pt in ("logged_in", "blocked", "phone_login"):
            return last
        if last.get("qr_element") or last.get("has_qr_text") or last.get("has_phone_text"):
            return last
        pub._sleep(1.0, minimum_seconds=0.5)
    return last or _detect_qr_login_page(pub)


def _open_login_for_qr(pub: Any, *, prefer_creator: bool = False) -> dict[str, Any]:
    """打开登录页并尽量切到二维码登录模式。"""
    try:
        pub._clear_login_cache()
    except Exception:
        pass

    urls = (XHS_WWW_LOGIN_URL, XHS_CREATOR_LOGIN_URL)
    if prefer_creator:
        urls = (XHS_CREATOR_LOGIN_URL, XHS_WWW_LOGIN_URL)
    else:
        try:
            if prefer_creator:
                urls = (XHS_CREATOR_LOGIN_URL,)
            elif pub.check_home_login(wait_seconds=1.0) and not pub.check_login():
                urls = (XHS_CREATOR_LOGIN_URL,)
        except Exception:
            pass

    for url in urls:
        pub._navigate(url)
        pub._sleep(2, minimum_seconds=1.0)
        check = _wait_for_login_page_ready(pub, timeout=10.0)
        if check.get("is_qr_login_page"):
            return check
        if check.get("page_type") in ("logged_in", "blocked"):
            return check

        switched = _switch_to_qr_login_mode(pub)
        if switched.get("switched"):
            pub._sleep(2, minimum_seconds=1.0)
            check = _detect_qr_login_page(pub)
            if check.get("is_qr_login_page"):
                check["switch_method"] = switched.get("method")
                return check

    return _detect_qr_login_page(pub)


def _page_check_error_message(check: dict[str, Any]) -> str:
    issues = list(check.get("issues") or [])
    page_type = check.get("page_type", "unknown")
    if page_type == "logged_in":
        return "账号已登录，无需扫码"
    if page_type == "blocked":
        issues.append("页面异常或触发风控验证")
    if not issues:
        if page_type == "phone_login":
            issues.append("当前为手机号/短信登录页，未能切换到扫码登录")
        elif page_type == "loading":
            issues.append("登录页仍在加载或未展示二维码")
        else:
            issues.append("当前页面不是小红书二维码登录页")
    url = check.get("url") or ""
    detail = "；".join(issues)
    if url:
        return f"当前页面不是二维码登录页（{detail}）\n页面地址：{url}"
    return f"当前页面不是二维码登录页（{detail}）"


def _ensure_qr_login_page(
    pub: Any,
    *,
    reopen: bool = False,
    max_attempts: int = 5,
    prefer_creator: bool = False,
) -> dict[str, Any]:
    """打开/等待登录页，自动切换到二维码登录后确认，或达到重试上限。"""
    last: dict[str, Any] = {}

    for attempt in range(1, max_attempts + 1):
        if attempt == 1 or reopen:
            try:
                last = _open_login_for_qr(pub, prefer_creator=prefer_creator)
            except Exception as e:
                last = {
                    "is_qr_login_page": False,
                    "page_type": "error",
                    "url": "",
                    "issues": [str(e)],
                    "signals": [],
                }
                pub._sleep(2, minimum_seconds=1.0)
                continue
            if last.get("is_qr_login_page"):
                return last
            page_type = last.get("page_type", "unknown")
            if page_type in ("logged_in", "blocked"):
                return last
        else:
            pub._sleep(1.5, minimum_seconds=1.0)
            last = _detect_qr_login_page(pub)
            if last.get("is_qr_login_page"):
                return last
            page_type = last.get("page_type", "unknown")
            if page_type in ("logged_in", "blocked"):
                return last

        switched = _switch_to_qr_login_mode(pub)
        if switched.get("switched"):
            pub._sleep(2, minimum_seconds=1.0)
            check = _detect_qr_login_page(pub)
            last = check
            if check.get("is_qr_login_page"):
                check["switch_method"] = switched.get("method")
                return check

        reopen = True

    issues: list[str] = []
    if not last.get("qr_element"):
        issues.append("未检测到二维码区域")
    pt = last.get("page_type", "unknown")
    if pt == "phone_login":
        issues.append("当前为手机号/短信登录页，未能切换到扫码登录")
    elif pt == "loading":
        issues.append("登录页仍在加载或未展示二维码")
    elif pt == "unknown":
        issues.append("页面内容与二维码登录不符")
    last["issues"] = issues
    last["is_qr_login_page"] = False
    return last


def _qr_filename_key(account_key: str, ctx: dict | None = None) -> str:
    """生成仅 ASCII 的文件名片段，避免 /api/centers/account/qr 中文编码问题。"""
    aid = str((ctx or {}).get("account_id") or "").strip()
    if aid and re.fullmatch(r"[\w\-]+", aid):
        return aid
    safe = re.sub(r"[^\w\-]", "_", account_key).strip("_")
    if safe and re.fullmatch(r"[\w\-]+", safe):
        return safe[:48]
    import hashlib

    digest = hashlib.sha1(account_key.encode("utf-8")).hexdigest()[:10]
    return f"acc_{digest}"


def _capture_raw_screenshot(pub: Any, account_key: str, ctx: dict | None = None) -> dict[str, Any]:
    """截取二维码区域并写入缓存；若无法定位二维码则截取全屏。"""
    os.makedirs(QR_CACHE_DIR, exist_ok=True)
    pub._sleep(1.0, minimum_seconds=0.5)
    clip = None
    try:
        clip = pub._evaluate(_QR_CLIP_JS)
    except Exception:
        pass
    params = {"format": "png", "captureBeyondViewport": False}
    if clip and isinstance(clip, dict) and clip.get("width", 0) > 0:
        params["clip"] = {
            "x": clip["x"], "y": clip["y"],
            "width": clip["width"], "height": clip["height"],
            "scale": clip.get("scale", 2),
        }
    shot = pub._send("Page.captureScreenshot", params)
    b64 = (shot or {}).get("data") or ""
    if not b64:
        return {"success": False, "error": "无法截取登录页截图，请检查 Chrome 是否正常运行"}

    raw = base64.b64decode(b64)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_key = _qr_filename_key(account_key, ctx)
    filename = f"login_{safe_key}_{ts}.png"
    filepath = os.path.join(QR_CACHE_DIR, filename)
    with open(filepath, "wb") as f:
        f.write(raw)

    result = {
        "success": True,
        "qr_base64": b64,
        "qr_file": filename,
        "qr_path": filepath,
    }
    return result


def _screenshot_login_page(
    pub: Any,
    account_key: str = "default",
    ctx: dict | None = None,
    *,
    prefer_creator: bool = False,
) -> dict[str, Any]:
    """打开登录页、尝试切换扫码模式并截图；即使未识别到二维码也返回截图。"""
    page = _ensure_qr_login_page(pub, prefer_creator=prefer_creator)

    if page.get("page_type") == "logged_in" or page.get("seems_logged_in"):
        return {
            "success": False,
            "already_logged_in": True,
            "message": "账号已登录，无需扫码",
            "page_check": page,
        }

    shot = _capture_raw_screenshot(pub, account_key, ctx)
    if not shot.get("success"):
        return shot

    result = {
        **shot,
        "page_check": page,
        "url": page.get("url", ""),
    }

    if ctx:
        try:
            from centers.tasks.qr_history import record_shot

            cfg = ctx.get("config") or {}
            record_shot(
                platform=ctx.get("platform", ""),
                account_id=ctx.get("account_id", ""),
                task_id=ctx.get("task_id") or cfg.get("task_id", ""),
                account_key=account_key,
                filename=result.get("qr_file", ""),
                qr_detected=bool(page.get("is_qr_login_page")),
                url=result.get("url", ""),
            )
        except Exception:
            pass

    if page.get("is_qr_login_page"):
        result["success"] = True
        result["qr_detected"] = True
        result["message"] = "请使用小红书 App 扫描下方二维码登录"
        return result

    warning = _page_check_error_message(page)
    result["success"] = True
    result["qr_detected"] = False
    result["warning"] = warning
    result["message"] = "未能自动确认二维码区域，请查看截图并尝试扫码"
    return result


def _log_qr(ctx: dict, result: dict[str, Any], message: str) -> None:
    extra = {
        "qr_file": result.get("qr_file"),
        "runtime": (ctx.get("config") or {}).get("runtime", "server"),
    }
    if result.get("qr_detected") is False:
        extra["qr_detected"] = False
    _log_step(ctx, "warn", "qr", message, extra=extra)


def capture_login_qr(ctx: dict, account_key: str, alias: str = "") -> dict[str, Any]:
    """
    打开小红书登录页并截图，返回 qr_base64 / qr_file。
    需在已启动 Chrome CDP 的服务器或本地 Mac 上运行。
    """
    _ensure_paths()

    from skills.account_ops.browser_session import (
        close_task_browser,
        create_xhs_publisher,
        ensure_chrome_account,
        register_task_browser,
    )

    headless = bool((ctx.get("config") or {}).get("headless", False))
    runtime = (ctx.get("config") or {}).get("runtime", "server")
    port = None
    pub = None
    try:
        cfg = ctx.get("config") or {}
        port = ensure_chrome_account(
            account_key,
            alias=alias or account_key,
            headless=headless,
            need_gui=(runtime == "server"),
            platform=ctx.get("platform", ""),
            account_id=ctx.get("account_id", ""),
            task_id=ctx.get("task_id") or cfg.get("task_id", ""),
        )
        register_task_browser(ctx, account_key, port, source="qr_scan")

        from skills.account_ops.browser_verify import (
            ensure_publisher_port,
            format_browser_hint,
            resolve_task_browser,
            scan_tabs_for_login,
        )

        probe = resolve_task_browser(ctx, account_key)
        _log_browser_probe(
            ctx,
            probe,
            f"已打开登录页专用 Chrome，请在此窗口扫码（勿用其他浏览器）",
        )

        pub = create_xhs_publisher(account_key, port=probe["port"])
        ensure_publisher_port(pub, probe["port"])
        pub.connect(reuse_existing_tab=True)

        prefer_creator = _login_prefer_creator(ctx)
        scan = scan_tabs_for_login(probe["port"])
        if scan.get("logged_in"):
            pub._clear_login_cache()
            if prefer_creator and pub.check_login():
                pub.disconnect()
                pub = None
                return {
                    "success": True,
                    "already_logged_in": True,
                    "message": f"创作者中心已登录（{format_browser_hint(probe)}）",
                    "browser_probe": probe,
                }
            if not prefer_creator and pub.check_home_login(wait_seconds=1.0):
                pub.disconnect()
                pub = None
                return {
                    "success": True,
                    "already_logged_in": True,
                    "message": f"小红书主页已登录（{format_browser_hint(probe)}）",
                    "browser_probe": probe,
                }

        if prefer_creator and pub.check_login():
            pub.disconnect()
            pub = None
            return {
                "success": True,
                "already_logged_in": True,
                "message": "创作者中心已登录，无需扫码",
            }
        if not prefer_creator and pub.check_home_login(wait_seconds=1.0):
            pub.disconnect()
            pub = None
            return {
                "success": True,
                "already_logged_in": True,
                "message": "小红书主页已登录，无需扫码",
            }

        result = _screenshot_login_page(
            pub, account_key, ctx, prefer_creator=prefer_creator
        )
        result["browser_probe"] = probe
        result["browser_hint"] = format_browser_hint(probe)
        pub.disconnect()
        pub = None
        if result.get("already_logged_in"):
            return {
                "success": True,
                "already_logged_in": True,
                "message": result.get("message", "账号已登录，无需扫码"),
            }
        return result
    finally:
        if pub:
            try:
                pub.disconnect()
            except Exception:
                pass
        # 扫码后保持 Chrome 打开，便于在同一进程完成登录（勿立即关闭浏览器）


def capture_and_log_login_qr(ctx: dict, account_key: str, alias: str = "") -> dict[str, Any]:
    """捕获登录二维码并写入任务日志（不等待）。"""
    from skills.account_ops.browser_session import reload_skill_modules

    reload_skill_modules()
    _log_step(ctx, "info", "login", "账号未登录，正在打开登录页并截取二维码…")
    try:
        result = capture_login_qr(ctx, account_key, alias)
    except Exception as e:
        msg = f"截取登录二维码失败: {e}"
        _log_step(ctx, "error", "login", msg)
        return {"success": False, "error": msg}

    if result.get("already_logged_in"):
        _log_step(ctx, "info", "login", result.get("message", "已登录"))
        if (ctx.get("task_type") or "") == "publish":
            _log_step(
                ctx,
                "info",
                "login",
                "登录就绪。若任务未自动继续，请点击「立即执行」或关闭再开启任务开关",
            )
        return result

    if not result.get("success"):
        err = result.get("error", "截取失败")
        _log_step(ctx, "error", "login", err)
        page_check = result.get("page_check")
        if page_check:
            _log_step(
                ctx,
                "warn",
                "login",
                f"页面检测未通过：{page_check.get('page_type', 'unknown')}",
                extra={"page_check": page_check, "url": result.get("url", "")},
            )
        return result

    log_msg = "请扫描下方二维码完成小红书登录（有效期约 2 分钟）"
    if result.get("qr_detected") is False:
        log_msg = "未能自动识别二维码区域，仍已截取登录页截图，请查看并尝试扫码"
        if result.get("warning"):
            _log_step(ctx, "warn", "login", result["warning"])

    _log_qr(ctx, result, log_msg)
    result["success"] = True
    return result


def _session_login_ok(pub: Any, *, prefer_creator: bool) -> bool:
    """按任务类型确认登录：发表走创作者中心，评论/私信等走主页。"""
    if prefer_creator:
        return bool(pub.check_login())
    return bool(pub.check_home_login(wait_seconds=2.0))


def _try_confirm_server_login(
    ctx: dict,
    pub: Any,
    account_key: str,
    alias: str,
    *,
    prefer_creator: bool,
    wait_started_at: float,
) -> bool | None:
    """
    检测一次是否已扫码登录。
    返回 True=已登录，False=未登录，None=Chrome 未响应（跳过本轮）。
    """
    from skills.account_ops.browser_verify import (
        ensure_publisher_port,
        format_browser_hint,
        reconnect_publisher_to_tab,
        resolve_task_browser,
        scan_tabs_for_login,
    )

    probe = resolve_task_browser(ctx, account_key)
    if not probe.get("alive"):
        poll_int = max(10, int(LOGIN_POLL_SEC))
        _log_step(
            ctx,
            "warn",
            "browser",
            f"任务 Chrome 未响应（端口 {probe.get('port')}），将在 {poll_int} 秒后重试",
            extra={"browser_probe": probe},
        )
        return None

    ensure_publisher_port(pub, probe["port"])
    scan = scan_tabs_for_login(probe["port"])
    if not scan.get("logged_in"):
        checked = len(scan.get("checked_tabs") or [])
        _log_step(
            ctx,
            "info",
            "login",
            f"已检测 Chrome 端口 {probe.get('port')}（PID {probe.get('pid') or '未知'}）共 {checked} 个标签，尚未登录",
            extra={"browser_probe": probe, "login_scan": scan},
        )
        return False

    tab_id = scan.get("tab_id")
    if tab_id:
        reconnect_publisher_to_tab(pub, probe["port"], tab_id)
    pub._clear_login_cache()
    if not _session_login_ok(pub, prefer_creator=prefer_creator):
        if prefer_creator:
            msg = "主页已登录，等待创作者中心同步…"
        else:
            msg = "检测到登录痕迹，等待主页会话生效…"
        _log_step(
            ctx,
            "info",
            "login",
            msg,
            extra={"browser_probe": probe, "login_scan": scan},
        )
        return False

    elapsed = time.time() - wait_started_at
    duration_text = _format_wait_duration(elapsed)
    _log_step(
        ctx,
        "info",
        "login",
        f"账号「{alias}」登录成功（{format_browser_hint(probe)}，等待 {duration_text}），继续执行任务",
        extra=_wait_extra(
            elapsed,
            login_result="success",
            browser_port=probe.get("port"),
            browser_pid=probe.get("pid"),
            login_tab_id=scan.get("tab_id"),
            login_url=scan.get("url"),
        ),
    )
    return True


def wait_for_server_login(
    ctx: dict,
    pub: Any,
    account_key: str,
    alias: str = "",
    *,
    stop_event: threading.Event | None = None,
    timeout_sec: float | None = None,
    poll_sec: float | None = None,
    qr_refresh_sec: float | None = None,
) -> bool:
    """
    云服务器任务：展示登录二维码并阻塞等待，直到扫码登录成功、超时或任务被停止。
    pub 需已 connect；成功时保持连接并返回 True。
    """
    _ensure_paths()
    cfg = ctx.get("config") or {}
    timeout = timeout_sec if timeout_sec is not None else float(cfg.get("login_wait_timeout", DEFAULT_LOGIN_WAIT_SEC))
    poll = poll_sec if poll_sec is not None else LOGIN_POLL_SEC
    qr_refresh = qr_refresh_sec if qr_refresh_sec is not None else LOGIN_QR_REFRESH_SEC

    alias = alias or account_key
    poll_int = max(10, int(poll))
    _log_step(
        ctx,
        "info",
        "login",
        f"账号「{alias}」未登录，正在打开登录页并等待扫码（最长 {int(timeout)} 秒，每 {poll_int} 秒检测一次登录状态）…",
    )

    prefer_creator = _login_prefer_creator(ctx)
    shot = _screenshot_login_page(pub, account_key, ctx, prefer_creator=prefer_creator)
    if shot.get("already_logged_in"):
        _log_step(ctx, "info", "login", shot.get("message", "账号已登录，无需扫码"))
        return True
    if not shot.get("success"):
        _log_step(ctx, "error", "login", shot.get("error", "截取二维码失败"))
        return False

    qr_log_msg = f"请扫描下方二维码；每 {poll_int} 秒检测一次登录状态，扫码完成后任务将自动继续"
    if shot.get("qr_detected") is False:
        qr_log_msg = "未能自动识别二维码，已截取登录页截图，请查看并扫码"
        if shot.get("warning"):
            _log_step(ctx, "warn", "login", shot["warning"])
    _log_qr(ctx, shot, qr_log_msg)

    from skills.account_ops.browser_verify import (
        ensure_publisher_port,
        format_browser_hint,
        reconnect_publisher_to_tab,
        resolve_task_browser,
        scan_tabs_for_login,
    )

    probe = resolve_task_browser(ctx, account_key)
    ensure_publisher_port(pub, probe["port"])
    _log_browser_probe(
        ctx,
        probe,
        "登录监测已绑定到本任务 Chrome，请在此浏览器窗口扫码",
    )

    wait_started_at = time.time()
    deadline = wait_started_at + max(30.0, timeout)
    last_qr_at = wait_started_at
    last_heartbeat = wait_started_at

    # 扫码后可能已登录，先立即检测一轮（避免先 sleep 30s 才认登录）
    try:
        if _try_confirm_server_login(
            ctx, pub, account_key, alias, prefer_creator=prefer_creator, wait_started_at=wait_started_at
        ):
            return True
    except Exception as e:
        _log_step(ctx, "warn", "login", f"首次检测登录状态异常: {e}")

    while time.time() < deadline:
        if _stopped(stop_event):
            elapsed = time.time() - wait_started_at
            _log_step(
                ctx,
                "warn",
                "stop",
                f"等待登录期间任务被停止（已等待 {_format_wait_duration(elapsed)}）",
                extra=_wait_extra(elapsed),
            )
            return False

        time.sleep(max(10.0, poll))
        if _stopped(stop_event):
            return False

        try:
            confirmed = _try_confirm_server_login(
                ctx,
                pub,
                account_key,
                alias,
                prefer_creator=prefer_creator,
                wait_started_at=wait_started_at,
            )
            if confirmed:
                return True
        except Exception as e:
            _log_step(ctx, "warn", "login", f"检测登录状态异常，将在 {poll_int} 秒后重试: {e}")

        now = time.time()
        elapsed = now - wait_started_at
        if now - last_qr_at >= qr_refresh:
            try:
                refreshed = _screenshot_login_page(
                    pub, account_key, ctx, prefer_creator=prefer_creator
                )
                if refreshed.get("success"):
                    _log_qr(
                        ctx,
                        refreshed,
                        f"二维码已刷新，请重新扫码（已等待 {_format_wait_duration(elapsed)}）",
                    )
                    last_qr_at = now
                else:
                    _log_step(ctx, "warn", "login", "刷新二维码失败，将继续等待")
            except Exception as e:
                _log_step(ctx, "warn", "login", f"刷新二维码异常: {e}")

        if now - last_heartbeat >= max(30.0, poll):
            remain = max(0, int(deadline - now))
            _log_step(
                ctx,
                "info",
                "login",
                f"仍在等待扫码登录… 已等待 {_format_wait_duration(elapsed)}，剩余约 {remain} 秒",
                extra=_wait_extra(elapsed, remain_seconds=remain),
            )
            last_heartbeat = now

    elapsed = time.time() - wait_started_at
    _log_step(
        ctx,
        "error",
        "login",
        f"等待登录超时（已等待 {_format_wait_duration(elapsed)}，上限 {int(timeout)} 秒），请重新开启任务或点击「扫码」获取新二维码",
        extra=_wait_extra(elapsed, login_result="timeout", timeout_seconds=int(timeout)),
    )
    return False
