import json, time, sys, urllib.request
sys.path.insert(0, '/root/.openclaw/workspace/skills/xiaohongshuskills/scripts')
from cdp_publish import XiaohongshuPublisher
from websockets.sync import client as ws_client

# 用搜索标签页
tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json").read())
target_id = None
for t in tabs:
    if t.get("type") == "page" and "sw.js" not in t.get("url", ""):
        target_id = t["id"]
        print(f"Using tab: {t['url'][:60]}")
        break

p = XiaohongshuPublisher()
p.ws = ws_client.connect(f'ws://127.0.0.1:9222/devtools/page/{target_id}')
p._msg_id = 0
p._send('Page.enable')
time.sleep(1)

# 导航到搜索
from urllib.parse import quote
search_url = f'https://www.xiaohongshu.com/search_result?keyword={quote("西安企业社保代办")}&source=web_search_result_notes'
p._navigate(search_url)
time.sleep(5)

# 提取带 token 的链接
script = """
(() => {
    const links = document.querySelectorAll('a[href*="/explore/"]');
    return Array.from(links).slice(0, 5).map(a => {
        const href = a.href || '';
        const m = href.match(/\/explore\/([a-f0-9]+)/);
        return {
            href: href,
            id: m ? m[1] : '',
            has_token: href.includes('xsec_token')
        };
    });
})()
"""
result = p._evaluate(script)
print(f'Result: {result}')
p.disconnect()
