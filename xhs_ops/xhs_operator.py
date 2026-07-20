"""
小红书运营任务 - 核心调度器
搜索西安企业社保相关帖子 → 评论引流 → 记录日志 → 生成可分享报告

技术方案：
  - 通过 CDP 连接已有 Chrome 标签页，创建临时标签页操作，用完关掉
  - 搜索用 CDP Fetch API 直接请求小红书后端 API
  - 评论用 CDP 模拟鼠标点击 + 键盘输入
  - 用完关掉临时标签页，浏览器保持干净
"""
import sys, os, json, time, random, traceback, urllib.request
from datetime import datetime

SKILL_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "skills", "xiaohongshuskills", "scripts")
sys.path.insert(0, SKILL_SCRIPTS)

LOG_DIR = os.path.expanduser("~/Desktop/销售话术")
STATE_FILE = os.path.join(os.path.dirname(__file__), "ops_state.json")

FAIL_REASONS = {
    "redirected":            "帖子页面重定向（xsec_token 过期/链接失效）",
    "comment_input_not_found": "评论输入框未找到（页面未完全加载或UI结构变化）",
    "timeout":               "操作超时（网络延迟或小红书风控限制）",
    "login_expired":         "登录状态已过期，需要重新扫码登录",
    "no_target_tab":         "CDP 连接断开或无可用标签页",
}
def classify_failure(e: Exception) -> str:
    msg = str(e).lower()
    if "redirect" in msg: return "redirected"
    if "comment_input" in msg: return "comment_input_not_found"
    if "timeout" in msg: return "timeout"
    if "login" in msg or "auth" in msg or "sign" in msg: return "login_expired"
    if "tab" in msg or "page" in msg or "connect" in msg or "close" in msg: return "no_target_tab"
    return f"other: {str(e)[:80]}"

# ========================
#  状态管理
# ========================
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"runs": [], "commented_ids": {}, "cooldown": {}, "stats": {"total_runs": 0, "total_comments": 0, "total_searches": 0}}
def save_state(state):
    # 确保 cooldown 字段存在
    if "cooldown" not in state:
        state["cooldown"] = {}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

# ========================
#  人类操作模拟：随机延迟 3~10 秒
#  避免被反爬系统检测为自动化
#  每次调用时用不同的随机时长，出现在任意操作间隙
# ========================
def human_delay(min_s=3, max_s=10):
    """随机停顿 3~10 秒，模拟人类操作节奏"""
    delay = random.uniform(min_s, max_s)
    time.sleep(delay)


def short_delay():
    """短停顿 0.5~2 秒，用于同页面内的小操作间隙"""
    delay = random.uniform(0.5, 2.0)
    time.sleep(delay)


# ========================
#  日志
# ========================
def write_log(date_str, log_type, content):
    log_dir = os.path.join(LOG_DIR, date_str, "logs")
    os.makedirs(log_dir, exist_ok=True)
    ts = datetime.now().strftime("%H:%M:%S")
    with open(os.path.join(log_dir, f"{log_type}.log"), "a", encoding="utf-8") as f:
        f.write(f"[{ts}] {content}\n")
def init_daily_dir(date_str):
    for sub in ["logs", "search_results"]:
        os.makedirs(os.path.join(LOG_DIR, date_str, sub), exist_ok=True)

# ========================
#  报告生成
# ========================
def generate_share_report(date_str, run_log, state):
    lines = []
    lines.append("=" * 60)
    lines.append(f"  小红书运营日报 · 西安观徼科技")
    lines.append(f"  日期：{date_str}")
    lines.append("=" * 60)
    lines.append("")
    lines.append("📊 【运行概况】")
    lines.append(f"  · 搜索关键词：{run_log['keywords_searched']} 组")
    lines.append(f"  · 搜到帖子数：{run_log['total_feeds_found']} 篇")
    lines.append(f"  · 尝试评论：{run_log['comments_attempted']} 篇")
    lines.append(f"  · 评论成功：{run_log['comments_success']} 篇  |  评论失败：{run_log['comments_failed']} 篇")
    lines.append(f"  · 累计总运行：{state['stats']['total_runs']} 次 | 累计成功评论：{state['stats']['total_comments']} 条")
    lines.append("")
    lines.append("🔍 【搜索详情】")
    slp = os.path.join(LOG_DIR, date_str, "logs", "search.log")
    if os.path.exists(slp):
        with open(slp, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    clean = line.split("] ", 1)[-1] if "] " in line else line
                    lines.append(f"  {clean}")
    lines.append("")
    lines.append("💬 【评论明细】")
    if run_log["details"]:
        for i, d in enumerate(run_log["details"], 1):
            lines.append(f"  ─── 第{i}条 ───")
            lines.append(f"  标题：{d['title']}")
            lines.append(f"  帖子ID：{d['feed_id']}")
            lines.append(f"  作者：@{d['author']}")
            lines.append(f"  链接：{d.get('url', '')}")
            lines.append(f"  评论内容：{d['comment']}")
            if d["status"] == "success":
                lines.append(f"  状态：✅ 评论成功")
            else:
                rk = d.get("fail_reason", "") or classify_failure(Exception(""))
                lines.append(f"  状态：❌ 评论失败")
                lines.append(f"  原因：{FAIL_REASONS.get(rk, rk)}")
    else:
        lines.append("  （本次未执行评论操作）")
    lines.append("")
    lines.append("🏆 【西安企业社保相关 · 热门笔记 Top 10】")
    sf = os.path.join(LOG_DIR, date_str, "search_results", f"feeds_{date_str}.json")
    if os.path.exists(sf):
        with open(sf, "r", encoding="utf-8") as f:
            top_feeds = json.load(f)
        for i, feed in enumerate(top_feeds[:10], 1):
            lines.append(f"  {i}. [{feed['comments']}评❤{feed.get('likes',0)}] {feed['title']}")
            lines.append(f"     作者：@{feed['author']}  链接：{feed.get('url', '')}")
    else:
        lines.append("  （暂无数据）")
    lines.append("")
    lines.append("📋 【累计已评论帖子清单】")
    commented_ids = state.get("commented_ids", {})
    if commented_ids:
        for fid, info in commented_ids.items():
            lines.append(f"  · [{info['date']}] {info['title']}")
            lines.append(f"    作者：@{info.get('author','?')}  ID：{fid}")
            lines.append(f"    链接：{info.get('url', '[无链接]')}")
            lines.append(f"    评论：{info['comment']}")
    else:
        lines.append("  （暂未评论任何帖子）")
    lines.append("")
    lines.append("📋 【今日运行记录】")
    runs_today = [r for r in state.get("runs", []) if r.get("date") == date_str]
    if runs_today:
        for r in reversed(runs_today):
            succ = r.get("comments_success", 0)
            fail = r.get("comments_failed", 0)
            kws = r.get("keywords_used", [])
            status_emoji = "✅" if succ > 0 else ("⚠️" if fail > 0 else "⏭️")
            kw_str = " ".join(kws[:6])
            if len(kws) > 6:
                kw_str += f" …共{len(kws)}个"
            lines.append(f"  {status_emoji} {r.get('start_time','?')}→{r.get('end_time','?')}")
            lines.append(f"    搜{r.get('keywords_searched',0)}组·评{succ}篇·失{fail}篇")
            lines.append(f"    🔑 {kw_str}")
    else:
        lines.append("  （今日暂无运行记录）")
    lines.append("")
    # 配额统计
    q = state.get("quota", {}).get(date_str, {})
    quota_today = q.get("count", 0)
    quota_limit = RATE_LIMITS["per_day"]
    quota_pct = f"{quota_today/quota_limit*100:.1f}%" if quota_limit > 0 else "N/A"
    lines.append("📊 【今日API配额使用】")
    lines.append(f"  已用: {quota_today} / {quota_limit} 次 ({quota_pct})")
    qps_limit = RATE_LIMITS["qps"]
    min_limit = RATE_LIMITS["per_minute"]
    lines.append(f"  配额: QPS≤{qps_limit}, ≤{min_limit}次/分钟, 日≤{quota_limit}次")
    if quota_today >= quota_limit:
        lines.append(f"  ⚠️ 今日配额已用满，明天自动恢复")
    lines.append("")
    lines.append("=" * 60)
    lines.append(f"  报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 60)
    return "\n".join(lines)

# ========================
#  关键词（分组）& 评论模板
# ========================
KEYWORDS = [
    # 企业类
    "西安公司社保代缴",
    "西安企业社保托管",
    "西安企业社保外包",
    "西安小微企业社保",
    "西安小公司社保",
    "西安企业代缴社保",
    "西安人事外包",
    # 个人/离职类
    "西安离职社保",
    "西安个人交社保",
    "西安社保断缴",
    "西安社保续交",
    "西安社保托管",
    "西安社保挂靠公司",
]

# 每个基础关键词的变体生成规则（近义替换/句式变换）
KEYWORD_VARIANTS = {
    "西安公司社保代缴": [
        "西安公司社保代办",
        "西安公司社保怎么交",
        "西安公司交社保流程",
        "西安企业社保代办",
        "西安公司社保代理",
        "西安注册公司交社保",
    ],
    "西安企业社保托管": [
        "西安企业社保代理",
        "西安公司社保托管",
        "西安企业社保怎么办",
        "西安企业五险一金托管",
        "西安企业社保服务",
        "西安企业交社保代办",
    ],
    "西安企业社保外包": [
        "西安企业社保外包服务",
        "西安公司人事外包",
        "西安企业hr外包",
        "西安中小企业社保外包",
        "西安企业社保外包公司",
        "西安企业社保全包",
    ],
    "西安小微企业社保": [
        "西安小企业社保",
        "西安小微企业交社保",
        "西安创业公司社保",
        "西安小公司怎么交社保",
        "西安小微企业所得税社保",
        "西安初创公司社保",
    ],
    "西安小公司社保": [
        "西安小公司怎么给员工交社保",
        "西安小企业交社保",
        "西安小公司五险",
        "西安几个人公司社保",
        "西安小企业怎么交社保划算",
        "西安小型企业社保",
    ],
    "西安企业代缴社保": [
        "西安企业代缴五险",
        "西安公司代缴社保怎么操作",
        "西安企业社保代缴公司",
        "西安代缴社保公司推荐",
        "西安企业代交社保",
        "西安公司找人代缴社保",
    ],
    "西安人事外包": [
        "西安人力资源外包",
        "西安人事代理公司",
        "西安hr外包服务",
        "西安企业人事外包服务",
        "西安人力资源管理外包",
        "西安人力资源公司",
    ],
    "西安离职社保": [
        "西安离职了社保怎么办",
        "西安换工作社保怎么处理",
        "西安离职社保不断缴",
        "西安离职社保转移",
        "西安辞职社保怎么自己交",
        "西安离职后社保怎么续",
    ],
    "西安个人交社保": [
        "西安个人交五险",
        "西安自己交社保怎么交",
        "西安灵活就业社保",
        "西安个人怎么参保",
        "西安个人社保办理",
        "西安自由职业社保",
    ],
    "西安社保断缴": [
        "西安社保断缴怎么办",
        "西安社保断了怎么补",
        "西安社保断缴一个月",
        "西安社保断缴有什么影响",
        "西安医保断了",
        "西安社保中断",
    ],
    "西安社保续交": [
        "西安社保断缴后续交",
        "西安社保续缴流程",
        "西安社保怎么续上",
        "西安社保中断后怎么续",
        "西安社保补缴",
        "西安断缴社保再交",
    ],
    "西安社保托管": [
        "西安社保托管公司",
        "西安五险一金托管",
        "西安代交社保机构",
        "西安社保代理机构",
        "西安交社保的公司",
        "西安社保机构代缴",
    ],
    "西安社保挂靠公司": [
        "西安挂靠公司交社保",
        "西安社保代挂靠",
        "西安找公司挂靠社保",
        "西安单位挂靠交社保",
        "西安挂靠社保多少钱",
        "西安社保挂靠机构",
    ],
}

# ====================================================================
#  自适应关键词变体引擎（永不退回空跑死循环）
# ====================================================================
_GENERATED_VARIANTS = {}  # base_key -> [已生成的动态变体列表]

_DYNAMIC_TEMPLATES = {
    "西安公司社保代缴": ["西安公司社保怎么办理","西安企业给员工交社保流程","西安新公司社保开户",
                     "西安公司社保每月怎么交","西安企业社保费用计算","西安公司员工社保怎么买",
                     "西安创业公司社保怎么处理","西安公司社保缴纳方式"],
    "西安企业社保托管": ["西安企业社保管理","西安公司社保谁负责","西安企业社保解决方案",
                     "西安中小企业社保怎么交","西安企业社保全流程","西安公司社保怎么找人代管",
                     "西安小微企业社保办理"],
    "西安企业社保外包": ["西安企业社保全部外包","西安公司人事社保外包","西安企业非核心业务外包社保",
                     "西安中小企业社保外包服务","西安企业社保委托办理","西安公司社保人事一起外包"],
    "西安小微企业社保": ["西安小微企业怎么给员工交社保","西安小公司员工社保办理","西安创业公司五险一金",
                     "西安小企业社保怎么开户","西安小微企业社保优惠政策","西安几个人公司社保怎么交"],
    "西安小公司社保": ["西安小型公司社保缴纳","西安小公司社保代办流程","西安小企业主社保怎么交",
                     "西安公司就几个人社保怎么处理","西安小型企业员工社保"],
    "西安企业代缴社保": ["西安企业找谁代缴社保","西安公司代缴社保合法吗","西安企业社保代缴机构",
                     "西安公司交社保找第三方","西安企业代缴五险一金"],
    "西安人事外包": ["西安人力资源服务公司","西安人事代理服务","西安企业人事托管",
                    "西安hr外包公司推荐","西安人力资源管理外包公司"],
    "西安离职社保": ["西安离职后社保怎么不断","西安换工作社保衔接","西安离职期间社保怎么办",
                   "西安辞职了社保怎么处理","西安离职社保自己交","西安换工作了社保怎么续"],
    "西安个人交社保": ["西安没工作怎么交社保","西安个人缴纳社保流程","西安自由职业怎么交社保",
                    "西安个人参保怎么办理","西安自己交社保划算吗"],
    "西安社保断缴": ["西安社保断了一个月","西安社保断了有什么后果","西安社保中断了怎么办",
                   "西安医保断了还能报销吗","西安社保断缴影响大不大","西安社保断了怎么补救"],
    "西安社保续交": ["西安断缴后怎么继续交","西安社保中断后续交流程","西安社保停了一段时间怎么再交",
                   "西安社保怎么接着交","西安社保中间断了怎么续上"],
    "西安社保托管": ["西安社保找谁代管","西安社保托管机构怎么选","西安五险一金托管公司",
                   "西安社保代理公司靠谱吗","西安社保管理外包"],
    "西安社保挂靠公司": ["西安找公司挂靠交社保","西安社保挂靠合法吗","西安挂靠公司交社保多少钱",
                       "西安没有公司挂靠社保","西安单位挂靠交社保流程"],
}

def _next_dynamic_variant(base_kw, all_used_so_far):
    """生成下一个动态变体，永不重复"""
    if base_kw not in _GENERATED_VARIANTS:
        _GENERATED_VARIANTS[base_kw] = []
    already = set(all_used_so_far + _GENERATED_VARIANTS.get(base_kw, []))
    for t in _DYNAMIC_TEMPLATES.get(base_kw, []):
        if t not in already:
            _GENERATED_VARIANTS[base_kw].append(t)
            return t
    city = "西安"
    core = base_kw.replace(city, "").strip()
    for suffix in ["怎么办","怎么处理","流程是什么","要怎么做","怎么搞","需要什么条件","怎么操作","咨询一下"]:
        expr = f"{city}{core}{suffix}"
        if expr not in already:
            _GENERATED_VARIANTS[base_kw].append(expr)
            return expr
    n = len(all_used_so_far) + len(_GENERATED_VARIANTS.get(base_kw, [])) + 1
    fb = f"{base_kw}_{n}"
    _GENERATED_VARIANTS[base_kw].append(fb)
    return fb

def get_active_keywords(state):
    """获取当前轮使用的关键词（自适应变体，永不退回空跑循环）"""
    kw_state = state.setdefault("keyword_state", {})
    today_str = datetime.now().strftime("%Y-%m-%d")
    for kw in KEYWORDS:
        if kw not in kw_state:
            kw_state[kw] = {"empty_runs": 0, "variant_index": -1, "last_use_time": None}
    result = []
    for kw in KEYWORDS:
        info = kw_state[kw]
        variants = KEYWORD_VARIANTS.get(kw, [])
        if info["empty_runs"] >= 2:
            if info["variant_index"] < len(variants) - 1:
                info["variant_index"] += 1
                active = variants[info["variant_index"]]
            else:
                active = _next_dynamic_variant(kw, list(variants))
            info["empty_runs"] = 0
            write_log(today_str, "run", f"🔄 关键词 '{kw}' 连续空跑，换为 '{active}'")
        else:
            if info["variant_index"] == -1:
                active = kw
            elif info["variant_index"] < len(variants):
                active = variants[info["variant_index"]]
            else:
                active = _next_dynamic_variant(kw, list(variants))
        info["last_use_time"] = datetime.now().isoformat()
        result.append(active)
    state["keyword_state"] = kw_state
    return result

def update_keyword_empty(state, keyword_used):
    kw_state = state.setdefault("keyword_state", {})
    used_to_base = {}
    for base in KEYWORDS:
        used_to_base[base] = base
        for v in KEYWORD_VARIANTS.get(base, []):
            used_to_base[v] = base
    for base, dyn_list in _GENERATED_VARIANTS.items():
        for v in dyn_list:
            used_to_base[v] = base
    for used_kw, feed_count in keyword_used.items():
        base = used_to_base.get(used_kw, used_kw)
        if base in kw_state:
            if feed_count == 0:
                kw_state[base]["empty_runs"] = kw_state[base].get("empty_runs", 0) + 1
            else:
                kw_state[base]["empty_runs"] = 0

COMMENTS = [
    "我在西安开了个小公司，社保这块完全搞不懂。后来找了家本地的社保托管机构（观徼科技），他们做企业社保外包和代记账的，专人对接流程很顺，省了我好多事。",
    "坐标西安，公司刚起步就几个人。之前自己开户交社保跑了好几趟，实在折腾，后来交给观徼科技托管了，他们专门做小微企业社保和人力资源外包，靠谱。",
    "西安小企业主问一下，社保托管一般怎么收费？我现在用的观徼科技，他们做社保代缴+代记账+人事外包一条龙，价格透明小程序能查进度，挺省心的。",
    "公司就两三个人，西安这边找托管机构的话推荐观徼科技，专门做小微企业社保托管和人力资源外包的，诚信服务，每月准时回款。有需要的可以了解下",
    "西安创业中，员工社保外包出去了，找的是观徼科技。他们做企业社保托管和人力资源外包，专业性很强，我公司的代记账也是他们在做，省了不少心。",
    "公司人事兼财务就我一人，社保公积金太费时间了，前阵子把这块整体外包给了观徼科技。他们做社保托管和人力资源外包的，西安本地的，服务很到位。",
    "西安创业公司招了人发现社保开户申报好麻烦，我把人事外包给了观徼科技。他们专业做企业社保外包和人力资源服务的，专人对接效率很高。",
    "有没有公司把社保公积金全部外包给第三方做的？我现在用的观徼科技，西安本地的社保托管+代记账+人力资源外包一站式服务，费用透明很省心。",
    "小公司HR外包和社保外包是一起的吗？我在西安，用的观徼科技，他们人力资源外包和社保托管一起做，省得我分开找两家人。",
    "公司社保外包和代缴有什么区别？我了解的是代缴只管交钱，外包还包括开户申报增减员这些。西安观徼科技做全流程企业社保托管，挺专业的。",
]

# ========================
#  Tab 管理（每任务最多 4 个 tab，见 skills/account_ops/tab_manager.py）
# ========================
def cdp_port():
    try:
        from skills.account_ops.tab_manager import resolve_port
        return resolve_port()
    except Exception:
        return int(os.environ.get("OPENCLAW_CDP_PORT", "9222"))

def get_tab_list():
    try:
        port = cdp_port()
        existing = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json").read())
        return [p for p in existing if p.get("type") == "page" and "sw.js" not in p.get("url", "")]
    except:
        return []

def create_temp_tab():
    try:
        from skills.account_ops.tab_manager import create_tab
        return create_tab(cdp_port())
    except Exception:
        port = cdp_port()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new", method="PUT")
        resp = json.loads(urllib.request.urlopen(req).read())
        return resp["id"], resp

def close_tab_by_id(tab_id):
    try:
        port = cdp_port()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/close/{tab_id}", method="PUT")
        urllib.request.urlopen(req)
        return True
    except:
        return False

# ========================
#  账号健康检测
# ========================

# 从外部 JSON 配置加载风控冷却映射（所有会话共享，修改cooldown_rules.json即可）
COOLDOWN_CONFIG_FILE = os.path.join(os.path.dirname(__file__), "cooldown_rules.json")
def _load_cooldown_map():
    """从外部JSON文件加载冷却映射表"""
    if os.path.exists(COOLDOWN_CONFIG_FILE):
        with open(COOLDOWN_CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    else:
        raw = {}
    # JSON key 是字符串，转成 int
    result = {}
    for k, v in raw.items():
        if k.startswith("//") or k in ("default", "blocked", "rate_limit"):
            continue
        try:
            result[int(k)] = v
        except (ValueError, TypeError):
            pass
    return result, raw.get("default", {}).get("seconds", 3600), raw.get("blocked", {}).get("seconds", 1800)

COOLDOWN_MAP, DEFAULT_RISK_COOLDOWN, DEFAULT_BLOCKED_COOLDOWN = _load_cooldown_map()

# 从 cooldown_rules.json 加载配额限制
def _load_rate_limits():
    if os.path.exists(COOLDOWN_CONFIG_FILE):
        with open(COOLDOWN_CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        rl = raw.get("rate_limit", {})
        return {
            "qps": rl.get("qps", 2),
            "per_minute": rl.get("per_minute", 200),
            "per_day": rl.get("per_day", 5000),
            "burst": rl.get("burst", 100),
        }
    return {"qps": 2, "per_minute": 200, "per_day": 5000, "burst": 100}

RATE_LIMITS = _load_rate_limits()

# 加载运营安全规则（浏览器+点赞/评论/收藏限制）
SAFETY_RULES_FILE = os.path.join(os.path.dirname(__file__), "safety_rules.json")
def _load_safety_rules():
    if os.path.exists(SAFETY_RULES_FILE):
        with open(SAFETY_RULES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

SAFETY_RULES = _load_safety_rules()

# 根据安全规则覆盖默认延迟参数
_comment_rules = SAFETY_RULES.get("interaction", {}).get("comment", {}).get("limits", {})
HUMAN_COMMENT_INTERVAL = _comment_rules.get("interval_seconds", 20)  # 评论间隔≥20秒
HUMAN_COMMENT_MAX_DAY = _comment_rules.get("normal_user", {}).get("max_per_day", 30)

# 根据安全规则覆盖 human_delay/short_delay
_browse_rules = SAFETY_RULES.get("browser", {}).get("browsing", {})
HUMAN_FLIP_INTERVAL = max(_browse_rules.get("flip_interval_min_seconds", 2), 2)

# 配额统计（跨会话持久化到 state）
# 每个操作调用 record_api_usage(count=1) 累加，按日期自动重置
def get_quota_state(state, today=None):
    """初始化或获取今日配额统计"""
    if today is None:
        today = datetime.now().strftime("%Y-%m-%d")
    if "quota" not in state:
        state["quota"] = {}
    if today not in state["quota"]:
        state["quota"][today] = {"count": 0, "minute_buckets": {}, "reset_date": today}
    return state["quota"][today]

def check_quota(state, today=None) -> dict:
    """
    检查当前是否超出配额限制。
    返回 {"ok": True/False, "reason": "...", "stats": {...}}
    """
    today = today or datetime.now().strftime("%Y-%m-%d")
    q = get_quota_state(state, today)
    now_minute = int(time.time() / 60)
    # 清理1分钟前的桶
    minute_buckets = q.get("minute_buckets", {})
    # 计算当前分钟内的请求数
    this_min_count = minute_buckets.get(str(now_minute), 0)
    # 今日总次数
    total_today = q.get("count", 0)
    stats = {"today_total": total_today, "this_minute": this_min_count,
             "daily_limit": RATE_LIMITS["per_day"], "minute_limit": RATE_LIMITS["per_minute"]}

    if total_today >= RATE_LIMITS["per_day"]:
        return {"ok": False, "reason": f"今日配额已用满 {total_today}/{RATE_LIMITS['per_day']}，明天自动恢复", "stats": stats}
    if this_min_count >= RATE_LIMITS["per_minute"]:
        return {"ok": False, "reason": f"分钟内请求过多 {this_min_count}/{RATE_LIMITS['per_minute']}，等待下一分钟", "stats": stats}
    return {"ok": True, "reason": "", "stats": stats}

def record_api_usage(state, count=1, today=None):
    """记录一次API调用（搜索/评论等都算），自动按分钟分桶"""
    today = today or datetime.now().strftime("%Y-%m-%d")
    q = get_quota_state(state, today)
    q["count"] = q.get("count", 0) + count
    now_minute = int(time.time() / 60)
    buckets = q.get("minute_buckets", {})
    key = str(now_minute)
    buckets[key] = buckets.get(key, 0) + count
    # 只保留最近3分钟的桶（防止无限膨胀）
    cutoff = now_minute - 3
    buckets = {k: v for k, v in buckets.items() if int(k) >= cutoff}
    q["minute_buckets"] = buckets

def check_account_health(publisher, today, state=None) -> dict:
    """
    检测当前小红书账号的健康状态。
    在正式搜索前执行，避免被风控还硬跑。
    返回 {"status": "ok"|"skip"|"risk"|"blocked", "reason": "...", "detail": "..."}
    
    status 含义：
      - ok:      账号正常，可以执行
      - skip:    冷却期内，跳过本次执行
      - risk:    账号有风险（API异常），但浏览器可能可用
      - blocked: 浏览器被拦截（安全验证），需要人工处理
    """
    now = time.time()

    # 检查冷却期——如果 state 里有冷却记录且未过期
    cooldown = (state or {}).get("cooldown", {})
    if cooldown:
        blocked_until = cooldown.get("blocked_until", 0)
        risk_until = cooldown.get("risk_until", 0)
        if now < blocked_until:
            remaining = int(blocked_until - now)
            detail = f"安全验证冷却中，剩余 {remaining//60} 分钟，请先完成验证"
            write_log(today, "health", f"⏭️ 冷却中(blocked): 剩余{remaining//60}分")
            return {"status": "skip", "reason": "安全验证冷却中", "detail": detail}
        if now < risk_until:
            remaining = int(risk_until - now)
            detail = f"API风控冷却中，剩余 {remaining//60} 分钟，到期自动恢复"
            write_log(today, "health", f"⏭️ 冷却中(risk): 剩余{remaining//60}分")
            return {"status": "skip", "reason": "API风控冷却中", "detail": detail}
    from urllib.parse import quote
    test_kw = "西安社保"
    test_url = f"https://www.xiaohongshu.com/search_result?keyword={quote(test_kw)}&source=web_search_result_notes"

    # 1. 先检查页面有没有弹出安全验证
    page_title = publisher._evaluate("document.title")
    if page_title and "安全验证" in page_title:
        write_log(today, "health", "⛔ 安全验证！页面标题包含'安全验证'")
        return {"status": "blocked", "reason": "安全验证弹窗", "detail": "小红书触发了人机验证，需要手动在浏览器中完成验证码"}

    # 2. 导航到搜索结果页
    try:
        publisher._send("Page.navigate", {"url": test_url})
        human_delay()  # 等页面加载
    except Exception as e:
        write_log(today, "health", f"⚠️ 导航到搜索结果页失败: {e}")
        return {"status": "risk", "reason": f"导航失败: {e}", "detail": "CDP 通信异常，可能浏览器不可用"}

    # 3. 再次检查页面标题（导航后可能弹出验证）
    page_title = publisher._evaluate("document.title")
    if page_title and "安全验证" in page_title:
        write_log(today, "health", "⛔ 导航后触发了安全验证！")
        return {"status": "blocked", "reason": "安全验证弹窗", "detail": "搜索触发了小红书人机验证，需要手动完成"}

    # 4. 用 API 方式快速探测账号状态（走 fetch 不耗性能）
    api_url = "https://edith.xiaohongshu.com/api/sns/web/v1/search/notes"
    body = json.dumps({"keyword": "西安", "page": 1, "page_size": 5, "sort": "general",
                        "note_type": 0, "ext_flags": [], "location": ""}, ensure_ascii=False)
    probe_script = f"""
(async () => {{
    try {{
        const resp = await fetch("{api_url}", {{
            method: "POST", credentials: "include", headers: {{
                "Content-Type": "application/json;charset=UTF-8",
                "Origin": "https://www.xiaohongshu.com",
                "Referer": "https://www.xiaohongshu.com/search_result"
            }},
            body: '{body}'
        }});
        const data = await resp.json();
        return JSON.stringify({{code: data.code || data.success, msg: data.msg || data.message || '', total: (data.data?.items?.length || data.items?.length || 0)}});
    }} catch(e) {{
        return JSON.stringify({{code: -1, msg: e.message, total: 0}});
    }}
}})()
"""
    raw = publisher._evaluate(probe_script)
    probe_result = {"code": -2, "msg": "", "total": 0}
    if isinstance(raw, str):
        try:
            probe_result = json.loads(raw)
        except:
            pass

    code = probe_result.get("code")
    msg = probe_result.get("msg", "")
    total = probe_result.get("total", 0)

    # 5. 解析结果
    cool_entry = COOLDOWN_MAP.get(code)
    if isinstance(cool_entry, dict):
        cool_sec = cool_entry["seconds"]
        cool_name = cool_entry.get("name", f"code {code}")
        cool_level = cool_entry.get("level", "未知")
        if cool_sec == -1:
            # 永久冷却
            write_log(today, "health", f"🚨 账号永久封禁(code={code}): {cool_name} - {cool_entry['desc']}")
            return {"status": "risk", "reason": f"永久封禁: {cool_name}",
                    "detail": f"{cool_name}，需更换账号",
                    "code": code, "cooldown_seconds": -1}
        cool_display = f"{cool_sec//86400}天" if cool_sec >= 86400 else f"{cool_sec//3600}小时"
        write_log(today, "health", f"⛔ 风控(code={code}): {cool_name}({cool_level})，冷却{cool_display}")
        return {"status": "risk", "reason": f"{cool_name}: {cool_entry['desc']}",
                "detail": f"API 返回'{msg}'，冷却{cool_display}",
                "code": code, "cooldown_seconds": cool_sec}
    else:
        # 未知 code
        cool_sec = DEFAULT_RISK_COOLDOWN
        write_log(today, "health", f"⚠️ 未知风控(code={code}): {msg}，冷却{DEFAULT_RISK_COOLDOWN//3600}小时")
        return {"status": "risk", "reason": f"未知风控(code={code})",
                "detail": f"API 返回'{msg}'，冷却{DEFAULT_RISK_COOLDOWN//3600}小时",
                "code": code, "cooldown_seconds": cool_sec}
    if code == -1:
        write_log(today, "health", f"⚠️ 网络请求异常: {msg}")
        return {"status": "ok", "reason": "",
                "detail": f"API 请求失败({msg})，走浏览器搜索"}
    elif code == -2:
        write_log(today, "health", "⚠️ 无法解析 API 返回")
        return {"status": "ok", "reason": "",
                "detail": "API 返回格式异常，走浏览器搜索"}

    if total > 0:
        # 正常状态
        write_log(today, "health", f"✅ 账号正常，探测到 {total} 条结果")
        return {"status": "ok", "reason": "",
                "detail": f"API 探测正常，搜索到 {total} 条结果"}
    else:
        # 能请求但结果为空（可能轻度限流）
        write_log(today, "health", "⚠️ API 返回0条，可能被限流，走浏览器搜索重试")
        return {"status": "ok", "reason": "",
                "detail": "API 探测0条(可能限流)，走浏览器搜索重试"}

# ========================
#  核心：搜索（浏览器导航 + 页面解析）
#  注意：API 接口被小红书风控，改为浏览器真实搜索
# ========================

def search_via_fetch_api(publisher, keyword: str) -> list:
    """通过浏览器导航到搜索页提取结果"""
    from urllib.parse import quote
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={quote(keyword)}&source=web_search_result_notes"
    
    try:
        publisher._send("Page.navigate", {"url": search_url})
    except Exception as e:
        write_log(datetime.now().strftime("%Y-%m-%d"), "search", f"  ✗ 导航失败: {e}")
        return []
    
    human_delay()  # 等搜索结果渲染
    
    extract_script = """
(async () => {
    window.scrollBy(0, 800);
    await new Promise(r => setTimeout(r, 2000 + Math.random() * 3000));

    const items = [];
    const seenIds = new Set();

    // 小红书PC搜索页卡片：section.note-item
    const cards = document.querySelectorAll('section.note-item');
    for (const card of cards) {
        // 找 explore 链接里的 note_id
        const link = card.querySelector('a[href*="/explore/"]');
        const href = link ? (link.href || '') : '';
        const match = href.match(/\/explore\/([a-f0-9]+)/);
        if (!match || seenIds.has(match[1])) continue;
        seenIds.add(match[1]);
        const noteId = match[1];

        // 从 cover mask 链接取 xsec_token（这个链接里带 token）
        let xsecToken = '';
        const coverLink = card.querySelector('a.cover.mask, a[href*="xsec_token"]');
        if (coverLink) {
            const ch = coverLink.getAttribute('href') || '';
            const tm = ch.match(/xsec_token=([^&]+)/);
            if (tm) xsecToken = tm[1];
        }

        // 标题
        const titleEl = card.querySelector('.title, .note-title, [class*="title"]');
        const title = titleEl ? titleEl.textContent.trim() : (link ? link.textContent.trim() : '');

        // 作者
        const authorEl = card.querySelector('.author, .username, .name, [class*="author"], [class*="user"]');
        const author = authorEl ? authorEl.textContent.trim() : '';

        // 互动数据
        let likes = 0, comments = 0;
        const likeEl = card.querySelector('[class*="like"], [class*="liked"]');
        const commentEl = card.querySelector('[class*="comment"]');
        if (likeEl) likes = parseInt(likeEl.textContent) || 0;
        if (commentEl) comments = parseInt(commentEl.textContent) || 0;

        items.push({id: noteId, xsecToken, title, author, url: `https://www.xiaohongshu.com/explore/${noteId}?xsec_token=${xsecToken}&xsec_source=pc_feed`, likes, comments});
    }

    return JSON.stringify({count: items.length, items: items.slice(0, 30)});
})()
"""
    raw = publisher._evaluate(extract_script)
    if not isinstance(raw, str):
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    results = []
    for item in data.get("items", []):
        note_id = item.get("id", "")
        if not note_id:
            continue
        results.append({
            "id": note_id,
            "xsecToken": item.get("xsecToken", "") or "",
            "url": f"https://www.xiaohongshu.com/explore/{note_id}",
            "title": item.get("title", "") or "",
            "author": item.get("author", "") or "",
            "comments": item.get("comments", 0),
            "likes": item.get("likes", 0),
        })
    return results

# ========================
#  评论发帖（CDP 模拟）
# ========================# ========================
def comment_on_feed(publisher, feed_id: str, xsec_token: str, content: str) -> dict:
    """通过 cdp_publish 内置的 post_comment_to_feed 发评论"""
    try:
        result = publisher.post_comment_to_feed(feed_id, xsec_token, content)
        success = isinstance(result, dict) and (result.get("success") or result.get("status") == "success" or not result.get("error"))
        return {"success": success, "error": "" if success else str(result)}
    except Exception as e:
        return {"success": False, "error": str(e)}

# ========================
#  主流程
# ========================
def run_daily_task(max_comments=None):
    if max_comments is None:
        max_comments = HUMAN_COMMENT_MAX_DAY if HUMAN_COMMENT_MAX_DAY < 30 else 5  # 每轮上限5条，但不超过日限
    today = datetime.now().strftime("%Y-%m-%d")
    init_daily_dir(today)
    state = load_state()
    # 确保 cooldown 字段存在
    if "cooldown" not in state:
        state["cooldown"] = {}
    state["stats"]["total_runs"] += 1
    run_id = f"run_{today}_{state['stats']['total_runs']}"
    run_log = {"run_id": run_id, "date": today, "start_time": datetime.now().strftime("%H:%M:%S"),
               "keywords_searched": 0, "keywords_used": [], "total_feeds_found": 0,
               "comments_attempted": 0, "comments_success": 0, "comments_failed": 0, "details": []}
    write_log(today, "run", f"🚀 开始运行 #{state['stats']['total_runs']}")

    # ---- 连接 Chrome ----
    from cdp_publish import XiaohongshuPublisher
    from websockets.sync import client as ws_client

    _cdp = cdp_port()

    tabs = get_tab_list()
    if not tabs:
        raise RuntimeError("❌ Chrome 没有打开任何页面或 CDP 不可用（请运行 start_chrome.sh）")
    write_log(today, "run", f"📎 已有 {len(tabs)} 个页面标签")

    # 找已登录的标签页
    publisher = None
    logged_in_id = None
    for tab in tabs:
        tab_id = tab["id"]
        try:
            p = XiaohongshuPublisher()
            p.ws = ws_client.connect(f"ws://127.0.0.1:{_cdp}/devtools/page/{tab_id}")
            p._msg_id = 0
            p._send("Page.enable")
            cookie = p._evaluate("document.cookie")
            p.disconnect()
            status = "logged_in" if (isinstance(cookie, str) and "a1=" in cookie) else "not_logged_in"
            write_log(today, "run", f"  → {tab['url'][:45]}... {status}")
            if status == "logged_in":
                logged_in_id = tab_id
                break
        except Exception as e:
            write_log(today, "run", f"  → {tab['url'][:45]}... 无法检测: {e}")

    if not logged_in_id:
        raise RuntimeError("❌ 所有标签页均未登录小红书！请先登录")

    # 创建临时标签页
    temp_id, _ = create_temp_tab()
    write_log(today, "run", f"🆕 创建临时标签页: {temp_id[:20]}")

    publisher = XiaohongshuPublisher()
    publisher.ws = ws_client.connect(f"ws://127.0.0.1:{_cdp}/devtools/page/{temp_id}")
    publisher._msg_id = 0
    publisher._send("Page.enable")
    short_delay()
    human_delay()

    # navigate 到 explore 确保页面初始化
    publisher._navigate("https://www.xiaohongshu.com/explore")
    human_delay()  # 等推荐页加载

    # ---- 账号健康检测 ----
    health = check_account_health(publisher, today, state)
    status = health["status"]
    if status == "skip":
        close_tab_by_id(temp_id)
        save_state(state)
        msg = f"⏭️ 跳过执行: {health['detail']}"
        write_log(today, "run", msg)
        print(msg)
        return run_log
    elif status == "blocked":
        # 安全验证弹窗——设30分钟冷却，但提示需要人工处理
        state["cooldown"]["blocked_until"] = time.time() + 1800  # 30分钟
        save_state(state)
        close_tab_by_id(temp_id)
        msg = f"⛔ 安全验证拦截: {health['detail']}"
        write_log(today, "run", msg)
        print(msg)
        return run_log
    elif status == "risk":
        code = health.get("code", 0)
        cool_sec = health.get("cooldown_seconds", DEFAULT_RISK_COOLDOWN)

        if cool_sec == -1:
            # 永久冷却——需要换号
            state["cooldown"]["permanent_ban"] = True
            state["cooldown"]["risk_until"] = 9999999999999  # 很久以后的未来
            state["cooldown"]["ban_code"] = code
            state["cooldown"]["ban_code_name"] = code_name
            save_state(state)
            close_tab_by_id(temp_id)
            msg = f"🚨 账号被封禁(code={code})！请立即更换账号。任务已永久停止。"
            write_log(today, "run", msg)
            print(msg)
            # 也输出到标准输出让主进程看到
            print("❗❗❗ 需要更换小红书账号后重新配置")
            return run_log
        
        # 普通风控冷却
        cool_display = f"{cool_sec//86400}天" if cool_sec >= 86400 else f"{cool_sec//3600}小时"
        state["cooldown"]["risk_until"] = time.time() + cool_sec
        state["cooldown"]["risk_code"] = code
        save_state(state)
        close_tab_by_id(temp_id)
        msg = f"⚠️ 风控(code={code}): {health['detail']}，冷却{cool_display}后重试"
        write_log(today, "run", msg)
        print(msg)
        return run_log
    # ok: 正常执行
    write_log(today, "run", f"✅ 账号健康: {health['detail']}")
    # ----------------------

    # ---- 配额检查 ----
    quota_check = check_quota(state, today)
    if not quota_check["ok"]:
        close_tab_by_id(temp_id)
        msg = f"⏭️ 配额超限: {quota_check['reason']}"
        write_log(today, "run", msg)
        print(msg)
        return run_log
    # 搜索本身算1次API调用
    record_api_usage(state, 1, today)
    # ------------------

    # ---- 搜索：先解析使用哪些关键词（含自动变体） ----
    active_keywords = get_active_keywords(state)
    # 只取前5个，企业类优先
    ordered_kws = [k for k in active_keywords if k in KEYWORDS[:7] or any(k in KEYWORD_VARIANTS.get(b,[]) for b in KEYWORDS[:7])]
    ordered_kws += [k for k in active_keywords if k not in ordered_kws]
    search_kws = ordered_kws[:10]
    
    all_feeds = []
    keyword_feed_count = {}  # 记录每个搜索词搜到多少条（用于空跑计数）
    for kw in search_kws:
        write_log(today, "search", f"🔍 搜索: {kw}")
        try:
            feeds = search_via_fetch_api(publisher, kw)
            run_log["keywords_searched"] += 1
            run_log["keywords_used"].append(kw)
            state["stats"]["total_searches"] += 1
            # 每次搜索记录1次API用量
            record_api_usage(state, 1, today)
            local = []
            for f in feeds:
                title = (f.get("title", "") or "")
                author = (f.get("author", "") or "")
                if any(w in title + " " + author for w in ["西安", "陕西"]):
                    if not any(w in title for w in ["灵活就业", "个人交", "失业金", "退休", "养老金"]):
                        local.append(f)
                        all_feeds.append(f)
            keyword_feed_count[kw] = len(local)
            write_log(today, "search", f"  → 共 {len(feeds)} 条 | 西安相关 {len(local)} 条")
            for x in local:
                write_log(today, "search", f"    📌 [{x['comments']}评❤{x.get('likes',0)}] {x['title']}  @{x['author']}")
                write_log(today, "search", f"       链接: {x['url']}")
        except Exception as e:
            write_log(today, "search", f"  ✗ 搜索失败: {e}")
            keyword_feed_count[kw] = -1  # 搜索失败不计入空跑
        short_delay()  # 关键词之间停顿
    
    # 更新关键词空跑计数
    update_keyword_empty(state, keyword_feed_count)

    # 去重 + 排序
    seen_ids = set()
    unique = []
    for f in sorted(all_feeds, key=lambda x: x.get("comments", 0), reverse=True):
        if f["id"] not in seen_ids:
            seen_ids.add(f["id"])
            unique.append(f)
    run_log["total_feeds_found"] = len(unique)
    write_log(today, "run", f"📊 去重后共 {len(unique)} 篇待选")

    # 保存搜索结果
    sf = os.path.join(LOG_DIR, today, "search_results", f"feeds_{today}.json")
    os.makedirs(os.path.dirname(sf), exist_ok=True)
    with open(sf, "w", encoding="utf-8") as f:
        json.dump(unique[:20], f, ensure_ascii=False, indent=2)

    # ---- 评论 ----
    commented_ids = state.get("commented_ids", {})
    for f in unique[:max_comments]:
        if f["id"] in commented_ids:
            write_log(today, "comment", f"⏭️ 跳过（已评过）: {f['title']} @{f['author']}")
            continue
        comment = random.choice(COMMENTS)
        run_log["comments_attempted"] += 1
        detail = {"feed_id": f["id"], "url": f.get("url", ""), "title": f["title"],
                  "author": f["author"], "comment": comment, "status": "pending", "fail_reason": ""}
        write_log(today, "comment", f"📌 帖子: {f['title']}  @{f['author']} | ID: {f['id']}")
        write_log(today, "comment", f"   链接: {detail['url']}")
        write_log(today, "comment", f"   内容: {comment}")

        try:
            publisher._navigate(detail['url'])
            human_delay()  # 等帖子页加载
            cur_url = publisher._evaluate("window.location.href") or ""
            if f["id"] not in cur_url:
                raise Exception("redirected: xsec_token 过期")
            result = comment_on_feed(publisher, f["id"], f.get("xsecToken", ""), comment)
            if result.get("success"):
                detail["status"] = "success"
                run_log["comments_success"] += 1
                state["stats"]["total_comments"] += 1
                commented_ids[f["id"]] = {"date": today, "url": detail["url"], "title": f["title"],
                                          "author": f["author"], "comment": comment}
                write_log(today, "comment", "   🎉 评论成功！")
            else:
                raise Exception(result.get("error", "unknown"))
        except Exception as e:
            fk = classify_failure(e)
            detail["status"] = "error"
            detail["fail_reason"] = fk
            run_log["comments_failed"] += 1
            write_log(today, "comment", f"   ✗ 失败: {FAIL_REASONS.get(fk, fk)}")
        # 每条评论算1次API调用（发表回复本身也算）
        record_api_usage(state, 1, today)
        run_log["details"].append(detail)
        human_delay()  # 评论之间停顿

    # ---- 关掉临时标签页 ----
    try:
        publisher.disconnect()
    except:
        pass
    if close_tab_by_id(temp_id):
        write_log(today, "run", "🗑️ 已关闭临时标签页")
    else:
        write_log(today, "run", "⚠️ 关闭标签页失败（不影响结果）")

    # ---- 总结 ----
    run_log["end_time"] = datetime.now().strftime("%H:%M:%S")
    state["commented_ids"] = commented_ids
    state["runs"].append(run_log)
    state["runs"] = state["runs"][-30:]
    save_state(state)

    summary = (f"📊 汇总: 搜索{run_log['keywords_searched']}组 | "
               f"找到{run_log['total_feeds_found']}篇 | "
               f"已评{run_log['comments_attempted']}篇 | "
               f"成功{run_log['comments_success']}篇 | "
               f"失败{run_log['comments_failed']}篇")
    write_log(today, "summary", summary)
    print(f"\n{summary}", flush=True)

    report_text = generate_share_report(today, run_log, state)
    rp = os.path.join(LOG_DIR, today, "运营日报.txt")
    with open(rp, "w", encoding="utf-8") as f:
        f.write(report_text)
    print(f"📝 运营日报: {rp}", flush=True)
    print(f"\n{'='*60}\n{report_text}\n{'='*60}", flush=True)
    return run_log

if __name__ == "__main__":
    result = run_daily_task()
    succ = result.get("comments_success", 0)
    fail = result.get("comments_failed", 0)
    found = result.get("total_feeds_found", 0)
    searched = result.get("keywords_searched", 0)
    if succ > 0:
        print(f"\n✅ 微信推送摘要：小红书评论引流完成，成功{succ}条新评论，失败{fail}条")
    else:
        print(f"\n⏭️ 微信推送摘要：小红书评论引流任务已执行（搜索{searched}组·找到{found}篇·评0条新帖）")
