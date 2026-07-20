import json, time, sys
from urllib.request import urlopen
sys.path.insert(0, '/root/.openclaw/workspace/skills/xiaohongshuskills/scripts')
from cdp_publish import XiaohongshuPublisher
from websockets.sync import client as ws_client

# 连接已有标签页
p = XiaohongshuPublisher()
p.ws = ws_client.connect('ws://127.0.0.1:9222/devtools/page/6830F67360DEF0992F60')
p._msg_id = 0
p._send('Page.enable')
time.sleep(1)

url = p._evaluate('window.location.href')
print(f'Current URL: {url}')

# 检查有没有搜索结果的卡片
note_item = p._evaluate('document.querySelector("section.note-item") ? "has section.note-item" : "no section.note-item"')
print(f'note-item: {note_item}')

explore_links = p._evaluate('document.querySelectorAll("a[href*=\\"explore\\"]").length')
print(f'explore link count: {explore_links}')

# 试试导航到搜索
p._navigate('https://www.xiaohongshu.com/search_result?keyword=西安公司社保代缴&source=web_search_result_notes')
time.sleep(5)

url2 = p._evaluate('window.location.href')
print(f'After nav URL: {url2}')

note_item2 = p._evaluate('document.querySelector("section.note-item") ? "has section.note-item" : "no section.note-item"')
print(f'note-item after nav: {note_item2}')

explore2 = p._evaluate('document.querySelectorAll("a[href*=\\"explore\\"]").length')
print(f'explore link count after nav: {explore2}')

# 打印几个链接
links = p._evaluate('Array.from(document.querySelectorAll("a[href*=\\"explore\\"]")).slice(0,5).map(a => a.href).join("\\n")')
print(f'Sample links:\\n{links}')

p.disconnect()
