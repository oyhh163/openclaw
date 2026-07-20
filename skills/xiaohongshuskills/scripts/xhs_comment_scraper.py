"""
小红书：帖子评论爬取模块
从帖子详情页翻页拉取所有可见评论（含用户名、用户ID、评论内容）
只读不写，不走 API，纯 CDP evaluate 从 __INITIAL_STATE__ 读取
"""
import json
import time
import random
import json
from typing import Any


def human_sleep(base_min=3, base_max=8):
    """模拟真人操作停顿，不固定间隔"""
    time.sleep(random.uniform(base_min, base_max))


def _check_page_accessible(publisher, feed_id: str) -> bool:
    """
    检查当前页面是否可访问（没有被风控重定向到验证码/404页）。
    小红书 SPA 加载后，判断依据：
    1. URL 没有重定向到 sec_/verify 等风控页面
    2. __INITIAL_STATE__ 中有 note.noteDetailMap[feed_id] 数据
    """
    current_url = publisher._evaluate("window.location.href")
    if not isinstance(current_url, str):
        return False

    # 被风控重定向到验证码/404页的特征
    if "/404" in current_url or "sec_" in current_url or "verify" in current_url or "captcha" in current_url:
        print(f"  ↪ URL被重定向: {current_url[:100]}")
        return False

    if feed_id not in current_url:
        print(f"  ↪ URL中无feed_id: {current_url[:80]}")
        return False

    # 通过 __INITIAL_STATE__ 判断数据是否正常加载
    has_data = publisher._evaluate(f"""
        (() => {{
            const feedId = {json.dumps(feed_id)};
            const state = window.__INITIAL_STATE__;
            if (!state || !state.note || !state.note.noteDetailMap) return false;
            const detail = state.note.noteDetailMap[feedId];
            return !!(detail && detail.note && detail.comments);
        }})()
    """)
    return bool(has_data)


def extract_comments_from_state(publisher) -> list[dict]:
    """
    从当前页面的 __INITIAL_STATE__ 中提取评论列表。
    小红书评论数据结构: note.noteDetailMap[xxx].comments.list
    返回: [{"user_id": str, "nickname": str, "content": str, "likes": int}, ...]
    """
    raw = publisher._evaluate("""
        (() => {
            const state = window.__INITIAL_STATE__;
            if (!state || !state.note || !state.note.noteDetailMap) return "";

            const detailMap = state.note.noteDetailMap;
            const keys = Object.keys(detailMap);
            if (!keys.length) return "";

            const detail = detailMap[keys[0]];
            if (!detail) return "";

            // 评论在 comments.list 中
            const commentsObj = detail.comments;
            if (!commentsObj) return "";
            const list = commentsObj.list || [];
            if (!Array.isArray(list) || list.length === 0) return "";

            // 提取关键信息
            const result = list.map(c => {
                const userInfo = c.userInfo || {};
                return {
                    "user_id": userInfo.userId || "",
                    "nickname": userInfo.nickname || "",
                    "content": (c.content || "").trim(),
                    "likes": parseInt(c.likeCount) || 0,
                    "time": c.createTime || "",
                    "id": c.id || "",
                    "ip_location": c.ipLocation || "",
                    "sub_comment_count": parseInt(c.subCommentCount) || 0,
                };
            });

            return JSON.stringify(result);
        })()
    """)

    if not raw or not isinstance(raw, str):
        return []

    try:
        comments = json.loads(raw)
        if isinstance(comments, list):
            return comments
    except (json.JSONDecodeError, TypeError):
        pass

    return []


def try_load_more_comments(publisher) -> int:
    """
    尝试滚动页面加载更多评论。
    返回本次新加载的评论数（估算值）。
    """
    # 先记录滚动前的评论数
    before = publisher._evaluate("""
        (() => {
            const state = window.__INITIAL_STATE__;
            if (!state || !state.note || !state.note.noteDetailMap) return 0;
            const detailMap = state.note.noteDetailMap;
            const keys = Object.keys(detailMap);
            if (!keys.length) return 0;
            const list = detailMap[keys[0]]?.comments?.list || [];
            return list.length;
        })()
    """)

    if not isinstance(before, (int, float)):
        before = 0

    # 模拟真人滚动：缓慢、不规律
    scroll_steps = random.randint(2, 4)
    for step in range(scroll_steps):
        delta = random.randint(400, 900)
        publisher._evaluate(f"window.scrollBy(0, {delta})")
        time.sleep(random.uniform(1.0, 2.5))

    # 等待数据加载
    time.sleep(random.uniform(2.0, 4.0))

    # 尝试点击"展开更多回复"类按钮
    publisher._evaluate("""
        (() => {
            // 找所有可能展开更多回复的按钮/链接
            const texts = ['展开', '更多回复', '查看回复', '展开回复', '展开更多'];
            for (const el of document.querySelectorAll('span, div, a')) {
                const text = (el.textContent || '').trim();
                if (texts.some(t => text.includes(t)) && el.offsetParent !== null) {
                    if (!el.hasAttribute('data-xhs-expanded')) {
                        el.setAttribute('data-xhs-expanded', '1');
                        el.click();
                        return true;
                    }
                }
            }
            return false;
        })()
    """)

    time.sleep(random.uniform(1.5, 3.0))

    # 滚动后重新读取评论数
    after = publisher._evaluate("""
        (() => {
            const state = window.__INITIAL_STATE__;
            if (!state || !state.note || !state.note.noteDetailMap) return 0;
            const detailMap = state.note.noteDetailMap;
            const keys = Object.keys(detailMap);
            if (!keys.length) return 0;
            const list = detailMap[keys[0]]?.comments?.list || [];
            return list.length;
        })()
    """)

    if isinstance(after, (int, float)):
        return max(0, int(after) - int(before))
    return 0


def scrape_all_comments(publisher, feed_id: str, xsec_token: str,
                        max_scroll_rounds: int = 5) -> list[dict]:
    """
    打开帖子详情页，翻页拉取全部评论。

    参数:
        publisher: XiaohongshuPublisher 实例
        feed_id: 帖子ID
        xsec_token: xsec token
        max_scroll_rounds: 最大滚动次数（控制翻页深度）

    返回:
        [{"user_id": str, "nickname": str, "content": str, "likes": int}, ...]
    """
    detail_url = (f"https://www.xiaohongshu.com/explore/{feed_id}"
                  f"?xsec_token={xsec_token}&xsec_source=pc_feed")

    # 导航到帖子页（用 JS location.replace 跳转，SPA 兼容性更好）
    publisher._evaluate("window.location.replace(" + json.dumps(detail_url) + ")")
    human_sleep(5, 9)

    # 检查页面是否可访问
    accessible = _check_page_accessible(publisher, feed_id)
    if not accessible:
        # 等几秒再试一次
        human_sleep(3, 5)
        accessible = _check_page_accessible(publisher, feed_id)
    
    if not accessible:
        # 最后试一次：用 JS location.replace 重新加载
        print(f"  🔄 SPA数据未加载，尝试JS刷新...")
        publisher._evaluate("window.location.replace(" + json.dumps(detail_url) + ")")
        human_sleep(5, 8)
        accessible = _check_page_accessible(publisher, feed_id)
    
    if not accessible:
        print(f"  ⚠️  页面无法访问（已删除/隐私/风控重定向），跳过")
        return []

    # 首次提取评论
    comments = extract_comments_from_state(publisher)
    print(f"  📝 初始加载评论: {len(comments)} 条")

    # 尝试滚动加载更多
    for round_idx in range(max_scroll_rounds):
        # 模拟真人：不一定每次都滚到底
        if round_idx > 0 and random.random() < 0.25:
            print(f"  ⏸️  暂停滚动（模拟真人阅读习惯）")
            break

        new_count = try_load_more_comments(publisher)
        if new_count <= 0:
            print(f"  ✅ 评论已全部加载（第{round_idx+1}轮无新评论）")
            break

        print(f"  📝 第{round_idx+1}轮滚动加载: +{new_count} 条评论")
        comments = extract_comments_from_state(publisher)
        print(f"  📝 当前累计: {len(comments)} 条评论")

        # 随机停顿，模拟真人阅读
        human_sleep(2, 5)

    # 去重（按 user_id + comment_id 去重）
    seen = set()
    unique_comments = []
    for c in comments:
        key = f"{c.get('user_id', '')}:{c.get('id', '')}"
        if key == ":":
            # 没有ID就按内容去重
            key = c.get("content", "")
        if key and key not in seen:
            seen.add(key)
            unique_comments.append(c)

    if len(unique_comments) < len(comments):
        print(f"  📊 去重后: {len(unique_comments)} 条（原始{len(comments)}条）")
    return unique_comments
