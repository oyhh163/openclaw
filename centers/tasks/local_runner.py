#!/usr/bin/env python3
"""
本地任务执行器（Mac）
====================
轮询并执行账号中心里 runtime=local 的任务（本机 Chrome）。

推荐流程:
  1. 终端 A: 启动看板  bash ops/centers-8898.sh start
  2. 账号中心创建任务，运行环境选「本地 Mac」，点「开始运行」
  3. 终端 B: bash ops/run-local-tasks.sh

单次执行某任务:
  python3 centers/tasks/local_runner.py run \\
    --platform xiaohongshu --account-id acc_default --task-id task_xxx

环境变量:
  OPENCLAW_WORKSPACE   工作区路径（默认 ~/.openclaw/workspace）
  OPENCLAW_LOCAL_STANDALONE=1  直接读写本地 account_states（默认开启）
  OPENCLAW_LOCAL_POLL  轮询间隔秒（默认 6）
"""

from __future__ import annotations

import argparse
import os
import sys
import time

def _detect_workspace() -> str:
    env = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
    if env:
        return os.path.expanduser(env)
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", ".."))


WORKSPACE = _detect_workspace()
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

os.environ.setdefault("OPENCLAW_NODE", "local")
os.environ.setdefault("OPENCLAW_LOCAL_STANDALONE", "1")

POLL_SEC = float(os.environ.get("OPENCLAW_LOCAL_POLL", "6"))


def cmd_poll(engine, once: bool) -> int:
    if once:
        stats = engine.poll_once()
        n = stats.get("started", 0)
        print(f"[local_runner] poll once: started={n}", flush=True)
        return 0
    print(
        f"[local_runner] mode={engine.mode} workspace={WORKSPACE} poll={POLL_SEC}s",
        flush=True,
    )
    print("[local_runner] 在账号中心创建「本地 Mac」任务后，在此终端保持运行即可", flush=True)
    while True:
        try:
            stats = engine.poll_once()
            if stats.get("started"):
                print(f"[local_runner] started {stats['started']} task(s)", flush=True)
        except KeyboardInterrupt:
            print("\n[local_runner] 已退出", flush=True)
            return 0
        except Exception as e:
            print(f"[local_runner] poll error: {e}", flush=True)
        time.sleep(POLL_SEC)


def cmd_run(engine, args) -> int:
    ok, reason = engine.run_task(
        args.platform,
        args.account_id,
        args.task_id,
        wait=args.wait,
        wait_timeout=args.timeout,
    )
    if ok:
        print(f"[local_runner] 已启动: {args.task_id}", flush=True)
        if args.wait:
            print("[local_runner] 执行结束或超时", flush=True)
        return 0
    print(f"[local_runner] 未启动: {reason}", flush=True)
    return 1


def cmd_status(engine) -> int:
    import json

    print(json.dumps(engine.status(), ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    from centers.tasks.local_engine import LocalTaskEngine

    parser = argparse.ArgumentParser(description="OpenClaw 本地任务执行器")
    sub = parser.add_subparsers(dest="command")

    p_poll = sub.add_parser("poll", help="轮询本地任务（默认）")
    p_poll.add_argument("--once", action="store_true", help="只轮询一次后退出")

    p_run = sub.add_parser("run", help="立即执行指定本地任务")
    p_run.add_argument("--platform", required=True)
    p_run.add_argument("--account-id", required=True)
    p_run.add_argument("--task-id", required=True)
    p_run.add_argument("--wait", action="store_true", help="等待任务线程结束")
    p_run.add_argument("--timeout", type=float, default=3600.0)

    sub.add_parser("status", help="打印本地执行器与任务状态")

    parser.add_argument("--standalone", action="store_true", help="读写本地 account_states")
    parser.add_argument("--remote", action="store_true", help="经 OPENCLAW_SERVER 同步任务状态")

    parser.set_defaults(command="poll")
    args = parser.parse_args()
    if args.standalone:
        os.environ["OPENCLAW_LOCAL_STANDALONE"] = "1"
    if args.remote:
        os.environ["OPENCLAW_LOCAL_STANDALONE"] = "0"

    mode = "remote" if os.environ.get("OPENCLAW_LOCAL_STANDALONE") in ("0", "false") else "standalone"
    engine = LocalTaskEngine(mode=mode)

    if args.command == "run":
        return cmd_run(engine, args)
    if args.command == "status":
        return cmd_status(engine)
    once = getattr(args, "once", False)
    return cmd_poll(engine, once)


if __name__ == "__main__":
    raise SystemExit(main())
