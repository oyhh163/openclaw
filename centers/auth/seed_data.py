"""
数据初始化脚本：
1. 建立 admin + test 用户
2. 将所有无归属业务数据打上 owner: "test"
"""
import os
import json
import sys
import shutil

# 允许从 workspace 根导入
sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))

from centers.auth.users import init_users, list_users

WORKSPACE = os.path.expanduser("~/.openclaw/workspace")
DESKTOP = os.path.expanduser("~/Desktop")


def _backup(path):
    """做 .bak 备份"""
    if not os.path.isfile(path):
        return
    bak = path + ".bak"
    if not os.path.isfile(bak):
        shutil.copy2(path, bak)
        print(f"  🔹 已备份 → {bak}")


def tag_account_states():
    """给 account_states.json 打 owner 标签"""
    path = os.path.join(WORKSPACE, "centers", "accounts", "account_states.json")
    if not os.path.isfile(path):
        print("  ⏭️  account_states.json 不存在")
        return

    _backup(path)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    changed = False
    for plat, pdata in data.items():
        if "accounts" not in pdata:
            continue
        for acc_id, acc in pdata["accounts"].items():
            if "owner" not in acc:
                acc["owner"] = "test"
                changed = True

        # 平台级 daily_stats 也打 owner
        if "daily_stats" in pdata and "owner" not in pdata:
            pdata["owner"] = "test"
            changed = True

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  ✅ account_states.json — 所有记录已标记 owner=test")
    else:
        print(f"  ⏭️  account_states.json — 无需修改")


def tag_content_log():
    """给 content_log.json 打 owner 标签"""
    path = os.path.join(WORKSPACE, "centers", "content_log.json")
    if not os.path.isfile(path):
        print("  ⏭️  content_log.json 不存在")
        return

    _backup(path)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    changed = False
    if isinstance(data, list):
        for item in data:
            if "owner" not in item:
                item["owner"] = "test"
                changed = True
    elif isinstance(data, dict):
        if "owner" not in data:
            data["owner"] = "test"
            changed = True

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  ✅ content_log.json — 已标记 owner=test")
    else:
        print(f"  ⏭️  content_log.json — 无需修改")


def tag_operation_stats():
    """给 operation_stats.json 打 owner 标签"""
    path = os.path.join(WORKSPACE, "centers", "operation_stats.json")
    if not os.path.isfile(path):
        print("  ⏭️  operation_stats.json 不存在")
        return

    _backup(path)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    changed = False
    if "owner" not in data:
        data["owner"] = "test"
        changed = True
    if "platforms" in data and "owner" not in data["platforms"]:
        # platforms 级别也标记
        pass

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  ✅ operation_stats.json — 已标记 owner=test")
    else:
        print(f"  ⏭️  operation_stats.json — 无需修改")


def tag_projects():
    """给 projects.json 打 owner 标签"""
    path = os.path.join(WORKSPACE, "centers", "projects", "projects.json")
    if not os.path.isfile(path):
        print("  ⏭️  projects.json 不存在")
        return

    _backup(path)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    changed = False
    if isinstance(data, dict):
        for proj_id, proj in data.items():
            if "owner" not in proj:
                proj["owner"] = "test"
                changed = True

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  ✅ projects.json — 所有项目已标记 owner=test")
    else:
        print(f"  ⏭️  projects.json — 无需修改")


def tag_vocab():
    """给词库 JSON 打 owner 标签"""
    vocab_dir = os.path.join(WORKSPACE, "centers", "vocab")
    if not os.path.isdir(vocab_dir):
        print("  ⏭️  vocab 目录不存在")
        return

    for fname in os.listdir(vocab_dir):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(vocab_dir, fname)
        _backup(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        changed = False
        if "owner" not in data:
            data["owner"] = "test"
            changed = True
        if changed:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  ✅ vocab/{fname} — 已标记 owner=test")
        else:
            print(f"  ⏭️  vocab/{fname} — 无需修改")


def tag_realtime_data():
    """给实时数据打 owner 标签"""
    data_dir = os.path.join(DESKTOP, "销售话术")
    if not os.path.isdir(data_dir):
        print("  ⏭️  销售话术 目录不存在")
        return

    for root, dirs, files in os.walk(data_dir):
        for fname in files:
            if fname != "实时数据.json":
                continue
            path = os.path.join(root, fname)
            _backup(path)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                print(f"  ⚠️  无法解析 {path}")
                continue

            changed = False
            if "owner" not in data:
                data["owner"] = "test"
                changed = True

            # 如果有分类列表，每条记录也标记
            for key in ("high", "medium", "low", "possible", "logs"):
                items = data.get(key)
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict) and "owner" not in item:
                            item["owner"] = "test"
                            changed = True

            if changed:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                print(f"  ✅ {path} — 已标记 owner=test")
            else:
                print(f"  ⏭️  {path} — 无需修改")


def run(admin_password: str = "gougougouoleileiolei", test_password: str = "test1234gou"):
    """执行完整初始化"""
    print("=" * 60)
    print("🔐 运营系统鉴权初始化")
    print("=" * 60)

    # 1. 创建用户
    print("\n📋 创建用户...")
    ok, result = init_users(admin_password, test_password)
    if ok:
        print(f"  ✅ admin ID: {result['admin_id']}")
        print(f"  ✅ test  ID: {result['test_id']}")
        print(f"  🔑 admin 密码: {result['admin_password']}")
        print(f"  🔑 test  密码: {result['test_password']}")
    else:
        print(f"  ⏭️  {result}")

    # 2. 标记数据
    print("\n📦 标记业务数据归属...")
    tag_account_states()
    tag_content_log()
    tag_operation_stats()
    tag_projects()
    tag_vocab()
    tag_realtime_data()

    print("\n" + "=" * 60)
    print("✅ 初始化完成")
    print("=" * 60)

    # 列出已有用户
    print("\n👥 系统用户:")
    for u in list_users():
        print(f"   - {u['username']} ({u['role']}) [{u['status']}]")
    print()


if __name__ == "__main__":
    run()
