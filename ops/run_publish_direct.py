#!/usr/bin/env python3
"""Direct run_account_task for publish — blocks until login+publish or timeout."""
from __future__ import annotations

import os
import sys
import threading
import time

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, WORKSPACE)
os.environ.setdefault("DISPLAY", ":99")
os.environ.setdefault("PYTHONUNBUFFERED", "1")

PLATFORM, ACCOUNT_ID, TASK_ID = "xiaohongshu", "acc_default", "task_880b3f54"
TIMEOUT = int(os.environ.get("OPENCLAW_TASK_TIMEOUT", "600"))


def main() -> int:
    from skills.account_ops.dispatch import run_account_task
    from skills.account_ops.business import load_business
    from centers.tasks.task_log import query as query_logs

    ctx = {
        "platform": PLATFORM,
        "account_id": ACCOUNT_ID,
        "task_id": TASK_ID,
        "account_nickname": "xiaohongshu 默认号",
        "task_type": "publish",
        "config": {
            "name": "发表测试",
            "runtime": "server",
            "publish_mode": "test",
            "project_id": "content-creation",
            "project_name": "观徼科技推广内容创作",
            "execution_count": 1,
            "task_id": TASK_ID,
            "login_wait_timeout": 300,
        },
    }
    ctx.update(load_business(ctx))
    stop = threading.Event()
    ctx["stop_event"] = stop
    started_at = time.time()
    result_holder: dict = {}

    def _run() -> None:
        result_holder["result"] = run_account_task(ctx)

    th = threading.Thread(target=_run, daemon=True)
    th.start()

    seen: set[str] = set()
    while th.is_alive() and time.time() - started_at < TIMEOUT:
        logs = query_logs(platform=PLATFORM, account_id=ACCOUNT_ID, task_id=TASK_ID, limit=20).get("logs", [])
        for row in logs:
            ts = row.get("ts", "")
            if ts < time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started_at - 5)):
                continue
            key = ts + (row.get("message") or "")
            if key in seen:
                continue
            seen.add(key)
            phase = row.get("phase", "")
            print(f"[{ts[:19]}] {phase}: {row.get('message','')}", flush=True)
            extra = row.get("extra") or {}
            if extra.get("qr_file"):
                print(f"  >>> 扫码: http://115.190.121.4:8898/api/centers/account/qr?file={extra['qr_file']}", flush=True)
                print(f"  >>> 或账号中心任务日志查看二维码", flush=True)
        time.sleep(12)

    th.join(timeout=5)
    res = result_holder.get("result") or {"success": False, "error": "timeout or no result"}
    print("RESULT:", res, flush=True)
    return 0 if res.get("success") and not res.get("pending_manual") else 1


if __name__ == "__main__":
    raise SystemExit(main())
