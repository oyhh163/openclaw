"""
小红书搜索西安企业社保代缴/托管/外包相关帖子 → 评论引流
"""
import sys, os, json, time, random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(line_buffering=True)

from cdp_publish import XiaohongshuPublisher, CDPError

# 评论模板 - 以企业主/个体工商户/创业者的口吻提问
COMMENTS = [
    # 企业社保代缴方向
    "我在西安开了个小公司，社保这块完全搞不懂，想问下你们找代缴机构还是自己办的？",
    "坐标西安，公司刚起步就几个人，自己开户交社保太麻烦想找机构托管，有靠谱的推荐吗",
    "西安小企业主问一下，社保托管一般怎么收费的？找代理和自己办哪个划算？",
    "公司就两三个人，西安这边有专门做小微企业社保托管的机构吗？求推荐🙏",
    "西安创业中，员工社保这块想外包出去，有同行用过托管服务的说说经验吗",
    # 企业社保外包方向
    "公司人事兼财务就我一人，社保公积金太费时间了，想把这块整体外包出去，有做企业社保外包的推荐吗",
    "西安创业公司招了人发现社保开户申报好麻烦，想把人事外包出去，有靠谱的西安本地服务商吗",
    "有没有公司把社保公积金全部外包给第三方做的？西安这边的，想了解下费用和流程",
    "小公司HR外包和社保外包是一起的吗？我在西安，想把人事行政这块全包出去省心",
    "公司社保外包和代缴有什么区别？西安有做企业全流程社保外包的机构吗？",
]

# 搜索关键词 - 聚焦企业社保代缴/托管/外包
KEYWORDS = [
    "西安公司社保代缴",
    "西安企业社保托管",
    "西安企业社保外包",
    "西安小微企业社保",
    "西安小公司社保",
    "西安企业代缴社保",
    "西安人事外包",
    "西安社保挂靠公司",
]

def main():
    publisher = XiaohongshuPublisher()
    publisher.connect(reuse_existing_tab=True)

    all_feeds = []

    for kw in KEYWORDS:
        print(f"\n🔍 搜索: {kw}", flush=True)
        try:
            result = publisher.search_feeds(keyword=kw)
            feeds = result.get("feeds", [])
            xi_an_kws = ["西安", "陕西"]
            # 过滤西安相关
            local = []
            for f in feeds:
                try:
                    card = f.get("noteCard", {}) or {}
                    if not card:
                        continue
                    title = card.get("displayTitle", "") or ""
                    nick = ""
                    user_obj = card.get("user") or {}
                    if user_obj:
                        nick = user_obj.get("nickName", "") or ""
                    if any(w in title + " " + nick for w in xi_an_kws):
                        local.append(f)
                except:
                    continue
            for f in local:
                card = f.get("noteCard", {}) or {}
                user = card.get("user", {}) or {}
                interact = card.get("interactInfo", {}) or {}
                title = card.get("displayTitle", "") or ""
                # 排除明显不相关的个人话题
                exclude = ["灵活就业", "个人交", "失业金", "退休", "养老金", "个人账户"]
                if any(w in title for w in exclude):
                    continue
                all_feeds.append({
                    "id": f.get("id", ""),
                    "xsecToken": f.get("xsecToken", ""),
                    "title": title,
                    "author": user.get("nickName", ""),
                    "comments": interact.get("commentCount", 0),
                    "likes": interact.get("likedCount", 0),
                })
            filtered = [x for x in local if not any(
                w in x.get("noteCard", {}).get("displayTitle", "")
                for w in ["灵活就业","个人交","失业金","退休","养老金","个人账户"]
            )]
            print(f"  → {len(local)} 条西安相关（过滤后{len(filtered)}条）", flush=True)
        except Exception as e:
            print(f"  ✗ 搜索失败: {e}", flush=True)
        time.sleep(2)

    # 去重 + 评论排序
    seen = set()
    unique = []
    for f in sorted(all_feeds, key=lambda x: x["comments"], reverse=True):
        if f["id"] not in seen and f["id"]:
            seen.add(f["id"])
            unique.append(f)

    print(f"\n📊 西安企业社保相关笔记（按评论排序）:", flush=True)
    for i, f in enumerate(unique[:10]):
        print(f"  {i+1}. [{f['comments']}评 ❤️{f['likes']}] {f['title']} @{f['author']}", flush=True)

    # 发评论 - 最多挑3篇
    success = 0
    for f in unique[:3]:
        comment = random.choice(COMMENTS)
        print(f"\n💬 → {f['title']}", flush=True)
        print(f"   内容: {comment}", flush=True)

        try:
            url = f"https://www.xiaohongshu.com/explore/{f['id']}?xsec_token={f['xsecToken']}&xsec_source=pc_feed"
            publisher._navigate(url)
            time.sleep(3)

            cur = publisher._evaluate("window.location.href")
            if f["id"] not in cur:
                print(f"    ✗ 重定向，跳过", flush=True)
                continue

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

    # 保存搜索结果
    today = time.strftime("%Y-%m-%d")
    out_dir = os.path.expanduser(f"~/Desktop/销售话术/{today}")
    os.makedirs(out_dir, exist_ok=True)
    report = {
        "date": today,
        "keywords": KEYWORDS,
        "total_found": len(unique),
        "commented": success,
        "feeds": unique[:10],
    }
    with open(os.path.join(out_dir, "xhs_comment_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n📝 报告已保存: {out_dir}/xhs_comment_report.json", flush=True)

    publisher.disconnect()

if __name__ == "__main__":
    main()
