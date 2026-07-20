#!/usr/bin/env python3
"""
dy-publish-approved：审核通过后，精确发布到抖音创作者平台

与小红书 publish_approved_note.py 模式一致：
  默认只预览（preview 模式）
  --allow-live --confirm-title "精确标题" 才实际执行 CDP 发布

用法：
    # 预览模式（默认）
    python3 publish_approved_note.py --input package.json

    # 批准后执行发布
    python3 publish_approved_note.py --input package.json \\
        --allow-live --confirm-title "断缴3个月，他看病花了20万"
"""

import argparse, asyncio, base64, json, os, re, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path


WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
OUTPUT_BASE = os.path.expanduser("~/Desktop/销售话术")
CREATOR_URL = "https://creator.douyin.com"
PUBLISH_URL = "https://creator.douyin.com/creator-micro/content/publish"
CHROME_PORTS = [18800, 9222]


# ── Chrome 自动启动 ──

def _ensure_chrome():
    """检测 Chrome，没有则自动启动（虚拟桌面 :99，端口 9222）"""
    import urllib.request, os as _os
    # Check CDP_PORT env var first
    env_port = _os.environ.get("CDP_PORT", "").strip()
    if env_port:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{env_port}/json/version", timeout=3)
            return int(env_port)
        except Exception:
            pass
    for port in CHROME_PORTS:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3)
            return port  # 已存在
        except Exception:
            continue
    # 未检测到，自动启动
    display = os.environ.get("DISPLAY", ":99")
    user_data = os.path.expanduser("~/.config/google-chrome-douyin")
    os.makedirs(user_data, exist_ok=True)
    remote_port = 9222
    cmd = [
        "google-chrome-stable",
        f"--remote-debugging-port={remote_port}",
        f"--user-data-dir={user_data}",
        f"--display={display}",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--window-size=1280,720",
        "--window-position=0,0",
        "--no-first-run",
        "--disable-features=TranslateUI",
        "--lang=zh-CN",
    ]
    print(f"[dy-publish] 🚀 启动 Chrome（端口 {remote_port}，显示 {display}）...")
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # 等待 Chrome 就绪
    import time
    for attempt in range(30):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{remote_port}/json/version", timeout=2)
            print(f"[dy-publish] ✅ Chrome 启动成功（{attempt + 1}s）")
            return remote_port
        except Exception:
            time.sleep(1)
    print("[dy-publish] ❌ Chrome 启动超时（30s）")
    return None


# ── CDP 底层操作 ──

async def _connect_browser(launch_if_missing=False):
    import urllib.request
    for port in CHROME_PORTS:
        try:
            req = urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=3)
            info = json.loads(req.read())
            ws_url = info["webSocketDebuggerUrl"]
            tabs_req = urllib.request.urlopen(f"http://127.0.0.1:{port}/json")
            tabs = json.loads(tabs_req.read())
            print(f"[dy-publish] ✅ Chrome 已检测（端口 {port}）")
            return ws_url, tabs, port
        except Exception:
            continue
    if launch_if_missing:
        port = _ensure_chrome()
        if port:
            return await _connect_browser(launch_if_missing=False)
    print("[dy-publish] ❌ 未检测到 Chrome")
    return None, None, None


async def _send(ws, msg_id, method, params=None, session_id=None):
    import websockets
    payload = {"id": msg_id, "method": method}
    if params: payload["params"] = params
    if session_id: payload["sessionId"] = session_id
    await ws.send(json.dumps(payload))
    while True:
        resp = json.loads(await ws.recv())
        if resp.get("id") == msg_id:
            return resp


async def _eval(ws, sid, js):
    resp = await _send(ws, 0, "Runtime.evaluate",
                       {"expression": js, "returnByValue": True, "awaitPromise": True},
                       session_id=sid)
    result = resp.get("result", {}).get("result", {})
    return result.get("value")


async def _screenshot(ws, sid, path):
    resp = await _send(ws, 0, "Page.captureScreenshot",
                       {"format": "png", "fromSurface": True}, session_id=sid)
    data = resp.get("result", {}).get("data", "")
    if data:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))
        return path
    return None


async def _navigate(ws, sid, url):
    await _send(ws, 0, "Page.navigate", {"url": url}, session_id=sid)
    for _ in range(20):
        ready = await _eval(ws, sid, "document.readyState")
        if ready == "complete":
            break
        await asyncio.sleep(1)
    await asyncio.sleep(3)


async def _type_text(ws, sid, text, delay_ms=30):
    escaped = json.dumps(text)
    js = f"""
    (async () => {{
        const el = document.activeElement;
        if (!el) return false;
        const text = {escaped};
        el.value = '';
        for (const ch of text) {{
            el.value += ch;
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
            await new Promise(r => setTimeout(r, {delay_ms}));
        }}
        return true;
    }})()
    """
    return await _eval(ws, sid, js)


async def _click_by_text(ws, sid, text):
    js = f"""
    (() => {{
        for (const el of document.querySelectorAll('button, span, div[role="button"]')) {{
            if (el.textContent.trim() === {json.dumps(text)} && el.offsetParent !== null) {{
                el.scrollIntoView({{block: 'center', behavior: 'instant'}});
                el.click();
                return true;
            }}
        }}
        return false;
    }})()
    """
    return await _eval(ws, sid, js)


async def _upload_file(ws, sid, file_path):
    abs_path = os.path.abspath(file_path)
    if not os.path.exists(abs_path):
        print(f"[dy-publish] ❌ 文件不存在: {abs_path}")
        return False
    resp = await _send(ws, 0, "DOM.querySelector",
                       {"nodeId": 1, "selector": "input[type='file']"},
                       session_id=sid)
    node_id = resp.get("result", {}).get("nodeId")
    if not node_id:
        print("[dy-publish] ❌ 未找到文件上传元素")
        return False
    await _send(ws, 0, "DOM.setFileInputFiles",
                {"nodeId": node_id, "files": [abs_path]},
                session_id=sid)
    print(f"[dy-publish] ✅ 文件已上传: {os.path.basename(abs_path)}")
    return True


# ── 加载发布包 ──

def load_payload(path_arg):
    if path_arg:
        return json.loads(Path(path_arg).read_text(encoding="utf-8"))
    if not sys.stdin.isatty():
        return json.loads(sys.stdin.read())
    raise SystemExit("Provide --input <json-file> or pipe JSON via stdin.")


def normalize_list(value):
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [p.strip() for p in value.replace("，", ",").split(",") if p.strip()]
    return []


# ── 预览 ──

def preview(payload):
    tags = normalize_list(payload.get("tags", []))
    tag_line = " ".join(t if t.startswith("#") else f"#{t}" for t in tags)
    print("# 抖音发布预览\n")
    print(f"- 角度: {payload.get('angle', '?')}")
    print(f"- 标题: {payload.get('title', '').strip()}")
    print(f"- 类型: {payload.get('kind', 'image')}")
    print(f"- 封面: {payload.get('cover_desc', '').strip()}")
    print(f"- 话题: {tag_line}\n")
    print("## 正文\n")
    print(payload.get("body", "").strip())


# ── CDP 执行发布 ──

async def _do_publish(payload, date_str):
    """核心发布逻辑"""
    ws_url, tabs, port = await _connect_browser(launch_if_missing=True)
    if not ws_url:
        return False

    import websockets
    import urllib.request

    # 找已有 creator.douyin.com 标签页
    target_id = None
    for t in tabs:
        if "creator.douyin.com" in t.get("url", ""):
            target_id = t["id"]
            break
    if not target_id:
        async with websockets.connect(ws_url) as ws:
            resp = await _send(ws, 1, "Target.createTarget", {"url": CREATOR_URL})
            target_id = resp.get("result", {}).get("targetId")
        if not target_id:
            print("[dy-publish] ❌ 无法创建标签页")
            return False
        await asyncio.sleep(3)

    async with websockets.connect(ws_url) as ws:
        # attach
        resp = await _send(ws, 1, "Target.attachToTarget",
                           {"targetId": target_id, "flatten": True})
        sid = resp["result"]["sessionId"]
        await asyncio.sleep(1)

        # ── 扫码登录等待 ──
        import time
        login_deadline = time.time() + 180  # 3分钟超时
        while time.time() < login_deadline:
            body_text = await _eval(ws, sid, "document.body?.innerText?.substring(0, 500) || ''")
            url = await _eval(ws, sid, "window.location.href")
            has_login_form = ("登录" in (body_text or "")) and ("扫码" in (body_text or "") or "密码登录" in (body_text or ""))
            is_creator_page = "creator.douyin.com" in (url or "")
            if is_creator_page and not has_login_form:
                print("[dy-publish] ✅ 抖音已登录")
                break
            # 无登录内容 → 可能已在其他页面
            if "扫码" not in (body_text or "") and "密码登录" not in (body_text or "") and "登录" not in (body_text or ""):
                print("[dy-publish] ✅ 抖音已登录（无登录表单）")
                break
            # 截图保存二维码供用户扫码
            qr_path = os.path.join(OUTPUT_BASE, "抖音登录二维码.png")
            await _screenshot(ws, sid, qr_path)
            elapsed = int(time.time() - (login_deadline - 180))
            print(f"[dy-publish] ⏳ 等待扫码登录...（{elapsed}s / 180s）二维码已保存: {qr_path}")
            await asyncio.sleep(5)
        else:
            print("[dy-publish] ❌ 扫码登录超时（180s）")
            return False

        # 导航到发布页
        print("[dy-publish] 🚀 打开发布页...")
        await _navigate(ws, sid, PUBLISH_URL)
        await asyncio.sleep(3)

        # 探测页面
        page_info = await _eval(ws, sid, """
        (() => {
            const inputs = Array.from(document.querySelectorAll('input, textarea, [contenteditable="true"]'))
                .map(el => ({tag: el.tagName, type: el.type || '', placeholder: el.placeholder || ''}));
            const buttons = [...new Set(Array.from(document.querySelectorAll('button,span,div')).filter(el => el.offsetParent !== null && el.textContent.trim()).map(el => el.textContent.trim()))];
            return {inputs: inputs.slice(0, 10), buttons: buttons.slice(0, 15)};
        })()
        """)

        title = payload.get("title", "").strip()
        body = payload.get("body", "").strip()
        tags = normalize_list(payload.get("tags", []))
        tag_line = " ".join(t if t.startswith("#") else f"#{t}" for t in tags)
        full_text = f"{body}\n\n{tag_line}" if tags else body
        kind = payload.get("kind", "douyin-image")

        # ── 上传素材 ──
        if kind == "douyin-video":
            file_path = payload.get("video_path", "")
            if file_path:
                await _upload_file(ws, sid, file_path)
                print("[dy-publish] ⏳ 等待视频上传处理...")
                await asyncio.sleep(15)
        # 图文：点击"上传"按钮打开文件选择器
        else:
            await _click_by_text(ws, sid, "上传")
            await asyncio.sleep(2)
            # 发完"上传"点击后，input[type=file] 可能动态创建
            has_file = await _eval(ws, sid,
                "document.querySelector('input[type=\"file\"]') !== null")
            if has_file:
                images = normalize_list(payload.get("images", []))
                if images:
                    await _upload_file(ws, sid, images[0])
                    print("[dy-publish] ⏳ 等待图片上传...")
                    await asyncio.sleep(5)

        # ── 填标题 ──
        for sel in ["input[placeholder*='标题']", "input[placeholder*='作品名称']",
                     "input:not([type='file']):not([type='hidden'])"]:
            has = await _eval(ws, sid, f"document.querySelector({json.dumps(sel)}) !== null")
            if has:
                await _eval(ws, sid, f"""
                    document.querySelector({json.dumps(sel)}).focus()
                """)
                await asyncio.sleep(0.3)
                await _type_text(ws, sid, title)
                print("[dy-publish] ✅ 标题已填写")
                break

        # ── 填正文 ──
        for sel in ["textarea", "div[contenteditable='true']",
                     "[class*='ql-editor']", ".notranslate"]:
            has = await _eval(ws, sid, f"document.querySelector({json.dumps(sel)}) !== null")
            if has:
                await _eval(ws, sid, f"""
                    document.querySelector({json.dumps(sel)}).focus()
                """)
                await asyncio.sleep(0.3)
                await _type_text(ws, sid, full_text)
                print("[dy-publish] ✅ 正文已填写")
                break

        # ── 点发布 ──
        await asyncio.sleep(2)
        published = await _click_by_text(ws, sid, "发布")
        if not published:
            published = await _eval(ws, sid, """
            (() => {
                for (const el of document.querySelectorAll('button')) {
                    if ((el.textContent.trim() === '发布' || el.textContent.trim() === '发表')
                        && el.offsetParent !== null) {
                        el.click();
                        return true;
                    }
                }
                return false;
            })()
            """)
        await asyncio.sleep(5)

        # ── 截图 ──
        timestamp = datetime.now().strftime("%H%M%S")
        angle = payload.get("angle", "X")
        final_img = os.path.join(OUTPUT_BASE, date_str or ".",
                                 f"发布结果_{angle}_{timestamp}.png")
        await _screenshot(ws, sid, final_img)
        print(f"[dy-publish] 📸 截图: {final_img}")

        # ── 保存记录 ──
        record = {
            "angle": angle,
            "title": title,
            "type": kind,
            "status": "published" if published else "manual_check_needed",
            "screenshot": final_img,
            "time": datetime.now().isoformat(),
        }
        if date_str and os.path.isdir(os.path.join(OUTPUT_BASE, date_str)):
            record_path = os.path.join(OUTPUT_BASE, date_str, "抖音发布记录.json")
            existing = []
            if os.path.exists(record_path):
                with open(record_path) as f:
                    try: existing = json.load(f)
                    except: pass
            existing.append(record)
            with open(record_path, "w") as f:
                json.dump(existing, f, ensure_ascii=False, indent=2)

        print(f"[dy-publish] {'✅ 发布成功' if published else '⚠️ 手动检查（按钮未找到）'}")
        return True


def main():
    parser = argparse.ArgumentParser(description="抖音审核后精确发布")
    parser.add_argument("--input", help="发布包 JSON 文件路径")
    parser.add_argument("--date", help="发布日期（覆盖包内日期）")
    parser.add_argument("--allow-live", action="store_true", help="允许执行真实发布")
    parser.add_argument("--confirm-title", help="精确匹配的标题，确认后执行")
    args = parser.parse_args()

    payload = load_payload(args.input)
    title = str(payload.get("title", "")).strip()

    # ── 预览模式（默认） ──
    if not args.allow_live:
        preview(payload)
        print(f'\n[blocked] 如需发布，请执行：')
        print(f'  python3 publish_approved_note.py --input {args.input} \\')
        print(f'      --allow-live --confirm-title "{title}"')
        return

    # ── 精确确认 ──
    if args.confirm_title != title:
        raise SystemExit(
            f'❌ 标题不匹配\n'
            f'   期望: {title}\n'
            f'   收到: {args.confirm_title}'
        )

    print(f"[dy-publish] 🎬 开始发布（已确认标题）")
    date_str = args.date or payload.get("source_date", datetime.now().strftime("%Y-%m-%d"))
    success = asyncio.run(_do_publish(payload, date_str))
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
