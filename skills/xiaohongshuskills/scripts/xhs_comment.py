"""
小红书搜索西安帖子 → 发评论（带实时flush）
"""
import sys, os, json, time, random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(line_buffering=True)  # 强制行缓冲

from cdp_publish import XiaohongshuPublisher, CDPError

COMMENTS = [
    "同在西安，离职空窗期好怕医保断了，想问下大家都是怎么处理这个过渡期的？",
    "西安的姐妹问一下，灵活就业医保和职工医保报销差多少呀？断了之后再交会不会有影响？",
    "离职一个月了，医保还没着落😭 想找机构托管过渡一下但不知道靠不靠谱，有经验的姐妹说说",
    "想问下灵活就业交的医保和公司交的报销比例一样吗？准备离职了在想要不要找个社保托管",
    "西安这边医保断了次月就报不了了对吧？那中间断一个月再交算连续还是重新算？",
]

def main():
    publisher = XiaohongshuPublisher()
    publisher.connect(reuse_existing_tab=True)

    keywords = ["西安灵活就业医保", "西安离职社保", "西安个人交社保"]
    all_feeds = []

    for kw in keywords:
        print(f"\n🔍 搜索: {kw}", flush=True)
        try:
            result = publisher.search_feeds(keyword=kw)
            feeds = result.get("feeds", [])
            xi_an_kws = ["西安", "陕西"]
            local = [f for f in feeds if any(w in f.get("noteCard", {}).get("displayTitle", "") for w in xi_an_kws)]
            for f in local:
                card = f.get("noteCard", {})
                user = card.get("user", {})
                interact = card.get("interactInfo", {})
                all_feeds.append({
                    "id": f.get("id", ""),
                    "xsecToken": f.get("xsecToken", ""),
                    "title": card.get("displayTitle", ""),
                    "author": user.get("nickName", ""),
                    "comments": interact.get("commentCount", 0),
                    "likes": interact.get("likedCount", 0),
                })
            print(f"  → {len(local)} 条西安相关", flush=True)
        except Exception as e:
            print(f"  ✗ 搜搜失败: {e}", flush=True)
        time.sleep(2)

    # 去重按评论排序
    seen = set()
    unique = []
    for f in sorted(all_feeds, key=lambda x: x["comments"], reverse=True):
        if f["id"] not in seen and f["id"]:
            seen.add(f["id"])
            unique.append(f)

    print(f"\n📊 共 {len(unique)} 篇西安笔记:", flush=True)
    for i, f in enumerate(unique[:8]):
        print(f"  {i+1}. [{f['comments']}评] {f['title'][:30]} @{f['author']}", flush=True)

    # 发评论 - 最多3篇
    success = 0
    for f in unique[:3]:
        comment = random.choice(COMMENTS)
        print(f"\n💬 → {f['title'][:25]}...", flush=True)
        print(f"   内容: {comment}", flush=True)

        try:
            url = f"https://www.xiaohongshu.com/explore/{f['id']}?xsec_token={f['xsecToken']}&xsec_source=pc_feed"
            publisher._navigate(url)
            time.sleep(3)

            cur = publisher._evaluate("window.location.href")
            if f["id"] not in cur:
                print(f"    ✗ 重定向，跳过", flush=True)
                continue

            # 点击评论框
            publisher._click_element_by_cdp("comment input", """
                (() => {
                    const sels = [
                        "div.input-box div.content-edit p.content-input",
                        "div.input-box div.content-edit [contenteditable='true']",
                        "div.input-box .content-input", "p.content-input",
                        "[class*='content-edit'] [contenteditable='true']",
                    ];
                    for (const s of sels) {
                        const el = document.querySelector(s);
                        if (el && el.offsetParent !== null) {
                            const r = el.getBoundingClientRect();
                            return {x: r.x, y: r.y, width: r.width, height: r.height};
                        }
                    }
                    return null;
                })()
            """)
            time.sleep(0.5)

            filled = publisher._fill_comment_content(comment)
            print(f"    ✅ 填入 {filled}字", flush=True)

            publisher._click_element_by_cdp("submit", """
                (() => {
                    const sels = [
                        "div.bottom button.submit",
                        "button.submit", "button[class*='submit']",
                    ];
                    for (const s of sels) {
                        const el = document.querySelector(s);
                        if (el && el.offsetParent !== null && !el.disabled) {
                            const r = el.getBoundingClientRect();
                            if (r.width>=8 && r.height>=8) return {x:r.x,y:r.y,width:r.width,height:r.height};
                        }
                    }
                    for (const btn of document.querySelectorAll("button")) {
                        if (btn.offsetParent===null || btn.disabled) continue;
                        const t = (btn.textContent||"").trim();
                        if (["发送","提交","评论"].includes(t)) {
                            const r = btn.getBoundingClientRect();
                            if (r.width>=8 && r.height>=8) return {x:r.x,y:r.y,width:r.width,height:r.height};
                        }
                    }
                    return null;
                })()
            """)
            time.sleep(1.5)
            success += 1
            print(f"    🎉 成功！({success}/3)", flush=True)

        except Exception as e:
            print(f"    ✗ 失败: {e}", flush=True)

        time.sleep(random.uniform(3, 5))

    print(f"\n✅ 完成：成功评论 {success}/3 篇", flush=True)
    publisher.disconnect()

if __name__ == "__main__":
    main()
