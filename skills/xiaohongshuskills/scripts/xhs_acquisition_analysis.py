"""
小红书 · 中央空调意向用户采集分析工具 v3.2
边采边写实时JSON，看板自动刷新
"""
import sys, os, json, time, random, re, requests
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import websockets.sync.client as ws_client


def human_sleep(base=3, base_max=8):
    time.sleep(random.uniform(base, base_max))


def random_delay(min_s=0.5, max_s=2.0):
    time.sleep(random.uniform(min_s, max_s))


# ===================== 文件路径 =====================

REALTIME_JSON_PATH = os.path.expanduser("~/Desktop/销售话术/中央空调/实时数据.json")
REALTIME_TXT_PATH = os.path.expanduser("~/Desktop/销售话术/中央空调/中央空调实时报告.txt")

_seen_user_ids_global = set()
_realtime_data = None


def _load_realtime():
    """从文件加载已有数据"""
    global _realtime_data
    default = {
        "status": "running", "updateTime": "",
        "progress": {
            "round": 0, "highTarget": 100,
            "highCount": 0, "mediumCount": 0, "lowCount": 0,
            "totalComments": 0, "feedsScanned": 0, "currentPost": "",
        },
        "high": [], "medium": [], "low": [], "logs": [],
    }
    path = REALTIME_JSON_PATH
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            for key in default:
                if key not in existing:
                    existing[key] = default[key]
            for k in ["high", "medium", "low"]:
                if k not in existing or not isinstance(existing[k], list):
                    existing[k] = []
            _realtime_data = existing
            print(f"[实时数据] 加载已有数据: 高{len(existing.get('high',[]))} 中{len(existing.get('medium',[]))}")
            return
        except Exception as e:
            print(f"[实时数据] 加载失败: {e}")
    _realtime_data = default


def _write_realtime():
    """写入实时文件（按时间分类：40天内为高/中意向，超过40天归为可能意向）"""
    _realtime_data["updateTime"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 时间阈值：40天前（毫秒）
    now_ms = int(datetime.now().timestamp() * 1000)
    month_ago_ms = now_ms - 40 * 24 * 3600 * 1000

    # 重新分类
    fresh_high = []
    fresh_medium = []
    possible = _realtime_data.get("possible", [])  # 保留原有的可能意向

    for u in _realtime_data.get("high", []):
        utime = u.get("time", 0)
        if isinstance(utime, (int, float)) and utime > 0 and utime < month_ago_ms:
            u["_ori_level"] = "high"
            possible.append(u)
        else:
            fresh_high.append(u)

    for u in _realtime_data.get("medium", []):
        utime = u.get("time", 0)
        if isinstance(utime, (int, float)) and utime > 0 and utime < month_ago_ms:
            u["_ori_level"] = "medium"
            possible.append(u)
        else:
            fresh_medium.append(u)

    _realtime_data["high"] = fresh_high
    _realtime_data["medium"] = fresh_medium
    _realtime_data["possible"] = possible

    # 更新进度
    p = _realtime_data["progress"]
    p["highCount"] = len(fresh_high)
    p["mediumCount"] = len(fresh_medium)
    p["possibleCount"] = len(possible)
    p["lowCount"] = len(_realtime_data.get("low", []))

    try:
        with open(REALTIME_JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(_realtime_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ 写入实时JSON失败: {e}")

    try:
        lines = [f"= 中央空调意向用户采集 实时报告 =", f"更新时间: {_realtime_data['updateTime']}",
                 f"状态: {_realtime_data['status']}",
                 f"进度: 🔥高意向 {p['highCount']}/{p['highTarget']} | 👀中意向 {p['mediumCount']} | 💭可能意向 {p.get('possibleCount',0)}",
                 f"评论: {p['totalComments']} | 帖子: {p['feedsScanned']} | 轮次: {p['round']}",
                 "|",
                 f"📅 40天内为当前意向，超过40天的自动归为可能意向",
                 ""]
        for level, label, emoji in [
            ("high", "🔥 高意向", "🟢"),
            ("medium", "👀 中意向", "🟡"),
            ("possible", "💭 可能意向", "⚪"),
        ]:
            items = _realtime_data.get(level, [])
            if items:
                lines.append(f"{label} ({len(items)}条):")
                for u in items:
                    t = ""
                    if isinstance(u.get("time"), (int, float)):
                        try:
                            t = datetime.fromtimestamp(u["time"] / 1000).strftime("%m-%d %H:%M")
                        except:
                            t = str(u["time"])
                    else:
                        t = str(u.get("time", ""))[:16]
                    rid = u.get('red_id', '')
                    rid_str = f" (小红书号{rid})" if rid else ""
                    notes = ''
                    if level == 'possible' and u.get('_ori_level') == 'high':
                        notes = ' [原高意向]'
                    lines.append(f"  @{u['nickname']}{rid_str} ({u.get('score','?')}%){notes} [{t}] {u.get('content','')[:40]}")
                lines.append("")
        logs = _realtime_data.get("logs", [])[-20:]
        if logs:
            lines.append("📋 运行日志:")
            for l in logs:
                lines.append(f"  {l}")
        with open(REALTIME_TXT_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception as e:
        print(f"⚠️ 写入实时TXT失败: {e}")


def _export_csv():
    """导出CSV：用户昵称、用户ID、评论内容、来源帖子、帖子链接"""
    try:
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = REALTIME_JSON_PATH.replace("实时数据.json", f"意向用户导出_{now_str}.csv")
        import csv
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["等级","昵称","用户ID","小红书号","意向评分","评论内容","来源帖子","帖子链接","评论时间"])
            for level in ["high","medium","low"]:
                label = {"high":"高意向","medium":"中意向","low":"低意向"}.get(level, level)
                for u in _realtime_data.get(level, []):
                    w.writerow([
                        label,
                        u.get("nickname",""),
                        u.get("user_id",""),
                        u.get("red_id",""),
                        u.get("score",""),
                        u.get("content",""),
                        u.get("source_post",""),
                        u.get("post_url",""),
                        u.get("time",""),
                    ])
        print(f"📄 CSV导出: {csv_path} ({sum(len(_realtime_data.get(l,[])) for l in ['high','medium','low'])}条)")
    except Exception as e:
        print(f"⚠️ CSV导出失败: {e}")


def _fill_red_ids():
    """采集完成后调用 fill_ac_red_ids 子任务补全用户的小红书号(red_id)"""
    try:
        # 先保存当前数据到文件，让子任务读取
        _write_realtime()
        
        # 导入子任务模块
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "xhs_ops"))
        from fill_ac_red_ids import run_fill
        
        # 传递内存数据引用，补全直接操作内存
        run_fill(data_ref=_realtime_data, no_stdout_title=True, max_users=50)
        
        # 回写
        _write_realtime()
        _export_csv()
        print(f"✅ red_id 子任务完成")
    except Exception as e:
        print(f"⚠️ red_id 子任务失败: {e}")

_add_log_buffer = []

# 全局 socket 超时，防止无限阻塞

def _add_log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    _realtime_data["logs"].append(f"[{ts}] {msg}")
    _realtime_data["logs"] = _realtime_data["logs"][-100:]
    _add_log_buffer.append(f"[{ts}] {msg}")
    _write_realtime()


# ===================== 关键词库 =====================

HIGH_INTENT_KEYWORDS = {
    "多少钱": 0.80, "价格": 0.75, "报价": 0.80, "贵吗": 0.85,
    "贵不贵": 0.85, "价位": 0.75, "预算": 0.70,
    "要多少": 0.80, "花多少": 0.80, "费用": 0.70,
    "怎么买": 0.75, "哪里买": 0.75, "在哪买": 0.75,
    "推荐": 0.70, "推荐一下": 0.75, "推不推荐": 0.75,
    "求推荐": 0.80, "求建议": 0.75, "建议": 0.65,
    "准备买": 0.85, "打算买": 0.85, "想买": 0.80,
    "要买": 0.75, "正要": 0.75, "打算装": 0.85,
    "准备装": 0.85, "想装": 0.80, "要装": 0.75,
    "下单": 0.85, "已定": 0.70, "订了": 0.70,
    "你们选": 0.70, "你选的": 0.70, "你最后": 0.70,
    "怎么谈": 0.80, "谈到": 0.80, "还能便宜": 0.85,
    "渠道": 0.65, "经销商": 0.70,
    "划算": 0.70, "省钱": 0.65,
}

MEDIUM_INTENT_KEYWORDS = {
    "怎么样": 0.60, "好用吗": 0.65, "值得买吗": 0.70,
    "纠结": 0.65, "性价比": 0.60, "质量": 0.55,
    "制冷效果": 0.65, "制热": 0.55, "耗电": 0.55,
    "省电": 0.55, "噪音": 0.55,
    "保修": 0.50, "安装费": 0.55,
    "匹数": 0.55, "几匹": 0.55, "一拖几": 0.65,
    "一拖四": 0.60, "一拖五": 0.60, "一拖六": 0.60,
    "对比": 0.60, "哪个好": 0.70, "选哪个": 0.65,
    "怎么选": 0.65, "怎么挑": 0.60,
    "评价": 0.50, "口碑": 0.55,
    "看中": 0.60, "方案": 0.55, "配置": 0.55,
    "日立": 0.55, "大金": 0.55, "三菱": 0.55,
    "格力": 0.50, "美的": 0.50, "海信": 0.50,
    "约克": 0.55, "东芝": 0.55, "品牌": 0.50,
}

LOW_INTENT_KEYWORDS = {
    "好看": 0.30, "不错": 0.25, "可以": 0.20, "还行": 0.20,
    "用过": 0.30, "分享": 0.25, "同款": 0.30, "同问": 0.35,
    "想问": 0.35, "请问": 0.35,
}

BAN_COMMENT_KEYWORDS = [
    "装好了", "用了三年", "用了两年", "用了五年",
    "装修好了", "装完", "买了一年了", "买了两年",
    "用了半年", "已经装上了", "已经装好", "已经买了",
    "刚到的", "到货了", "收到了", "用了一年",
    "用过三年", "用过两年", "刚装好", "装了一年了",
    "安好了", "安装好了", "安装完",
    "昨天刚安的", "前天安的", "上周安的",
    "用了一段时间", "用了几个月",
]


# ===================== 搜索关键词列表（直接轮换用） =====================

SEARCH_KEYWORDS = [
    # ===== 中央空调精准 =====
    "中央空调 多少钱",
    "中央空调 报价",
    "中央空调 价格",
    "中央空调 怎么选",
    "中央空调 推荐",
    "中央空调 一拖四 价格",
    "中央空调 一拖五 报价",
    "中央空调 预算",
    "中央空调 品牌 对比",
    "中央空调 安装 费用",
    # ===== 品牌精准 =====
    "大金 中央空调 报价",
    "日立 中央空调 价格",
    "格力 中央空调 多少钱",
    "美的 中央空调 一拖四",
    "三菱 中央空调 报价",
    "东芝 中央空调 价格",
    "海尔 中央空调 推荐",
    "海信 中央空调 怎么样",
    # ===== 装修+空调交叉 =====
    "装修 中央空调 怎么选",
    "装修 中央空调 什么时候装",
    "装修 吊顶 中央空调",
    # ===== 风管机对比 =====
    "风管机 还是 中央空调",
    "中央空调 还是 风管机",
    "中央空调 选购 攻略",
    "中央空调 避坑",
    # ===== 装修场景（全国） =====
    "新房装修 家电选购",
    "装修 家电 清单",
    "装修 买什么 家电",
    "装修 预算 报价",
    "装修公司 怎么选",
    "开工 装修 准备",
    "全屋装修 预算",
    "毛坯房 装修 流程",
    "刚交房 装修 准备",
    "旧房改造 装修",
    "精装房 改造",
    "装修日记 记录",
    # ===== 家用中央空调场景 =====
    "家用中央空调 推荐",
    "中央空调 省钱 攻略",
    "中央空调 最新 价格",
    "中央空调 品牌 排行",
]

TITLE_FILTER_KEYWORDS = [        # 空调核心词
    "中央空调", "一拖四", "一拖五", "一拖六",
    "风管机", "中空", "家用中央空调",
    "中空空调", "中央空调报价", "中央空调价格",
]


TITLE_FALLBACK_KEYWORDS = [      # 品牌/空调/装修词（全国范围）
    "大金", "日立", "三菱", "格力", "美的",
    "海信", "海尔", "东芝", "约克", "麦克维尔",
    "空调", "装修", "新房", "毛坯", "精装",
    "收房", "交房", "全屋", "开工", "家电",
]

# ===================== 搜索超参数 =====================

MAX_SEARCH_SCROLLS = 3           # 搜索页最大翻页次数
MAX_SEARCH_SCROLL_SAME = 1       # 同一页最多累计新帖数，超了继续翻

# ===================== 风控参数 =====================

RISK_CONTROL = {
    "max_feeds_per_round": 6,       # 每轮6篇
    "delay_after_post": (5, 10),    # 每篇后等待秒数
    "delay_after_round": (6, 12),   # 每轮后等待
    "delay_after_empty": (6, 10),   # 空轮等待
    "delay_before_search": (2, 4),  # 搜索前等待
    "new_tab_close_delay": (1, 2),  # 关标签页后等待
    "comments_scroll_delay": (2, 4),# 评论翻页间隔
    "page_load_delay": (8, 12),      # 页面加载等待
    # 以下是为了类人行为
    "new_tab_via_menu": False,      # True=模拟点击"+"建新标签页（而不是API）
                                    # 暂不启用，API更可靠
}

# ===================== 搜索函数 =====================


def _search_from_new_tab(keyword: str, max_scrolls: int = 3) -> list[dict]:
    """用CDP新标签页搜索，支持重试等待SPA渲染"""
    import urllib.parse

    encoded_kw = urllib.parse.quote(keyword)
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={encoded_kw}&source=web_explore_feed"

    try:
        new_page = requests.put('http://127.0.0.1:18800/json/new',
                                json={'url': 'about:blank'}, timeout=5).json()
        new_id = new_page['id']
        new_ws_url = new_page['webSocketDebuggerUrl']
    except Exception as e:
        print(f'    [创建标签页失败: {e}]')
        return []

    ws = None
    try:
        ws = ws_client.connect(new_ws_url, timeout=25)
    except Exception as e:
        print(f'    [连接WS失败: {e}]')
        try:
            requests.get(f'http://127.0.0.1:18800/json/close/{new_id}', timeout=2)
        except:
            pass
        return []

    items = []
    _msg_id = [0]

    def ws_cmd(method, params=None):
        _msg_id[0] += 1
        msg_id = _msg_id[0]
        msg = {'id': msg_id, 'method': method}
        if params:
            msg['params'] = params
        try:
            ws.send(json.dumps(msg))
            while True:
                try:
                    raw = ws.recv(timeout=25)
                except Exception as e:
                    print(f'    [ws_cmd超时: method={method}]')
                    raise TimeoutError(f'ws_cmd timeout for {method}')
                data = json.loads(raw)
                if 'id' in data and data['id'] == msg_id:
                    return data.get('result', {})
        except Exception as e:
            raise

    # 搜索页JS - 提取__INITIAL_STATE__
    search_js = """
(() => {
    const s = window.__INITIAL_STATE__;
    if (!s) return "[]";
    if (!s.search || !s.search.feeds) return "WAIT";
    const feeds = s.search.feeds;
    const data = feeds.value || feeds._value || [];
    if (!data || !data.length) return "EMPTY";
    return JSON.stringify(data);
})()
"""

    try:
        ws_cmd('Page.enable')
        human_sleep(0.5, 1)

        ws_cmd('Page.navigate', {'url': search_url})
        human_sleep(8, 12)

        for retry in range(6):
            result = ws_cmd('Runtime.evaluate', {
                'expression': search_js,
                'returnByValue': True,
                'awaitPromise': True,
            })
            raw = (result.get('result') or {}).get('value', '')
            if raw and raw not in ('[]', 'WAIT', 'EMPTY', ''):
                try:
                    all_items = json.loads(raw)
                    seen = set()
                    for f in all_items:
                        nc = f.get('noteCard')
                        if not nc:
                            continue
                        fid = f.get('id', '')
                        if fid in seen:
                            continue
                        seen.add(fid)
                        items.append({
                            'id': fid,
                            'xsec_token': f.get('xsecToken', ''),
                            'title': nc.get('displayTitle', ''),
                            'author': nc.get('user', {}).get('nickName', ''),
                            'commentCount': int(nc.get('interactInfo', {}).get('commentCount', 0)),
                        })
                except json.JSONDecodeError as e:
                    print(f'    [JSON解析错误: {e}]')
                break
            elif raw == 'WAIT':
                print(f'    [SPA渲染中...重试{retry+1}/6]')
                human_sleep(2, 4)
            elif raw == 'EMPTY':
                print(f'    [搜索无结果...重试{retry+1}/6]')
                human_sleep(2, 4)
            else:
                break

        print(f'    [搜到 {len(items)} 篇帖子]')

        for s in range(max_scrolls):
            try:
                ws_cmd('Runtime.evaluate', {
                    'expression': 'window.scrollTo(0, document.body.scrollHeight)',
                })
            except:
                break
            human_sleep(3, 5)

            try:
                more = ws_cmd('Runtime.evaluate', {
                    'expression': search_js,
                    'returnByValue': True,
                    'awaitPromise': True,
                })
            except:
                break
            raw2 = (more.get('result') or {}).get('value', '')
            if raw2 and raw2 not in ('[]', 'WAIT', 'EMPTY', ''):
                try:
                    more_items = json.loads(raw2)
                    before = len(items)
                    seen_ids = set(f['id'] for f in items)
                    for f in more_items:
                        nc = f.get('noteCard')
                        if not nc:
                            continue
                        fid = f.get('id', '')
                        if fid in seen_ids:
                            continue
                        seen_ids.add(fid)
                        items.append({
                            'id': fid,
                            'xsec_token': f.get('xsecToken', ''),
                            'title': nc.get('displayTitle', ''),
                            'author': nc.get('user', {}).get('nickName', ''),
                            'commentCount': int(nc.get('interactInfo', {}).get('commentCount', 0)),
                        })
                    if len(items) > before:
                        print(f'    [翻页{s+1}: +{len(items)-before}篇]')
                    else:
                        break
                except:
                    break
            else:
                break

    except Exception as e:
        print(f'    [搜索异常: {e}]')
    finally:
        try:
            ws.close()
        except:
            pass
        try:
            requests.get(f'http://127.0.0.1:18800/json/close/{new_id}', timeout=3)
        except:
            pass

    seen_ids = set()
    unique = []
    for f in sorted(items, key=lambda x: -x['commentCount']):
        if f['id'] not in seen_ids:
            seen_ids.add(f['id'])
            unique.append(f)
    return unique

def _check_tab_page_valid(ws, ws_cmd_func) -> bool:
    try:
        title_r = ws_cmd_func('Runtime.evaluate', {
            'expression': 'document.title',
            'returnByValue': True,
        })
        title = (title_r.get('result') or {}).get('value', '')
        if not title or '不见了' in title or '404' in title:
            return False
        check_r = ws_cmd_func('Runtime.evaluate', {
            'expression': 'typeof window.__INITIAL_STATE__ !== "undefined"',
            'returnByValue': True,
        })
        return bool((check_r.get('result') or {}).get('value', False))
    except Exception:
        return False


def _new_tab_get_comments(feed_id: str, xsec_token: str, max_scroll: int = 3,
                          max_retries: int = 1) -> list[dict]:
    """用独立标签页获取一篇帖子的评论"""
    tokens_to_try = [xsec_token]
    if xsec_token and len(xsec_token) > 5:
        tokens_to_try.append("")

    last_error = ""

    for attempt, token in enumerate(tokens_to_try[:max_retries + 1]):
        if attempt > 0:
            print(f"    🔄 重试 {attempt}/{max_retries}...")
            human_sleep(2, 4)

        current_token = token or xsec_token
        detail_url = (f"https://www.xiaohongshu.com/explore/{feed_id}"
                      f"?xsec_token={current_token}&xsec_source=pc_feed")

        try:
            new_page = requests.put('http://127.0.0.1:18800/json/new',
                                    json={'url': 'about:blank'}, timeout=5).json()
            new_id = new_page['id']
            new_ws_url = new_page['webSocketDebuggerUrl']
        except Exception as e:
            print(f"    ⚠️ 创建新标签页失败: {e}")
            continue

        try:
            ws = ws_client.connect(new_ws_url, timeout=20)
        except Exception as e:
            print(f"    ⚠️ 连接新标签页 WebSocket 失败: {e}")
            try:
                requests.get(f'http://127.0.0.1:18800/json/close/{new_id}', timeout=2)
            except:
                pass
            continue

        comments = []
        _msg_id = [0]

        def ws_cmd(method, params=None):
            _msg_id[0] += 1
            msg_id = _msg_id[0]
            msg = {'id': msg_id, 'method': method}
            if params:
                msg['params'] = params
            ws.send(json.dumps(msg))
            while True:
                try:
                    raw = ws.recv(timeout=25)
                except Exception as e:
                    print(f"    [评论ws_cmd超时: {method}]")
                    return {}
                data = json.loads(raw)
                if 'id' in data and data['id'] == msg_id:
                    return data.get('result', {})

        try:
            ws_cmd('Page.enable')
            human_sleep(0.5, 1)

            ws_cmd('Page.navigate', {'url': detail_url})
            human_sleep(*RISK_CONTROL["page_load_delay"])

            if not _check_tab_page_valid(ws, ws_cmd):
                title_r = ws_cmd('Runtime.evaluate', {
                    'expression': 'document.title',
                    'returnByValue': True,
                })
                page_title = (title_r.get('result') or {}).get('value', '')
                if '不见了' in page_title:
                    last_error = "页面不存在"
                    continue
                else:
                    last_error = f"页面异常: {page_title}"
                    continue

            # 额外等待（模拟人类)
            human_sleep(2, 4)

            # 提取评论
            eval_result = ws_cmd('Runtime.evaluate', {
                'expression': '''
(() => {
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
        red_id: c.userInfo?.redId || "",
        content: (c.content || "").trim(),
        likes: parseInt(c.likeCount) || 0,
        time: c.createTime || "",
        id: c.id || "",
    })));
})()
''',
                'returnByValue': True,
                'awaitPromise': True,
            })
            raw = (eval_result.get('result') or {}).get('value', '')
            if raw and raw not in ('NO_DATA', 'NO_DETAIL', 'NO_LIST', ''):
                try:
                    comments = json.loads(raw)
                except json.JSONDecodeError:
                    pass

            # 滚动加载更多评论
            if comments:
                for scroll_round in range(max_scroll):
                    ws_cmd('Runtime.evaluate', {
                        'expression': f'window.scrollBy(0, {random.randint(400, 800)})',
                    })
                    human_sleep(*RISK_CONTROL["comments_scroll_delay"])

                    more = ws_cmd('Runtime.evaluate', {
                        'expression': '''
(() => {
    const s = window.__INITIAL_STATE__;
    if (!s || !s.note || !s.note.noteDetailMap) return "[]";
    const keys = Object.keys(s.note.noteDetailMap);
    if (!keys.length) return "[]";
    const d = s.note.noteDetailMap[keys[0]];
    const list = d.comments?.list || [];
    return JSON.stringify(list.map(c => ({
        user_id: c.userInfo?.userId || "",
        nickname: c.userInfo?.nickname || "",
        red_id: c.userInfo?.redId || "",
        content: (c.content || "").trim(),
        likes: parseInt(c.likeCount) || 0,
        time: c.createTime || "",
        id: c.id || "",
    })) || []);
})()
''',
                        'returnByValue': True,
                        'awaitPromise': True,
                    })
                    raw2 = (more.get('result') or {}).get('value', '')
                    if raw2 and raw2 != '[]':
                        try:
                            new_list = json.loads(raw2)
                            if len(new_list) > len(comments):
                                comments = new_list
                            else:
                                break
                        except json.JSONDecodeError:
                            break
                    else:
                        break

            return comments

        except Exception as e:
            last_error = str(e)
            print(f"    ⚠️ 读评论异常: {e}")
        finally:
            try:
                ws.close()
            except:
                pass
            try:
                requests.get(f'http://127.0.0.1:18800/json/close/{new_id}', timeout=3)
            except:
                pass

    return []


# ===================== AI意图分析 =====================


def keyword_prefilter(comments: list[dict]) -> list[dict]:
    """关键词预筛"""
    ban_regex = re.compile("|".join(BAN_COMMENT_KEYWORDS), re.IGNORECASE)
    for c in comments:
        content = c.get("content", "")
        c["keyword_level"] = "none"
        c["keyword_score"] = 0.0
        c["matched_keywords"] = []
        c["kws_filter_out"] = False

        if ban_regex.search(content):
            c["kws_filter_out"] = True
            continue

        for kw, score in sorted(HIGH_INTENT_KEYWORDS.items(), key=lambda x: -x[1]):
            if kw in content:
                c["keyword_level"] = "high"
                c["keyword_score"] = max(c["keyword_score"], score)
                c["matched_keywords"].append(kw)

        if c["keyword_level"] == "none":
            for kw, score in sorted(MEDIUM_INTENT_KEYWORDS.items(), key=lambda x: -x[1]):
                if kw in content:
                    c["keyword_level"] = "medium"
                    c["keyword_score"] = max(c["keyword_score"], score)
                    c["matched_keywords"].append(kw)

        if c["keyword_level"] == "none":
            for kw, score in sorted(LOW_INTENT_KEYWORDS.items(), key=lambda x: -x[1]):
                if kw in content:
                    c["keyword_level"] = "low"
                    c["keyword_score"] = max(c["keyword_score"], score)
                    c["matched_keywords"].append(kw)

    return comments


def ai_analyze_single(c: dict) -> dict:
    """AI分析单条评论"""
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key or c.get("keyword_level") == "none" or c.get("kws_filter_out"):
        if c.get("keyword_level") and c["keyword_level"] != "none":
            c["ai_score"] = c["keyword_score"] * 100
            c["final_score"] = int(c["keyword_score"] * 100)
            c["final_level"] = c["keyword_level"]
        return c

    import urllib.request

    content = c.get("content", "")
    kw_score = c["keyword_score"]

    prompt = (
        f"你是中央空调购买意向分析专家。评分：\n"
        f"0-20=已买/无购买意向(已经装好了/用了几年了/分享经验)\n"
        f"21-40=低意向(一般讨论)\n"
        f"41-70=中意向(对比品牌/纠结/怎么选)\n"
        f"71-100=高意向(询价/求推荐/准备买/准备装)\n"
        f"注意区分「已购买完成」和「准备买」\n"
        f"评论：{content}\n只返回数字。"
    )

    payload = json.dumps({
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": "中央空调购买意向分析专家，只返回数字评分。"},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 10,
        "temperature": 0.1,
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            "https://api.deepseek.com/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        resp = urllib.request.urlopen(req, timeout=30)
        result = json.loads(resp.read().decode())
        ai_score_text = result["choices"][0]["message"]["content"].strip()
        ai_score = float(re.search(r"\d+", ai_score_text).group())

        if ai_score <= 20:
            c["ai_score"] = round(ai_score, 1)
            c["final_score"] = int(ai_score)
            c["final_level"] = "none"
        else:
            final_score_num = max(kw_score * 100, ai_score)
            c["ai_score"] = round(ai_score, 1)
            c["final_level"] = "high" if final_score_num >= 65 else "medium" if final_score_num >= 40 else "low"
            c["final_score"] = min(int(final_score_num), 100)

    except Exception as e:
        c["ai_score"] = kw_score * 100
        c["final_score"] = int(kw_score * 100)
        c["final_level"] = c["keyword_level"]

    return c


def _process_post_comments(comments: list[dict], post_title: str, feed_id: str = ""):
    """处理一篇帖子的评论"""
    enriched = keyword_prefilter(comments)

    new_high = 0
    new_medium = 0
    new_low = 0

    for c in enriched:
        if c.get("kws_filter_out"):
            continue
        level = c["keyword_level"]
        if level == "none":
            continue

        c = ai_analyze_single(c)
        final_level = c.get("final_level", "none")
        score = c.get("final_score", 0)
        nickname = c.get("nickname", "?")
        content_preview = c.get("content", "")[:30]

        uid = c.get("user_id", "")
        if uid in _seen_user_ids_global:
            continue

        entry = {
            "user_id": uid,
            "red_id": c.get("red_id", ""),
            "nickname": nickname,
            "content": c.get("content", ""),
            "score": score,
            "time": c.get("time", ""),
            "source_post": post_title[:30],
            "post_url": f"https://www.xiaohongshu.com/explore/{feed_id}" if feed_id else "",
        }
        if c.get("matched_keywords"):
            entry["matched"] = c["matched_keywords"][:4]

        if final_level == "high":
            _realtime_data["high"].append(entry)
            _seen_user_ids_global.add(uid)
            new_high += 1
            print(f"      🔥 新增高意向: @{nickname} ({score}%) {content_preview}")
        elif final_level == "medium":
            _realtime_data["medium"].append(entry)
            _seen_user_ids_global.add(uid)
            new_medium += 1
        elif final_level == "low":
            _realtime_data["low"].append(entry)
            _seen_user_ids_global.add(uid)
            new_low += 1

    if new_high or new_medium:
        p = _realtime_data["progress"]
        p["highCount"] = len(_realtime_data["high"])
        p["mediumCount"] = len(_realtime_data["medium"])
        p["lowCount"] = len(_realtime_data["low"])
        _write_realtime()

    return new_high, new_medium, new_low


# ===================== 主循环 =====================


def run_analysis():
    """主入口"""
    TARGET_HIGH = 300
    MAX_ROUNDS = 1000
    MAX_FEEDS_PER_ROUND = RISK_CONTROL["max_feeds_per_round"]

    print("╔" + "═" * 54 + "╗")
    print("║     中央空调 · 意向用户采集 v3.2 风控增强版      ║")
    print("╚" + "═" * 54 + "╝")
    print(f"🎯 目标：高意向 ≥{TARGET_HIGH}条，最多 {MAX_ROUNDS} 轮")
    print(f"📄 实时数据：{REALTIME_JSON_PATH}")
    print(f"📄 实时报告：{REALTIME_TXT_PATH}")
    print()

    # 从文件加载已有数据（不会覆盖已收集的数据）
    _load_realtime()
    _realtime_data["status"] = "running"
    _realtime_data["progress"]["highTarget"] = TARGET_HIGH
    _write_realtime()

    # 不需要publisher，直接用CDP搜索和评论
    print("✅ Chrome CDP 模式启动 (端口18800)")

    # ===== 搜索关键词 =====
    keywords = list(SEARCH_KEYWORDS)

    seen_feed_ids = set()
    _seen_user_ids_global.clear()
    for u in _realtime_data["high"] + _realtime_data["medium"] + _realtime_data["low"]:
        if u.get("user_id"):
            _seen_user_ids_global.add(u["user_id"])

    total_feeds_scanned = 0
    empty_rounds = 0
    # 风控：连续空轮计数，用于调整搜索策略
    total_empty_resets = 0
    _add_log("🚀 采集启动")

    try:
        for round_num in range(1, MAX_ROUNDS + 1):
            if len(_realtime_data["high"]) >= TARGET_HIGH:
                _add_log(f"✅ 高意向已达目标 {TARGET_HIGH}条，停止")
                break

            # 清理多余标签页（保持≤5个）
            try:
                tabs = requests.get('http://127.0.0.1:18800/json', timeout=5).json()
                if len(tabs) > 5:
                    extra = tabs[5:]  # 保留前5个
                    for t in extra:
                        tid = t.get("id", "")
                        if tid:
                            requests.get(f'http://127.0.0.1:18800/json/close/{tid}', timeout=2)
                    print(f"    🧹 清理 {len(extra)} 个多余标签页")
            except:
                pass

            _realtime_data["progress"]["round"] = round_num
            _realtime_data["progress"]["currentPost"] = ""

            kw_idx = (round_num - 1) % len(keywords)
            kw = keywords[kw_idx]

            # 每50轮重置帖子去重，允许重新扫已有帖子找新评论
            if round_num % 50 == 0:
                old_count = len(seen_feed_ids)
                seen_feed_ids = set()
                _add_log(f"♻️ 第{round_num}轮重置帖子去重({old_count}→0)，重新扫新评论")

            # 如果连续空轮次数过多，放宽标题过滤
            use_strict_title_filter = total_empty_resets < 3

            _add_log(f"🔁 第{round_num}轮 搜索「{kw}」")
            print(f"  当前: 高{len(_realtime_data['high'])}/{TARGET_HIGH} 中{len(_realtime_data['medium'])}")

            # 用全新的临时标签页搜索
            try:
                feeds = _search_from_new_tab(kw, max_scrolls=MAX_SEARCH_SCROLLS)
                print(f"    [搜索返回 {len(feeds)} 篇帖子, 关键词: {kw}]")
            except Exception as e:
                _add_log(f"⚠️ 搜索失败: {e}")
                print(f"    [搜索异常: {e}]")
                human_sleep(*RISK_CONTROL["delay_after_empty"])
                continue

            # 标题过滤
            new_feeds = []
            for f in feeds:
                fid = f.get("id", "")
                if fid in seen_feed_ids:
                    continue
                title = f.get("title", "")

                # 标题过滤：空调相关或装修场景相关都收录
                if "空调" in title or any(ak in title for ak in TITLE_FILTER_KEYWORDS):
                    seen_feed_ids.add(fid)
                    new_feeds.append(f)
                    if len(new_feeds) <= 3:
                        print(f'    [通过: 空调相关] {title[:40]}')
                elif any(rk in title for rk in ["装修","新房","毛坯","精装","收房","交房","开工","全屋","家电","改造","旧房"]):
                    seen_feed_ids.add(fid)
                    new_feeds.append(f)
                    if len(new_feeds) <= 3:
                        print(f'    [通过: 装修相关] {title[:40]}')
            
            if feeds and not new_feeds:
                print(f'    [标题过滤: 全部{len(feeds)}篇被过滤]')
                for ff in feeds[:5]:
                    print(f'      - {ff.get("title","?")[:50]}')

            if not new_feeds:
                empty_rounds += 1
                if empty_rounds >= 5:
                    total_empty_resets += 1
                    _add_log(f"⚠️ 连续{empty_rounds}轮无新帖(第{total_empty_resets}次重置)")
                    seen_feed_ids = set()
                    empty_rounds = 0
                else:
                    _add_log(f"无新帖(×{empty_rounds})，等下轮")
                human_sleep(*RISK_CONTROL["delay_after_empty"])
                continue

            empty_rounds = 0
            new_feeds.sort(key=lambda x: -x["commentCount"])
            round_feeds = new_feeds[:MAX_FEEDS_PER_ROUND]
            _add_log(f"新发现 {len(new_feeds)} 篇，本轮回取 {len(round_feeds)} 篇")

            for i, f in enumerate(round_feeds):
                if len(_realtime_data["high"]) >= TARGET_HIGH:
                    break

                total_feeds_scanned += 1
                _realtime_data["progress"]["feedsScanned"] = total_feeds_scanned
                _realtime_data["progress"]["currentPost"] = f['title'][:35]
                _write_realtime()

                print(f"\n  📖 [{i+1}/{len(round_feeds)}] {f['title'][:35]} ({f['commentCount']}评)")

                try:
                    comments = _new_tab_get_comments(
                        f["id"], f["xsec_token"], max_scroll=3
                    )
                except Exception as e:
                    import traceback
                    print(f"    ❌ 评论错误: {e}")
                    traceback.print_exc()
                    human_sleep(3, 6)
                    continue

                if not comments:
                    continue

                _realtime_data["progress"]["totalComments"] += len(comments)

                nh, nm, nl = _process_post_comments(comments, f["title"], f["id"])
                if nh:
                    _add_log(f"📝 {f['title'][:20]}... +{nh}高 +{nm}中")
                else:
                    print(f"    → 本批高意向: {nh} 中意向: {nm}")

                # 每篇后冷却
                if len(_realtime_data["high"]) < TARGET_HIGH:
                    time.sleep(random.uniform(*RISK_CONTROL["delay_after_post"]))

            # 轮次冷却
            if len(_realtime_data["high"]) < TARGET_HIGH:
                time.sleep(random.uniform(*RISK_CONTROL["delay_after_round"]))

        # 完成
        _realtime_data["status"] = "completed"
        _add_log("🏁 采集完成！")
        print(f"\n{'='*50}")
        print(f"📊 采集完成")
        print(f"  🔥 高意向: {len(_realtime_data['high'])}")
        print(f"  👀 中意向: {len(_realtime_data['medium'])}")
        print(f"  💬 低意向: {len(_realtime_data['low'])}")
        _write_realtime()
        _export_csv()
        _fill_red_ids()

    except KeyboardInterrupt:
        _realtime_data["status"] = "interrupted"
        _add_log("⏹️ 手动中断")
        _write_realtime()
        _export_csv()
        _fill_red_ids()
        print("\n⏹️ 已中断，实时数据已保存")
    except Exception as e:
        _realtime_data["status"] = f"error: {e}"
        _add_log(f"❌ 运行出错: {e}")
        _write_realtime()
        _export_csv()
        _fill_red_ids()
        import traceback
        traceback.print_exc()
    finally:
        print("👋 已完成")


if __name__ == "__main__":

    run_analysis()
