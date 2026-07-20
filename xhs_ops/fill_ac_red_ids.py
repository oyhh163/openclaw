#!/usr/bin/env python3
"""
中央空调看板 · 小红书号(red_id)补充工具 v1.0
============================================
功能：从实时数据JSON中找出缺少red_id（小红书号）的条目，
      通过CDP连接Chrome，导航到用户主页从__INITIAL_STATE__提取red_id并回填。

用法：
  python3 fill_ac_red_ids.py              # 补充50条（默认）
  python3 fill_ac_red_ids.py --all        # 补充全部
  python3 fill_ac_red_ids.py --max=100    # 补充100条
  python3 fill_ac_red_ids.py --dry-run    # 只看数量，不执行
  python3 fill_ac_red_ids.py --force      # 所有条目重新获取（包括已有red_id的）
  python3 fill_ac_red_ids.py --status     # 只看统计状态

Chrome端口：自动检测 18800 → 9222 回退
"""

import sys, os, json, time, random, urllib.request
from datetime import datetime

# ---------- 优先使用平台模块 ----------
_PLATFORM_DIR = os.path.join(os.path.dirname(__file__), "..", "platforms", "xiaohongshu")
if os.path.exists(os.path.join(_PLATFORM_DIR, "config.py")):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from platforms.xiaohongshu.config import CONFIG
    CONFIG.load()
    REALTIME_JSON = CONFIG.data_file("realtime_json")
    DEFAULT_PORTS = CONFIG.get("chrome.ports", [18800, 9222])
    DEFAULT_MAX = CONFIG.get("fill_red_ids.max_per_run", 50)
else:
    # 回退到硬编码（无平台模块场景）
    _SCRIPTS_DIR = os.path.join(os.path.dirname(__file__), "..", "skills", "xiaohongshuskills", "scripts")
    if _SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, _SCRIPTS_DIR)
    REALTIME_JSON = os.path.expanduser("~/Desktop/销售话术/中央空调/实时数据.json")
    DEFAULT_MAX = 50
    DEFAULT_PORTS = [18800, 9222]

# ---------- 工具函数 ----------

def load_data():
    if os.path.exists(REALTIME_JSON):
        with open(REALTIME_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_data(data):
    with open(REALTIME_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def human_delay(a=2, b=5):
    time.sleep(random.uniform(a, b))

def short_delay():
    time.sleep(random.uniform(0.8, 2.0))

# ---------- Chrome CDP 操作 ----------

def get_tab_list(port):
    try:
        existing = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read())
        return [p for p in existing if p.get("type") == "page" and "sw.js" not in p.get("url", "")]
    except Exception as e:
        return []

def create_temp_tab(port):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new", method="PUT")
    resp = json.loads(urllib.request.urlopen(req, timeout=10).read())
    return resp["id"], resp

def close_tab_by_id(tab_id, port):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/close/{tab_id}", method="PUT")
        urllib.request.urlopen(req, timeout=5)
        return True
    except:
        return False

def detect_chrome_port():
    """自动检测可用的Chrome CDP端口"""
    for port in DEFAULT_PORTS:
        if get_tab_list(port):
            return port
    return None

def check_login(tabs, port):
    """检查是否有已登录小红书账号的标签页"""
    from cdp_publish import XiaohongshuPublisher
    from websockets.sync import client as ws_client
    for tab in tabs:
        tab_id = tab["id"]
        try:
            p = XiaohongshuPublisher()
            p.ws = ws_client.connect(f"ws://127.0.0.1:{port}/devtools/page/{tab_id}", timeout=10)
            p._msg_id = 0
            p._send("Page.enable")
            cookie = p._evaluate("document.cookie")
            p.disconnect()
            if isinstance(cookie, str) and "a1=" in cookie:
                return True
        except:
            continue
    return False

# ---------- 核心：提取 red_id ----------

def extract_red_id(publisher, user_id):
    """
    导航到用户主页，从 __INITIAL_STATE__.user.userPageData.basicInfo.redId 提取。
    采用方案：
      方案1: userPageData._rawValue.basicInfo.redId（最可靠）
      方案2: userInfo._rawValue.redId
    """
    profile_url = f"https://www.xiaohongshu.com/user/profile/{user_id}"
    try:
        publisher._navigate(profile_url)
        human_delay(3, 7)

        # 确认导航成功（没被重定向）
        cur_url = publisher._evaluate("window.location.href") or ""
        if "user/profile" not in cur_url and "profile" not in cur_url:
            return None

        script = """(() => {
    const s = window.__INITIAL_STATE__;
    if (!s || !s.user) return null;
    // 方案1: userPageData.basicInfo.redId（实测有效）
    try {
        const upd = s.user.userPageData;
        if (upd) {
            const raw = upd._rawValue || upd;
            if (raw && raw.basicInfo && raw.basicInfo.redId) {
                return raw.basicInfo.redId;
            }
        }
    } catch(e) {}
    // 方案2: userInfo._rawValue.redId
    try {
        const ui = s.user.userInfo;
        if (ui && ui._rawValue && ui._rawValue.redId) {
            return ui._rawValue.redId;
        }
    } catch(e) {}
    return null;
})()"""
        raw = publisher._evaluate(script)
        return raw if raw else None
    except Exception as e:
        return None

# ---------- 主要逻辑 ----------

def run_fill(dry_run=False, force=False, max_users=DEFAULT_MAX, data_ref=None, no_stdout_title=False):
    """
    核心函数 — 补充小红书号(red_id)
    
    参数:
      dry_run: 只看统计不执行
      force: 强制重新获取所有
      max_users: 最多处理条数 (0=全部)
      data_ref: 内存数据引用（被其他模块调用时传入，省去从文件读取）
      no_stdout_title: 作为子任务时不打印大标题
    """
    if data_ref is not None:
        data = data_ref
    else:
        data = load_data()
    
    if not data:
        print("❌ 实时数据JSON为空或不存在")
        return
    
    if not no_stdout_title:
        print(f"\n{'='*50}")
        print(f"📊 实时数据状态")

    # 收集需要补充的条目（按 user_id 去重，避免同一个人反复翻页）
    categories = ["high", "medium", "low", "possible"]
    seen_uids = set()
    targets = []  # (cat, u) 保留第一个出现的引用
    for cat in categories:
        for u in data.get(cat, []):
            uid = u.get("user_id", "")
            if not uid:
                continue
            if force or (not u.get("red_id") and uid not in seen_uids):
                if not u.get("red_id") or not force:  # 按force决定是否跳过已有
                    targets.append((cat, u))
                    seen_uids.add(uid)
    
    # 补充：已经补过的条目（同一user_id在别的类别）也同步已有值
    # 例如：high里有张三(red_id=123)，possible里也有张三(red_id=空)→需要同步
    # 这一步在上面的逻辑里已经处理了（seen标记跳过），但要同步已有red_id
    uid_red_map = {}
    for cat in categories:
        for u in data.get(cat, []):
            if u.get("red_id") and u.get("user_id"):
                uid_red_map[u["user_id"]] = u["red_id"]
    
    # 对未标记也补不上来的条目，先尝试用已有数据填充
    for cat in categories:
        for u in data.get(cat, []):
            uid = u.get("user_id", "")
            if not u.get("red_id") and uid in uid_red_map:
                u["red_id"] = uid_red_map[uid]

    # 重新统计
    targets = []
    seen_uids.clear()
    for cat in categories:
        for u in data.get(cat, []):
            uid = u.get("user_id", "")
            if not uid or uid in seen_uids:
                continue
            if force or not u.get("red_id"):
                targets.append((cat, u))
                seen_uids.add(uid)

    # 统计状态
    total_all = sum(len(data.get(c, [])) for c in categories)
    total_done = sum(1 for c in categories for x in data.get(c, []) if x.get("red_id"))
    total_missing = len(targets)

    print(f"\n{'='*50}")
    print(f"{'📊 实时数据状态' if not no_stdout_title else '🧩 子任务：补全 red_id'}")
    print(f"   总条目: {total_all}")
    print(f"   已有red_id: {total_done}")
    print(f"   去重后待处理: {total_missing}")
    print(f"{'='*50}\n")

    if not targets:
        print("✅ 所有用户已有 red_id，无需补充")
        return

    if dry_run or "--status" in sys.argv:
        cat_counts = {}
        for cat, _ in targets:
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
        for cat, cnt in sorted(cat_counts.items()):
            print(f"   [{cat}] 缺 {cnt} 条")
        print(f"\n若要执行补充，运行: python3 fill_ac_red_ids.py")
        return

    # 按高→低优先级排序（高意向优先）
    priority_order = {"high": 0, "medium": 1, "possible": 2, "low": 3}
    targets.sort(key=lambda t: priority_order.get(t[0], 99))

    if max_users > 0 and len(targets) > max_users:
        targets = targets[:max_users]
    print(f"🔍 本次处理: {len(targets)} 条（按意向优先级）\n")

    # ---- 连接Chrome ----
    port = detect_chrome_port()
    if not port:
        print("❌ Chrome 未运行，CDP 端口不可用（检查 18800 / 9222）。")
        print("   请先启动 Chrome（带 --remote-debugging-port=18800）")
        return

    print(f"📡 Chrome 端口: {port}")

    tabs = get_tab_list(port)
    if not check_login(tabs, port):
        print("❌ 未检测到已登录小红书。请先手动登录后再运行。")
        return

    # ---- 创建临时标签页 ----
    temp_id, temp_info = create_temp_tab(port)
    print(f"🆕 标签页已创建...")

    from cdp_publish import XiaohongshuPublisher
    from websockets.sync import client as ws_client

    publisher = XiaohongshuPublisher()
    publisher.ws = ws_client.connect(temp_info["webSocketDebuggerUrl"], timeout=20)
    publisher._msg_id = 0
    publisher._send("Page.enable")
    short_delay()

    # 先导航到小红书首页初始化
    publisher._navigate("https://www.xiaohongshu.com/explore")
    human_delay(4, 8)

    # ---- 逐条补充 ----
    success_count = 0
    skip_count = 0

    for idx, (cat, u) in enumerate(targets):
        user_id = u.get("user_id", "")
        nickname = u.get("nickname", "?")
        
        print(f"[{idx+1}/{len(targets)}] @{nickname}  ", end="", flush=True)

        red_id = extract_red_id(publisher, user_id)
        if red_id:
            u["red_id"] = red_id
            # 同步写入所有同 user_id 的条目
            for c in categories:
                for entry in data.get(c, []):
                    if entry.get("user_id") == user_id and not entry.get("red_id"):
                        entry["red_id"] = red_id
            print(f"✅ {red_id}")
            success_count += 1
        else:
            u["red_id"] = ""
            print("⏭️")
            skip_count += 1

        # 休息策略
        remaining = len(targets) - idx - 1
        if remaining > 0 and (idx + 1) % 5 == 0:
            rest = random.uniform(5, 10)
            print(f"  ⏸️ 已处理 {idx+1}/{len(targets)}，休息 {rest:.0f}s 后继续...")
            time.sleep(rest)
        elif remaining > 0:
            short_delay()

    # ---- 保存 ----
    data["lastUpdate"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_data(data)

    print(f"\n{'='*50}")
    print(f"📊 补充完成")
    print(f"   ✅ 成功: {success_count} 条")
    print(f"   ⏭️ 跳过: {skip_count} 条")
    print(f"   📁 已保存: {REALTIME_JSON}")

    # ---- 清理 ----
    try:
        publisher.disconnect()
    except:
        pass
    close_tab_by_id(temp_id, port)

    print(f"\n🌐 刷新看板即可看到更新（F5）")
    print(f"   http://localhost:8899/看板.html")

if __name__ == "__main__":
    max_n = DEFAULT_MAX
    force = False
    dry_run = False

    args = [a.lower() for a in sys.argv[1:]]
    if "--status" in args or "-s" in args:
        dry_run = True
    if "--dry-run" in args or "--dry" in args:
        dry_run = True
    if "--force" in args:
        force = True
    if "--all" in args:
        max_n = 0  # 0 = 不限制
    for i, a in enumerate(sys.argv):
        if a.startswith("--max="):
            max_n = int(a.split("=")[1])

    run_fill(dry_run=dry_run, force=force, max_users=max_n)
