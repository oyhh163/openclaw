"""
小红书平台 · 意向用户采集分析 — 主任务
=======================================
按任务/活动关联词库采集意向用户，完成后可调用 fill_red_ids 子任务补号。

独立运行：
  python3 acquisition.py
"""
from __future__ import annotations

_OPENCLAW_CODE_REV = "20260610-vocab5"

import sys, os, json, time, random, re, urllib.parse, urllib.request
from datetime import datetime

_PLATFORM_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..")
if _PLATFORM_DIR not in sys.path:
    sys.path.insert(0, _PLATFORM_DIR)

from platforms.xiaohongshu.chrome import (
    create_temp_tab, close_tab_by_id, get_tab_list,
    detect_port, human_delay
)
from platforms.xiaohongshu.config import CONFIG

# 从配置中心读取
CONFIG.load()
REALTIME_JSON = CONFIG.data_file("realtime_json")
REALTIME_TXT = CONFIG.data_file("realtime_txt")
XHS_PORTS = CONFIG.get("chrome.ports", [18800, 9222])
_ACQ_STOP_EVENT = None
_PANEL_LOG_HOOK = None


def _cdp_ports() -> list[int]:
    """优先使用 OpenClaw 本地控制面板指定的 CDP 端口。"""
    env_port = os.environ.get("OPENCLAW_CDP_PORT", "").strip()
    if env_port:
        try:
            preferred = int(env_port)
            return [preferred] + [p for p in XHS_PORTS if p != preferred]
        except ValueError:
            pass
    return list(XHS_PORTS)


RISK_CONTROL = CONFIG.get("acquisition.delay", {
    "page_load": [3, 6],
    "scroll": [0.5, 1.5],
    "after_post": [2, 4],
    "after_round": [5, 10],
    "after_empty": [3, 6],
})

try:
    import websockets.sync.client as ws_client
except ImportError:
    ws_client = None

# ===================== 数据管理 =====================

_realtime_data = None
_seen_uids_global = set()
_seen_scanned_keys = set()
_campaign_id = ""
_source_id = ""
_sync_hook = None
_sync_lead_hook = None


def _lead_key(user_id: str, note_id: str) -> tuple[str, str]:
    return (str(user_id or ""), str(note_id or ""))


def _persist_lead(level: str, entry: dict) -> None:
    """单条评论实时写入本地 SQLite，并上传服务器 DB。"""
    if not _campaign_id or not _source_id:
        return
    try:
        from centers.intent import db as _db
        _db.init_db()
        _db.upsert_lead(_campaign_id, _source_id, level, entry)
    except Exception as e:
        print(f"[采集] 本地 DB 写入失败 ({level}): {e}")
    try:
        if _sync_lead_hook:
            _sync_lead_hook(level, entry)
        else:
            from centers.intent.sync_client import sync_lead_to_server
            if not sync_lead_to_server(_campaign_id, _source_id, level, entry):
                print(f"[采集] 服务器同步失败 ({level}): {entry.get('nickname', '')[:20]}")
    except Exception as e:
        print(f"[采集] 服务器同步异常 ({level}): {e}")


def _persist_run_progress() -> None:
    if not _campaign_id or not _source_id or not _realtime_data:
        return
    try:
        from centers.intent import db as _db
        _db.init_db()
        p = _realtime_data.get("progress") or {}
        _db.upsert_run(
            _campaign_id,
            _source_id,
            status=str(_realtime_data.get("status") or "running"),
            high_target=int(p.get("highTarget") or 100),
            high_count=len(_realtime_data.get("high") or []),
            medium_count=len(_realtime_data.get("medium") or []),
            low_count=len(_realtime_data.get("low") or []),
            possible_count=len(_realtime_data.get("possible") or []),
            feeds_scanned=int(p.get("feedsScanned") or 0),
            total_comments=int(p.get("totalComments") or 0),
            round=int(p.get("round") or 0),
            current_post=str(p.get("currentPost") or ""),
            update_time=_realtime_data.get("updateTime") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
    except Exception as e:
        print(f"[采集] DB 进度更新失败: {e}")


def _trigger_sync() -> None:
    if not _sync_hook:
        return
    try:
        _sync_hook()
    except Exception as e:
        print(f"[采集] 同步服务器失败: {e}")


def _load():
    """从 DB 或 JSON 加载已有数据"""
    global _realtime_data, _seen_uids_global, _seen_scanned_keys
    default = {
        "status": "running", "updateTime": "",
        "progress": {
            "round": 0, "highTarget": 100,
            "highCount": 0, "mediumCount": 0, "lowCount": 0,
            "possibleCount": 0, "scannedCount": 0,
            "totalComments": 0, "feedsScanned": 0, "currentPost": "",
        },
        "high": [], "medium": [], "low": [], "possible": [], "scanned": [], "logs": [],
    }
    if _campaign_id and _source_id:
        try:
            from centers.intent import db as _db
            _db.init_db()
            existing = _db.load_realtime(_campaign_id, _source_id, high_target=default["progress"]["highTarget"])
            if existing:
                for key in default:
                    if key not in existing:
                        existing[key] = default[key]
                _realtime_data = existing
                _seen_uids_global = set()
                _seen_scanned_keys = set()
                for level in ("high", "medium", "low", "possible", "scanned"):
                    for u in _realtime_data.get(level) or []:
                        if u.get("user_id"):
                            _seen_uids_global.add(u["user_id"])
                        _seen_scanned_keys.add(_lead_key(u.get("user_id"), u.get("note_id")))
                print(
                    f"[采集] 已从 DB 加载: 高{len(existing.get('high', []))} "
                    f"中{len(existing.get('medium', []))} 扫描{len(existing.get('scanned', []))}"
                )
                return
        except Exception as e:
            print(f"[采集] DB 加载失败，回退 JSON: {e}")
    if os.path.exists(REALTIME_JSON):
        with open(REALTIME_JSON, "r", encoding="utf-8") as f:
            existing = json.load(f)
        for key in default:
            if key not in existing:
                existing[key] = default[key]
        _realtime_data = existing
        _seen_uids_global = set(existing.get("_seen_uids") or [])
        for level in ("high", "medium", "low", "possible"):
            for u in existing.get(level) or []:
                if u.get("user_id"):
                    _seen_uids_global.add(u["user_id"])
        _seen_scanned_keys = set()
        for u in existing.get("scanned") or []:
            _seen_scanned_keys.add(_lead_key(u.get("user_id"), u.get("note_id")))
        print(f"[采集] 加载已有数据: 高{len(existing.get('high',[]))} 中{len(existing.get('medium',[]))}")
    else:
        _realtime_data = default
        _seen_scanned_keys = set()

def _save():
    _realtime_data["updateTime"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    p = _realtime_data["progress"]
    p["highCount"] = len(_realtime_data.get("high", []))
    p["mediumCount"] = len(_realtime_data.get("medium", []))
    p["possibleCount"] = len(_realtime_data.get("possible", []))
    p["lowCount"] = len(_realtime_data.get("low", []))
    p["scannedCount"] = len(_realtime_data.get("scanned", []))
    
    _realtime_data["_seen_uids"] = list(_seen_uids_global)
    save_data = dict(_realtime_data)
    su = save_data.get("_seen_uids")
    if isinstance(su, set):
        save_data["_seen_uids"] = list(su)
    with open(REALTIME_JSON, "w", encoding="utf-8") as f:
        json.dump(save_data, f, ensure_ascii=False, indent=2)

    if _campaign_id and _source_id:
        try:
            from centers.intent import db as _db
            _db.init_db()
            _db.sync_realtime_snapshot(_campaign_id, _source_id, _realtime_data)
        except Exception as e:
            print(f"[采集] 本地 DB 快照失败: {e}")

    _persist_run_progress()
    try:
        from centers.intent.sync_client import sync_progress_to_server
        sync_progress_to_server(
            _campaign_id,
            _source_id,
            status=str(_realtime_data.get("status") or "running"),
            progress=dict(_realtime_data.get("progress") or {}),
        )
    except Exception:
        pass
    _trigger_sync()
    
    # 同步写入报告
    try:
        lines = [
            f"= 中央空调意向用户采集 实时报告 =",
            f"更新时间: {_realtime_data['updateTime']}",
            f"状态: {_realtime_data['status']}",
            f"进度: 🔥高意向 {p['highCount']}/{p['highTarget']} | 👀中意向 {p['mediumCount']} | 💭可能意向 {p.get('possibleCount',0)}",
            f"评论: {p['totalComments']} | 帖子: {p['feedsScanned']} | 轮次: {p['round']}",
        ]
        for level, label, emoji in [
            ("high", "🔥 高意向", "🟢"),
            ("medium", "👀 中意向", "🟡"),
            ("possible", "💭 可能意向", "⚪"),
        ]:
            items = _realtime_data.get(level, [])
            if items:
                lines.append(f"\n{'='*40}")
                lines.append(f"{emoji} {label} ({len(items)}条)")
                for u in items[:50]:
                    score = u.get("score", 0) or 0
                    content = (u.get("content", "") or "")[:60]
                    nickname = u.get("nickname", "?")
                    tag = ""
                    if u.get("_ori_level"):
                        tag = f"[原{u.get('_ori_level')}]"
                    elif u.get("_promoted"):
                        tag = "[提升]"
                    lines.append(f"  @{nickname} (评分{score:.0f}){tag} {content}")
        
        lines.append(f"\n📋 运行日志:")
        for log in (_realtime_data.get("logs") or [])[-20:]:
            lines.append(f"  {log}")
        
        with open(REALTIME_TXT, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except:
        pass

def _log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    _realtime_data.setdefault("logs", []).append(line)
    _realtime_data["logs"] = _realtime_data["logs"][-100:]
    hook = _PANEL_LOG_HOOK
    if callable(hook):
        try:
            hook(line)
        except Exception:
            pass
    if _campaign_id and _source_id:
        try:
            from centers.intent import db as _db
            _db.init_db()
            _db.append_log(
                _campaign_id,
                _source_id,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                msg,
            )
        except Exception:
            pass
    _save()

# ===================== 搜索 & 评论爬取 =====================

def _search(keyword, max_scrolls=3):
    """用 CDP 搜索帖子"""
    encoded_kw = urllib.parse.quote(keyword)
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={encoded_kw}&source=web_explore_feed"
    
    port = detect_port(_cdp_ports())
    if not port:
        _log("❌ Chrome 不可用，无法搜索")
        return []
    
    try:
        new_id, new_info = create_temp_tab(port)
        ws_url = new_info["webSocketDebuggerUrl"]
    except Exception as e:
        _log(f"⚠️ 创建标签页失败: {e}")
        return []
    
    ws = None
    try:
        ws = ws_client.connect(ws_url, timeout=25)
    except Exception as e:
        print(f"    ⚠️ WS连接失败: {e}")
        try:
            close_tab_by_id(new_id, port)
        except:
            pass
        return []
    
    msg_id = [0]
    def cmd(m, p=None):
        msg_id[0] += 1
        ws.send(json.dumps({"id": msg_id[0], "method": m, "params": p or {}}))
        while True:
            try:
                r = json.loads(ws.recv(timeout=25))
            except:
                return {}
            if "id" in r and r["id"] == msg_id[0]:
                return r.get("result", {})
    
    items = []
    try:
        cmd("Page.enable")
        time.sleep(0.5)
        cmd("Page.navigate", {"url": search_url})
        time.sleep(8)
        
        for retry in range(6):
            js = """(() => {
                const s = window.__INITIAL_STATE__;
                if (!s || !s.search || !s.search.feeds) return "WAIT";
                const feeds = s.search.feeds;
                const data = feeds.value || feeds._value || [];
                if (!data || !data.length) return "EMPTY";
                return JSON.stringify(data);
            })()"""
            r = cmd("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
            raw = (r.get("result") or {}).get("value", "")
            if raw and raw not in ("[]", "WAIT", "EMPTY"):
                items = json.loads(raw)
                break
            time.sleep(3)
        
        # 翻页
        for _ in range(max_scrolls - 1):
            cmd("Runtime.evaluate", {"expression": f"window.scrollBy(0, {random.randint(400,800)})"})
            time.sleep(1.5)
            r = cmd("Runtime.evaluate", {
                "expression": """(() => {
                    const s = window.__INITIAL_STATE__?.search?.feeds;
                    if (!s) return "[]";
                    const data = s.value || s._value || [];
                    return JSON.stringify(data || []);
                })()""",
                "returnByValue": True, "awaitPromise": True,
            })
            raw = (r.get("result") or {}).get("value", "")
            if raw and raw not in ("[]", "EMPTY"):
                try:
                    more = json.loads(raw)
                    if isinstance(more, list) and len(more) > len(items):
                        items = more
                except:
                    pass
    except Exception as e:
        _log(f"⚠️ 搜索异常: {e}")
    finally:
        try:
            ws.close()
        except:
            pass
        close_tab_by_id(new_id, port)
    
    # 提取标准格式（XHS 搜索页 noteCard 使用 displayTitle / interactInfo）
    feeds = []
    seen_ids: set[str] = set()
    for f in items:
        if not isinstance(f, dict):
            continue
        note = f.get("noteCard") or f
        if not isinstance(note, dict):
            continue
        raw_id = str(f.get("id") or note.get("noteId") or note.get("id") or "").strip()
        if "#" in raw_id:
            raw_id = raw_id.split("#", 1)[0]
        if not raw_id or raw_id in seen_ids:
            continue
        seen_ids.add(raw_id)

        title = (
            note.get("displayTitle")
            or note.get("title")
            or note.get("desc")
            or ""
        ).strip()
        interact = note.get("interactInfo") or {}
        cc_raw = interact.get("commentCount") or note.get("commentCount") or note.get("comments") or 0
        try:
            comment_count = int(str(cc_raw).replace(",", "").strip() or 0)
        except (TypeError, ValueError):
            comment_count = 0

        feeds.append({
            "id": raw_id,
            "title": title,
            "commentCount": comment_count,
            "xsecToken": f.get("xsecToken", "") or note.get("xsec_token", "") or note.get("xsecToken", ""),
        })
    if feeds:
        _log(f"🔍 搜索「{keyword}」找到 {len(feeds)} 篇")
    else:
        _log(f"🔍 搜索「{keyword}」无结果")
    return feeds

def _get_comments(feed_id, xsec_token="", max_scroll=3):
    """用 CDP 获取帖子评论"""
    tokens = [xsec_token] if xsec_token and len(xsec_token) > 5 else [""]
    
    for token in tokens:
        detail_url = f"https://www.xiaohongshu.com/explore/{feed_id}?xsec_token={token}&xsec_source=pc_feed"
        
        port = detect_port(_cdp_ports())
        if not port:
            return []
        
        try:
            new_id, new_info = create_temp_tab(port)
        except Exception:
            continue
        
        ws = None
        try:
            ws = ws_client.connect(new_info["webSocketDebuggerUrl"], timeout=20)
        except:
            close_tab_by_id(new_id, port)
            continue
        
        msg_id = [0]
        def cmd(m, p=None):
            msg_id[0] += 1
            ws.send(json.dumps({"id": msg_id[0], "method": m, "params": p or {}}))
            while True:
                try:
                    r = json.loads(ws.recv(timeout=20))
                except:
                    return {}
                if "id" in r and r["id"] == msg_id[0]:
                    return r.get("result", {})
        
        comments = []
        try:
            cmd("Page.enable")
            time.sleep(0.5)
            cmd("Page.navigate", {"url": detail_url})
            time.sleep(random.uniform(3, 6))
            
            # 提取评论
            js = """(() => {
                const s = window.__INITIAL_STATE__;
                if (!s || !s.note || !s.note.noteDetailMap) return "NO_DATA";
                const keys = Object.keys(s.note.noteDetailMap);
                if (!keys.length) return "NO_DETAIL";
                const d = s.note.noteDetailMap[keys[0]];
                const list = d.comments?.list || [];
                if (!Array.isArray(list)) return "NO_LIST";
                return JSON.stringify(list.map(c => ({
                    user_id: c.userInfo?.userId || "",
                    nickname: c.userInfo?.nickname || "",
                    content: (c.content || "").trim(),
                    likes: parseInt(c.likeCount) || 0,
                    time: c.createTime || "",
                    id: c.id || "",
                })));
            })()"""
            r = cmd("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
            raw = (r.get("result") or {}).get("value", "")
            if raw and raw not in ("NO_DATA", "NO_DETAIL", "NO_LIST"):
                comments = json.loads(raw)
            
            # 滚动加载更多
            for _ in range(max_scroll - 1):
                cmd("Runtime.evaluate", {"expression": f"window.scrollBy(0,{random.randint(400,800)})"})
                time.sleep(random.uniform(0.5, 1.5))
                r = cmd("Runtime.evaluate", {"expression": js.replace("return JSON.stringify(", "return JSON.stringify("),
                                                 "returnByValue": True, "awaitPromise": True})
                raw2 = (r.get("result") or {}).get("value", "")
                if raw2 and raw2 != "[]":
                    try:
                        nl = json.loads(raw2)
                        if len(nl) > len(comments):
                            comments = nl
                    except:
                        pass
            
            return comments
        except:
            pass
        finally:
            try:
                ws.close()
            except:
                pass
            close_tab_by_id(new_id, port)
    
    return []

# ===================== 关键词（从配置中心读取）=====================

HIGH_KEYWORDS = CONFIG.get("keywords.high", {})
MEDIUM_KEYWORDS = CONFIG.get("keywords.medium", {})
LOW_KEYWORDS = CONFIG.get("keywords.low", {})
BAN_KEYWORDS = CONFIG.get("keywords.ban", [])
SEARCH_KEYWORDS = CONFIG.get("search_keywords", [])
TITLE_FILTER = CONFIG.get("title_filters", ["空调", "中央空调"])
_TASK_VOCAB_ID = ""
_DEFAULT_SEARCH_KWS = tuple(SEARCH_KEYWORDS[:5])


def _is_platform_default_keywords(keywords: list) -> bool:
    if not keywords or not _DEFAULT_SEARCH_KWS:
        return False
    return tuple(keywords[: min(3, len(keywords))]) == _DEFAULT_SEARCH_KWS[: min(3, len(_DEFAULT_SEARCH_KWS))]


def _server_base_url(config: dict | None = None) -> str:
    cfg = config or {}
    return (
        os.environ.get("OPENCLAW_SERVER")
        or cfg.get("server_url")
        or cfg.get("_server_url")
        or ""
    ).strip().rstrip("/")


def _auth_headers() -> dict[str, str]:
    token = (os.environ.get("OPENCLAW_AUTH_TOKEN") or "").strip()
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _resolve_vocab_id(config: dict) -> str:
    """任务 config → 服务器活动 API → 本地 IntentCenter。"""
    vid = (config.get("vocab_id") or "").strip()
    if vid:
        return vid
    cid = (config.get("campaign_id") or config.get("intent_campaign_id") or "").strip()
    if not cid:
        return ""
    server = _server_base_url(config)
    if server:
        try:
            url = f"{server}/api/centers/intent/campaign?id={urllib.parse.quote(cid)}"
            req = urllib.request.Request(url, headers=_auth_headers(), method="GET")
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and not data.get("error"):
                vid = (data.get("vocab_id") or "").strip()
                if vid:
                    config["vocab_id"] = vid
                    return vid
        except Exception as e:
            print(f"[采集] 服务器活动词库解析失败 ({cid}): {e}")
    try:
        from centers.intent.center import IntentCenter
        camp = IntentCenter().get_campaign(cid) or {}
        vid = (camp.get("vocab_id") or "").strip()
        if vid:
            config["vocab_id"] = vid
        return vid
    except Exception:
        return ""


def _inline_search_keywords(config: dict) -> list[str]:
    inline = config.get("_vocab_keywords") or config.get("search_keywords") or []
    if isinstance(inline, str):
        inline = [k.strip() for k in inline.split(",") if k.strip()]
    return [str(k).strip() for k in inline if str(k).strip()]

def _analyze(comments, post_title, feed_id, search_keyword=""):
    """分析评论；未命中关键词的也写入 scanned，并逐条落库。"""
    ban = re.compile("|".join(BAN_KEYWORDS), re.IGNORECASE) if BAN_KEYWORDS else None
    
    results = {"high": [], "medium": [], "low": [], "scanned": []}
    seen = set()
    
    for c in comments:
        content = c.get("content", "")
        uid = c.get("user_id", "")
        
        if not uid or not content:
            continue
        if uid in seen:
            continue
        if ban and ban.search(content):
            continue
        
        kw_score = 0.0
        kw_matches = []
        
        for kw, score in sorted(HIGH_KEYWORDS.items(), key=lambda x: -x[1]):
            if kw in content:
                kw_score = max(kw_score, score)
                kw_matches.append(f"{kw}({score})")
                break
        
        if kw_score == 0:
            for kw, score in sorted(MEDIUM_KEYWORDS.items(), key=lambda x: -x[1]):
                if kw in content:
                    kw_score = max(kw_score, score)
                    kw_matches.append(f"{kw}({score})")
                    break
        
        if kw_score == 0:
            for kw, score in sorted(LOW_KEYWORDS.items(), key=lambda x: -x[1]):
                if kw in content:
                    kw_score = max(kw_score, score)
                    kw_matches.append(f"{kw}({score})")
                    break
        
        ai_score = round(kw_score * 100, 1) if kw_score else 0.0
        entry = {
            "user_id": uid,
            "nickname": c.get("nickname", ""),
            "content": content,
            "likes": c.get("likes", 0),
            "time": c.get("time", ""),
            "score": ai_score,
            "matched_keywords": kw_matches,
            "source_post": post_title,
            "note_id": feed_id if feed_id else "",
            "search_keyword": search_keyword,
        }

        if ai_score >= 65:
            level = "high"
        elif ai_score >= 50:
            level = "medium"
        elif ai_score >= 30:
            level = "low"
        else:
            level = "scanned"

        _persist_lead(level, entry)
        results[level].append(entry)
        seen.add(uid)
    
    return results


def _resolve_task_vocab_id(config: dict) -> str:
    return _resolve_vocab_id(config)


def _fetch_vocab_from_task_package(config: dict, kwargs: dict | None = None) -> dict | None:
    """与控制面板相同：从服务器 task-package 拉取当前任务绑定的词库。"""
    kwargs = kwargs or {}
    server = _server_base_url(config)
    task_id = (config.get("task_id") or kwargs.get("task_id") or "").strip()
    platform = (config.get("platform") or kwargs.get("platform") or "xiaohongshu").strip()
    account_id = (config.get("account_id") or kwargs.get("account_id") or "acc_default").strip()
    if not server or not task_id:
        return None
    try:
        body = json.dumps(
            {"platform": platform, "account_id": account_id, "task_id": task_id},
            ensure_ascii=False,
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json", **_auth_headers()}
        req = urllib.request.Request(
            f"{server}/api/centers/task-package",
            data=body,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            pkg = json.loads(resp.read().decode("utf-8"))
        if not isinstance(pkg, dict) or not pkg.get("success"):
            err = (pkg or {}).get("error") if isinstance(pkg, dict) else ""
            print(f"[采集] task-package 失败: {err or 'unknown'}")
            return None
        task_cfg = (pkg.get("task") or {}).get("config") or {}
        for key in ("vocab_id", "campaign_id", "intent_campaign_id", "source_id", "high_target"):
            val = task_cfg.get(key)
            if val is not None and str(val).strip() != "":
                config.setdefault(key, val)
        if not config.get("vocab_id"):
            camp = pkg.get("campaign") or {}
            vid = (camp.get("vocab_id") or "").strip()
            if not vid:
                vid = _resolve_vocab_id(config)
            if vid:
                config["vocab_id"] = vid
        vocab = pkg.get("vocab")
        if isinstance(vocab, dict) and (vocab.get("search_keywords") or vocab.get("keywords")):
            return vocab
        vid = _resolve_vocab_id(config)
        if vid:
            fetched = _fetch_server_vocab(vid, config)
            if fetched:
                return fetched
        return None
    except Exception as e:
        print(f"[采集] task-package 词库拉取异常: {e}")
        return None


def _fetch_server_vocab(vocab_id: str, config: dict | None = None) -> dict | None:
    """远程看板词库（与网页任务一致）。"""
    server = _server_base_url(config)
    if not server or not vocab_id:
        return None
    try:
        url = f"{server}/api/centers/vocab?name={urllib.parse.quote(vocab_id)}"
        req = urllib.request.Request(url, headers=_auth_headers(), method="GET")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or data.get("error"):
            err = (data or {}).get("error") if isinstance(data, dict) else "unknown"
            print(f"[采集] 服务器词库无效 ({vocab_id}): {err}")
            return None
        data.setdefault("id", vocab_id)
        return data
    except Exception as e:
        print(f"[采集] 服务器词库拉取异常 ({vocab_id}): {e}")
        return None


def _load_local_vocab(vocab_id: str) -> dict | None:
    if not vocab_id:
        return None
    try:
        from centers.vocab import VocabCenter
        return VocabCenter().load(vocab_id)
    except Exception:
        return None


def _validate_search_keywords(keywords: list, *, config: dict | None = None) -> None:
    """词库无效则抛错，禁止回退到平台默认词。"""
    if not keywords:
        raise RuntimeError(
            "未获取到搜索词库，采集已停止。"
            "请在本地控制面板点击「获取词库」，或确认服务器上活动已绑定词库。"
        )
    if _is_platform_default_keywords(keywords):
        raise RuntimeError(
            "禁止使用平台默认中央空调词库。"
            "请在控制面板重新「获取词库」，并确认任务绑定了正确的活动词库。"
        )


def _apply_vocab_to_globals(vocab: dict, *, search_override: list | None = None) -> None:
    global SEARCH_KEYWORDS, HIGH_KEYWORDS, MEDIUM_KEYWORDS, LOW_KEYWORDS, BAN_KEYWORDS, TITLE_FILTER
    sk = list(search_override) if search_override else list(vocab.get("search_keywords") or [])
    if not sk:
        return
    if search_override and _is_platform_default_keywords(sk):
        sk = list(vocab.get("search_keywords") or [])
    if not sk or _is_platform_default_keywords(sk):
        return
    SEARCH_KEYWORDS = sk
    kws = vocab.get("keywords") or {}
    if isinstance(kws, dict):
        if kws.get("high"):
            HIGH_KEYWORDS = dict(kws["high"])
        if kws.get("medium"):
            MEDIUM_KEYWORDS = dict(kws["medium"])
        if kws.get("low"):
            LOW_KEYWORDS = dict(kws["low"])
    bans = vocab.get("ban_keywords") or (kws.get("ban") if isinstance(kws, dict) else []) or []
    if bans:
        BAN_KEYWORDS = list(bans)
    tf = vocab.get("title_filters") or []
    if tf:
        TITLE_FILTER = list(tf)


def _load_vocab_from_task_config(config: dict, kwargs: dict | None = None) -> tuple[bool, str]:
    """采集执行时加载任务词库；失败返回 False，绝不使用 config.json 默认词。"""
    kwargs = kwargs or {}
    if kwargs.get("task_id"):
        config.setdefault("task_id", kwargs["task_id"])
    if kwargs.get("account_id"):
        config.setdefault("account_id", kwargs["account_id"])

    def _try_apply(vocab: dict | None, source: str) -> tuple[bool, str]:
        if not isinstance(vocab, dict):
            return False, ""
        sk = list(vocab.get("search_keywords") or [])
        if not sk or _is_platform_default_keywords(sk):
            return False, ""
        vid = (vocab.get("id") or config.get("vocab_id") or "").strip()
        if vid:
            config["vocab_id"] = vid
        _apply_vocab_to_globals(vocab)
        if not SEARCH_KEYWORDS:
            return False, ""
        return True, source

    embedded = config.get("_task_vocab")
    ok, src = _try_apply(embedded if isinstance(embedded, dict) else None, "缓存词库")
    if ok:
        return True, src

    pkg_vocab = _fetch_vocab_from_task_package(config, kwargs)
    ok, src = _try_apply(pkg_vocab, f"task-package · {config.get('vocab_id') or 'server'}")
    if ok:
        return True, src

    vocab_id = _resolve_vocab_id(config)
    if vocab_id:
        config["vocab_id"] = vocab_id

    vocab = _fetch_server_vocab(vocab_id, config) if vocab_id else None
    if vocab:
        ok, src = _try_apply(vocab, f"服务器 · {vocab_id}")
        if ok:
            return True, src

    if vocab_id:
        local = _load_local_vocab(vocab_id)
        ok, src = _try_apply(local, f"本地 · {vocab_id}")
        if ok:
            return True, src

    return False, ""


def _apply_task_config(kwargs):
    """从任务 config 注入词库关键词与意向数据路径。"""
    global SEARCH_KEYWORDS, REALTIME_JSON, REALTIME_TXT, _realtime_data
    global HIGH_KEYWORDS, MEDIUM_KEYWORDS, LOW_KEYWORDS, BAN_KEYWORDS, TITLE_FILTER
    global _campaign_id, _source_id, _sync_hook, _sync_lead_hook, _TASK_VOCAB_ID
    config = kwargs.get("config") or {}
    sync_cb = config.get("_sync_callback")
    _sync_hook = sync_cb if callable(sync_cb) else None
    lead_cb = config.get("_sync_lead_callback")
    _sync_lead_hook = lead_cb if callable(lead_cb) else None
    campaign_id = (config.get("campaign_id") or config.get("intent_campaign_id") or "").strip()
    source_id = (config.get("source_id") or "xiaohongshu").strip()
    high_target = 0
    ht_raw = config.get("high_target")
    if ht_raw is not None and str(ht_raw).strip() != "":
        try:
            high_target = max(1, int(ht_raw))
        except (TypeError, ValueError):
            high_target = 0

    loaded, vocab_src = _load_vocab_from_task_config(config, kwargs)
    _TASK_VOCAB_ID = str(config.get("vocab_id") or "").strip()

    if not loaded or not SEARCH_KEYWORDS:
        raise RuntimeError(
            f"未获取到任务词库，采集已停止（task={config.get('task_id') or '-'}, "
            f"campaign={campaign_id or '-'}, vocab={config.get('vocab_id') or '-'}）。"
            "请在本地控制面板点击「获取词库」。"
        )

    _validate_search_keywords(list(SEARCH_KEYWORDS), config=config)

    preview = "、".join(SEARCH_KEYWORDS[:3])
    print(f"[采集] 词库加载完成 ({vocab_src}): {len(SEARCH_KEYWORDS)} 个搜索词，示例: {preview}")

    if campaign_id:
        _campaign_id = campaign_id
        _source_id = source_id
        ws = os.environ.get("OPENCLAW_WORKSPACE", "").strip()
        if not ws:
            ws = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        data_dir = os.path.join(ws, "centers", "intent", "data", campaign_id)
        os.makedirs(data_dir, exist_ok=True)
        REALTIME_JSON = os.path.join(data_dir, f"实时数据_{source_id}.json")
        REALTIME_TXT = os.path.join(data_dir, f"实时报告_{source_id}.txt")
        print(f"[采集] 数据文件: {REALTIME_JSON}")
        _realtime_data = None
        if not high_target:
            try:
                from centers.intent.center import IntentCenter
                camp = IntentCenter().get_campaign(campaign_id) or {}
                ht = int((camp.get("config") or {}).get("high_target") or 0)
                if ht > 0:
                    high_target = ht
            except Exception as e:
                print(f"[采集] 读取活动目标失败 {campaign_id}: {e}")
        if not high_target:
            cfg_path = os.path.join(os.path.expanduser("~/.openclaw"), "launcher_config.json")
            try:
                if os.path.isfile(cfg_path):
                    with open(cfg_path, encoding="utf-8") as f:
                        ht = int(json.load(f).get("pending_high_target") or 0)
                    if ht > 0:
                        high_target = ht
            except Exception:
                pass
        if not high_target:
            high_target = int(CONFIG.get("acquisition.target_high", 20) or 20)

    return high_target


# ===================== 主入口 =====================

def run_analysis(**kwargs):
    """主任务入口"""
    global _ACQ_STOP_EVENT, _PANEL_LOG_HOOK
    print(f"[采集] 入口 run_analysis · rev={_OPENCLAW_CODE_REV} · 文件: {__file__}")
    cfg_in = dict(kwargs.get("config") or {})
    stop_ev = cfg_in.get("_acq_stop_event")
    _ACQ_STOP_EVENT = stop_ev if hasattr(stop_ev, "is_set") else None
    hook = cfg_in.get("_panel_log")
    _PANEL_LOG_HOOK = hook if callable(hook) else None
    try:
        from skills.library.loader import prepare_local_acquisition

        prep = prepare_local_acquisition("xiaohongshu", "acquisition", cfg_in)
        if not prep.get("ok"):
            raise RuntimeError(prep.get("error") or "本地采集 Skill 未加载")
        kwargs = dict(kwargs)
        kwargs["config"] = prep.get("config") or cfg_in
        for line in prep.get("log_lines") or []:
            print(f"[采集] {line}")
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"本地采集 Skill 加载失败: {e}") from e

    high_target = _apply_task_config(kwargs)
    TARGET = high_target or CONFIG.get("acquisition.target_high", 300)
    MAX_ROUNDS = 1000
    MAX_FEEDS = RISK_CONTROL.get("max_feeds_per_round", 6)
    
    print("╔" + "═"*54 + "╗")
    print("║  小红书 · 意向用户采集                 ║")
    print("╚" + "═"*54 + "╝")
    print(f"🎯 高意向目标: ≥{TARGET}条")
    print(f"📄 数据: {REALTIME_JSON}")
    print()
    
    _load()
    _realtime_data["status"] = "running"
    _realtime_data["progress"]["highTarget"] = TARGET
    _save()
    
    keywords = list(SEARCH_KEYWORDS)
    _validate_search_keywords(keywords, config=kwargs.get("config") or {})
    _log(
        f"📚 词库 {_TASK_VOCAB_ID or '未命名'} · 共 {len(keywords)} 个搜索词 · "
        f"首词「{keywords[0]}」"
    )
    seen_feeds = set()
    _realtime_data.setdefault("_seen_uids", [])
    global _seen_uids_global
    _seen_uids_global = set(_realtime_data.get("_seen_uids") or [])
    # 恢复已有用户
    for u in _realtime_data.get("high", []) + _realtime_data.get("medium", []):
        if u.get("user_id"):
            _seen_uids_global.add(u["user_id"])
    
    empty_rounds = 0
    total_feeds = 0
    _log("🚀 采集启动")
    
    try:
        for rnd in range(1, MAX_ROUNDS + 1):
            if _ACQ_STOP_EVENT and _ACQ_STOP_EVENT.is_set():
                _log("⏹ 采集已停止（将重新加载词库后启动）")
                break
            high_cnt = len(_realtime_data.get("high", []))
            if high_cnt >= TARGET:
                _log(f"✅ 高意向已达 {TARGET}条")
                break
            
            kw = keywords[(rnd - 1) % len(keywords)]
            _realtime_data["progress"]["round"] = rnd
            _log(f"🔁 第{rnd}轮 搜索「{kw}」 高{high_cnt}/{TARGET}")
            
            feeds = _search(kw, max_scrolls=3)
            if not feeds:
                empty_rounds += 1
                if empty_rounds >= 5:
                    _log(f"⚠️ 连续{empty_rounds}轮无结果，重置去重")
                    seen_feeds = set()
                    empty_rounds = 0
                time.sleep(random.uniform(3, 6))
                continue
            
            empty_rounds = 0
            
            # 过滤：标题需命中词库 title_filters；无标题时保留（已由搜索词筛过）
            new_feeds = []
            skipped_title = 0
            for f in feeds:
                if f["id"] in seen_feeds:
                    continue
                title = f.get("title", "")
                if TITLE_FILTER and title:
                    if not any(k in title for k in TITLE_FILTER):
                        skipped_title += 1
                        continue
                seen_feeds.add(f["id"])
                new_feeds.append(f)

            if skipped_title and not new_feeds:
                _log(f"⚠️ {len(feeds)} 篇标题未匹配过滤器，跳过")
            if not new_feeds:
                time.sleep(random.uniform(3, 6))
                continue
            
            new_feeds.sort(key=lambda x: -x["commentCount"])
            round_feeds = new_feeds[:MAX_FEEDS]
            _log(f"新发现 {len(new_feeds)} 篇，取 {len(round_feeds)} 篇")
            
            for f in round_feeds:
                if len(_realtime_data["high"]) >= TARGET:
                    break
                total_feeds += 1
                _realtime_data["progress"]["feedsScanned"] = total_feeds
                _save()
                
                _log(f"📖 {f['title'][:40]} ({f['commentCount']}评)")
                
                comments = _get_comments(f["id"], f.get("xsecToken", ""))
                if not comments:
                    _log("  💬 未获取到评论，跳过")
                    continue
                
                _log(f"  💬 获取 {len(comments)} 条评论")
                
                _realtime_data["progress"]["totalComments"] += len(comments)
                
                result = _analyze(comments, f["title"], f["id"], kw)
                
                new_high = 0
                new_scanned = 0
                for u in result["high"]:
                    if u["user_id"] not in _seen_uids_global:
                        _realtime_data["high"].append(u)
                        _seen_uids_global.add(u["user_id"])
                        new_high += 1
                
                for lst, key in [(result["medium"], "medium"), (result["low"], "low")]:
                    for u in lst:
                        if u["user_id"] not in _seen_uids_global:
                            _realtime_data[key].append(u)
                            _seen_uids_global.add(u["user_id"])

                for u in result.get("scanned") or []:
                    lk = _lead_key(u.get("user_id"), u.get("note_id"))
                    if lk in _seen_scanned_keys:
                        continue
                    _realtime_data.setdefault("scanned", []).append(u)
                    _seen_scanned_keys.add(lk)
                    new_scanned += 1
                
                if new_high:
                    _log(f"📝 +{new_high}高意向")
                elif new_scanned:
                    _log(f"📋 +{new_scanned}条已扫描入库")
                else:
                    _save()
                
                if len(_realtime_data["high"]) < TARGET:
                    time.sleep(random.uniform(2, 4))
            
            if len(_realtime_data["high"]) < TARGET:
                time.sleep(random.uniform(5, 10))
        
        # 完成
        _realtime_data["status"] = "completed"
        _log("🏁 采集完成")
        print(f"\n📊 采集完成: high={len(_realtime_data['high'])} medium={len(_realtime_data['medium'])}")
        _save()
        
        # 子任务：补 red_id
        print("\n🧩 触发子任务：补全 red_id...")
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
            from platforms.xiaohongshu.tasks.fill_red_ids import run_fill
            run_fill(data_ref=_realtime_data, no_stdout_title=True, max_users=50)
            _save()
        except Exception as e:
            print(f"  ⚠️ red_id 子任务失败: {e}")
    
    except KeyboardInterrupt:
        _realtime_data["status"] = "interrupted"
        _log("⏹️ 手动中断")
        _save()
    except Exception as e:
        _realtime_data["status"] = f"error: {e}"
        _log(f"❌ 运行出错: {e}")
        _save()
    finally:
        print("👋 采集任务结束")

if __name__ == "__main__":
    run_analysis()