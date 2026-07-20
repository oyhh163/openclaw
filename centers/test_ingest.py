#!/usr/bin/env python3
import os, sys
sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
os.chdir(os.path.expanduser("~/.openclaw/workspace"))

from centers.intent import ingest, db as idb

cid = "camp_test_ingest"
sid = "douyin"
idb.init_db()
# cleanup test rows
with idb._LOCK, idb._conn() as c:
    c.execute("DELETE FROM intent_leads WHERE campaign_id=?", (cid,))
    c.execute("DELETE FROM intent_runs WHERE campaign_id=?", (cid,))

lead = {"user_id": "u_test", "username": "测试", "content": "想贷款", "ai_score": 70, "video_id": "v1"}
ingest.persist_lead(cid, sid, "high", lead, platform="douyin", push_remote=False)
snap = ingest.douyin_payload_to_realtime({
    "status": "running", "high": [lead], "medium": [], "low": [],
    "progress": {"highCount": 1, "highTarget": 100},
})
ingest.persist_snapshot(cid, sid, snap, platform="douyin")

data = idb.load_realtime(cid, sid)
assert data and len(data.get("high") or []) >= 1
row = idb._conn().__enter__()  # bad
print("PASS ingest roundtrip")
with idb._LOCK, idb._conn() as c:
    c.execute("DELETE FROM intent_leads WHERE campaign_id=?", (cid,))
    c.execute("DELETE FROM intent_runs WHERE campaign_id=?", (cid,))
