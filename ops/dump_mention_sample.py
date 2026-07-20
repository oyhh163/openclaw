#!/usr/bin/env python3
"""Dump one mention item from live Chrome session."""
import json
import os
import sys

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, os.path.join(WORKSPACE, "skills", "xiaohongshuskills", "scripts"))
sys.path.insert(0, WORKSPACE)

from cdp_publish import XiaohongshuPublisher
from platforms.xiaohongshu.passive_reply import (
    _extract_comment_id_from_mention,
    _extract_note_from_mention,
)

port = int(os.environ.get("CDP_PORT", "9238"))
pub = XiaohongshuPublisher(port=port, account_name="xiaohongshu_默认号")
pub.connect(reuse_existing_tab=True)
pub._navigate("https://www.xiaohongshu.com/notification")
pub._sleep(2.5, minimum_seconds=1.0)
payload = pub._fetch_notification_mentions_via_page()
if not payload:
    payload = pub.get_notification_mentions(wait_seconds=12)
items = (payload or {}).get("items") or []
print("count", len(items))
for it in items[:3]:
    nid, tok = _extract_note_from_mention(it)
    cid = _extract_comment_id_from_mention(it)
    print("---")
    print("note_id", nid)
    print("xsec", (tok or "")[:80])
    print("comment_id", cid)
    print(json.dumps(it, ensure_ascii=False)[:1500])
