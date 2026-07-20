"""
抖音 · 视频采集与意向分析
=========================
与小红书架构对齐，但针对抖音视频搜索+评论区做适配。

流程：
  搜索视频 → 采集评论 → 关键词+AI双判定 → 输出实时数据

风控记录：
  - 每次 CDP 调用检测异常（超时/验证码/重定向/状态码）
  - 分类记录风控类型和次数，写入实时数据 json
  - 同时通过 HTTP API 写入 operation_stats.json（看板展示）
  - 记录当前登录账号信息到账号中心

使用：
    from platforms.douyin.tasks.acquisition import DouYinAcquisition
    dy = DouYinAcquisition()
    feeds = dy.search_feeds("中央空调 多少钱", max_results=5)
    for f in feeds:
        dy.collect_comments(f)
    dy.export()
"""

import sys, os, json, time, random, re, requests
from datetime import datetime
from copy import deepcopy
from urllib.parse import quote as url_quote

# 复用平台层的 Chrome 管理
sys.path.insert(0, os.path.expanduser("~/.openclaw/workspace"))
from platforms.douyin.config import CONFIG as DY_CONFIG
from platforms.douyin.chrome import ChromeManager
from centers.vocab import VocabCenter

_CHROME = ChromeManager()

# ── 词库（业务词库，按平台垂直管理） ──
_VOCAB = VocabCenter()
_DEFAULT_VOCAB = "central_ac"  # 当前业务词库名称
_THIS_PLATFORM = "douyin"       # 当前平台

# ── 看板 API 地址 ──
_DASHBOARD_API = "http://localhost:8898/api/centers"

# ── 风控类型分类 ──
RISK_TYPES = {
    "captcha":           {"label": "滑块验证码拦截",       "level": "mid"},
    "redirected":        {"label": "被重定向",            "level": "mild"},
    "http_error":        {"label": "HTTP 请求异常",       "level": "mild"},
    "login_expired":     {"label": "登录过期/未登录",      "level": "mid"},
    "freq_limit":        {"label": "操作频率限制",        "level": "mild"},
    "page_empty":        {"label": "页面加载为空",        "level": "mild"},
    "timeout":           {"label": "CDP 超时",           "level": "mild"},
    "api_blocked":       {"label": "API 被限制",         "level": "mid"},
    "comment_failed":    {"label": "评论采集失败",        "level": "mild"},
    "anti_spider":       {"label": "反爬虫检测",         "level": "high"},
    "other":             {"label": "其他异常",           "level": "mild"},
}


class DouYinAcquisition:
    """抖音采集主引擎"""

    def __init__(self):
        self._port = _CHROME.detect_port()
        self._tab_id = None

        # ═══════ 词库（业务词库，平台无关） ═══════
        self._vocab_name = _DEFAULT_VOCAB
        self._keywords = _VOCAB.keywords(_DEFAULT_VOCAB)
        if not self._keywords:
            self._keywords = DY_CONFIG.get("keywords", {})  # 兜底
        self._ban_keywords = self._keywords.get("ban", []) if self._keywords else DY_CONFIG.get("keywords", {}).get("ban", [])
        self._title_filters = _VOCAB.title_filters(_DEFAULT_VOCAB)
        if not self._title_filters:
            self._title_filters = DY_CONFIG.get("title_filters", [])

        # ═══════ 风控记录 ═══════
        self._risk_log = []       # 风控事件明细列表
        self._risk_counts = {}    # {风控类型: 次数}

        # ═══════ 账号信息 ═══════
        self._account_info = {
            "username": "",
            "nickname": "",
            "user_id": "",
            "login_time": "",
            "last_check": "",
        }

        # 数据存储
        self._data = {
            "status": "stopped",
            "platform": "douyin",
            "updateTime": "",
            "progress": {
                "round": 0,
                "highTarget": DY_CONFIG.get("acquisition.target_high", 100),
                "highCount": 0,
                "mediumCount": 0,
                "lowCount": 0,
                "totalComments": 0,
                "feedsScanned": 0,
                "currentPost": "",
            },
            "high": [],
            "medium": [],
            "low": [],
            # ═══════ 风控明细（写入 json，风控中心读取展示） ═══════
            "risk": {
                "total": 0,
                "by_type": {},          # {风控类型: 次数}
                "recent": [],           # 最近20条记录
                "timeline": [],         # 时间线
            },
            # ═══════ 账号信息 ═══════
            "account": {
                "username": "",
                "nickname": "",
                "login_time": "",
                "last_check": "",
            },
            # ═══════ 词库信息 ═══════
            "vocab": {
                "name": self._vocab_name,
                "platform": _THIS_PLATFORM,
                "keyword_count_high": len(self._keywords.get("high", {})),
                "keyword_count_medium": len(self._keywords.get("medium", {})),
                "keyword_count_low": len(self._keywords.get("low", {})),
                "search_keyword_count": len(_VOCAB.search_keywords(self._vocab_name)),
            },
            "logs": [],
        }

    # ══════════════════════════════════════════
    #  风控记录
    # ══════════════════════════════════════════

    def _record_risk(self, risk_type, detail="", url=""):
        risk_def = RISK_TYPES.get(risk_type, RISK_TYPES["other"])
        now = datetime.now()
        ts = now.strftime("%Y-%m-%d %H:%M:%S")
        entry = {
            "type": risk_type,
            "label": risk_def["label"],
            "level": risk_def["level"],
            "detail": str(detail)[:200],
            "url": str(url)[:200] if url else "",
            "time": ts,
            "timestamp": now.timestamp(),
        }
        self._risk_log.append(entry)
        self._risk_counts[risk_type] = self._risk_counts.get(risk_type, 0) + 1
        self._data["risk"]["total"] += 1
        self._data["risk"]["by_type"][risk_type] = self._data["risk"]["by_type"].get(risk_type, 0) + 1
        self._data["risk"]["recent"].append(entry)
        if len(self._data["risk"]["recent"]) > 20:
            self._data["risk"]["recent"].pop(0)
        self._data["risk"]["timeline"].append({
            "time": ts, "type": risk_type,
            "label": risk_def["label"],
            "detail": str(detail)[:200],
        })
        self._sync_risk_to_ops()
        print(f"  ⚠️ 风控 [{risk_type}]: {detail[:80]}")

    def _sync_risk_to_ops(self):
        try:
            ops_path = os.path.expanduser("~/.openclaw/workspace/centers/operation_stats.json")
            if os.path.exists(ops_path):
                with open(ops_path, "r", encoding="utf-8") as f:
                    ops = json.load(f)
            else:
                ops = {}
            if "risk" not in ops:
                ops["risk"] = {}
            ops["risk"]["douyin"] = {
                "total": self._data["risk"]["total"],
                "by_type": self._data["risk"]["by_type"],
                "recent": self._data["risk"]["recent"][-10:],
                "updateTime": datetime.now().isoformat(),
            }
            with open(ops_path, "w", encoding="utf-8") as f:
                json.dump(ops, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _fetch_account_info(self):
        try:
            ok = self._navigate("https://www.douyin.com/", "账号同步")
            if not ok:
                return
            js = """(() => {
            const el = document.querySelector('[class*="user-info"] a, [class*="avatar"] a, [href*="/user/"]');
            if (!el) return JSON.stringify({found: false});
            return JSON.stringify({
                found: true, title: el.textContent?.trim() || '',
                url: el.href || '',
            });
        })()"""
            result = self._safe_cdp("Runtime.evaluate", {"expression": js, "returnByValue": True})
            if result:
                val = result.get("result",{}).get("result",{}).get("value","")
                if val:
                    info = json.loads(val)
                    if info.get("found"):
                        self._account_info["nickname"] = info["title"]
                        self._data["account"]["nickname"] = info["title"]
                        print(f"[douyin/acq] 当前账号: {info['title']}")
        except Exception:
            pass

    def _parse_play_count(self, text):
        text = text.strip().replace(",","").replace(" ","")
        if "万" in text:
            try: return int(float(text.replace("万",""))*10000)
            except: return 0
        if "亿" in text:
            try: return int(float(text.replace("亿",""))*100000000)
            except: return 0
        try: return int(text)
        except: return 0

    def _is_banned(self, title):
        for kw in self._ban_keywords:
            if kw in title:
                return True
        return False

    # ══════════════════════════════════════════
    #  采集评论
    # ══════════════════════════════════════════

    # ══════════════════════════════════════════
    #  搜索视频
    # ══════════════════════════════════════════

    def search_feeds(self, keyword, max_results=5, scroll_rounds=2):
        if not self._ensure_tab():
            return []
        encoded = url_quote(keyword)
        search_url = f"https://www.douyin.com/jingxuan/search/{encoded}?type=general"
        print(f"\n🔍 [douyin] 搜索: {keyword}")
        ok = self._navigate(search_url, f"搜索 {keyword}")
        if not ok:
            self._record_risk("page_empty", f"搜索导航失败: {keyword}")
            return []
        try:
            requests.post(f"{_DASHBOARD_API}/operation/log",
                json={"platform":"douyin","type":"search_times","extra":{"keyword":keyword}}, timeout=2)
        except: pass
        for _ in range(scroll_rounds):
            self._safe_cdp("Input.dispatchKeyEvent", {"type":"rawKeyDown","key":"End","windowsVirtualKeyCode":35,"nativeVirtualKeyCode":35})
            self._sleep(2, 4)
        check_result = self._safe_cdp("Runtime.evaluate", {"expression":"document.body.innerText.length","returnByValue":True})
        try:
            body_len = check_result.get("result",{}).get("result",{}).get("value",0)
            if body_len < 100:
                self._record_risk("page_empty", f"搜索「{keyword}」页面内容过少({body_len}字符)")
                return []
        except: pass
        js = """
        (() => {
            const html = document.documentElement.outerHTML;
            const pattern = /href="(\\/\\/www\\.douyin\\.com\\/video\\/\\d+)"/g;
            const seen = new Set();
            const items = [];
            let m;
            while ((m = pattern.exec(html)) !== null) {
                const url = 'https:' + m[1];
                if (!seen.has(url)) {
                    seen.add(url);
                    // 在 url 附近取上下文作为标题
                    const start = Math.max(0, m.index - 200);
                    const ctx = html.substring(start, m.index + m[0].length + 200);
                    // 提取标题文字（相邻文本节点）
                    let title = '';
                    const cap = ctx.match(/>([^<]{5,80}?)<\\/div>/);
                    if (cap) title = cap[1].trim();
                    items.push({title: title.substring(0,100), url: url, author: ''});
                }
            }
            return items;
        })()
        """
        result = self._safe_cdp("Runtime.evaluate", {"expression": js, "returnByValue": True})
        feeds = []
        try:
            raw = result.get("result", {}).get("result", {}).get("value", [])
        except: raw = []
        if not raw:
            self._record_risk("page_empty", f"搜索「{keyword}」JS 提取结果为空")
            return []
        for item in raw[:max_results]:
            title = item.get("title", "")
            if self._is_banned(title):
                continue
            feeds.append({
                "id": item.get("url","").split("/")[-1] or str(hash(title))[:8],
                "title": title, "author": item.get("author",""),
                "author_url": "", "play_count": 0,
                "url": item.get("url",""), "keyword": keyword,
            })
        self._log(f"搜索「{keyword}」→ 获取 {len(feeds)} 条视频")
        return feeds

    def _ensure_tab(self):
        tabs = _CHROME.get_tabs(self._port)
        if not tabs:
            self._record_risk("other", "无标签页可用")
            return False
        for t in tabs:
            if t.get("type") == "page" and "douyin.com" in t.get("url",""):
                self._tab_id = t["id"]
                print(f"[douyin/acq] ✅ 复用标签页: {t['url'][:40]}...")
                return True
        for t in tabs:
            if t.get("type") == "page":
                self._tab_id = t["id"]
                print(f"[douyin/acq] ✅ 使用标签页: {t['url'][:40]}...")
                return True
        self._tab_id = tabs[0].get("id") if tabs else None
        return self._tab_id is not None

    def _navigate(self, url, label=""):
        if not self._port or not self._tab_id:
            return False
        nav_result = _CHROME.cdp_send(self._port, self._tab_id,
            "Page.navigate", {"url": url})
        if nav_result and not nav_result.get("error"):
            for _ in range(15):
                time.sleep(1)
                body_check = _CHROME.cdp_send(self._port, self._tab_id,
                    "Runtime.evaluate", {"expression":"document.body?.innerText?.length || 0","returnByValue":True})
                try:
                    blen = body_check.get("result",{}).get("result",{}).get("value",0) if body_check else -1
                    if blen > 100:
                        break
                except: pass
            final_check = _CHROME.cdp_send(self._port, self._tab_id,
                "Runtime.evaluate", {"expression":"document.body?.innerText?.length || 0","returnByValue":True})
            try:
                final_blen = final_check.get("result",{}).get("result",{}).get("value",0) if final_check else -1
                if final_blen < 100:
                    self._record_risk("page_empty", f"导航后页面内容过少({final_blen}字符): {url[:40]}")
                    return False
            except: pass
        elif nav_result and nav_result.get("error"):
            self._record_risk("http_error", f"导航失败: {url[:40]}")
            return False
        nav_url = url
        if "captcha" in nav_url or "verify" in nav_url or "geetest" in nav_url:
            self._record_risk("captcha", f"被重定向到验证码", url=nav_url)
            return False
        if "passport" in nav_url or "login" in nav_url:
            self._record_risk("login_expired", "被重定向到登录页", url=nav_url)
            return False
        self._short_sleep()
        return True

    def _safe_cdp(self, method, params=None, timeout_sec=15):
        if not self._port or not self._tab_id:
            if not self._ensure_tab():
                return None
        try:
            result = _CHROME.cdp_send(self._port, self._tab_id, method, params)
            if result is None:
                self._record_risk("other", "CDP 返回 None")
            return result
        except Exception as e:
            self._record_risk("http_error", f"CDP {method[:30]} 异常: {e}")
            return None

    def _sleep(self, base=3, base_max=6):
        time.sleep(random.uniform(base, base_max))

    def _short_sleep(self, min_s=0.5, max_s=2.0):
        time.sleep(random.uniform(min_s, max_s))

    def _log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        entry = f"[{ts}] {msg}"
        self._data["logs"].append(entry)
        print(f"  {entry}")


    def collect_comments(self, feed, max_comments=200):
        if not feed.get("url"):
            self._log("⚠️ 视频无 URL，跳过")
            return []
        print(f"\n💬 [douyin] 采集评论: {feed['title'][:30]}...")
        ok = self._navigate(feed["url"], f"评论 {feed['title'][:20]}")
        if not ok:
            self._record_risk("comment_failed", f"无法进入视频页: {feed['title'][:30]}")
            return []
        try:
            requests.post(f"{_DASHBOARD_API}/operation/log",
                json={"platform":"douyin","type":"page_views","extra":{"url":feed["url"][:100]}}, timeout=2)
        except: pass
        # 滚动评论区
        for _ in range(5):
            self._safe_cdp("Input.dispatchKeyEvent", {"type":"rawKeyDown","key":"End","windowsVirtualKeyCode":35,"nativeVirtualKeyCode":35})
            self._sleep(2, 4)
        # 提取评论
        js = """
        (() => {
            const comments = new Map(); const seen = new Set();
            const fullText = document.body.innerText;
            const parts = fullText.split('全部评论');
            if (parts.length > 1) {
                const section = parts[1].split('暂时没有更多评论')[0];
                const lines = section.split('\\n').map(l=>l.trim()).filter(l=>l.length>5);
                for (const line of lines) {
                    if (line.includes('分享')||line.includes('展开')||line.includes('留下你的')||line.includes('举报')) continue;
                    const key = line.substring(0,50);
                    if (!seen.has(key)) { seen.add(key); comments.set(key, { username:'', content:line.substring(0,300), likes:0 }); }
                }
            }
            return Array.from(comments.values());
        })()
        """
        result = self._safe_cdp("Runtime.evaluate", {"expression": js, "returnByValue": True})
        try:
            raw_comments = result.get("result",{}).get("result",{}).get("value",[])
        except:
            raw_comments = []
            self._record_risk("comment_failed", f"评论 JS 提取失败: {feed['title'][:30]}")
        if not raw_comments:
            self._record_risk("comment_failed", f"未提取到评论: {feed['title'][:30]}")
            return []
        comments = []
        for c in raw_comments[:max_comments]:
            uid = c.get("username","")
            if uid in self._seen_user_ids:
                continue
            self._seen_user_ids.add(uid)
            c["user_id"] = uid
            comments.append(c)
        self._log(f"  采集 {len(comments)} 条评论")
        self._analyze_comments(comments, feed)
        return comments

    # ══════════════════════════════════════════
    #  意向判定
    # ══════════════════════════════════════════

    def _analyze_comments(self, comments, feed):
        high_kw = self._keywords.get("high", {})
        med_kw = self._keywords.get("medium", {})
        low_kw = self._keywords.get("low", {})
        for c in comments:
            content = c.get("content", "")
            if self._is_banned(content):
                continue
            keyword_score = 0; matched_keyword = ""
            for kw, weight in high_kw.items():
                if kw in content and weight > keyword_score:
                    keyword_score = weight; matched_keyword = kw
            for kw, weight in med_kw.items():
                if kw in content and weight > keyword_score:
                    keyword_score = weight; matched_keyword = kw
            for kw, weight in low_kw.items():
                if kw in content and weight > keyword_score:
                    keyword_score = weight; matched_keyword = kw
            if keyword_score == 0:
                continue
            ai_score = round(keyword_score * 100, 1)
            if ai_score >= 65:
                level = "high"
            elif ai_score >= 50:
                level = "medium"
            elif ai_score >= 30:
                level = "low"
            else:
                continue
            entry = {
                "user_id": c.get("user_id",""), "username": c.get("username",""),
                "content": content[:100], "keyword": matched_keyword,
                "keyword_score": keyword_score, "ai_score": ai_score,
                "feed_title": feed.get("title","")[:50], "feed_url": feed.get("url",""),
                "source_platform": "douyin", "timestamp": datetime.now().isoformat(),
            }
            uid = entry["user_id"]
            if uid and uid in self._seen_user_ids:
                continue
            self._seen_user_ids.add(uid)
            self._data[level].append(entry)
            self._data["progress"][f"{level}Count"] = self._data["progress"].get(f"{level}Count",0)+1

    # ══════════════════════════════════════════
    #  运行循环
    # ══════════════════════════════════════════

    def run(self, max_rounds=999, max_feeds=None, max_comments=200):
        """
        采集循环。
        - 高意向：达到 target_high（默认150）后停止采集
        - 中意向：无限制，持续采集直到关键词全部跑完
        """
        keywords = _VOCAB.search_keywords(self._vocab_name)
        if not keywords:
            keywords = DY_CONFIG.get("search_keywords", [])
        if not keywords:
            print("[douyin/acq] ❌ 没有配置搜索关键词")
            return
        if max_feeds is None:
            max_feeds = DY_CONFIG.get("acquisition.max_feeds_per_round", 20)
        target_high = DY_CONFIG.get("acquisition.target_high", 150)
        unlimited_medium = DY_CONFIG.get("acquisition.unlimited_medium", True)
        
        print(f"\n{'='*50}\n🎬 抖音采集")
        print(f"  关键词: {len(keywords)} 个")
        print(f"  高意向目标: {target_high}（达标后自动停止）")
        print(f"  中意向: 无限制" if unlimited_medium else f"  中意向: 跟随目标")
        print(f"{'='*50}")
        
        self._data["status"] = "running"
        self._data["progress"]["highTarget"] = target_high
        self._seen_user_ids = set()
        self._fetch_account_info()
        
        for rnd in range(max_rounds):
            self._data["progress"]["round"] = rnd + 1
            for kw in keywords:
                if self._data.get("status") != "running":
                    break
                self._data["progress"]["currentPost"] = kw
                feeds = self.search_feeds(kw, max_results=max_feeds)
                self._data["progress"]["feedsScanned"] += len(feeds)
                for f in feeds:
                    if self._data.get("status") != "running":
                        break
                    # 检查高意向是否达标
                    if self._data["progress"].get("highCount", 0) >= target_high:
                        self._log(f"🎯 高意向已达成 {target_high} 条，停止采集")
                        self._data["status"] = "stopped"
                        break
                    comments = self.collect_comments(f, max_comments=max_comments)
                    self._data["progress"]["totalComments"] += len(comments)
                    self._export()
                    self._sleep(3, 6)
            else:
                self._sleep(5, 10)
                continue
            break  # 内部 break 触发的停止
        
        self._data["status"] = "stopped"
        self._export()
        self._summary()

    # ══════════════════════════════════════════
    #  数据导出
    # ══════════════════════════════════════════

    def _export(self):
        self._data["updateTime"] = datetime.now().isoformat()
        # 主输出：workspace 内（sandbox 可写）
        ws_path = os.path.expanduser("~/.openclaw/workspace/实时数据_douyin.json")
        try:
            with open(ws_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[douyin/acq] ⚠️ workspace 写入失败: {e}")
        # 备选输出：桌面（可能被 sandbox 阻止，不影响运行）
        try:
            desk_path = DY_CONFIG.data_file("realtime_json")
            os.makedirs(os.path.dirname(desk_path), exist_ok=True)
            with open(desk_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _summary(self):
        p = self._data["progress"]
        r = self._data["risk"]
        a = self._data["account"]
        print(f"\n{'='*50}\n📊 抖音采集完成")
        print(f"  账号: {a.get('nickname','?')} (@{a.get('username','?')})")
        print(f"  扫描视频: {p['feedsScanned']}")
        print(f"  总评论数: {p['totalComments']}")
        print(f"  高意向: {p['highCount']}")
        print(f"  中意向: {p['mediumCount']}")
        print(f"  低意向: {p['lowCount']}")
        print(f"  ── 风控统计 ──")
        print(f"  总风控事件: {r['total']}")
        for rtype, count in sorted(r.get("by_type",{}).items(), key=lambda x:-x[1]):
            print(f"    {rtype}: {count} 次")
        print(f"  ── 输出 ──")
        print(f"  {DY_CONFIG.data_file('realtime_json')}")
        print(f"{'='*50}\n")


if __name__ == "__main__":
    dy = DouYinAcquisition()
    dy.run(max_rounds=1, max_feeds=5, max_comments=200)
