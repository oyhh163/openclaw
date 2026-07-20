"""
batch_collect_enterprise.py
批量采集企业社保外包/小微企业相关视频的评论
"""
import sys, json, os, time, requests as req_module, websocket as ws_module

PORT = 18800

# 先把现有的 intent_keywords_v2 扩展为企业版
ENTERPRISE_HIGH_PATTERNS = [
    # 代缴/挂靠/外包类（B端）
    ("代缴", "企业找代缴/想代缴", 87),
    ("挂靠", "想挂靠", 85),
    ("外包", "企业社保外包需求", 85),
    ("人力资源公司", "找人力资源公司", 82),
    ("找代理", "找代理公司", 80),
    ("托管", "社保托管", 82),
    ("劳务公司", "劳务派遣/劳务公司", 78),
    ("劳务派遣", "劳务派遣", 78),
    ("第三方交", "找第三方交社保", 80),
    ("第三方代", "第三方代缴", 80),
    
    # 公司类（B端）
    ("公司没交", "公司漏交", 85),
    ("公司不给交", "公司不交社保", 85),
    ("公司不交", "公司不交社保", 85),
    ("公司没买", "公司没买社保", 83),
    ("公司只交", "只交了部分", 80),
    ("公司发的现金", "公司发现金没流水", 82),
    ("不给交", "单位不给交社保", 83),
    ("不给买", "单位不给买", 80),
    ("没给交", "没给交社保", 82),
    ("没交社保", "没交社保", 80),
    ("没交保险", "没交保险", 75),
    
    # 个转企/注册类
    ("自己开公司", "自己开公司交社保", 78),
    ("开个公司", "开公司交社保", 78),
    ("开了个公司", "已开公司", 75),
    ("自己注册公司", "注册公司自己交", 80),
    ("注册公司交", "注册公司交社保", 78),
    
    # 小微企业主焦虑
    ("小企业", "小企业主咨询", 80),
    ("中小企业", "中小企业", 78),
    ("创业公司", "创业公司社保", 78),
    ("员工社保", "员工社保问题", 80),
    ("给员工", "给员工交社保", 82),
    ("招人", "招人社保问题", 72),
    ("员工工资", "员工工资社保", 72),
    
    # 费用/成本
    ("成本", "社保成本咨询", 72),
    ("费用", "费用咨询", 68),
    ("多少钱", "多少钱", 65),
    
    # 注册个体户自己交
    ("个体户", "个体户交社保", 72),
    ("营业执照", "营业执照交社保", 72),
    
    # 举报/合规
    ("举报", "想举报不交社保公司", 75),
    ("违法", "关心违法问题", 65),
    ("合法", "关心合法合规", 65),
    
    # 生育津贴
    ("生育津贴", "想要生育津贴", 75),
    
    # 影响
    ("影响", "社保影响", 62),
    ("后果", "后果", 65),
    
    # 本地
    ("西安", "西安用户", 60),
]

ENTERPRISE_DOWNGRADE = [
    # 纯个人（非B端）
    ("我就是自己给自己", "已自己解决"),
    ("我交的灵活就业", "个人灵活就业"),
    ("灵活就业人员", "个人灵活就业"),
    ("导游全代缴的", "陈述事实"),
    ("代缴的人好多", "陈述事实"),
]

def do_fetch(vid, tab_id):
    ws = ws_module.create_connection(f'ws://127.0.0.1:{PORT}/devtools/page/{tab_id}', timeout=10)
    expr = f"""
(async () => {{
    try {{
        const r = await fetch('https://www.douyin.com/aweme/v1/web/comment/list/?aweme_id={vid}&count=50&offset=0&item_type=0', {{
            credentials:'include', headers:{{'Accept':'application/json'}}
        }});
        const d = await r.json();
        if (!d.comments) return JSON.stringify({{ok:false}});
        return JSON.stringify({{ok:true, comments: d.comments.map(c=>({{text:c.text, nickname:c.user?.nickname||'', unique_id:(c.user?.unique_id||c.user?.short_id||''), sec_uid:c.user?.sec_uid||''}}))}});
    }}catch(e){{return JSON.stringify({{ok:false, error:e.message}});}}
}})()
"""
    ws.send(json.dumps({"id":1,"method":"Runtime.evaluate","params":{"expression":expr,"returnByValue":True,"awaitPromise":True}}))
    r = json.loads(ws.recv())
    ws.close()
    return json.loads(r.get("result",{}).get("result",{}).get("value","{}"))

def evaluate_enterprise(text):
    """企业版意向评估"""
    # 降级检查
    for down, reason in ENTERPRISE_DOWNGRADE:
        if down in text:
            return None
    
    matched = []
    best_score = 0
    best_reason = ""
    
    for pattern, reason, score in ENTERPRISE_HIGH_PATTERNS:
        if pattern in text:
            matched.append(pattern)
            if score > best_score:
                best_score = score
                best_reason = reason
    
    if best_score == 0:
        return None
    
    level = "high" if best_score >= 75 else "medium"
    matched_str = "+".join(matched[:3])
    return (level, best_score, f"{best_reason} [{matched_str}]")

# ====== 视频列表 ======
videos = [
    # 现有热门
    ("7223791236602268987", "社保代缴违法，举报最高奖励10万", "直男财经", "小微企业 社保 代缴"),
    ("7536127851876306236", "9月1日社保按规定强制执行", "粘粘怪人", "小微企业 社保"),
    ("7600061375185015105", "社保新规让小微企业更难了", "熊林谈管理", "小微企业 社保"),
    ("7218004166853569847", "社保外包和社保代缴有什么不同", "锋鸣文化~人力资源", "企业社保外包"),
    # 新加
    ("7486678842816105739", "如何自查社保涉及挂靠", "李哥生活笔记", "社保 挂靠"),
    ("7524273625615985961", "没单位上班自己交社保还是挂公司", "真诚小杨", "自己交 挂靠"),
]

def main():
    db_path = os.path.expanduser("~/Desktop/销售话术/企业社保/实时数据_企业.json")
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    
    # 初始化或读取
    if os.path.exists(db_path):
        with open(db_path, "r", encoding="utf-8") as f:
            db = json.load(f)
    else:
        db = {"high":[], "medium":[], "low":[], "logs":[], "progress":{"highTarget":100,"highCount":0,"mediumCount":0,"lowCount":0,"videos":0}}
    
    for vid, title, author, keyword in videos:
        tabs = req_module.get(f'http://127.0.0.1:{PORT}/json', timeout=5).json()
        tab_id = [t['id'] for t in tabs if t.get('type')=='page' and vid in t.get('url','')]
        if not tab_id:
            tab_id = [t['id'] for t in tabs if t.get('type')=='page']
        if not tab_id:
            print(f"❌ {title}: 无标签页")
            continue
        tab_id = tab_id[0]
        
        val = do_fetch(vid, tab_id)
        if not val.get("ok"):
            print(f"❌ {title}: 采集失败")
            continue
        comments = val.get("comments",[])
        print(f"\n📹 {title} ({author}): {len(comments)}条")
        
        existing = set()
        for lv in ["high","medium","low"]:
            for e in db.get(lv,[]):
                existing.add(e.get("user_id","") + "|" + e.get("content",""))
        
        new_h = new_m = 0
        for c in comments:
            r = evaluate_enterprise(c["text"])
            if not r: continue
            level, score, reason = r
            uid = c.get("sec_uid") or c.get("unique_id") or ""
            if not uid:
                continue
            key = uid + "|" + c["text"]
            if key in existing: continue
            
            entry = {"user_id": c.get("unique_id") or c.get("sec_uid") or "", "user_display":c["nickname"], "content":c["text"],
                "sec_uid": c.get("sec_uid") or "",
                "unique_id": c.get("unique_id") or "",
                "video_id":vid,"video_title":title, "video_author":author,
                "search_keyword":keyword, "source_platform":"douyin",
                "time":"2026-05-20", "score":score, "intent_reason":reason}
            db[level].append(entry)
            existing.add(key)
            if level == "high": new_h += 1
            else: new_m += 1
        
        h = len(db["high"])
        print(f"  ➕ 高+{new_h} 中+{new_m}  累计高{h}")
        if h >= 100:
            print(f"🎯 目标100达成！")
            break
    
    # 最终写入
    h = len(db["high"])
    m = len(db["medium"])
    db["updateTime"] = "2026-05-20"
    db["progress"] = {"highTarget":100,"highCount":h,"mediumCount":m,"lowCount":0,"videos":len(set(e.get("video_id") for e in db.get("high",[])+db.get("medium",[])+db.get("low",[])))}
    db["logs"].append(f"[20T] 采集完成: 高{h}/100 中{m}")
    
    with open(db_path, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    
    print(f"\n{'='*40}")
    print(f"🏁 最终结果")
    print(f"🔥 高意向: {h}")
    print(f"👀 中意向: {m}")
    print(f"📹 视频: {db['progress']['videos']}个")
    print(f"🎯 目标100: {'✅ 完成!' if h >= 100 else f'还差{100-h}条'}")
    print(f"📁 {db_path}")

if __name__ == "__main__":
    main()
