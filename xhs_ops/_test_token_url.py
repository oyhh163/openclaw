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

# 提取所有含 xsec_token 的链接
links = p._evaluate("""
(() => {
    const items = [];
    const cards = document.querySelectorAll('section.note-item');
    cards.forEach(card => {
        const links = card.querySelectorAll('a[href*="xsec_token"]');
        links.forEach(a => {
            const href = a.href || '';
            const mid = href.match(/\\/([a-f0-9]{24})\\?/);
            const exp = href.match(/\\/explore\\/([a-f0-9]+)/);
            const id = mid ? mid[1] : (exp ? exp[1] : '');
            if (id && href.includes('xsec_token')) {
                items.push({id, href: href.substring(0, 160)});
            }
        });
    });
    return items.slice(0, 5);
})()
""")
print(f'Token links: {len(links)}')
for l in links:
    print(f'  id={l["id"]}')
    print(f'  href={l["href"]}')

# 使用第二个链接（带 token）导航
if len(links) >= 1:
    token_url = links[0]["href"]
    print(f'\nNavigating to: {token_url[:130]}')
    p._navigate(token_url)
    time.sleep(5)
    final_url = p._evaluate('window.location.href')
    print(f'Final URL: {final_url[:130]}')
    
    # 检查评论框是否存在
    has_comment = p._evaluate("""
    document.querySelector('div.input-box') ? 'has input-box' : 'no input-box'
    """)
    print(f'Comment box: {has_comment}')

p.disconnect()

# 关闭标签页
try:
    req = urllib.request.Request(f"http://127.0.0.1:9222/json/close/{temp_id}", method="PUT")
    urllib.request.urlopen(req)
except:
    pass
