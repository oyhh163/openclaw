"""
测试：用 websockets 库连接新标签页
"""
import sys, json, time, random, requests
import websockets.sync.client as ws_client

# 创建新标签页
new_page = requests.put('http://127.0.0.1:9222/json/new', json={'url': 'about:blank'}).json()
new_ws = new_page['webSocketDebuggerUrl']
new_id = new_page['id']
print(f"新建标签页: {new_id[:16]}...")

# 连接
ws = ws_client.connect(new_ws)
print("WebSocket 连接成功!")

def send_cmd(method, params=None):
    msg = {'id': random.randint(10000, 99999), 'method': method}
    if params: msg['params'] = params
    ws.send(json.dumps(msg))
    resp = ws.recv()
    return json.loads(resp)

# 启用 Page
send_cmd('Page.enable')
time.sleep(1)

# 导航到搜索页
search_url = 'https://www.xiaohongshu.com/search_result?keyword=%E7%A9%BA%E8%B0%83%E6%8E%A8%E8%8D%90&source=web_explore_feed'
send_cmd('Page.navigate', {'url': search_url})
time.sleep(6)

# 检查状态
resp = send_cmd('Runtime.evaluate', {
    'expression': 'JSON.stringify({url: window.location.href.slice(0, 60), state: !!window.__INITIAL_STATE__})',
    'returnByValue': True
})
print(f"新标签页: {resp.get('result',{}).get('result',{}).get('value','')}")

# 看有没有登录 / 搜索结果
resp = send_cmd('Runtime.evaluate', {
    'expression': """
(() => {
    const s = window.__INITIAL_STATE__;
    if (!s) return "no state";
    return JSON.stringify({
        hasFeed: !!s.feed,
        feedLen: (Array.isArray(s.feed) ? s.feed.length : 0),
        userId: s.user?.userInfo?.nickname ? s.user.userInfo.nickname : "(not logged in)"
    });
})()
""",
    'returnByValue': True
})
print(f"状态: {resp.get('result',{}).get('result',{}).get('value','')}")

# 获取帖子列表
resp = send_cmd('Runtime.evaluate', {
    'expression': """
(() => {
    const s = window.__INITIAL_STATE__;
    if (!s || !Array.isArray(s.feed)) return "[]";
    const items = s.feed.filter(f => f.noteCard).slice(0, 3).map(f => ({
        title: (f.noteCard?.displayTitle || "").slice(0, 25),
        id: f.id,
        xsec: f.xsecToken || "",
        cc: f.noteCard?.interactInfo?.commentCount || 0
    }));
    return JSON.stringify(items);
})()
""",
    'returnByValue': True
})
items = json.loads(resp.get('result',{}).get('result',{}).get('value','[]'))
print(f"帖子: {len(items)} 条")
if items:
    for it in items:
        print(f"  [{it.get('cc',0)}评] {it.get('title','')[:20]}")

# 打开第一篇
if items:
    item = items[0]
    url = f"https://www.xiaohongshu.com/explore/{item['id']}?xsec_token={item['xsec']}&xsec_source=pc_feed"
    print(f"\n打开: {item['title'][:20]}")
    send_cmd('Page.navigate', {'url': url})
    time.sleep(6)
    
    resp2 = send_cmd('Runtime.evaluate', {
        'expression': f"""
(() => {{
    const s = window.__INITIAL_STATE__;
    if (!s || !s.note || !s.note.noteDetailMap) return "no data";
    const d = s.note.noteDetailMap["{item['id']}"];
    if (!d) return "no detail";
    return JSON.stringify({{ok: true, cc: d.comments?.list?.length || 0}});
}})()
""",
        'returnByValue': True
    })
    print(f"详情: {resp2.get('result',{}).get('result',{}).get('value','')}")

ws.close()
requests.get(f'http://127.0.0.1:9222/json/close/{new_id}')
print("✅ 完成")
