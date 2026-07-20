import json, time, sys
sys.path.insert(0, '/root/.openclaw/workspace/skills/xiaohongshuskills/scripts')
from cdp_publish import XiaohongshuPublisher
from websockets.sync import client as ws_client

# 找当前活跃的搜索标签页
import urllib.request
tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json").read())
print(f"Total tabs: {len(tabs)}")
target_id = None
for t in tabs:
    if t.get("type") == "page" and "sw.js" not in t.get("url", ""):
        target_id = t["id"]
        print(f"Using tab: {target_id[:20]}... {t['url'][:70]}")
        break

if not target_id:
    print("No suitable tab found")
    sys.exit(1)

p = XiaohongshuPublisher()
p.ws = ws_client.connect(f'ws://127.0.0.1:9222/devtools/page/{target_id}')
p._msg_id = 0
p._send('Page.enable')
time.sleep(1)

url = p._evaluate('window.location.href')
print(f'Current URL: {url[:80]}')

# 检查各种选择器
checks = [
    ('section.note-item', 'section.note-item'),
    ('div[class*="note-item"]', 'div[class*="note-item"]'),
    ('div[class*="card"]', 'div[class*="card"]'),
    ('a[href*="/explore/"]', 'a[href*="/explore/"]'),
    ('a[href*="/discovery/item/"]', 'a[href*="/discovery/item/"]'),
    ('.feeds-page .note-item', '.feeds-page .note-item'),
]
for desc, sel in checks:
    safe_sel = sel.replace('"', '\\"')
    result = p._evaluate(f'document.querySelectorAll("{safe_sel}").length')
    print(f'  {desc}: {result}')

# 获取页面中所有可见文本的前200个字符，了解页面状态
body_text = p._evaluate('document.body ? document.body.innerText.substring(0, 500) : "no body"')
print(f'\\nPage text (first 500 chars):\\n{body_text}')

# 查看html的一部分结构
html_part = p._evaluate('document.querySelector("#__nuxt") ? "has #__nuxt" : "no #__nuxt"')
print(f'\\nNuxt root: {html_part}')

# 看看是否在错误/风控页面
err_checks = [
    ('验证', '验证'),
    ('滑动', '滑动'),
    ('登录', '登录'),
    ('刷新', '刷新'),
    ('错误', '错误'),
    ('block', 'block'),
    ('captcha', 'captcha'),
]
for label, kw in err_checks:
    found = p._evaluate(f'document.body && document.body.innerText.includes("{kw}")')
    if found:
        print(f'  ⚠️ Found "{kw}" in page (possible captcha/block)')

p.disconnect()
