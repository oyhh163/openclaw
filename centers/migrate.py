#!/usr/bin/env python3
"""OpenClaw 数据迁移 CLI — JSON → SQLite"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime

WORKSPACE = os.environ.get("OPENCLAW_WORKSPACE", os.path.expanduser("~/.openclaw/workspace"))
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

ARCHIVE = os.path.join(os.path.expanduser("~/.openclaw/data"), "archive")


def _archive(path: str) -> None:
    if not os.path.isfile(path):
        return
    os.makedirs(ARCHIVE, exist_ok=True)
    base = os.path.basename(path)
    dst = os.path.join(ARCHIVE, f"{base}.{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(path, dst)
    print(f"  archived -> {dst}")


def migrate_accounts(dry_run: bool = False) -> int:
    from centers.accounts import db as adb
    src = os.path.join(WORKSPACE, "centers", "accounts", "account_states.json")
    stats = os.path.join(WORKSPACE, "centers", "operation_stats.json")
    if dry_run:
        print(f"[dry-run] accounts from {src}")
        return 0
    n = adb.migrate_from_json(src)
    if adb.get_operation_stats() is None:
        adb.migrate_operation_stats_from_json(stats)
    print(f"  accounts: {n} platforms")
    return n


def migrate_auth(dry_run: bool = False) -> int:
    from centers.auth import db as udb
    src = os.path.join(WORKSPACE, "centers", "auth", "users.json")
    if dry_run:
        print(f"[dry-run] auth from {src}")
        return 0
    n = udb.migrate_from_json(src)
    print(f"  users: {n}")
    return n


def migrate_projects(dry_run: bool = False) -> int:
    from centers.projects import db as pdb
    src = os.path.join(WORKSPACE, "centers", "projects", "projects.json")
    if dry_run:
        print(f"[dry-run] projects from {src}")
        return 0
    n = pdb.migrate_from_json(src)
    print(f"  projects: {n}")
    return n


def migrate_content(dry_run: bool = False) -> int:
    from centers.content import db as cdb
    src = os.path.join(WORKSPACE, "centers", "content_log.json")
    if dry_run:
        print(f"[dry-run] content from {src}")
        return 0
    n = cdb.migrate_from_json(src)
    print(f"  content records: {n}")
    return n


def migrate_intent_imports(dry_run: bool = False) -> int:
    from centers.intent import db as idb
    imports_dir = os.path.join(WORKSPACE, "centers", "intent", "imports")
    if dry_run:
        print(f"[dry-run] intent imports from {imports_dir}")
        return 0
    if hasattr(idb, "migrate_imports_from_dir"):
        n = idb.migrate_imports_from_dir(imports_dir)
        print(f"  intent imports: {n}")
        return n
    print("  intent imports: skip (no migrate fn)")
    return 0


MODULES = {
    "accounts": migrate_accounts,
    "auth": migrate_auth,
    "projects": migrate_projects,
    "content": migrate_content,
    "intent-imports": migrate_intent_imports,
}


def main() -> int:
    p = argparse.ArgumentParser(description="OpenClaw JSON → SQLite migration")
    p.add_argument("--module", choices=list(MODULES.keys()) + ["all"], default="all")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    mods = list(MODULES.keys()) if args.module == "all" else [args.module]
    print("OpenClaw migrate", "DRY-RUN" if args.dry_run else "LIVE")
    for m in mods:
        print(f"== {m} ==")
        MODULES[m](dry_run=args.dry_run)
    if not args.dry_run:
        print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
