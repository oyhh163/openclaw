"""抖音精确标签页 CDP 会话、浏览器操作租约与风险检测。"""

from __future__ import annotations

import base64
import fcntl
import json
import os
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class CDPSessionError(RuntimeError):
    """CDP 通信失败。"""


class TargetNotFound(CDPSessionError):
    """未找到指定用途的抖音标签页。"""


class BrowserBusy(CDPSessionError):
    """浏览器正在执行其他互斥操作。"""


@dataclass(frozen=True)
class TargetRef:
    """一个确定的 Chrome 页面 target。"""

    target_id: str
    url: str
    ws_url: str


def select_target(targets: list[dict[str, Any]], kind: str) -> TargetRef:
    """按域名选择标签页，禁止依赖 /json 返回顺序。"""
    prefixes = {
        "creator": "https://creator.douyin.com/",
        "web": "https://www.douyin.com/",
    }
    if kind not in prefixes:
        raise ValueError(f"unknown_douyin_target_kind:{kind}")
    prefix = prefixes[kind]
    page = next(
        (
            item
            for item in targets
            if item.get("type") == "page"
            and str(item.get("url") or "").startswith(prefix)
            and item.get("webSocketDebuggerUrl")
        ),
        None,
    )
    if not page:
        raise TargetNotFound(f"douyin_{kind}_target_not_found")
    return TargetRef(
        target_id=str(page["id"]),
        url=str(page["url"]),
        ws_url=str(page["webSocketDebuggerUrl"]),
    )


def _read_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise CDPSessionError("websocket_closed")
        data.extend(chunk)
    return bytes(data)


def _send_frame(sock: socket.socket, payload: bytes, opcode: int = 0x1) -> None:
    mask = os.urandom(4)
    header = bytearray([0x80 | opcode])
    size = len(payload)
    if size < 126:
        header.append(0x80 | size)
    elif size < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack(">H", size))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack(">Q", size))
    header.extend(mask)
    body = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
    sock.sendall(bytes(header) + body)


def _recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    header = _read_exact(sock, 2)
    opcode = header[0] & 0x0F
    masked = bool(header[1] & 0x80)
    size = header[1] & 0x7F
    if size == 126:
        size = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif size == 127:
        size = struct.unpack(">Q", _read_exact(sock, 8))[0]
    mask = _read_exact(sock, 4) if masked else b""
    payload = _read_exact(sock, size)
    if masked:
        payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
    return opcode, payload


class CDPConnection:
    """绑定单一 target 的短连接 WebSocket 客户端。"""

    def __init__(self, target: TargetRef, timeout: float = 15.0):
        self.target = target
        self.timeout = timeout
        self.sock: socket.socket | None = None
        self._message_id = 0

    def __enter__(self) -> "CDPConnection":
        parsed = urllib.parse.urlparse(self.target.ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        sock = socket.create_connection((host, port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        sock.sendall(request)
        response = bytearray()
        while b"\r\n\r\n" not in response:
            response.extend(sock.recv(4096))
        if not bytes(response).startswith(b"HTTP/1.1 101"):
            sock.close()
            raise CDPSessionError("websocket_handshake_failed")
        self.sock = sock
        return self

    def command(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.sock:
            raise CDPSessionError("websocket_not_connected")
        self._message_id += 1
        message_id = self._message_id
        request = {"id": message_id, "method": method, "params": params or {}}
        _send_frame(self.sock, json.dumps(request, ensure_ascii=False).encode("utf-8"))
        while True:
            opcode, payload = _recv_frame(self.sock)
            if opcode == 0x9:
                _send_frame(self.sock, payload, opcode=0xA)
                continue
            if opcode == 0x8:
                raise CDPSessionError("websocket_closed_by_browser")
            if opcode != 0x1:
                continue
            response = json.loads(payload.decode("utf-8", "replace"))
            if response.get("id") != message_id:
                continue
            if response.get("error"):
                raise CDPSessionError(
                    f"cdp_command_failed:{method}:{response['error'].get('message', '')}"
                )
            return response

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.sock:
            try:
                self.sock.close()
            finally:
                self.sock = None


class BrowserOperationLease:
    """同一 CDP 端口的跨线程、跨进程可重入短时互斥租约。"""

    _mutex_guard = threading.Lock()
    _mutexes: dict[str, threading.RLock] = {}
    _local = threading.local()

    def __init__(self, port: int, timeout: float = 30.0, lock_dir: str | None = None):
        self.port = int(port)
        self.timeout = float(timeout)
        self.lock_dir = lock_dir or os.path.expanduser("~/.openclaw/locks")
        self.lock_path = os.path.join(self.lock_dir, f"douyin-{self.port}.lock")
        self._file = None
        self._mutex: threading.RLock | None = None
        self._nested = False

    @classmethod
    def _mutex_for(cls, path: str) -> threading.RLock:
        with cls._mutex_guard:
            return cls._mutexes.setdefault(path, threading.RLock())

    def __enter__(self) -> "BrowserOperationLease":
        os.makedirs(self.lock_dir, exist_ok=True)
        self._mutex = self._mutex_for(self.lock_path)
        if not self._mutex.acquire(timeout=self.timeout):
            raise BrowserBusy("browser_busy")
        depths = getattr(self._local, "depths", {})
        self._local.depths = depths
        if depths.get(self.lock_path, 0):
            depths[self.lock_path] += 1
            self._nested = True
            return self
        self._file = open(self.lock_path, "a+", encoding="utf-8")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                depths[self.lock_path] = 1
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    self._file.close()
                    self._file = None
                    self._mutex.release()
                    raise BrowserBusy("browser_busy")
                time.sleep(0.05)

    def __exit__(self, exc_type, exc, tb) -> None:
        depths = getattr(self._local, "depths", {})
        depth = depths.get(self.lock_path, 0)
        if self._nested:
            depths[self.lock_path] = max(0, depth - 1)
        else:
            depths.pop(self.lock_path, None)
            if self._file:
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
                self._file.close()
                self._file = None
        if self._mutex:
            self._mutex.release()


class DouyinCDPSession:
    """通过明确 target 执行抖音 CDP 操作。"""

    def __init__(self, port: int = 9242, timeout: float = 15.0):
        self.port = int(port)
        self.timeout = float(timeout)
        self.base_url = f"http://127.0.0.1:{self.port}"

    def _http_json(self, path: str, method: str = "GET") -> Any:
        request = urllib.request.Request(self.base_url + path, method=method)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read().decode("utf-8")
        try:
            return json.loads(raw)
        except ValueError:
            return raw

    def list_targets(self) -> list[dict[str, Any]]:
        result = self._http_json("/json")
        return result if isinstance(result, list) else []

    def available_pages(self) -> list[TargetRef]:
        return [
            TargetRef(str(item["id"]), str(item.get("url") or ""), str(item["webSocketDebuggerUrl"]))
            for item in self.list_targets()
            if item.get("type") == "page" and item.get("id") and item.get("webSocketDebuggerUrl")
        ]

    def get_target(self, kind: str) -> TargetRef:
        return select_target(self.list_targets(), kind)

    def create_target(self, url: str = "about:blank") -> TargetRef:
        encoded = urllib.parse.quote(url, safe="")
        item = self._http_json(f"/json/new?{encoded}", method="PUT")
        return TargetRef(str(item["id"]), str(item.get("url") or url), str(item["webSocketDebuggerUrl"]))

    def close_target(self, target: TargetRef) -> bool:
        result = self._http_json(f"/json/close/{target.target_id}")
        return str(result).lower() in {"true", "target is closing"} or bool(result)

    def command(
        self,
        target: TargetRef,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with CDPConnection(target, timeout=self.timeout) as connection:
            return connection.command(method, params)

    def evaluate(self, target: TargetRef, expression: str, await_promise: bool = False) -> Any:
        response = self.command(
            target,
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        result = response.get("result", {}).get("result", {})
        if result.get("subtype") == "error":
            raise CDPSessionError(str(result.get("description") or "javascript_error"))
        return result.get("value")

    def navigate(self, target: TargetRef, url: str) -> dict[str, Any]:
        return self.command(target, "Page.navigate", {"url": url})

    def capture_screenshot(self, target: TargetRef, output_path: str) -> str:
        response = self.command(target, "Page.captureScreenshot", {"format": "png"})
        data = response.get("result", {}).get("data")
        if not data:
            raise CDPSessionError("screenshot_empty")
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "wb") as output:
            output.write(base64.b64decode(data))
        return output_path

    def visible_risk(self, target: TargetRef) -> dict[str, Any]:
        expression = r'''(() => {
            const text = (document.body?.innerText || '').replace(/\s+/g, ' ').trim();
            const url = location.href;
            const rules = [
                ['captcha', ['验证码', '安全验证', '完成验证']],
                ['frequency', ['操作频繁', '发送频繁', '请求频繁', '稍后再试']],
                ['login', ['登录后即可', '扫码登录', '手机号登录']],
                ['identity', ['实名认证', '身份验证']]
            ];
            for (const [kind, words] of rules) {
                const word = words.find(item => text.includes(item));
                if (word) return {blocked:true, kind, word, url};
            }
            if (url.includes('passport.douyin.com') || url.includes('/login')) {
                return {blocked:true, kind:'login', word:'login_redirect', url};
            }
            return {blocked:false, url};
        })()'''
        result = self.evaluate(target, expression)
        return result if isinstance(result, dict) else {"blocked": False}
