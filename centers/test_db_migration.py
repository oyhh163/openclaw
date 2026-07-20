#!/usr/bin/env python3
"""DB 化冒烟测试"""
import os, sys
WORK = os.path.expanduser("~/.openclaw/workspace")
sys.path.insert(0, WORK)
os.chdir(WORK)

errors = []

def check(name, fn):
    try:
        fn()
        print(f"PASS {name}")
    except Exception as e:
        print(f"FAIL {name}: {e}")
        errors.append(name)

def test_accounts():
    from centers.accounts import db as adb
    from centers.accounts.center import AccountCenter
    adb.init_db()
    states = adb.load_states()
    assert isinstance(states, dict) and len(states) >= 1
    ac = AccountCenter()
    assert ac._states
    st = ac.status()
    assert isinstance(st, (dict, str))

def test_auth():
    from centers.auth import db as udb
    from centers.auth import users
    udb.init_db()
    allu = udb.load_all()
    assert len(allu) >= 1
    listed = users.list_users()
    assert len(listed) >= 1

def test_projects():
    from centers.projects import db as pdb
    from centers.projects.center import ProjectCenter
    pdb.init_db()
    pc = ProjectCenter()
    assert isinstance(pc.list_projects(), list)

def test_content():
    from centers.content import db as cdb
    cdb.init_db()
    recs = cdb.load_records()
    assert isinstance(recs, list)

def test_intent():
    from centers.intent import db as idb
    from centers.intent.center import IntentCenter
    idb.init_db()
    ic = IntentCenter()
    camps = ic.list_campaigns()
    assert len(camps) >= 1
    cid = camps[0]["id"]
    data = ic.get_realtime_data(cid)
    assert isinstance(data, dict)

def test_vocab():
    from centers.vocab import VocabCenter
    vc = VocabCenter()
    ids = [x.get("id") if isinstance(x, dict) else x for x in vc.list()]
    assert len(ids) >= 1
    assert vc.load(ids[0])

def test_operation_stats():
    from centers.accounts import db as adb
    adb.init_db()
    stats = adb.get_operation_stats()
    assert stats is None or isinstance(stats, dict)

check("accounts", test_accounts)
check("auth", test_auth)
check("projects", test_projects)
check("content", test_content)
check("intent", test_intent)
check("vocab", test_vocab)
check("operation_stats", test_operation_stats)

if errors:
    print("FAILED:", errors)
    raise SystemExit(1)
print("ALL TESTS PASSED")
