"""
抖音 · 图文作品发布器（CDP）
============================
对标小红书 publish_note.py，独立实现抖音图文作品发布，不与小红书共用。

流程（对标小红书 XiaohongshuPublisher.publish）:
  1. 导航到图文发布页 (content/upload?default-tab=3)
  2. 上传图片 (CDP DOM.setFileInputFiles, 触发跳转到编辑页)
  3. 填标题 (input.semi-input, placeholder=添加作品标题)
  4. 填正文 (div[contenteditable], placeholder=添加作品描述...)
  5. 点发布 (button.primary-cECiOJ, 文字=发布)

环境约束:
  - chromium 133, 仅 WebSocket CDP
  - profile /root/.openclaw/chrome_data/douyin @ 9242
@author yunbo
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import time
from urllib.parse import urlparse
import urllib.request

from platforms.douyin.cdp_session import BrowserOperationLease, select_target

# 抖音图文发布页
DOUYIN_UPLOAD_URL = "https://creator.douyin.com/creator-micro/content/upload?default-tab=3"

# DOM 选择器（2026-06-20 实测）
SELECTORS = {
    "file_input": "input[type=file]",
    "title_input": "input.semi-input",
    "title_placeholder": "添加作品标题",
    "content_editable": "div[contenteditable=true]",
    "publish_button_text": "发布",
}


class CDPError(Exception):
    pass


class DouyinCDP:
    """抖音图文发布的 CDP 通信封装（每实例一条 WebSocket 长连接）。"""

    def __init__(self, port: int = 9242):
        self.port = port
        self.sock = None
        self._mid = 0

    def connect(self) -> None:
        targets = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=5).read().decode()
        )
        try:
            target = select_target(targets, "creator")
        except Exception as exc:
            raise CDPError(f"未找到抖音创作者标签页: {exc}") from exc
        ws_url = target.ws_url
        p = urlparse(ws_url)
        host, wp = p.hostname or "127.0.0.1", p.port or self.port
        path = p.path + (("?" + p.query) if p.query else "")
        key = base64.b64encode(os.urandom(16)).decode()
        CR = "\r\n"
        hs = ("GET " + path + " HTTP/1.1" + CR + "Host: " + host + ":" + str(wp) + CR +
              "Upgrade: websocket" + CR + "Connection: Upgrade" + CR +
              "Sec-WebSocket-Key: " + key + CR + "Sec-WebSocket-Version: 13" + CR + CR).encode()
        s = socket.socket()
        s.settimeout(20)
        s.connect((host, wp))
        s.sendall(hs)
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = s.recv(4096)
            if not chunk:
                raise CDPError("WebSocket 握手失败")
            resp += chunk
        if b"101" not in resp[:20]:
            raise CDPError("WebSocket 握手未返回 101")
        self.sock = s

    def _send_frame(self, text: str) -> None:
        data = text.encode()
        hdr = bytearray([0x81])
        n = len(data)
        mask = os.urandom(4)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126); hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127); hdr += struct.pack(">Q", n)
        hdr += mask
        self.sock.sendall(bytes(hdr) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _recv_frame(self) -> str:
        b0 = b""
        while len(b0) < 2:
            b0 += self.sock.recv(2 - len(b0))
        ln = b0[1] & 0x7F
        if ln == 126:
            ext = b""
            while len(ext) < 2: ext += self.sock.recv(2 - len(ext))
            ln = struct.unpack(">H", ext)[0]
        elif ln == 127:
            ext = b""
            while len(ext) < 8: ext += self.sock.recv(8 - len(ext))
            ln = struct.unpack(">Q", ext)[0]
        buf = b""
        while len(buf) < ln:
            buf += self.sock.recv(ln - len(buf))
        return buf.decode("utf-8", "replace")

    def cmd(self, method: str, params: dict | None = None, timeout_loops: int = 200) -> dict:
        if not self.sock:
            raise CDPError("未连接")
        self._mid += 1
        mid = self._mid
        self._send_frame(json.dumps({"id": mid, "method": method, "params": params or {}}))
        for _ in range(timeout_loops):
            d = json.loads(self._recv_frame())
            if d.get("id") == mid:
                return d
        raise CDPError(f"命令 {method} 超时未返回")

    def evaluate(self, expr: str):
        r = self.cmd("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return r.get("result", {}).get("result", {}).get("value")

    def close(self) -> None:
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        self.sock = None


class DouyinImagePublisher:
    """抖音图文作品发布器（对标 XiaohongshuPublisher）。"""

    def __init__(self, port: int = 9242, log_fn=None):
        self.cdp = DouyinCDP(port)
        self.port = port
        self._log_fn = log_fn

    def _lg(self, phase: str, msg: str) -> None:
        if self._log_fn:
            self._log_fn("info", phase, msg)
        print(f"[douyin_publish] {phase}: {msg}", flush=True)

    def connect(self) -> None:
        self.cdp.connect()
        self.cdp.cmd("Page.enable")
        self.cdp.cmd("DOM.enable")
        self.cdp.cmd("Runtime.enable")

    def _navigate_upload_page(self) -> None:
        self._lg("publish", "导航到图文发布页…")
        self.cdp.cmd("Page.navigate", {"url": DOUYIN_UPLOAD_URL})
        time.sleep(6)

    def _upload_images(self, image_paths: list[str]) -> None:
        """通过 CDP DOM.setFileInputFiles 上传图片（不依赖任何外部函数）。"""
        missing = [p for p in image_paths if not os.path.isfile(p)]
        if missing:
            raise CDPError(f"图片不存在: {missing}")
        # 拿 file input 的 objectId
        _sel = SELECTORS["file_input"]
        r = self.cdp.cmd("Runtime.evaluate", {
            "expression": "document.querySelector('" + _sel + "')",
            "returnByValue": False,
        })
        oid = r.get("result", {}).get("result", {}).get("objectId")
        if not oid:
            raise CDPError("未找到文件上传输入框")
        abs_paths = [os.path.abspath(p) for p in image_paths]
        rr = self.cdp.cmd("DOM.setFileInputFiles", {"files": abs_paths, "objectId": oid})
        if "error" in rr:
            raise CDPError(f"上传失败: {rr['error']}")
        self._lg("publish", f"已上传 {len(abs_paths)} 张图，等待编辑页加载…")
        time.sleep(8)

    def _fill_title(self, title: str) -> bool:
        """填标题（Semi UI input, placeholder=添加作品标题）。"""
        js = (
            "(function(){"
            "var es=document.querySelectorAll('input');"
            "for(var i=0;i<es.length;i++){"
            "var ph=es[i].placeholder||'';"
            "if(ph.indexOf('标题')>=0){"
            "es[i].focus();"
            "var setter=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;"
            "setter.call(es[i]," + json.dumps(title) + ");"
            "es[i].dispatchEvent(new Event('input',{bubbles:true}));"
            "es[i].dispatchEvent(new Event('change',{bubbles:true}));"
            "return true;}}"
            "return false;})()"
        )
        ok = bool(self.cdp.evaluate(js))
        self._lg("publish", f"填标题{'成功' if ok else '失败(未找到标题框)'}: {title[:30]}")
        time.sleep(1)
        return ok

    def _fill_content(self, content: str) -> bool:
        """填正文（contenteditable, placeholder=添加作品描述）。逐段插入。"""
        js = (
            "(function(){"
            "var e=document.querySelector('div[contenteditable=true]');"
            "if(!e)return false;"
            "e.focus();"
            "document.execCommand('selectAll',false,null);"
            "document.execCommand('insertText',false," + json.dumps(content) + ");"
            "e.dispatchEvent(new Event('input',{bubbles:true}));"
            "return true;})()"
        )
        ok = bool(self.cdp.evaluate(js))
        self._lg("publish", f"填正文{'成功' if ok else '失败(未找到正文区)'}")
        time.sleep(1)
        return ok

    def _click_publish(self) -> bool:
        """点发布按钮（文字=发布且非 disabled）。"""
        js = (
            "(function(){"
            "var bs=document.querySelectorAll('button');"
            "for(var i=0;i<bs.length;i++){"
            "var t=(bs[i].innerText||'').trim();"
            "if((t==='发布'||t==='发表')&&!bs[i].disabled){"
            "bs[i].click();return true;}}"
            "return false;})()"
        )
        ok = bool(self.cdp.evaluate(js))
        self._lg("publish", f"点发布按钮{'成功' if ok else '失败(按钮不可点)'}")
        return ok

    def publish(self, title: str, content: str, image_paths: list[str],
                auto_publish: bool = True) -> dict:
        """完整发布流程（对标小红书 publish_and_submit）。"""
        if not image_paths:
            raise CDPError("抖音图文作品至少需要一张图片")
        self.connect()
        self._navigate_upload_page()
        self._upload_images(image_paths)
        self._fill_title(title)
        self._fill_content(content)

        if not auto_publish:
            self._lg("publish", "已填表，auto_publish=False，等待人工发布")
            return {"status": "pending_manual"}

        time.sleep(2)
        clicked = self._click_publish()
        time.sleep(5)
        # 抖音发布可能有二次确认页，再点一次
        self._click_publish()
        time.sleep(6)

        # 判断是否发布成功（URL 跳转或不再在编辑页）
        url = self.cdp.evaluate("window.location.href") or ""
        published = ("/content/manage" in url or "/creator-micro/home" in url
                     or "success" in url)
        status = "published" if published else ("clicked" if clicked else "failed")
        self._lg("publish", f"发布结果: status={status}, url={url[:60]}")
        return {"status": status, "url": url}

CN_FONT = "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc"
CN_FONT_REG = "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc"


def create_cover(title: str, out_dir: str) -> str:
    """生成 9:16 竖版封面图（标题居中）。返回图片路径。"""
    from PIL import Image, ImageDraw, ImageFont
    w, h = 1080, 1920
    img = Image.new("RGB", (w, h), color=(18, 18, 22))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (w, 12)], fill=(238, 65, 55))
    draw.rectangle([(0, h - 6), (w, h)], fill=(238, 65, 55))

    display = (title or "观徼科技")[:18]
    try:
        font_t = ImageFont.truetype(CN_FONT, 96)
    except Exception:
        font_t = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), display, font=font_t)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx, ty = (w - tw) // 2, (h - th) // 2 - 120
    for off in range(8, 28, 8):
        draw.text((tx + off, ty + off), display, font=font_t, fill=(0, 0, 0))
    draw.text((tx, ty), display, font=font_t, fill=(255, 255, 255))

    try:
        font_s = ImageFont.truetype(CN_FONT_REG, 48)
    except Exception:
        font_s = font_t
    sub = "观徼科技 · 社保规划"
    b2 = draw.textbbox((0, 0), sub, font=font_s)
    sx = (w - (b2[2] - b2[0])) // 2
    draw.text((sx, ty + th + 80), sub, font=font_s, fill=(160, 160, 170))

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"cover_{time.strftime('%Y%m%d_%H%M%S')}.jpg")
    img.save(path, format="JPEG", quality=92)
    return path


def run_publish(title: str, body: str, image_paths: list[str] | None = None,
                port: int = 9242, auto_publish: bool = True, log_fn=None) -> dict:
    """抖音图文发布入口。image_paths 为空时用标题现画封面。"""
    if not image_paths:
        covers_dir = os.path.expanduser("~/.openclaw/workspace/.openclaw/pending-douyin/covers")
        image_paths = [create_cover(title, covers_dir)]
    pub = DouyinImagePublisher(port=port, log_fn=log_fn)
    try:
        # 发布过程包含页面跳转和连续表单操作，必须独占 creator target。
        with BrowserOperationLease(port):
            result = pub.publish(title=title, content=body, image_paths=image_paths,
                                 auto_publish=auto_publish)
        return {"success": result.get("status") in ("published", "clicked", "pending_manual"),
                "publish": result}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        pub.cdp.close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="抖音图文发布器")
    ap.add_argument("--port", type=int, default=9242)
    ap.add_argument("--title", required=True)
    ap.add_argument("--body", default="")
    ap.add_argument("--images", nargs="*", default=None)
    ap.add_argument("--no-publish", action="store_true", help="只填表不发布")
    args = ap.parse_args()
    r = run_publish(args.title, args.body, args.images, port=args.port,
                    auto_publish=not args.no_publish)
    print(json.dumps(r, ensure_ascii=False))



