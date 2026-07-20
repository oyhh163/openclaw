"""
抖音社保采集 · 简单版
===================
不走 Page.navigate（被风控拦截），全程用 Runtime.evaluate 操作

用法：
    python3 platforms/douyin/tasks/douyin_collect_simple.py [词库名]
    
    默认用 social_security（社保词库）
    也可以：python3 platforms/douyin/tasks/douyin_collect_simple.py central_ac
"""

import sys, os, json, time, random, re, requests
from datetime import datetime
from urllib.parse import quote

sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
from centers.vocab import VocabCenter

PORT = 18800
VOCAB = VocabCenter()

# ── 风控类型 ──
RISK_TYPES = {
    "captcha": {"label": "滑块验证码拦截", "level": "high"},
    "redirected": {"label": "被重定向", "level": "mild"},
    "page_empty": {"label": "页面加载为空", "level": "mild"},
    "timeout": {"label": "CDP 超时", "level": "mild"},
    "comment_failed": {"label": "评论采集失败", "level": "mild"},
    "other": {"label": "其他异常", "level": "mild"},
}


def get_tab():
    """获取一个可用的抖音页面标签页"""
    tabs = requests.get(f"http://127.0.0.1:{PORT}/json", timeout=5).json()
    # 优先用搜索页标签页
    for t in tabs:
        u = t.get("url", "")
        if "douyin.com" in u and "page" == t.get("type", ""):
            return t["id"], t.get("url", "")
    # 任何 douyin 页面
    for t in tabs:
        u = t.get("url", "")
        if "douyin.com" in u:
            return t["id"], u
    return None, None


def cdp(method, params=None, timeout_sec=20):
    """CDP HTTP API"""
    if not TAB_ID:
        return None
    if params is None:
        params = {}
    payload = {"id": int(time.time() * 1000) % 100000, "method": method, "params": params}
    try:
        r = requests.post(
            f"http://127.0.0.1:{PORT}/json/devtools/page/{TAB_ID}",
            json=payload, timeout=timeout_sec
        )
        if r.status_code != 200:
            return None
        return r.json()
    except Exception as e:
        return {"error": str(e)}


def js(expr):
    """执行 JS 并返回值"""
    r = cdp("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
    if r and r.get("result"):
        return r["result"].get("result", {}).get("value")
    return None


def js_void(expr):
    """执行 JS 不返回值"""
    cdp("Runtime.evaluate", {"expression": expr, "returnByValue": True})


def navigate(url, wait_min=5, wait_max=8):
    """用 window.location.href 导航（模拟用户操作）"""
    print(f"  🔗 导航到: {url[:60]}...")
    safe_url = json.dumps(url)
    js_void(f"window.location.href = {safe_url}")
    time.sleep(random.uniform(wait_min, wait_max))
    
    # 检查是否被重定向到验证码
    cur = js("window.location.href") or ""
    if "nocaptcha" in cur or "captcha" in cur:
        print(f"  ⚠️ 验证码拦截: {cur[:50]}")
        return False
    if "passport" in cur or "login" in cur:
        print(f"  ⚠️ 登录过期: {cur[:50]}")
        return False
    return True


def search(keyword, max_scroll=2):
    """搜索关键词，返回视频列表"""
    print(f"\n🔍 搜索: {keyword}")
    encoded = quote(keyword)
    ok = navigate(f"https://www.douyin.com/search/{encoded}?type=general")
    if not ok:
        return []
    
    # 滚动加载
    for _ in range(max_scroll):
        js_void("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(random.uniform(2, 4))
    
    # 从页面文本提取视频信息
    text = js("document.body.innerText") or ""
    lines = text.split("\n")
    
    videos = []
    seen = set()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # 视频行特征：#标签 + @作者 + ·时间
        if "#" in line and "@" in line and "·" in line and 20 < len(line) < 300:
            key = line[:60]
            if key not in seen:
                seen.add(key)
                # 提取作者
                author = ""
                at_idx = line.find("@")
                if at_idx >= 0:
                    rest = line[at_idx+1:]
                    if rest:
                        author = "@" + rest.split()[0]
                
                # 提取赞数（行首的数字）
                like_count = 0
                num_match = re.match(r"^(\d+\.?\d*[万]?)", line)
                if num_match:
                    like_str = num_match.group(1)
                    if "万" in like_str:
                        like_count = int(float(like_str.replace("万", "")) * 10000)
                    else:
                        like_count = int(like_str)
                
                videos.append({
                    "text": line,
                    "author": author,
                    "like_count": like_count,
                })
    
    # 按赞数排序
    videos.sort(key=lambda x: -x["like_count"])
    print(f"  → 找到 {len(videos)} 个视频")
    for v in videos[:5]:
        print(f"    👍{v['like_count']} {v['text'][:60]}")
    
    return videos


def collect_comments(video_info, max_scroll=5):
    """打开视频采集评论"""
    print(f"\n💬 采集评论: {video_info['text'][:30]}...")
    
    # 从文本提取可能的视频URL
    text = video_info["text"]
    
    # 直接导航到视频页（我们需要视频的ID）
    # 从搜索页用点击方式打开，但我们现在直接用导航
    # 先导航到搜索页用搜索词的第一个词，再提取视频URL
    # 但更好的方式：直接导航到视频详情页
    # 抖音视频URL模式：https://www.douyin.com/video/{ID}
    # 但我们没有ID
    
    # 方法：点击当前页面上的视频卡片（需要坐标）
    # 不行，我们需要视频URL才能导航
    
    # 方法：在搜索页中用JS找出视频卡片并提取链接
    # 抖音搜索页的视频卡片是div，不是a标签，不直接暴露链接
    
    # 方法：在当前搜索页中用 RENDER_DATA 解析视频ID
    render_data = js("document.getElementById('RENDER_DATA')?.textContent || ''")
    if render_data:
        decoded = __import__('urllib.parse').unquote(render_data)
        # 找视频ID
        ids = re.findall(r'"aweme_id"\s*:\s*"(\d{15,25})"', decoded)
        if ids:
            video_ids = list(set(ids))[:5]
            print(f"  🆔 找到视频ID: {video_ids}")
            # 取第一个视频
            vid = video_ids[0]
            video_url = f"https://www.douyin.com/video/{vid}"
            return collect_comments_from_url(video_url, video_info, max_scroll)
    
    # fallback: 使用搜索结果中的图文笔记(用modal_id)
    # 在搜索页URL追加modal_id = 视频ID
    return []


def collect_comments_from_url(video_url, feed_info, max_scroll=5):
    """从视频URL采集评论"""
    ok = navigate(video_url, 5, 8)
    if not ok:
        return []
    
    # 等待评论加载
    time.sleep(random.uniform(3, 5))
    
    # 滚动评论区
    for _ in range(max_scroll):
        js_void("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(random.uniform(2, 4))
    
    # 提取评论
    text = js("document.body.innerText") or ""
    
    # 找评论区（在"全部评论"和"暂时没有更多评论"之间）
    comments = []
    parts = text.split("全部评论")
    if len(parts) > 1:
        comment_section = parts[1].split("暂时没有更多评论")[0]
        lines = [l.strip() for l in comment_section.split("\n") if l.strip()]
        
        for line in lines:
            if len(line) < 5 or len(line) > 500:
                continue
            if any(x in line for x in ["分享", "回复", "展开", "留下你的", "举报", "推荐视频"]):
                continue
            comments.append(line)
    
    print(f"  → 采集到 {len(comments)} 条评论")
    for c in comments[:5]:
        print(f"    💬 {c[:60]}")
    
    return comments


def analyze_intent(comments, keyword, vocab_name="social_security"):
    """用词库判定意向"""
    keywords = VOCAB.keywords(vocab_name)
    high_kw = keywords.get("high", {})
    med_kw = keywords.get("medium", {})
    low_kw = keywords.get("low", {})
    ban_kw = keywords.get("ban", [])
    
    results = {"high": [], "medium": [], "low": []}
    
    for comment in comments:
        # 排除
        banned = False
        for bk in ban_kw:
            if bk in comment:
                banned = True
                break
        if banned:
            continue
        
        # 判定意向
        score = 0
        matched = ""
        
        for kw, w in high_kw.items():
            if kw in comment and w > score:
                score = w
                matched = kw
        for kw, w in med_kw.items():
            if kw in comment and w > score:
                score = w
                matched = kw
        for kw, w in low_kw.items():
            if kw in comment and w > score:
                score = w
                matched = kw
        
        if score == 0:
            continue
        
        ai_score = round(score * 100, 1)
        if ai_score >= 65:
            level = "high"
        elif ai_score >= 50:
            level = "medium"
        elif ai_score >= 30:
            level = "low"
        else:
            continue
        
        results[level].append({
            "text": comment[:100],
            "keyword": matched,
            "score": ai_score,
            "search_keyword": keyword,
            "source_platform": "douyin",
            "timestamp": datetime.now().isoformat(),
        })
    
    return results


def save_results(all_results, vocab_name="social_security"):
    """保存结果到实时数据JSON"""
    from platforms.douyin.config import CONFIG as DY_CONFIG
    
    now = datetime.now()
    data = {
        "status": "stopped",
        "platform": "douyin",
        "vocab": vocab_name,
        "updateTime": now.isoformat(),
        "progress": {
            "highCount": len(all_results.get("high", [])),
            "mediumCount": len(all_results.get("medium", [])),
            "lowCount": len(all_results.get("low", [])),
        },
        "high": all_results.get("high", []),
        "medium": all_results.get("medium", []),
        "low": all_results.get("low", []),
        "risk": {"total": 0, "by_type": {}, "recent": [], "timeline": []},
        "logs": [],
    }
    
    output_path = DY_CONFIG.data_file("realtime_json")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    print(f"\n📁 保存到: {output_path}")
    print(f"  高意向: {data['progress']['highCount']}")
    print(f"  中意向: {data['progress']['mediumCount']}")
    print(f"  低意向: {data['progress']['lowCount']}")
    
    return output_path


# ══════════════════════════════════════════
#  主流程
# ══════════════════════════════════════════

def main():
    vocab_name = sys.argv[1] if len(sys.argv) > 1 else "social_security"
    
    # 获取搜索词
    search_keywords = VOCAB.search_keywords(vocab_name)
    print(f"🎬 抖音社保采集 · 词库: {vocab_name}")
    print(f"   搜索词: {len(search_keywords)} 个")
    print(f"   取前5个测试")
    
    # 找标签页
    global TAB_ID
    TAB_ID, cur_url = get_tab()
    if not TAB_ID:
        print("❌ 没有抖音页面标签页，请先用 browser 打开抖音")
        return
    
    print(f"✅ 标签页: {cur_url[:50]}...")
    
    # 先导航到抖音首页确保干净
    navigate("https://www.douyin.com/", 3, 5)
    
    all_results = {"high": [], "medium": [], "low": []}
    
    # 只跑前5个搜索词
    for kw in search_keywords[:5]:
        videos = search(kw)
        if not videos:
            print("  ⚠️ 未找到视频")
            continue
        
        # 取前3个视频提交评论（赞数最多的）
        for v in videos[:3]:
            # 获取该视频的评论（先找视频ID）
            # 重新加载搜索页并用modal_id点击
            encoded = quote(kw)
            navigate(f"https://www.douyin.com/search/{encoded}?type=general", 4, 6)
            time.sleep(2)
            
            # 从RENDER_DATA找视频ID
            rd = js("document.getElementById('RENDER_DATA')?.textContent || ''")
            if rd:
                decoded = __import__('urllib.parse').unquote(rd)
                ids = re.findall(r'"aweme_id"\s*:\s*"(\d{15,25})"', decoded)
                if ids:
                    vid = ids[0]
                    comments = collect_comments_from_url(
                        f"https://www.douyin.com/video/{vid}",
                        v
                    )
                    
                    # 判定意向
                    result = analyze_intent(comments, kw, vocab_name)
                    for level in ["high", "medium", "low"]:
                        all_results[level].extend(result[level])
                    
                    print(f"  判定: 高{len(result['high'])}/中{len(result['medium'])}/低{len(result['low'])}")
                    
                    # 每采集一个视频休息
                    time.sleep(random.uniform(5, 10))
        
        # 每搜索一个词休息
        time.sleep(random.uniform(8, 15))
    
    # 保存
    save_results(all_results, vocab_name)


if __name__ == "__main__":
    main()
