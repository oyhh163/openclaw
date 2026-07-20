#!/usr/bin/env python3
"""Trigger publish task and poll logs until done or timeout."""
from __future__ import annotations

import json
import os
import sys
import time

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, WORKSPACE)
os.environ.setdefault("DISPLAY", ":99")
os.environ.setdefault("PYTHONUNBUFFERED", "1")

PLATFORM, ACCOUNT_ID, TASK_ID = "xiaohongshu", "acc_default", "task_880b3f54"
POLL = 20
MAX_WAIT = int(os.environ.get("OPENCLAW_PUBLISH_POLL_MAX", "600"))


def main() -> int:
    from centers.accounts.center import get_account_center
    from centers.tasks.runner import get_task_runner
    from centers.tasks.task_log import query as query_logs

    ac = get_account_center()
    ac.toggle_task(PLATFORM, ACCOUNT_ID, TASK_ID, True)
    acc = ac.get_account(PLATFORM, ACCOUNT_ID) or {}
    task = (acc.get("tasks") or {}).get(TASK_ID)
    if not task:
        print("[ERROR] task missing")
        return 1

    runner = get_task_runner(ac)
    started, reason = runner.try_run(PLATFORM, ACCOUNT_ID, TASK_ID, task)
    print(f"[trigger] started={started} reason={reason}")

    seen = set()
    deadline = time.time() + MAX_WAIT
    while time.time() < deadline:
        logs = query_logs(platform=PLATFORM, account_id=ACCOUNT_ID, task_id=TASK_ID, limit=30).get("logs", [])
        for row in reversed(logs):
            key = row.get("ts", "") + row.get("message", "")
            if key in seen:
                continue
            seen.add(key)
            phase = row.get("phase", "")
            msg = row.get("message", "")
            print(f"[{row.get('ts','')[:19]}] {phase}: {msg}")
            extra = row.get("extra") or {}
            if extra.get("qr_file"):
                print(f"  QR: /api/centers/account/qr?file={extra['qr_file']}")
            if phase in ("done", "failed") and phase != "publish":
                if "发表" in msg or "发布" in msg or phase == "failed":
                    return 0 if row.get("level") != "error" else 2
            if extra.get("result", {}).get("note_link"):
                print("SUCCESS", extra["result"]["note_link"])
                return 0

        st = runner.status()
        running = [x for x in st.get("running", []) if x.get("task_id") == TASK_ID]
        if not running and len(seen) > 3:
            print("[trigger] task no longer running")
            break
        time.sleep(POLL)

    print("[trigger] timeout waiting for publish")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
