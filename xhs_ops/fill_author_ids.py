#!/usr/bin/env python3
"""
小红书作者用户ID补充工具
从 ops_state.json 的 commented_ids 中找出缺少 author_id 的条目，
通过 CDP 连接 Chrome，逐一打开帖子页面提取作者的用户ID。

用法：
  python3 fill_author_ids.py          # 全量补充
  python3 fill_author_ids.py --diff   # 只补缺少 author_id 的
"""
import sys, os, json, time, random, urllib.request
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "xiaohongshuskills", "scripts"))

STATE_FILE = os.path.join(os.path.dirname(__file__), "ops_state.json")

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"runs": [], "commented_ids": {}, "cooldown": {}, "stats": {}}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def human_delay(min_s=3, max_s=8):
    time.sleep(random.uniform(min_s, max_s))

def short_delay():
    time.sleep(random.uniform(0.5, 1.5))

def get_tab_list():
    try:
        existing = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json").read())
        return [p for p in existing if p.get("type") == "page" and "sw.js" not in p.get("url", "")]
    except:
        return []

def create_temp_tab():
    req = urllib.request.Request("http://127.0.0.1:9222/json/new", method="PUT")
    resp = json.loads(urllib.request.urlopen(req).read())
    return resp["id"], resp

def close_tab_by_id(tab_id):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:9222/json/close/{tab_id}", method="PUT")
        urllib.request.urlopen(req)
        return True
    except:
        return False

def extract_author_id(publisher, note_url):
    """
    导航到帖子页面，通过 __INITIAL_STATE__ 提取作者的小红书用户ID（user_id）。
    返回 dict {user_id, nickname, avatar} 或 None。
    """
    try:
        publisher._navigate(note_url)
        human_delay(4, 10)  # 等页面加载

        # 检查是否重定向
        cur_url = publisher._evaluate("window.location.href") or ""
        if "explore" not in cur_url and "discovery" not in cur_url:
            return None  # 重定向了，跳过

        # 从 __INITIAL_STATE__ 提取作者信息
        script = """
(() => {
    try {
        const state = window.__INITIAL_STATE__;
        if (!state || !state.note) return null;
        const noteData = state.note.noteDetailMap;
        if (!noteData) return null;
        const keys = Object.keys(noteData);
        if (!keys.length) return null;
        const first = noteData[keys[0]];
        const note = first.note || first;
        const user = (note.noteCard && note.noteCard.user) || note.user || {};
        return JSON.stringify({
            user_id: user.user_id || user.userId || '',
            nickname: user.nickname || user.nickName || '',
            avatar: user.avatar || '',
        });
    } catch(e) {
        return null;
    }
})();
"""
        raw = publisher._evaluate(script)
        if raw and isinstance(raw, str) and raw.startswith("{"):
            return json.loads(raw)
        return None
    except Exception as e:
        return None

def run_fill(dry_run=False):
    """
    补充 commented_ids 中缺少 author_id 的条目。
    dry_run=True 时不连浏览器，只输出需要补充的条目。
    """
    state = load_state()
    commented_ids = state.get("commented_ids", {})
    today = datetime.now().strftime("%Y-%m-%d")

    # 找出缺少 author_id 的条目
    to_fill = []
    for fid, info in commented_ids.items():
        if not info.get("author_id"):
            to_fill.append((fid, info))

    if not to_fill:
        print("✅ 所有已评论帖子都已含有 author_id，无需补充。")
        return

    print(f"📋 发现 {len(to_fill)} 条缺少 author_id：")
    for fid, info in to_fill:
        print(f"   · {info.get('title','?')}  @{info.get('author','?')}  ID: {fid}")

    if dry_run:
        print("\n🔍 Dry run 模式，不执行实际补充。")
        return

    # ---- 连接 Chrome ----
    tabs = get_tab_list()
    if not tabs:
        print("❌ Chrome 未运行或 CDP 不可用。请先执行 start_chrome.sh")
        return

    # 找已登录的标签页
    from cdp_publish import XiaohongshuPublisher
    from websockets.sync import client as ws_client

    logged_in_id = None
    for tab in tabs:
        tab_id = tab["id"]
        try:
            p = XiaohongshuPublisher()
            p.ws = ws_client.connect(f"ws://127.0.0.1:9222/devtools/page/{tab_id}")
            p._msg_id = 0
            p._send("Page.enable")
            cookie = p._evaluate("document.cookie")
            p.disconnect()
            if isinstance(cookie, str) and "a1=" in cookie:
                logged_in_id = tab_id
                break
        except:
            continue

    if not logged_in_id:
        print("❌ 未找到已登录小红书账号的标签页。请先手动登录。")
        return

    # 创建临时标签页
    temp_id, _ = create_temp_tab()
    print(f"🆕 创建临时标签页: {temp_id[:20]}")

    publisher = XiaohongshuPublisher()
    publisher.ws = ws_client.connect(f"ws://127.0.0.1:9222/devtools/page/{temp_id}")
    publisher._msg_id = 0
    publisher._send("Page.enable")
    short_delay()

    # 先导航到 explore 初始化页面
    publisher._navigate("https://www.xiaohongshu.com/explore")
    human_delay(5, 10)

    success_count = 0
    skip_count = 0

    for fid, info in to_fill:
        url = info.get("url", f"https://www.xiaohongshu.com/explore/{fid}")
        print(f"\n🔍 提取: {info.get('title','?')}  @{info.get('author','?')}")

        author_info = extract_author_id(publisher, url)
        if author_info and author_info.get("user_id"):
            user_id = author_info["user_id"]
            commented_ids[fid]["author_id"] = user_id
            commented_ids[fid]["author_nickname"] = author_info.get("nickname", info.get("author", ""))
            print(f"   ✅ 获取到 author_id: {user_id}")
            success_count += 1
        else:
            print(f"   ⏭️ 无法获取（可能链接失效或页面异常）")
            commented_ids[fid]["author_id"] = ""
            skip_count += 1

        # 每处理 3 条休息久一点
        if success_count > 0 and success_count % 3 == 0:
            print(f"\n⏸️  已处理 {success_count} 条，休息 10~15 秒...")
            human_delay(10, 15)

    # 写入 state
    state["commented_ids"] = commented_ids
    save_state(state)

    # 清理
    try:
        publisher.disconnect()
    except:
        pass
    close_tab_by_id(temp_id)

    print(f"\n{'='*50}")
    print(f"📊 补充完成")
    print(f"   ✅ 成功获取: {success_count} 条")
    print(f"   ⏭️ 跳过/失败: {skip_count} 条")
    print(f"   📝 已写入: {STATE_FILE}")
    print(f"{'='*50}")

if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv or "--dry" in sys.argv
    diff_only = "--diff" in sys.argv
    run_fill(dry_run=dry_run)
