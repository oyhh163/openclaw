#!/usr/bin/env python3
"""
OpenClaw 本地执行器 - Mac 桌面版
双击运行，自动连接服务器，操控本地 Chrome 采集数据并同步到服务器。
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, scrolledtext
from typing import Any

APP_NAME = "OpenClaw"
APP_VERSION = "1.0.0"
CONFIG_DIR = Path.home() / ".openclaw"
CONFIG_FILE = CONFIG_DIR / "launcher_config.json"
CHROME_USER_DATA = CONFIG_DIR / "browser" / "openclaw" / "user-data"
CDP_PORT = 9222
POLL_INTERVAL = 6


def load_config() -> dict:
    defaults = {
        "server_url": "http://streage.cn:8898",
        "cdp_port": CDP_PORT,
        "poll_interval": POLL_INTERVAL,
        "auto_connect": True,
    }
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, encoding="utf-8") as f:
                defaults.update(json.load(f))
    except Exception:
        pass
    return defaults


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_chrome_path() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    try:
        r = subprocess.run(
            ["mdfind", "kMDItemFSName == 'Google Chrome' && kMDItemContentType == 'com.apple.application-bundle'"],
            capture_output=True, text=True, timeout=5,
        )
        for line in r.stdout.strip().splitlines():
            mac_path = os.path.join(line, "Contents/MacOS/Google Chrome")
            if os.path.isfile(mac_path):
                return mac_path
    except Exception:
        pass
    return None


def is_chrome_running_on_port(port: int) -> bool:
    try:
        r = subprocess.run(
            ["lsof", f"-iTCP:{port}", "-sTCP:LISTEN", "-P", "-n"],
            capture_output=True, text=True, timeout=3,
        )
        return bool(re.findall(r":(\d+)\s+\(LISTEN\)", r.stdout))
    except Exception:
        return False


def launch_chrome(port: int, user_data_dir: str) -> subprocess.Popen | None:
    chrome_path = find_chrome_path()
    if not chrome_path:
        return None
    Path(user_data_dir).mkdir(parents=True, exist_ok=True)
    cmd = [
        chrome_path,
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        f"--user-data-dir={user_data_dir}",
        "about:blank",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(30):
            if is_chrome_running_on_port(port):
                return proc
            time.sleep(0.5)
        return proc
    except Exception:
        return None


def api_request(server: str, path: str, body: dict | None = None, timeout: int = 10) -> dict:
    import urllib.request
    url = f"{server.rstrip('/')}{path}"
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_server(server: str) -> bool:
    try:
        api_request(server, "/api/centers/local/status", timeout=5)
        return True
    except Exception:
        return False


class LocalExecutor:
    def __init__(self, server: str, cdp_port: int, log_cb=None):
        self.server = server.rstrip("/")
        self.cdp_port = cdp_port
        self.log = log_cb or print
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        if self._running:
            return True
        self.log("正在连接服务器...")
        if not check_server(self.server):
            self.log("❌ 无法连接服务器，请检查地址")
            return False
        self.log("✅ 服务器连接成功")
        if not is_chrome_running_on_port(self.cdp_port):
            self.log("正在启动 Chrome...")
            proc = launch_chrome(self.cdp_port, str(CHROME_USER_DATA))
            if not proc:
                self.log("❌ 未找到 Chrome，请先安装 Google Chrome")
                return False
            self.log("✅ Chrome 已启动")
        else:
            self.log("✅ Chrome 已在运行")
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def _loop(self) -> None:
        self.log("🔄 开始轮询任务...")
        while self._running:
            try:
                self._poll()
            except Exception as e:
                self.log(f"⚠️ 轮询出错: {e}")
            time.sleep(POLL_INTERVAL)
        self.log("⏹ 执行器已停止")

    def _poll(self) -> None:
        try:
            snapshot = api_request(self.server, "/api/centers/account")
            for platform, block in snapshot.items():
                if platform in ("time",) or not isinstance(block, dict):
                    continue
                for account_id, acc in (block.get("accounts") or {}).items():
                    if acc.get("status") != "active":
                        continue
                    for task_id, task in (acc.get("tasks") or {}).items():
                        cfg = (task.get("config") or {})
                        if cfg.get("runtime", "server") != "local":
                            continue
                        if task.get("run_state") != "running":
                            continue
                        self._execute_task_with_package(platform, account_id, task_id, task)
        except Exception as e:
            self.log(f"⚠️ 获取任务失败: {e}")

    def _execute_task_with_package(self, platform: str, account_id: str, task_id: str, task: dict) -> None:
        """获取完整任务包并执行"""
        task_type = task.get("type", "search")
        config = task.get("config") or {}
        campaign_id = config.get("campaign_id") or config.get("intent_campaign_id") or ""
        vocab_id = config.get("vocab_id") or ""

        self.log(f"▶ {platform}/{task_type} ({task_id})")
        if campaign_id:
            self.log(f"  📋 活动: {campaign_id}")
        if vocab_id:
            self.log(f"  📖 词库: {vocab_id}")

        # 获取完整任务包
        try:
            pkg = api_request(self.server, "/api/centers/task-package", {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
            }, timeout=15)

            if not pkg.get("success"):
                self.log(f"  ⚠️ 获取任务包失败: {pkg.get('error', '未知错误')}")
                return

            # 执行任务
            skill_info = pkg.get("skill", {})
            vocab_data = pkg.get("vocab", {})
            routing = pkg.get("routing", {})

            if skill_info:
                self.log(f"  🔧 Skill: {skill_info.get('name', '未知')}")
            if vocab_data:
                self.log(f"  📖 词库: {vocab_data.get('name', vocab_id)} ({len(vocab_data.get('search_keywords', []))} 个搜索词)")

            # 调用服务器执行任务
            api_request(self.server, "/api/centers/account/task/run", {
                "platform": platform,
                "account_id": account_id,
                "task_id": task_id,
            })
            self.log(f"  ✅ 任务已启动")

        except Exception as e:
            self.log(f"  ❌ 获取任务包失败: {e}")


class LauncherGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("520x480")
        self.root.resizable(False, False)
        self.config = load_config()
        self.executor: LocalExecutor | None = None
        self._build_ui()
        self.entry_server.insert(0, self.config.get("server_url", ""))
        if self.config.get("auto_connect"):
            self.root.after(500, self._on_connect)

    def _build_ui(self):
        hdr = tk.Frame(self.root, bg="#2e7d32", height=50)
        hdr.pack(fill=tk.X); hdr.pack_propagate(False)
        tk.Label(hdr, text=f"🦞 {APP_NAME}", font=("SF Pro Display", 18, "bold"),
                 bg="#2e7d32", fg="white").pack(side=tk.LEFT, padx=15, pady=10)
        tk.Label(hdr, text=f"v{APP_VERSION}", font=("SF Pro Text", 11),
                 bg="#2e7d32", fg="#c8e6c9").pack(side=tk.LEFT, pady=10)

        cf = tk.LabelFrame(self.root, text="服务器配置", padx=10, pady=8)
        cf.pack(fill=tk.X, padx=12, pady=(12, 6))
        r1 = tk.Frame(cf); r1.pack(fill=tk.X, pady=2)
        tk.Label(r1, text="服务器地址:", width=10, anchor=tk.W).pack(side=tk.LEFT)
        self.entry_server = tk.Entry(r1, width=40)
        self.entry_server.pack(side=tk.LEFT, fill=tk.X, expand=True)
        r2 = tk.Frame(cf); r2.pack(fill=tk.X, pady=(6, 0))
        self.status_label = tk.Label(r2, text="⚪ 未连接", fg="#888", anchor=tk.W)
        self.status_label.pack(side=tk.LEFT)
        self.btn_connect = tk.Button(r2, text="连接", command=self._on_connect, width=8)
        self.btn_connect.pack(side=tk.RIGHT)
        self.btn_disconnect = tk.Button(r2, text="断开", command=self._on_disconnect,
                                        width=8, state=tk.DISABLED)
        self.btn_disconnect.pack(side=tk.RIGHT, padx=(0, 6))

        ch = tk.LabelFrame(self.root, text="Chrome 浏览器", padx=10, pady=8)
        ch.pack(fill=tk.X, padx=12, pady=6)
        r3 = tk.Frame(ch); r3.pack(fill=tk.X)
        self.chrome_label = tk.Label(r3, text="⚪ 未检测", fg="#888", anchor=tk.W)
        self.chrome_label.pack(side=tk.LEFT)
        tk.Button(r3, text="启动 Chrome", command=self._launch_chrome, width=12).pack(side=tk.RIGHT)

        lf = tk.LabelFrame(self.root, text="运行日志", padx=6, pady=6)
        lf.pack(fill=tk.BOTH, expand=True, padx=12, pady=(6, 12))
        self.log_text = scrolledtext.ScrolledText(lf, height=12, font=("SF Mono", 10),
                                                   state=tk.DISABLED, bg="#1e1e1e", fg="#e0e0e0")
        self.log_text.pack(fill=tk.BOTH, expand=True)

        ft = tk.Frame(self.root, bg="#f5f5f5", height=28)
        ft.pack(fill=tk.X, side=tk.BOTTOM); ft.pack_propagate(False)
        self.footer = tk.Label(ft, text="就绪", font=("SF Pro Text", 10), bg="#f5f5f5", fg="#666", anchor=tk.W)
        self.footer.pack(side=tk.LEFT, padx=10, pady=4)

    def _log(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        def _a():
            self.log_text.config(state=tk.NORMAL)
            self.log_text.insert(tk.END, line)
            self.log_text.see(tk.END)
            self.log_text.config(state=tk.DISABLED)
        self.root.after(0, _a)

    def _set_status(self, text, color="#888"):
        self.root.after(0, lambda: self.status_label.config(text=text, fg=color))

    def _set_chrome(self, text, color="#888"):
        self.root.after(0, lambda: self.chrome_label.config(text=text, fg=color))

    def _set_footer(self, text):
        self.root.after(0, lambda: self.footer.config(text=text))

    def _on_connect(self):
        server = self.entry_server.get().strip()
        if not server:
            messagebox.showwarning("提示", "请输入服务器地址")
            return
        self.config["server_url"] = server
        save_config(self.config)
        self._set_status("🟡 连接中...", "#e65100")
        self._log(f"正在连接 {server}...")

        def _do():
            if not check_server(server):
                self._set_status("❌ 连接失败", "#c62828")
                self._log("❌ 无法连接服务器")
                return
            self._set_status("🟢 已连接", "#2e7d32")
            self._log("✅ 服务器连接成功")
            self.executor = LocalExecutor(server, self.config.get("cdp_port", CDP_PORT), self._log)
            if self.executor.start():
                self._set_footer(f"运行中 - {server}")
                self.root.after(0, lambda: self.btn_connect.config(state=tk.DISABLED))
                self.root.after(0, lambda: self.btn_disconnect.config(state=tk.NORMAL))
            else:
                self._set_status("❌ 启动失败", "#c62828")

        threading.Thread(target=_do, daemon=True).start()

    def _on_disconnect(self):
        if self.executor:
            self.executor.stop()
            self.executor = None
        self._set_status("⚪ 已断开", "#888")
        self._set_footer("已断开")
        self._log("已断开服务器连接")
        self.root.after(0, lambda: self.btn_connect.config(state=tk.NORMAL))
        self.root.after(0, lambda: self.btn_disconnect.config(state=tk.DISABLED))

    def _launch_chrome(self):
        port = self.config.get("cdp_port", CDP_PORT)
        if is_chrome_running_on_port(port):
            self._set_chrome("🟢 Chrome 已在运行", "#2e7d32")
            return
        self._log("正在启动 Chrome...")
        proc = launch_chrome(port, str(CHROME_USER_DATA))
        if proc:
            self._set_chrome("🟢 Chrome 已启动", "#2e7d32")
            self._log("✅ Chrome 已启动")
        else:
            self._set_chrome("❌ 未找到 Chrome", "#c62828")
            self._log("❌ 未找到 Chrome")

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()

    def _on_close(self):
        if self.executor:
            self.executor.stop()
        self.root.destroy()


def main():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    LauncherGUI().run()


if __name__ == "__main__":
    main()
