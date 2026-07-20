#!/usr/bin/env python3
"""Server-side: login wait + test publish (debug runner)."""
from __future__ import annotations

import os
import sys
import time

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, WORKSPACE)
sys.path.insert(0, os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts"))

os.environ.setdefault("DISPLAY", ":99")

PORT = int(os.environ.get("OPENCLAW_CDP_PORT", "9244"))
ACCOUNT = os.environ.get("OPENCLAW_ACCOUNT", "xiaohongshu_默认号")
PLATFORM = "xiaohongshu"
ACCOUNT_ID = "acc_default"
TASK_ID = os.environ.get("OPENCLAW_TASK_ID", "task_880b3f54")
LOGIN_WAIT = int(os.environ.get("OPENCLAW_LOGIN_WAIT", "180"))


def ensure_display() -> None:
    if os.environ.get("DISPLAY"):
        return
    os.environ["DISPLAY"] = ":99"
    lock = "/tmp/.X99-lock"
    if not os.path.exists(lock):
        import subprocess
        xvfb = "/usr/bin/Xvfb"
        if os.path.isfile(xvfb):
            subprocess.Popen([xvfb, ":99", "-screen", "0", "1280x720x24", "-ac"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.5)


def main() -> int:
    ensure_display()

    from cdp_publish import XiaohongshuPublisher
    from skills.account_ops.browser_session import ensure_chrome_account, resolve_cdp_port_for_task

    port = resolve_cdp_port_for_task(
        ACCOUNT, platform=PLATFORM, account_id=ACCOUNT_ID, task_id=TASK_ID
    )
    print(f"[run_publish_test] port={port} account={ACCOUNT}")

    port = ensure_chrome_account(
        ACCOUNT,
        alias=ACCOUNT,
        headless=False,
        need_gui=True,
        platform=PLATFORM,
        account_id=ACCOUNT_ID,
        task_id=TASK_ID,
    )

    pub = XiaohongshuPublisher(port=port, account_name=ACCOUNT)
    pub.connect(reuse_existing_tab=True)
    pub._clear_login_cache()

    from platforms.xiaohongshu.tasks.publish_note import (
        _ensure_creator_logged_in,
        build_test_bundle,
        publish_via_cdp,
    )

    if not _ensure_creator_logged_in(pub, timeout=20):
        print("[run_publish_test] 创作者中心未登录，打开登录页等待扫码…")
        pub.open_login_page()
        deadline = time.time() + LOGIN_WAIT
        while time.time() < deadline:
            if _ensure_creator_logged_in(pub, timeout=12, passive=True):
                print("[run_publish_test] 创作者中心登录成功!")
                break
            print("[run_publish_test] 等待创作者中心扫码…")
        else:
            print("[ERROR] 创作者中心登录超时，请在账号中心扫二维码")
            pub.disconnect()
            return 2

    bundle = build_test_bundle()
    print(f"[run_publish_test] title={bundle['title']}")
    print(f"[run_publish_test] images={bundle['image_paths']}")

    result = publish_via_cdp(
        pub,
        title=bundle["title"],
        content=bundle["content"],
        image_paths=bundle["image_paths"],
        auto_publish=True,
    )
    print("[run_publish_test] RESULT:", result)
    pub.disconnect()
    return 0 if result.get("status") == "published" else 3


if __name__ == "__main__":
    raise SystemExit(main())
