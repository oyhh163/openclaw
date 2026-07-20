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
    from skills.account_ops.browser_session import create_xhs_publisher, find_cdp_port_for_account
    from skills.account_ops.browser_verify import reconnect_publisher_to_tab, scan_tabs_for_login
    from platforms.xiaohongshu import passive_reply as pr

    port = find_cdp_port_for_account(ACCOUNT) or PORT
    print("cdp_port", port, flush=True)
    pub = create_xhs_publisher(ACCOUNT, port=port)
    pub.connect(reuse_existing_tab=True)
    scan = scan_tabs_for_login(port)
    print("login", scan.get("logged_in"), (scan.get("url") or "")[:80])
    if scan.get("tab_id"):
        reconnect_publisher_to_tab(pub, port, scan["tab_id"])

    result = pr.list_unread_dm_chats(pub, limit=20)
    print(json.dumps(result, ensure_ascii=False, indent=2)[:8000])
    pub.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
