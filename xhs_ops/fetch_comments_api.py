#!/usr/bin/env python3
"""
通过 CDP Fetch API 直接请求小红书评论数据
不走浏览器导航到详情页，避免触发风控

用法：
  python3 fetch_comments_api.py <feed_id> <xsec_token>
  返回 JSON 格式的评论列表

依赖：
  - Chrome 18800 端口（已登录小红书）
  - websockets
"""

import sys, os, json, urllib.request, time, random, re
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "xiaohongshuskills", "scripts"))
from websockets.sync import client as ws_client

PORT = 18800

def detect_port():
    for port in [18800, 9222]:
        try:
            info = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read())
            if info:
                return port
        except:
            continue
    return None

def get_first_tab_ws(port):
    """获取一个正常标签页的WebSocket连接"""
    info = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5).read())
    for p in info:
        if p.get("type") == "page" and "error" not in p.get("url", ""):
            return ws_client.connect(p["webSocketDebuggerUrl"], timeout=20), p["id"]
    return None, None

def call_api_via_cdp(ws, ws_cmd, api_url, cookie_str="", referer=""):
    """使用 CDP Fetch API 请求数据并返回 JSON"""
    # 启用 Fetch 域
    ws_cmd("Fetch.enable")
    time.sleep(0.3)
    
    # 用 fetch() JS 请求
    fetch_js = f"""
(async () => {{
    try {{
        const resp = await fetch("{api_url}", {{
            headers: {{
                "accept": "application/json, text/plain, */*",
                "referer": "{referer or "https://www.xiaohongshu.com/explore"}"
            }}
        }});
        const text = await resp.text();
        return text.substring(0, 200000);  // 限制200KB
    }} catch(e) {{
        return "FETCH_ERROR:" + e.message;
    }}
}})()
"""
    result = ws_cmd("Runtime.evaluate", {
        "expression": fetch_js,
        "returnByValue": True,
        "awaitPromise": True
    })
    
    raw = (result.get("result") or {}).get("value", "")
    if raw.startswith("FETCH_ERROR"):
        return None, raw
    
    # 禁用 Fetch 域
    ws_cmd("Fetch.disable")
    
    try:
        data = json.loads(raw)
        return data, None
    except json.JSONDecodeError as e:
        return None, f"JSON解析失败: {e}"

def fetch_comments(feed_id, xsec_token, max_scrolls=3):
    """通过 CDP fetch API 请求评论"""
    port = detect_port()
    if not port:
        print("❌ Chrome 未运行")
        return None
    
    ws, tab_id = get_first_tab_ws(port)
    if not ws:
        print("❌ 无法连接 Chrome 标签页")
        return None
    
    msg_id = [0]
    def ws_cmd(method, params=None):
        msg_id[0] += 1
        ws.send(json.dumps({"id": msg_id[0], "method": method, "params": params or {}}))
        while True:
            try:
                raw = ws.recv(timeout=15)
            except:
                return {}
            data = json.loads(raw)
            if "id" in data and data["id"] == msg_id[0]:
                return data.get("result", {})
    
    try:
        # 先用 fetch 请求评论 API
        api_url = f"https://edith.xiaohongshu.com/api/sns/web/v2/comment/page?note_id={feed_id}&image_formats=unknown&top_comment_id=&image_scenes="
        referer = f"https://www.xiaohongshu.com/explore/{feed_id}?xsec_token={xsec_token}&xsec_source=pc_feed"
        
        # 第一次请求
        data, err = call_api_via_cdp(ws, ws_cmd, api_url, referer=referer)
        
        if err or not data:
            print(f"⚠️ API 请求失败: {err}")
            return None
        
        comments = data.get("data", {}).get("comments", []) if isinstance(data, dict) else []
        cursor = data.get("data", {}).get("cursor", "") if isinstance(data, dict) else ""
        all_comments = list(comments)
        
        # 如果有cursor，请求更多
        for _ in range(max_scrolls - 1):
            if not cursor:
                break
            time.sleep(random.uniform(1, 2))
            
            more_url = api_url + f"&cursor={cursor}"
            more_data, more_err = call_api_via_cdp(ws, ws_cmd, more_url, referer=referer)
            
            if more_err or not more_data:
                break
            
            more_comments = more_data.get("data", {}).get("comments", []) if isinstance(more_data, dict) else []
            all_comments.extend(more_comments)
            
            cursor = more_data.get("data", {}).get("cursor", "") if isinstance(more_data, dict) else ""
        
        return all_comments
        
    finally:
        try:
            ws.close()
        except:
            pass

def parse_comment(comment):
    """提取评论中的用户信息"""
    user_info = comment.get("user_info", {})
    return {
        "user_id": user_info.get("user_id", ""),
        "nickname": user_info.get("nickname", ""),
        "content": (comment.get("content", "") or "").strip(),
        "likes": comment.get("like_count", 0) or 0,
        "time": comment.get("create_time", ""),
        "comment_id": comment.get("id", ""),
    }

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python3 fetch_comments_api.py <feed_id> [xsec_token]")
        print("示例: python3 fetch_comments_api.py 6612345678901234567 abcd1234")
        sys.exit(1)
    
    feed_id = sys.argv[1]
    xsec_token = sys.argv[2] if len(sys.argv) > 2 else ""
    
    comments = fetch_comments(feed_id, xsec_token)
    if comments is not None:
        parsed = [parse_comment(c) for c in comments]
        print(json.dumps(parsed, ensure_ascii=False, indent=2))
        print(f"\n共 {len(parsed)} 条评论")
    else:
        print("❌ 获取评论失败")
