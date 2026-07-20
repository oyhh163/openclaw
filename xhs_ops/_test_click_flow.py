import json, time, sys, urllib.request
from urllib.parse import quote
sys.path.insert(0, '/root/.openclaw/workspace/skills/xiaohongshuskills/scripts')
from cdp_publish import XiaohongshuPublisher
from websockets.sync import client as ws_client

# 创建新标签页
req = urllib.request.Request("http://127.0.0.1:9222/json/new", method="PUT")
resp = json.loads(urllib.request.urlopen(req).read())
temp_id = resp["id"]
print(f'Created temp tab: {temp_id[:20]}')

p = XiaohongshuPublisher()
p.ws = ws_client.connect(f'ws://127.0.0.1:9222/devtools/page/{temp_id}')
p._msg_id = 0
p._send('Page.enable')
time.sleep(1)

# 搜索
search_url = f'https://www.xiaohongshu.com/search_result?keyword={quote("西安公司社保代缴")}&source=web_search_result_notes'
p._navigate(search_url)
time.sleep(6)

# 获取所有卡片链接
result = p._evaluate("""
(() => {
    const links = document.querySelectorAll('section.note-item a');
    return Array.from(links).slice(0,5).map(a => ({
        href: a.href,
        text: (a.textContent || '').trim().substring(0, 40),
        classes: a.className
    }));
})()
""")
print(f'Card links ({len(result)}):')
for r in result:
    print(f'  href={r["href"][:90]}')

# 模拟点击第一个卡片
click_result = p._evaluate("""
(() => {
    const link = document.querySelector('section.note-item a[href*="/explore/"]');
    if (!link) return "no link found";
    link.click();
    return "clicked";
})()
""")
print(f'Click result: {click_result}')
time.sleep(5)

final_url = p._evaluate('window.location.href')
print(f'Final URL: {final_url[:130]}')

p.disconnect()

# 关闭标签页
try:
    req = urllib.request.Request(f"http://127.0.0.1:9222/json/close/{temp_id}", method="PUT")
    urllib.request.urlopen(req)
    print("Tab closed")
except:
    pass
