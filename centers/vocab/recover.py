#!/usr/bin/env python3
"""词库恢复工具 · 基于 SQLite 审计日志"""
import json
import sys

from centers.vocab import db as _vdb
from centers.vocab import VocabCenter


def cmd_list():
    entries = _vdb.list_audit()
    print(f"📋 共 {len(entries)} 条操作记录\n")
    for e in entries:
        print(f"  #{e.get('id','?')}  [{e.get('time','?')}]  {e.get('action','?')}")
        print(f"   词库: {e.get('vocab_id','?')}  来源: {e.get('source','?')}")
        print(f"   备注: {e.get('note','')}\n")


def cmd_log(vocab_id):
    entries = _vdb.list_audit(vocab_id)
    print(f"📋 词库「{vocab_id}」相关操作 {len(entries)} 条\n")
    for e in entries:
        print(f"  #{e.get('id')}  [{e.get('time')}]  {e.get('action')}")
        print(f"   {e.get('note','')}\n")


def cmd_lost():
    current = set(_vdb.list_vocab_ids())
    deleted = []
    for e in _vdb.list_audit():
        if e.get("action") == "delete" and e.get("vocab_id") not in current:
            deleted.append(e.get("vocab_id"))
    deleted = sorted(set(deleted))
    if not deleted:
        print("✅ 未发现已删除且未恢复的词库")
        return
    print("⚠️ 以下词库曾被删除，可尝试 recover：")
    for vid in deleted:
        print(" ", vid)


def cmd_status():
    ids = _vdb.list_vocab_ids()
    print(f"📊 当前词库 {len(ids)} 个（SQLite: {_vdb.db_path()}）")
    for vid in ids:
        v = _vdb.get_vocab(vid) or {}
        print(f"  · {vid}  {v.get('name', '')}")


def cmd_recover(vocab_id, entry_id=None):
    vc = VocabCenter()
    r = vc.recover(vocab_id)
    print(json.dumps(r, ensure_ascii=False, indent=2))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "list":
        cmd_list()
    elif cmd == "log" and len(sys.argv) > 2:
        cmd_log(sys.argv[2])
    elif cmd == "lost":
        cmd_lost()
    elif cmd == "status":
        cmd_status()
    elif cmd == "recover" and len(sys.argv) > 2:
        cmd_recover(sys.argv[2])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
