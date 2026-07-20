"""
小红书平台 · 补全用户小红书号(red_id) — 子任务
=================================================
作为采集任务的后续步骤调用，也可独立运行。

被主任务调用：
  from platforms.xiaohongshu.tasks.fill_red_ids import run_fill
  run_fill(data_ref=data_dict, no_stdout_title=True, max_users=50)

独立运行：
  python3 fill_red_ids.py --dry-run
  python3 fill_red_ids.py --max=50
"""

import sys, os, json, time, random, urllib.request
from datetime import datetime

# 加入平台模块路径
_PLATFORM_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..")
if _PLATFORM_DIR not in sys.path:
    sys.path.insert(0, _PLATFORM_DIR)

from platforms.xiaohongshu.chrome import (
    get_tab_list, create_temp_tab, close_tab_by_id,
    detect_port, human_delay, short_delay
)
from platforms.xiaohongshu.config import CONFIG

# 从配置中心读取
CONFIG.load()
REALTIME_JSON = CONFIG.data_file("realtime_json")
XHS_PORTS = CONFIG.get("chrome.ports", [18800, 9222])
DEFAULT_MAX = CONFIG.get("fill_red_ids.max_per_run", 50)
EXTRACT_SCRIPT = CONFIG.get("fill_red_ids.extract_script")

# ----- 数据读写 -----

def load_data():
    if os.path.exists(REALTIME_JSON):
        with open(REALTIME_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_data(data):
    with open(REALTIME_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ----- 核心：提取 red_id -----

def _extract(publisher, user_id):
    """导航到用户主页，从 __INITIAL_STATE__ 提取 red_id"""
    profile_url = f"https://www.xiaohongshu.com/user/profile/{user_id}"
    try:
        publisher._navigate(profile_url)
        human_delay(3, 7)
        
        # 确认导航成功
        cur_url = publisher._evaluate("window.location.href") or ""
        if "user/profile" not in cur_url:
            return None
        
        script = EXTRACT_SCRIPT
        raw = publisher._evaluate(script)
        return raw if raw else None
    except:
        return None

# ----- 主逻辑 -----

def run_fill(dry_run=False, force=False, max_users=DEFAULT_MAX, data_ref=None, no_stdout_title=False):
    """
    核心函数 — 补充小红书号(red_id)
    
    参数:
      dry_run: 只看统计不执行
      force: 强制重新获取所有
      max_users: 最多处理条数 (0=全部)
      data_ref: 内存数据引用（被其他模块调用时传入）
      no_stdout_title: 作为子任务时不打印大标题
    """
    data = data_ref if data_ref is not None else load_data()
    if not data:
        print("❌ 数据为空或不存在")
        return

    categories = ["high", "medium", "low", "possible"]
    
    # 预处理：先去重同步已有red_id
    uid_red_map = {}
    for cat in categories:
        for u in data.get(cat, []):
            if u.get("red_id") and u.get("user_id"):
                uid_red_map[u["user_id"]] = u["red_id"]
    
    for cat in categories:
        for u in data.get(cat, []):
            uid = u.get("user_id", "")
            if not u.get("red_id") and uid in uid_red_map:
                u["red_id"] = uid_red_map[uid]
    
    # 统计待处理
    seen_uids = set()
    targets = []
    for cat in categories:
        for u in data.get(cat, []):
            uid = u.get("user_id", "")
            if not uid or uid in seen_uids:
                continue
            if force or not u.get("red_id"):
                targets.append((cat, u))
                seen_uids.add(uid)

    total_all = sum(len(data.get(c, [])) for c in categories)
    total_done = sum(1 for c in categories for x in data.get(c, []) if x.get("red_id"))
    total_missing = len(targets)

    print(f"\n{'='*50}")
    print(f"{'📊' if not no_stdout_title else '🧩'} 小红书 · 补全 red_id")
    print(f"   总条目: {total_all} | 已有: {total_done} | 待处理: {total_missing}")
    print(f"{'='*50}\n")

    if not targets:
        print("✅ 所有用户已有 red_id，无需补充")
        return

    if dry_run:
        for cat, cnt in sorted({c: sum(1 for t in targets if t[0]==c) for c in categories}.items()):
            print(f"   [{cat}] 缺 {cnt} 条")
        return

    # 按高→低优先级排序
    priority = {"high": 0, "medium": 1, "possible": 2, "low": 3}
    targets.sort(key=lambda t: priority.get(t[0], 99))
    if max_users > 0 and len(targets) > max_users:
        targets = targets[:max_users]
    print(f"🔍 本次处理: {len(targets)} 条\n")

    # ---- 连接 Chrome ----
    port = detect_port(XHS_PORTS)
    if not port:
        print("❌ Chrome 未运行（检查端口）")
        return
    
    print(f"📡 Chrome 端口: {port}")
    
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", 
                                         "skills", "xiaohongshuskills", "scripts"))
        from cdp_publish import XiaohongshuPublisher
        from websockets.sync import client as ws_client
        
        # 检查登录
        tabs = get_tab_list(port)
        logged_in = False
        for tab in tabs:
            try:
                ws = ws_client.connect(f"ws://127.0.0.1:{port}/devtools/page/{tab['id']}", timeout=10)
                msg_id = [0]
                def _cmd(m, p=None):
                    msg_id[0] += 1
                    ws.send(json.dumps({"id": msg_id[0], "method": m, "params": p or {}}))
                    while True:
                        r = json.loads(ws.recv(timeout=10))
                        if "id" in r and r["id"] == msg_id[0]:
                            return r.get("result", {})
                _cmd("Page.enable")
                r = _cmd("Runtime.evaluate", {"expression": "document.cookie", "returnByValue": True})
                cookie = (r.get("result") or {}).get("value", "")
                ws.close()
                if isinstance(cookie, str) and "a1=" in cookie:
                    logged_in = True
                    break
            except:
                continue
        
        if not logged_in:
            print("❌ 未登录小红书，请先手动登录")
            return
    except:
        print("❌ 无法连接 Chrome")
        return

    # ---- 创建临时标签页 ----
    _, temp_info = create_temp_tab(port)
    
    publisher = XiaohongshuPublisher()
    publisher.ws = ws_client.connect(temp_info["webSocketDebuggerUrl"], timeout=20)
    publisher._msg_id = 0
    publisher._send("Page.enable")
    short_delay()
    
    # 初始化导航
    publisher._navigate("https://www.xiaohongshu.com/explore")
    human_delay(4, 8)

    # ---- 逐条补充 ----
    success_count = 0
    skip_count = 0

    for idx, (cat, u) in enumerate(targets):
        user_id = u.get("user_id", "")
        nickname = u.get("nickname", "?")
        print(f"[{idx+1}/{len(targets)}] @{nickname}  ", end="", flush=True)

        red_id = _extract(publisher, user_id)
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

        # 休息
        remaining = len(targets) - idx - 1
        if remaining > 0 and (idx + 1) % 5 == 0:
            rest = random.uniform(5, 10)
            print(f"  ⏸️ 休息 {rest:.0f}s...")
            time.sleep(rest)
        elif remaining > 0:
            short_delay()

    # ---- 保存 ----
    if data_ref is None:
        data["lastUpdate"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_data(data)

    # ---- 清理 ----
    try:
        publisher.disconnect()
    except:
        pass
    close_tab_by_id(temp_info["id"], port)

    print(f"\n{'='*50}")
    print(f"📊 补充完成: ✅ {success_count} | ⏭️ {skip_count}")
    print(f"{'='*50}")

if __name__ == "__main__":
    max_n = DEFAULT_MAX
    force = False
    dry_run = False

    for a in sys.argv[1:]:
        al = a.lower()
        if al in ("--status", "--dry-run", "--dry", "-s"):
            dry_run = True
        elif al == "--force":
            force = True
        elif al.startswith("--max="):
            max_n = int(a.split("=")[1])

    run_fill(dry_run=dry_run, force=force, max_users=max_n)
