"""
前置 Skill：打开浏览器 → 登录平台账号。

所有账号中心任务在执行业务 Skill 之前必须先经过本模块。
文档：skills/library/shared/browser-login/SKILL.md
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

_account_locks: dict[str, threading.Lock] = {}
_account_locks_guard = threading.Lock()


def _account_lock(account_key: str) -> threading.Lock:
    with _account_locks_guard:
        if account_key not in _account_locks:
            _account_locks[account_key] = threading.Lock()
        return _account_locks[account_key]

from skills.account_ops.browser_session import (
    BrowserSession,
    close_task_browser,
    create_xhs_publisher,
    ensure_chrome_account,
    register_task_browser,
    reload_skill_modules,
    resolve_account_key,
    _ensure_paths,
    _stopped,
)

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SKILL_SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")

LoginHandler = Callable[[dict, dict], BrowserSession]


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


def resolve_login_domain(ctx: dict) -> str:
    """返回登录域：home | creator | platform_default。"""
    platform = ctx.get("platform", "")
    task_type = ctx.get("task_type") or ""
    if platform == "xiaohongshu":
        if task_type == "publish":
            return "creator"
        cfg = ctx.get("config") or {}
        if cfg.get("prefer_creator_login"):
            return "creator"
        return "home"
    if platform == "douyin":
        return "home"
    return "platform_default"


def login_xiaohongshu(ctx: dict, business: dict) -> BrowserSession:
    _ensure_paths()
    reload_skill_modules()
    account_key = resolve_account_key(ctx)
    alias = ctx.get("account_nickname") or account_key
    headless = bool((ctx.get("config") or {}).get("headless", False))
    runtime = (ctx.get("config") or {}).get("runtime", "server")

    if _stopped(ctx.get("stop_event")):
        raise RuntimeError("任务已停止")

    cfg = ctx.get("config") or {}
    task_id = ctx.get("task_id") or cfg.get("task_id", "")
    cdp_port = ensure_chrome_account(
        account_key,
        alias=alias,
        headless=headless,
        need_gui=(runtime == "server"),
        platform=ctx.get("platform", ""),
        account_id=ctx.get("account_id", ""),
        task_id=task_id,
    )
    register_task_browser(ctx, account_key, cdp_port, source="task")

    pub = create_xhs_publisher(account_key, port=cdp_port)
    from skills.account_ops.browser_verify import (
        ensure_publisher_port,
        reconnect_publisher_to_tab,
        scan_tabs_for_login,
    )

    ensure_publisher_port(pub, cdp_port)
    pub.connect(reuse_existing_tab=True)

    scan = scan_tabs_for_login(cdp_port)
    already_logged_in = bool(scan.get("logged_in"))
    if already_logged_in and scan.get("tab_id"):
        reconnect_publisher_to_tab(pub, cdp_port, scan["tab_id"])

    require_creator = resolve_login_domain(ctx) == "creator"
    if require_creator:
        already_logged_in = bool(pub.check_login())
    elif not already_logged_in and pub.check_home_login(wait_seconds=1.0):
        already_logged_in = True

    if not already_logged_in:
        if runtime == "server":
            from skills.account_ops.login_qr import wait_for_server_login

            if _stopped(ctx.get("stop_event")):
                pub.disconnect()
                raise RuntimeError("任务已停止")
            ok = wait_for_server_login(
                ctx,
                pub,
                account_key,
                alias,
                stop_event=ctx.get("stop_event"),
            )
            if not ok:
                pub.disconnect()
                if _stopped(ctx.get("stop_event")):
                    raise RuntimeError("任务已停止")
                raise RuntimeError(
                    f"账号「{alias}」在云服务器登录超时。"
                    f"请在任务日志中扫码后重新开启任务。"
                )
        else:
            pub.disconnect()
            domain = "创作者中心" if require_creator else "主页"
            raise RuntimeError(
                f"账号「{alias}」未登录小红书（{domain}）。"
                f"请在本地 Mac 执行: cd {SKILL_SCRIPTS} && "
                f"python3 cdp_publish.py --account {account_key} login"
            )

    domain = resolve_login_domain(ctx)
    _log_step(
        ctx,
        "info",
        "login",
        f"小红书已登录（{'创作者中心' if domain == 'creator' else '主页'}）",
        extra={"login_domain": domain, "cdp_port": cdp_port},
    )
    return BrowserSession(
        platform="xiaohongshu",
        account_key=account_key,
        account_nickname=alias,
        publisher=pub,
        business=business,
        stop_event=ctx.get("stop_event"),
        meta={"cdp_port": cdp_port, "logged_in": True, "login_domain": domain},
    )


def _send_ws_frame(sock, text):
    data = text.encode("utf-8")
    length = len(data)
    frame = bytearray()
    frame.append(0x81)
    if length < 126:
        frame.append(0x80 | length)
    elif length < 65536:
        frame.append(0x80 | 126)
        frame.extend(length.to_bytes(2, "big"))
    else:
        frame.append(0x80 | 127)
        frame.extend(length.to_bytes(8, "big"))
    import random as _random
    mask = bytes([_random.randint(0, 255) for _ in range(4)])
    frame.extend(mask)
    frame.extend(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
    sock.sendall(bytes(frame))


def _recv_ws_frame(sock):
    header = sock.recv(2)
    if len(header) < 2:
        return ""
    masked = (header[1] & 0x80) != 0
    length = header[1] & 0x7F
    if length == 126:
        length = int.from_bytes(sock.recv(2), "big")
    elif length == 127:
        length = int.from_bytes(sock.recv(8), "big")
    mask_key = sock.recv(4) if masked else b""
    data = bytearray()
    while len(data) < length:
        chunk = sock.recv(min(length - len(data), 4096))
        if not chunk:
            break
        data.extend(chunk)
    if masked:
        data = bytearray(b ^ mask_key[i % 4] for i, b in enumerate(data))
    return data.decode("utf-8", errors="replace")


def _cdp_evaluate(port: int, expression: str) -> Any:
    import urllib.request
    import socket as _socket
    import base64 as _base64
    import os as _os
    from urllib.parse import urlparse as _urlparse

    targets = json.loads(
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read().decode()
    )
    page = next((t for t in targets if t.get("type") == "page"), None)
    if not page:
        return None
    ws_url = page.get("webSocketDebuggerUrl")
    if not ws_url:
        return None

    parsed = _urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    ws_port = parsed.port or port
    path = parsed.path
    if parsed.query:
        path += "?" + parsed.query

    key_bytes = _os.urandom(16)
    ws_key = _base64.b64encode(key_bytes).decode()
    CR = chr(13) + chr(10)
    handshake = (
        "GET " + path + " HTTP/1.1" + CR +
        "Host: " + host + ":" + str(ws_port) + CR +
        "Upgrade: websocket" + CR +
        "Connection: Upgrade" + CR +
        "Sec-WebSocket-Key: " + ws_key + CR +
        "Sec-WebSocket-Version: 13" + CR +
        CR
    ).encode()

    sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    sock.settimeout(10)
    try:
        sock.connect((host, ws_port))
        sock.sendall(handshake)
        resp = b""
        crlf = CR.encode()
        while crlf + crlf not in resp:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake failed")
            resp += chunk
        if b"101" not in resp[:20]:
            raise RuntimeError("WebSocket handshake failed")

        # Runtime.enable + read until matching id
        msg_id = 1
        _send_ws_frame(sock, json.dumps({"id": msg_id, "method": "Runtime.enable"}))
        while True:
            raw = _recv_ws_frame(sock)
            try:
                d = json.loads(raw)
                if d.get("id") == msg_id:
                    break
            except Exception:
                break

        # Runtime.evaluate + read until matching id
        msg_id += 1
        _send_ws_frame(
            sock,
            json.dumps({
                "id": msg_id,
                "method": "Runtime.evaluate",
                "params": {"expression": expression, "returnByValue": True},
            }),
        )
        while True:
            raw = _recv_ws_frame(sock)
            try:
                data = json.loads(raw)
                if data.get("id") == msg_id:
                    break
            except Exception:
                break
        return data.get("result", {}).get("result", {}).get("value")
    finally:
        try:
            sock.close()
        except Exception:
            pass
def _cdp_navigate(port: int, url: str) -> dict | None:
    import urllib.request, socket as _s, base64 as _b64, os as _os
    from urllib.parse import urlparse as _up
    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read().decode())
    page = next((t for t in targets if t.get("type") == "page"), None)
    if not page: return None
    ws_url = page.get("webSocketDebuggerUrl")
    if not ws_url: return None
    p = _up(ws_url)
    host, ws_port, path = p.hostname or "127.0.0.1", p.port or port, p.path
    if p.query: path += "?" + p.query
    kb = _os.urandom(16)
    wk = _b64.b64encode(kb).decode()
    CR = chr(13) + chr(10)
    hs = ("GET " + path + " HTTP/1.1" + CR + "Host: " + host + ":" + str(ws_port) + CR +
          "Upgrade: websocket" + CR + "Connection: Upgrade" + CR +
          "Sec-WebSocket-Key: " + wk + CR + "Sec-WebSocket-Version: 13" + CR + CR).encode()
    s = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
    s.settimeout(10)
    try:
        s.connect((host, ws_port)); s.sendall(hs)
        resp = b""
        crlf = CR.encode()
        while crlf + crlf not in resp:
            c = s.recv(4096)
            if not c: raise RuntimeError("WS handshake failed")
            resp += c
        if b"101" not in resp[:20]: raise RuntimeError("WS bad response")
        _send_ws_frame(s, json.dumps({"id": 1, "method": "Page.enable"}))
        _recv_ws_frame(s)
        _send_ws_frame(s, json.dumps({"id": 2, "method": "Page.navigate", "params": {"url": url}}))
        return json.loads(_recv_ws_frame(s))
    finally:
        try: s.close()
        except Exception: pass


def _cdp_screenshot(port: int) -> str | None:
    import urllib.request, socket as _s, base64 as _b64, os as _os
    from urllib.parse import urlparse as _up
    targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read().decode())
    page = next((t for t in targets if t.get("type") == "page"), None)
    if not page: return None
    ws_url = page.get("webSocketDebuggerUrl")
    if not ws_url: return None
    p = _up(ws_url)
    host, ws_port, path = p.hostname or "127.0.0.1", p.port or port, p.path
    if p.query: path += "?" + p.query
    kb = _os.urandom(16)
    wk = _b64.b64encode(kb).decode()
    CR = chr(13) + chr(10)
    hs = ("GET " + path + " HTTP/1.1" + CR + "Host: " + host + ":" + str(ws_port) + CR +
          "Upgrade: websocket" + CR + "Connection: Upgrade" + CR +
          "Sec-WebSocket-Key: " + wk + CR + "Sec-WebSocket-Version: 13" + CR + CR).encode()
    s = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
    s.settimeout(10)
    try:
        s.connect((host, ws_port)); s.sendall(hs)
        resp = b""
        crlf = CR.encode()
        while crlf + crlf not in resp:
            c = s.recv(4096)
            if not c: raise RuntimeError("WS handshake failed")
            resp += c
        if b"101" not in resp[:20]: raise RuntimeError("WS bad response")
        _send_ws_frame(s, json.dumps({"id": 1, "method": "Page.captureScreenshot",
                                       "params": {"format": "png", "captureBeyondViewport": True}}))
        return json.loads(_recv_ws_frame(s)).get("result", {}).get("data")
    finally:
        try: s.close()
        except Exception: pass


def _douyin_logged_in(port: int) -> bool:
    """Detect douyin login via URL, cookies, page title, and visible elements.
    No innerHTML scanning (causes false positives)."""
    try:
        url = _cdp_evaluate(port, "window.location.href")
        if not url or not isinstance(url, str):
            return False
        if "passport" in url or "login" in url:
            return False
        cookies_str = _cdp_evaluate(port, "document.cookie")
        if cookies_str and isinstance(cookies_str, str):
            for kw in ("passport_csrf_token", "sessionid", "sid_tt",
                        "sso_uid_tt", "sid_guard", "uid_tt", "odin_tt"):
                if kw in cookies_str:
                    return True
        title = _cdp_evaluate(port, "document.title")
        if title and isinstance(title, str):
            if "创作者中心" in title or "创作者" in title:
                return True
            has_menu = _cdp_evaluate(port,
                "(function(){"
                "var el=document.querySelector('[class*=avatar], [class*=user], [class*=menu], [class*=profile]');"
                "return !!(el && el.offsetParent!==null);"
                "})()")
            if has_menu:
                return True
        return False
    except Exception:
        return False

def _douyin_get_logged_in_user(port):
    """Return {"nickname","sec_uid","uid"} of logged-in Douyin user, or None."""
    import json as _json
    try:
        raw = _cdp_evaluate(port,
            "(function(){var s=window.__INITIAL_STATE__;"
            "if(!s||!s.userInfo||!s.userInfo.user)return null;"
            "var u=s.userInfo.user;"
            "return JSON.stringify({nickname:u.nickname||null,sec_uid:u.sec_uid||null,uid:u.uid||null});})()")
        if raw and isinstance(raw, str):
            d = _json.loads(raw)
            if d and d.get("nickname"):
                return d
    except Exception:
        pass
    try:
        url = _cdp_evaluate(port, "window.location.href") or ""
        if "creator.douyin.com" in url:
            nick = _cdp_evaluate(port,
                "(function(){var el=document.querySelector("
                "'[class*=user-name],[class*=nickname],[class*=userName],"
                "[class*=sidebar] img[alt]');"
                "if(!el)return null;"
                "return el.alt||el.textContent.trim()||null;})()")
            if nick and len(nick) > 1:
                return {"nickname": nick, "sec_uid": None, "uid": None}
    except Exception:
        pass
    return None

def login_douyin(ctx: dict, business: dict) -> BrowserSession:
    import base64 as _b64, os as _os

    account_key = resolve_account_key(ctx)
    alias = ctx.get("account_nickname") or account_key
    runtime = (ctx.get("config") or {}).get("runtime", "server")
    cfg = ctx.get("config") or {}
    task_id = ctx.get("task_id") or cfg.get("task_id", "")

    cdp_port = ensure_chrome_account(
        account_key, alias=alias, headless=False,
        need_gui=(runtime == "server"),
        platform="douyin", account_id=ctx.get("account_id", ""), task_id=task_id,
    )
    try:
        _cdp_evaluate(port=cdp_port, expression="location.href='https://www.douyin.com/'")
        time.sleep(2.0)
    except Exception as exc:
        _log_step(ctx, "warn", "login", f"打开抖音首页失败: {exc}")

    if _douyin_logged_in(cdp_port):
        _log_step(ctx, "info", "login", "抖音已登录", extra={"cdp_port": cdp_port})
        try:
            register_task_browser(ctx, account_key, cdp_port, source="task")
        except Exception as _e:
            _log_step(ctx, "warn", "login", f"register_task_browser 异常(已跳过): {_e}")
        return BrowserSession(
            platform="douyin", account_key=account_key, account_nickname=alias,
            publisher=None, business=business, stop_event=ctx.get("stop_event"),
            meta={"cdp_port": cdp_port, "logged_in": True},
        )

    # Not logged in on server: screenshot QR, wait for scan
    if runtime == "server":
        _log_step(ctx, "info", "login", "抖音未登录，正在打开登录页截取二维码...")

        # Navigate to creator.douyin.com for QR login
        try:
            _cdp_navigate(cdp_port, "https://creator.douyin.com/")
            time.sleep(4.0)
        except Exception as e:
            _log_step(ctx, "warn", "login", f"打开 creator.douyin.com 失败: {e}")

        if _douyin_logged_in(cdp_port):
            _log_step(ctx, "info", "login", "抖音已登录", extra={"cdp_port": cdp_port})
            try:
                register_task_browser(ctx, account_key, cdp_port, source="task")
            except Exception as _e:
                _log_step(ctx, "warn", "login", f"register_task_browser 异常(已跳过): {_e}")
            return BrowserSession(
                platform="douyin", account_key=account_key, account_nickname=alias,
                publisher=None, business=business, stop_event=ctx.get("stop_event"),
                meta={"cdp_port": cdp_port, "logged_in": True},
            )

        time.sleep(2.0)

        _qr_deadline = time.time() + 15.0
        _qr_found = False
        while time.time() < _qr_deadline:
            try:
                _has_qr = _cdp_evaluate(cdp_port,
                    "(function(){var imgs=document.querySelectorAll('img');"
                    "for(var i=0;i<imgs.length;i++){"
                    "if(imgs[i].src&&(imgs[i].src.includes('qr')||imgs[i].src.includes('login'))){"
                    "if(imgs[i].getBoundingClientRect().width>=100&&imgs[i].getBoundingClientRect().height>=100)return true;}}"
                    "var cans=document.querySelectorAll('canvas');"
                    "for(var j=0;j<cans.length;j++){"
                    "if(cans[j].width>100&&cans[j].height>100)return true;}"
                    "return false;})()")
                if _has_qr:
                    _qr_found = True
                    time.sleep(0.5)
                    break
            except Exception:
                pass
            time.sleep(1.5)
        if not _qr_found:
            _log_step(ctx, "warn", "login", "等待超时未检测到二维码图片，继续截图")

        # Screenshot QR code
        try:
            b64 = _cdp_screenshot(cdp_port)
        except Exception as e:
            _log_step(ctx, "error", "login", f"截图失败: {e}")
            raise RuntimeError(f"账号「{alias}」未登录抖音，且截图失败: {e}")

        if not b64:
            raise RuntimeError(f"账号「{alias}」未登录抖音，截图返回空")

        # Save to qr_cache
        qr_dir = _os.path.join(_os.path.expanduser("~/.openclaw/workspace"),
                               "centers", "tasks", "qr_cache")
        _os.makedirs(qr_dir, exist_ok=True)
        from datetime import datetime
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = "login_douyin_" + (account_key or "unknown") + "_" + ts + ".png"
        qr_path = _os.path.join(qr_dir, filename)
        with open(qr_path, "wb") as f:
            f.write(_b64.b64decode(b64))

        _log_step(ctx, "warn", "qr",
                  "请使用抖音 App 扫描下方二维码登录 creator.douyin.com",
                  extra={"qr_file": filename, "qr_base64": b64})

        # Wait for scan
        wait_start = time.time()
        deadline = wait_start + 300.0
        last_qr = wait_start
        while time.time() < deadline:
            if ctx.get("stop_event") and ctx["stop_event"].is_set():
                _log_step(ctx, "warn", "login", "等待扫码期间任务被停止")
                raise RuntimeError("任务已停止")

            # If user landed on www.douyin.com (not creator), redirect to creator
            try:
                _now_url = _cdp_evaluate(cdp_port, "window.location.href") or ""
                if "www.douyin.com" in _now_url and "creator.douyin.com" not in _now_url and _now_url.strip():
                    _log_step(ctx, "info", "login", "检测到已登录抖音首页，正在跳转到创作者中心...")
                    _cdp_navigate(cdp_port, "https://creator.douyin.com/")
                    time.sleep(4.0)
            except Exception:
                pass

            if _douyin_logged_in(cdp_port):
                elapsed = time.time() - wait_start
                _log_step(ctx, "info", "login",
                          f"账号「{alias}」扫码登录成功（等待 {elapsed:.0f} 秒），继续执行任务")
                try:
                    register_task_browser(ctx, account_key, cdp_port, source="task")
                except Exception as _e:
                    _log_step(ctx, "warn", "login", f"register_task_browser 异常(已跳过): {_e}")
                return BrowserSession(
                    platform="douyin", account_key=account_key, account_nickname=alias,
                    publisher=None, business=business, stop_event=ctx.get("stop_event"),
                    meta={"cdp_port": cdp_port, "logged_in": True},
                )

            # Refresh QR every 90s
            now = time.time()
            if now - last_qr >= 90:
                try:
                    _cdp_navigate(cdp_port, "https://creator.douyin.com/")
                    time.sleep(4.0)
                    if _douyin_logged_in(cdp_port):
                        continue
                    time.sleep(2.0)
                    b64 = _cdp_screenshot(cdp_port)
                    if b64:
                        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                        filename = "login_douyin_" + (account_key or "unknown") + "_" + ts + ".png"
                        qr_path = _os.path.join(qr_dir, filename)
                        with open(qr_path, "wb") as f:
                            f.write(_b64.b64decode(b64))
                        _log_step(ctx, "warn", "qr",
                                  "二维码已刷新，请重新扫码",
                                  extra={"qr_file": filename, "qr_base64": b64})
                        last_qr = now
                except Exception:
                    pass

            for _chunk in range(6):
                time.sleep(5.0)
                if not verify_popup_shown:
                    try:
                        _hvc = _cdp_evaluate(cdp_port,
                            "!!document.querySelector('.second_verify_panel_new-AFOWwI,[class*=second_verify]')")
                        if _hvc:
                            try:
                                _snc = _cdp_screenshot(cdp_port)
                                if _snc:
                                    _pfc = "login_douyin_verify_" + (account_key or "unknown") + "_" + _dt.now().strftime("%Y%m%d_%H%M%S") + ".png"
                                    _ppc = _os.path.join(qr_dir, _pfc)
                                    with open(_ppc, "wb") as _f2:
                                        _f2.write(_b64.b64decode(_snc))
                                    _log_step(ctx, "warn", "qr",
                                              "检测到手机刷脸验证弹窗，请扫描新码完成验证",
                                              extra={"qr_file": _pfc, "qr_base64": _snc})
                                    verify_popup_shown = True
                                    break
                            except Exception:
                                pass
                    except Exception:
                        pass

        raise RuntimeError(f"账号「{alias}」抖音扫码登录超时（5分钟），请重新开启任务。")

    # Local Mac
    raise RuntimeError(
        f"账号「{alias}」未登录抖音。"
        f"请先在本地 Chrome Profile「{account_key}」中登录 https://www.douyin.com"
    )


def login_content_platform(ctx: dict, business: dict) -> BrowserSession:
    """朋友圈 / 公众号：内容生成类任务通常无需浏览器登录，仅预留 Chrome。"""
    platform = ctx.get("platform", "unknown")
    account_key = resolve_account_key(ctx)
    alias = ctx.get("account_nickname") or account_key
    task_type = ctx.get("task_type") or ""

    if task_type == "publish":
        _log_step(
            ctx,
            "info",
            "login",
            f"{platform} 发表任务走内容生成脚本，无需浏览器登录",
            extra={"skip_browser_login": True},
        )
        return BrowserSession(
            platform=platform,
            account_key=account_key,
            account_nickname=alias,
            publisher=None,
            business=business,
            stop_event=ctx.get("stop_event"),
            meta={"logged_in": True, "skip_browser_login": True},
        )

    return login_generic(ctx, business)


def login_generic(ctx: dict, business: dict) -> BrowserSession:
    account_key = resolve_account_key(ctx)
    alias = ctx.get("account_nickname") or account_key
    try:
        cdp_port = ensure_chrome_account(
            account_key,
            alias=alias,
            headless=False,
            platform=ctx.get("platform", ""),
            account_id=ctx.get("account_id", ""),
            task_id=ctx.get("task_id") or (ctx.get("config") or {}).get("task_id", ""),
        )
        register_task_browser(ctx, account_key, cdp_port, source="task")
    except Exception as exc:
        print(f"[browser_login] Chrome 启动跳过: {exc}")
        from skills.account_ops.browser_session import resolve_cdp_port

        cdp_port = resolve_cdp_port(account_key)

    _log_step(
        ctx,
        "info",
        "login",
        f"Chrome 已就绪（平台 {ctx.get('platform', 'unknown')}）",
        extra={"cdp_port": cdp_port},
    )
    return BrowserSession(
        platform=ctx.get("platform", "unknown"),
        account_key=account_key,
        account_nickname=alias,
        publisher=None,
        business=business,
        stop_event=ctx.get("stop_event"),
        meta={"cdp_port": cdp_port, "logged_in": False},
    )


PLATFORM_LOGIN_HANDLERS: dict[str, LoginHandler] = {
    "xiaohongshu": login_xiaohongshu,
    "douyin": login_douyin,
    "pengyouquan": login_content_platform,
    "gongzhonghao": login_content_platform,
}


def login_platform(ctx: dict, business: dict) -> BrowserSession:
    platform = ctx.get("platform", "xiaohongshu")
    handler = PLATFORM_LOGIN_HANDLERS.get(platform, login_generic)
    return handler(ctx, business)


def run_browser_login(ctx: dict, business: dict) -> BrowserSession:
    """带标准日志的前置登录入口（dispatch / runner 调用）。"""
    account_key = resolve_account_key(ctx)
    with _account_lock(account_key):
        return _run_browser_login_locked(ctx, business, account_key)


def _run_browser_login_locked(ctx: dict, business: dict, account_key: str) -> BrowserSession:
    platform = ctx.get("platform", "xiaohongshu")
    task_type = ctx.get("task_type") or ctx.get("type") or ""
    _log_step(
        ctx,
        "info",
        "prelude",
        f"执行前置 Skill「浏览器登录」platform={platform} task={task_type}",
        extra={
            "skill": "browser-login",
            "skill_library": "skills/library/shared/browser-login/SKILL.md",
            "login_domain": resolve_login_domain(ctx),
        },
    )
    _log_step(ctx, "info", "browser", "正在打开 Chrome 并检查登录状态…")
    session = login_platform(ctx, business)
    _log_step(
        ctx,
        "info",
        "login",
        f"前置登录完成，账号就绪: {session.account_nickname} ({session.account_key})",
        extra={"platform": platform, "meta": session.meta},
    )
    return session


@contextmanager
def browser_login_session(ctx: dict, business: dict) -> Iterator[BrowserSession]:
    """上下文：登录 → yield session → 清理 Chrome 租约。"""
    session: BrowserSession | None = None
    try:
        session = run_browser_login(ctx, business)
        yield session
    finally:
        if session and session.publisher:
            try:
                session.publisher.disconnect()
            except Exception:
                pass
        if session:
            close_task_browser(ctx, session.account_key, source="task")
