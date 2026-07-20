"""
小红书：搜索西安社保相关热门帖子 → 发表评论引流
在一个会话中完成搜索+评论，保证 token 有效
"""
import sys
import os
import json
import time
import random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_publish import XiaohongshuPublisher, CDPError


# 评论模板（自然的口吻，装作普通用户提问，带出托管需求）
COMMENT_TEMPLATES = [
    "同在西安，离职空窗期好怕医保断了，想问下大家都是怎么处理这个过渡期的？",
    "西安的姐妹问一下，灵活就业医保和职工医保报销差多少呀？要是断了之后再交会不会有影响？",
    "我离职一个月了，医保还没着落😭 想找机构代缴过渡一下但不知道靠不靠谱，有经验的姐妹说说吗",
    "想问下灵活就业交的医保和公司交的医保，报销比例一样吗？我准备离职了在想要不要找个托管",
    "西安这边离职后医保断了的话，是次月就报不了销了对吧？那如果中间断了一个月再交上，算连续还是重新算？",
]


def pick_comment():
    """随机挑一个评论模板，并可做些微调"""
    return random.choice(COMMENT_TEMPLATES)


def search_and_comment(keywords, max_comments=3):
    """
    搜索关键词 → 找西安本地高评论帖子 → 发评论
    """
    publisher = XiaohongshuPublisher()
    publisher.connect(reuse_existing_tab=True)

    all_feeds = []

    for kw in keywords:
        print(f"\n🔍 搜索: {kw}")
        try:
            result = publisher.search_feeds(keyword=kw)
            feeds = result.get("feeds", [])
            for feed in feeds:
                card = feed.get("noteCard", {})
                user = card.get("user", {})
                interact = card.get("interactInfo", {})
                title = card.get("displayTitle", "")
                # 过滤：只保留标题含西安相关词的
                xi_an_keywords = ["西安", "陕西", "本市", "本地"]
                if any(w in title for w in xi_an_keywords):
                    all_feeds.append({
                        "id": feed.get("id", ""),
                        "xsecToken": feed.get("xsecToken", ""),
                        "title": title,
                        "author": user.get("nickName", ""),
                        "comments": interact.get("commentCount", 0),
                        "likes": interact.get("likedCount", 0),
                    })
            print(f"  → 找到 {len(feeds)} 条，含西安关键词 {sum(1 for f in feeds if any(w in f.get('noteCard',{}).get('displayTitle','') for w in ['西安','陕西']))} 条")
        except Exception as e:
            print(f"  ✗ 搜索失败: {e}")
        time.sleep(1.5)

    # 去重 + 按评论排序
    seen = set()
    unique = []
    for f in sorted(all_feeds, key=lambda x: x["comments"], reverse=True):
        if f["id"] not in seen and f["id"]:
            seen.add(f["id"])
            unique.append(f)

    print(f"\n{'='*60}")
    print(f"📊 找到 {len(unique)} 篇西安相关笔记（按评论数排序）")
    print(f"{'='*60}")

    for i, f in enumerate(unique[:10]):
        print(f"  {i+1}. [{f['comments']}评论] {f['title']} - @{f['author']}")

    # 选 top N 发评论
    commented = 0
    for f in unique[:max_comments]:
        comment_text = pick_comment()
        print(f"\n💬 发评论 → {f['title']} (评论数:{f['comments']})")
        print(f"   内容: {comment_text}")

        try:
            # 导航到帖子页面
            url = (
                f"https://www.xiaohongshu.com/explore/{f['id']}"
                f"?xsec_token={f['xsecToken']}&xsec_source=pc_feed"
            )
            publisher._navigate(url)
            time.sleep(2.5)

            # 检查是否成功加载
            current_url = publisher._evaluate("window.location.href")
            if f["id"] not in current_url:
                print(f"    ✗ 页面重定向，跳过")
                continue

            # 用 post-comment 的 _fill_comment_content 逻辑
            publisher._click_element_by_cdp(
                "comment input box",
                """
                (function() {
                    const selectors = [
                        "div.input-box div.content-edit p.content-input",
                        "div.input-box div.content-edit [contenteditable='true']",
                        "div.input-box .content-input",
                        "p.content-input",
                        "[class*='content-edit'] [contenteditable='true']",
                    ];
                    for (const s of selectors) {
                        const el = document.querySelector(s);
                        if (el && el.offsetParent !== null) {
                            const r = el.getBoundingClientRect();
                            return {x: r.x, y: r.y, width: r.width, height: r.height};
                        }
                    }
                    return null;
                })()
                """,
            )
            time.sleep(0.5)

            filled = publisher._fill_comment_content(comment_text)
            if filled > 0:
                print(f"    ✅ 内容已填入 ({filled}字)")

                # 点发布按钮
                publisher._click_element_by_cdp(
                    "comment submit button",
                    """
                    (function() {
                        const selectors = [
                            "div.bottom button.submit",
                            "div.bottom button[class*='submit']",
                            "button.submit",
                            "button[class*='submit']",
                            "button[type='submit']",
                        ];
                        for (const s of selectors) {
                            const el = document.querySelector(s);
                            if (el && el.offsetParent !== null && !el.disabled) {
                                const r = el.getBoundingClientRect();
                                if (r.width >= 8 && r.height >= 8) {
                                    return {x: r.x, y: r.y, width: r.width, height: r.height};
                                }
                            }
                        }
                        // fallback
                        const textSet = new Set(["发送", "提交", "评论"]);
                        for (const btn of document.querySelectorAll("button")) {
                            if (btn.offsetParent === null || btn.disabled) continue;
                            const t = (btn.textContent || "").trim();
                            if (textSet.has(t)) {
                                const r = btn.getBoundingClientRect();
                                if (r.width >= 8 && r.height >= 8) return {x: r.x, y: r.y, width: r.width, height: r.height};
                            }
                        }
                        return null;
                    })()
                    """,
                )
                time.sleep(1)
                commented += 1
                print(f"    🎉 评论已发布！({commented}/{max_comments})")
            else:
                print(f"    ✗ 填入内容失败")

        except Exception as e:
            print(f"    ✗ 评论失败: {e}")

        # 间隔，避免风控
        time.sleep(random.uniform(3, 5))

    print(f"\n{'='*60}")
    print(f"✅ 完成！成功评论 {commented}/{max_comments} 篇")
    print(f"{'='*60}")

    publisher.disconnect()


if __name__ == "__main__":
    keywords = [
        "西安灵活就业医保",
        "西安离职社保",
        "西安个人交社保",
        "西安社保",
    ]
    search_and_comment(keywords, max_comments=3)
