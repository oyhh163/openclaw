"""
对比验证：API搜索 vs 浏览器真实搜索
"""
import sys, os, json, time, urllib.parse, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "..", "skills", "xiaohongshuskills", "scripts"))

from cdp_publish import XiaohongshuPublisher
from websockets.sync import client as ws_client
from xhs_operator import search_via_fetch_api, get_tab_list

TEST_KEYWORD = "西安社保"

def browser_search(publisher, keyword):
    """通过浏览器导航到搜索页来搜"""
    encoded = urllib.parse.quote(keyword)
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={encoded}&source=web_search_result_notes"

def browser_search(publisher, keyword):
    """通过浏览器导航到搜索页来搜"""
    encoded = urllib.parse.quote(keyword)
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={encoded}&source=web_search_result_notes"

    # 1. 导航到搜索页
    publisher._send("Page.navigate", {"url": search_url})

    # 2. 等页面加载
    time.sleep(6)

    # 3. 提取搜索结果
    script = """
(async () => {
    await new Promise(r => setTimeout(r, 4000));

    // 滚动一下触发加载
    window.scrollBy(0, 800);
    await new Promise(r => setTimeout(r, 2000));

    // 找所有 explore 链接
    const items = [];
    const seen = new Set();
    const links = document.querySelectorAll('a[href*="explore"]');
    for (const a of links) {
        const href = a.href;
        if (seen.has(href)) continue;
        seen.add(href);
        // 找标题文本
        const possible = [a.querySelector('.title'), a.querySelector('[class*="title"]'),
                         a.querySelector('h3'), a.querySelector('span')];
        let title = '';
        for (const el of possible) {
            if (el && el.textContent.trim()) { title = el.textContent.trim(); break; }
        }
        if (!title) title = a.textContent.trim();
        // 找作者
        const card = a.closest('div,section,li,article');
        const authorEl = card ? card.querySelector('[class*="author"],[class*="user"],[class*="name"]') : null;
        const author = authorEl ? authorEl.textContent.trim() : '';
        items.push({title: title.substring(0,80), author: author, url: href});
    }

    // 再试一次 selectItem 选择器
    const sections = document.querySelectorAll('section.note-item, .feeds-page > div > div > div');
    let sectionCount = sections.length;

    return JSON.stringify({total: items.length, feeds_count: sectionCount, items: items.slice(0, 30)});
})()
"""
    raw = publisher._evaluate(script)
    return raw

def main():
    print("=" * 60)
    print("🔍 对比验证：API 搜索 vs 浏览器真实搜索")
    print(f"关键词: {TEST_KEYWORD}")
    print("=" * 60)

    tabs = get_tab_list()
    if not tabs:
        print("❌ 没有可用的 Chrome 标签页")
        return

    target_tab = tabs[0]
    ws_url = target_tab["webSocketDebuggerUrl"]
    print(f"✅ 连接到标签页: {target_tab.get('title','?')[:40]}")
    print(f"   URL: {target_tab.get('url','')[:80]}")

    publisher = XiaohongshuPublisher(ws_url, target_tab["id"])
    # 手动连 WebSocket（绕过 connect 的端口探测逻辑）
    publisher._ws_url = ws_url
    print(f"连接 WebSocket: {ws_url}")
    publisher.ws = ws_client.connect(ws_url)
    print("✅ 已连接 Chrome WebSocket")
    # 启用几个必要 domain
    for domain in ["Runtime", "Page", "DOM"]:
        publisher._send(f"{domain}.enable")
    
    # ---- A: API 搜索 ----
    print("\n--- A: CDP Fetch API 搜索（后端接口）---")
    api_results = search_via_fetch_api(publisher, TEST_KEYWORD)
    print(f"📊 结果数: {len(api_results)} 条")
    for r in api_results[:5]:
        print(f"  📌 {r['title'][:40]} @{r['author']}")
    if len(api_results) > 5:
        print(f"  ... 共 {len(api_results)} 条")

    # ---- B: 浏览器搜索 ----
    print(f"\n--- B:浏览器导航搜索 [{TEST_KEYWORD}] ---")
    browser_raw = browser_search(publisher, TEST_KEYWORD)
    try:
        if isinstance(browser_raw, str):
            bd = json.loads(browser_raw)
        else:
            bd = browser_raw
        bc = bd.get('total', 0)
        print(f"📊 结果数: {bc} 条")
        for item in bd.get('items', [])[:5]:
            print(f"  📌 {item.get('title','')[:50]}")
        if bc > 5:
            print(f"  ... 共 {bc} 条")
    except Exception as e:
        print(f"⚠️ 解析失败: {e}")
        print(f"原始返回: {str(browser_raw)[:200]}")
        bc = -1

    # ---- 结论 ----
    print("\n" + "=" * 60)
    print("📊 对比结论")
    print(f"  API 搜索:     {len(api_results)} 条")
    print(f"  浏览器搜索:   {bc} 条")

    if len(api_results) == 0 and bc > 0:
        print("\n⚠️ API 搜索0条但浏览器能搜到 → API被限流了!")
        print("💡 建议：改用浏览器搜索方案")
    elif len(api_results) > 0 and bc == 0:
        print("\n⚠️ 浏览器搜不到但API能搜到 → 页面选择器需要调优")
    elif len(api_results) > 0 and bc > 0:
        print("\n✅ 两种方式都能搜到，API 正常工作")
    elif len(api_results) == 0 and bc == 0:
        print("\n⚠️ 都搜不到 → 登录过期或网络问题，去浏览器手动验证吧")
    print("=" * 60)

if __name__ == "__main__":
    main()
