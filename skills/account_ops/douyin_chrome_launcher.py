"""
抖音 · Chrome 启动器（CDP 远程调试）
=====================================
独立于小红书 chrome_launcher，专供抖音 publish/采集任务使用。

与小红书版的三处关键差异:
  1. get_user_data_dir(): 固定返回 platform_config 中 douyin 的 user_data_dir
     (/root/.openclaw/chrome_data/douyin)，不再按账号名映射到 XiaohongshuProfiles。
  2. get_chrome_path(): 服务器优先 chromium（服务器装的是 chromium 133）。
  3. launch_chrome(): 补齐 chromium 133 必需启动参数
     (--enable-unsafe-swiftshader / --disable-software-rasterizer / --remote-allow-origins=*)。

其余逻辑与小红书版保持一致（复制而非共用，避免互相影响）。
@author yunbo
"""

from __future__ import annotations

import os
import sys
import time
import socket
import subprocess
from typing import Optional

# 抖音默认 CDP 端口（与 platform_config.PLATFORM_DEFAULTS["douyin"].cdp_port 一致）
CDP_PORT = 9242
STARTUP_TIMEOUT = 15  # 等待 Chrome 启动的秒数

# 跟踪本启动器拉起的 Chrome 进程，便于后续 kill
_chrome_process: subprocess.Popen | None = None
# 跟踪当前账号（抖音单 profile，仅用于日志/对齐占位）
_current_account: Optional[str] = None

# 抖音 profile 兜底路径（platform_config 不可用时使用）
_FALLBACK_DOUYIN_UDD = os.path.expanduser("~/.openclaw/chrome_data/douyin")


def get_douyin_user_data_dir() -> str:
    """抖音专用 user-data-dir：优先取 platform_config 的 douyin 配置，失败兜底。"""
    try:
        from centers.tasks.platform_config import get_platform_user_data_dir
        udd = get_platform_user_data_dir("douyin")
        if udd:
            return os.path.expanduser(udd)
    except Exception:
        pass
    return _FALLBACK_DOUYIN_UDD


def get_chrome_path() -> str:
    """查找浏览器可执行文件：服务器(Linux)优先 chromium 133。"""
    candidates = []

    if sys.platform == "win32":
        for env_var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_var, "")
            if base:
                candidates.append(
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
                )
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ]
        )
    else:
        # 抖音差异点②：服务器优先 chromium（装的是 chromium 133，google-chrome 行为不一致）
        candidates.extend(
            [
                "/usr/lib64/chromium-browser/chromium-browser",
                "/usr/bin/chromium-browser",
                "/usr/bin/chromium",
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
            ]
        )

    for path in candidates:
        if os.path.isfile(path):
            return path

    import shutil
    found = (
        shutil.which("chromium-browser")
        or shutil.which("chromium")
        or shutil.which("google-chrome")
        or shutil.which("google-chrome-stable")
        or shutil.which("chrome")
        or shutil.which("chrome.exe")
    )
    if found:
        return found

    raise FileNotFoundError(
        "未找到 Chromium/Chrome，请确认服务器已安装 chromium-browser。"
    )


def get_user_data_dir(account: Optional[str] = None) -> str:
    """抖音差异点①：固定返回 douyin profile，忽略 account（抖音单 profile）。"""
    return get_douyin_user_data_dir()


def get_port_profile_dir(port: int) -> str | None:
    """从绑定该 CDP 端口的 Chrome 进程读取其 --user-data-dir。"""
    import re

    try:
        ps = subprocess.check_output(["ps", "aux"], text=True, errors="replace")
    except Exception:
        return None

    needle = f"--remote-debugging-port={port}"
    for line in ps.splitlines():
        if needle not in line or "user-data-dir=" not in line:
            continue
        m = re.search(r"--user-data-dir=([^\s]+)", line)
        if m:
            return m.group(1).rstrip('"').rstrip("'")
    return None


def port_matches_account(port: int, account: str | None) -> bool:
    """该端口上的 Chrome 是否用的是抖音 profile（account 仅占位，恒比对 douyin 路径）。"""
    if not is_port_open(port):
        return False
    expected = get_user_data_dir(account)
    actual = get_port_profile_dir(port)
    if not actual:
        return True
    return os.path.normpath(actual) == os.path.normpath(expected)


def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    """检查 TCP 端口是否可连接。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        try:
            s.connect((host, port))
            return True
        except (ConnectionRefusedError, socket.timeout, OSError):
            return False


def launch_chrome(
    port: int = CDP_PORT,
    headless: bool = False,
    account: Optional[str] = None,
) -> subprocess.Popen | None:
    """用抖音 profile 启动 Chromium（带 CDP 远程调试）。端口已占用则不重复启动。"""
    global _chrome_process, _current_account

    if is_port_open(port):
        if account:
            _current_account = account
        print(f"[douyin_chrome] Chrome 已在端口 {port} 运行。")
        return None

    chrome_path = get_chrome_path()
    user_data_dir = get_user_data_dir(account)
    _current_account = account

    # 清理可能残留的 profile 单例锁，避免 Chrome 启动即退
    for lock in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        try:
            os.remove(os.path.join(user_data_dir, lock))
        except OSError:
            pass

    cmd = [
        chrome_path,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]

    if sys.platform not in ("win32", "darwin"):
        # 抖音差异点③：补齐 chromium 133 在无头服务器上的必需参数
        cmd.extend([
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--enable-unsafe-swiftshader",
            "--disable-software-rasterizer",
            "--remote-allow-origins=*",
        ])

    if headless:
        cmd.append("--headless=new")

    mode_label = "headless" if headless else "headed"
    print(f"[douyin_chrome] 启动 Chromium ({mode_label}, 抖音 profile)...")
    print(f"  executable : {chrome_path}")
    print(f"  profile dir: {user_data_dir}")
    print(f"  debug port : {port}")

    # 抖音服务器需要 Xvfb 虚拟显示
    env = dict(os.environ)
    if sys.platform.startswith("linux") and not env.get("DISPLAY"):
        env["DISPLAY"] = ":99"

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,  # 脱离父进程会话,父python退出/server重启不连带杀Chrome
    )
    _chrome_process = proc

    deadline = time.time() + STARTUP_TIMEOUT
    while time.time() < deadline:
        if is_port_open(port):
            print(f"[douyin_chrome] Chromium 已就绪，端口 {port}。")
            return proc
        time.sleep(0.5)

    print(
        f"[douyin_chrome] 警告: Chromium 已启动但端口 {port} 在 {STARTUP_TIMEOUT}s 内未响应，"
        f"可能仍在初始化。",
        file=sys.stderr,
    )
    return proc


def kill_chrome(port: int = CDP_PORT):
    """关闭指定 CDP 端口上的 Chrome（多重兜底策略）。"""
    global _chrome_process

    # 策略1: CDP Browser.close
    try:
        import requests
        resp = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=2)
        if resp.ok:
            ws_url = resp.json().get("webSocketDebuggerUrl")
            if ws_url:
                import websockets.sync.client as ws_client
                ws = ws_client.connect(ws_url)
                ws.send('{"id":1,"method":"Browser.close"}')
                try:
                    ws.recv(timeout=2)
                except Exception:
                    pass
                ws.close()
                print("[douyin_chrome] 已通过 CDP 发送 Browser.close。")
    except Exception:
        pass

    time.sleep(1)

    # 策略2: 终止本启动器跟踪的子进程
    if _chrome_process and _chrome_process.poll() is None:
        try:
            _chrome_process.terminate()
            _chrome_process.wait(timeout=5)
            print("[douyin_chrome] 已终止跟踪的 Chrome 进程。")
        except Exception:
            try:
                _chrome_process.kill()
            except Exception:
                pass
    _chrome_process = None

    # 等待端口释放
    deadline = time.time() + 5
    while time.time() < deadline:
        if not is_port_open(port):
            return
        time.sleep(0.5)

    # 策略3: Linux fuser 按端口强杀
    if sys.platform.startswith("linux") and is_port_open(port):
        try:
            subprocess.run(["fuser", "-k", f"{port}/tcp"], capture_output=True, timeout=5)
            print(f"[douyin_chrome] fuser 已清理端口 {port} 上的监听。")
        except Exception:
            pass

    if is_port_open(port):
        print(f"[douyin_chrome] 警告: 端口 {port} 在清理后仍开放。", file=sys.stderr)


def restart_chrome(
    port: int = CDP_PORT,
    headless: bool = False,
    account: Optional[str] = None,
) -> subprocess.Popen | None:
    """杀掉当前 Chrome 并用抖音 profile 重启。"""
    print(f"[douyin_chrome] 重启 Chromium ({'headless' if headless else 'headed'}, 抖音 profile)...")
    kill_chrome(port)
    time.sleep(1)
    return launch_chrome(port, headless=headless, account=account)


def ensure_chrome(
    port: int = CDP_PORT,
    headless: bool = False,
    account: Optional[str] = None,
) -> bool:
    """确保抖音 profile 的 Chrome 在指定端口运行。"""
    if is_port_open(port) and not port_matches_account(port, account):
        actual = get_port_profile_dir(port)
        expected = get_user_data_dir(account)
        print(
            f"[douyin_chrome] 端口 {port} 当前 profile {actual!r}，"
            f"期望抖音 profile {expected!r}；重启中…"
        )
        restart_chrome(port=port, headless=headless, account=account)
    elif is_port_open(port):
        if account:
            global _current_account
            _current_account = account
        return True
    try:
        launch_chrome(port, headless=headless, account=account)
        return is_port_open(port)
    except FileNotFoundError as e:
        print(f"[douyin_chrome] 错误: {e}", file=sys.stderr)
        return False


def get_current_account() -> Optional[str]:
    """获取当前账号名（抖音单 profile，仅占位）。"""
    return _current_account


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="抖音 Chrome 启动器 (CDP)")
    parser.add_argument("--port", type=int, default=CDP_PORT,
                        help=f"CDP 远程调试端口 (默认: {CDP_PORT})")
    parser.add_argument("--headless", action="store_true", help="无头模式启动")
    parser.add_argument("--kill", action="store_true", help="关闭运行中的 Chrome")
    parser.add_argument("--restart", action="store_true", help="重启 Chrome")
    args = parser.parse_args()

    if args.kill:
        kill_chrome(port=args.port)
        print("[douyin_chrome] Chrome 已关闭。")
    elif args.restart:
        restart_chrome(port=args.port, headless=args.headless)
        print("[douyin_chrome] Chrome 已重启。")
    elif ensure_chrome(port=args.port, headless=args.headless):
        print("[douyin_chrome] Chrome 已就绪，可接受 CDP 连接。")
    else:
        print("[douyin_chrome] 启动 Chrome 失败。", file=sys.stderr)
        sys.exit(1)


