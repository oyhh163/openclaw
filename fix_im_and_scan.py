#!/usr/bin/env python3
"""启动 Chrome → 进入私信页 → 扫描未读。"""

from __future__ import annotations

import json
import os
import sys

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
SCRIPTS = os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts")
for p in (WORKSPACE, SCRIPTS):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

ACCOUNT = "xiaohongshu_默认号"
PORT = 9237


def main() -> int:
    from skills.account_ops.browser_session import ensure_chrome_account, create_xhs_publisher
    from skills.account_ops.browser_verify import reconnect_publisher_to_tab, scan_tabs_for_login
    from platforms.xiaohongshu import passive_reply as pr

    ensure_chrome_account(ACCOUNT, alias=ACCOUNT, need_gui=True)
    pub = create_xhs_publisher(ACCOUNT, port=PORT)
    pub.connect(reuse_existing_tab=True)
    scan = scan_tabs_for_login(PORT)
    print("login", scan.get("logged_in"), (scan.get("url") or "")[:80])
    if scan.get("tab_id"):
        reconnect_publisher_to_tab(pub, PORT, scan["tab_id"])

    result = pr.list_unread_dm_chats(pub, limit=20)
    print(json.dumps(result, ensure_ascii=False, indent=2)[:8000])
    pub.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
