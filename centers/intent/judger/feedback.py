"""V2.3 销售反馈 API 入口 (feedback.py).

提供 2 个函数:
  - submit_feedback(lead_id, real_result, note)  -> 写 DB
  - get_feedback_stats(campaign_id)              -> 统计查询

7 选 1 反馈选项: 成交/未成交/失联/已找竞品/价格太高/暂无需求/信息错误
"""
from __future__ import annotations
import sqlite3
from typing import Any

from centers.intent import db

VALID_RESULTS = (
    "成交", "未成交", "失联", "已找竞品", "价格太高", "暂无需求", "信息错误",
)


def submit_feedback(lead_id: int, real_result: str, note: str = "",
                    submitter: str = "", campaign_id: str = "") -> dict:
    """销售提交反馈. 返回 {success, lead_id, record_id}.

    - 校验 real_result 必须在 7 选 1
    - 自动从 leads 表读 judge_tier 和 judge_final_score
    - 写 intent_judge_feedback + 更新 intent_leads.real_result 三列
    """
    if real_result not in VALID_RESULTS:
        return {"success": False, "error": f"real_result 必须是 {VALID_RESULTS} 之一"}
    init_db = db.init_db
    init_db()
    import sqlite3
    c = sqlite3.connect(str(db._DB_PATH) if hasattr(db, "_DB_PATH") else
                        "/root/openclaw-home/centers/intent/intent.db")
    row = c.execute(
        "SELECT campaign_id, judge_tier, judge_final_score FROM intent_leads WHERE id=?",
        (int(lead_id),),
    ).fetchone()
    c.close()
    if not row:
        return {"success": False, "error": f"lead_id={lead_id} 不存在"}
    cid = row[0] or campaign_id or ""
    tier = row[1] or ""
    score = float(row[2] or 0)
    rid = db.record_feedback(
        lead_id=int(lead_id),
        campaign_id=cid,
        judge_tier=tier,
        judge_final_score=score,
        real_result=real_result,
        submitter=submitter,
        note=note,
    )
    # V2.7: 提交反馈后, 异步触发规则自动优化 (每累计 5 条反馈触发一次, 避免每条都调 LLM)
    try:
        _count_res = db.get_feedback_stats(campaign_id=cid) or {}
        _total_feedback = _count_res.get("sample_size", 0) or 0
        if cid and _total_feedback > 0 and _total_feedback % 5 == 0:
            def _auto_optimize_feedback():
                try:
                    from .rule import optimize_rule_with_llm
                    # 拿最近 20 条反馈
                    _fb_rows = []
                    try:
                        import sqlite3
                        _c = sqlite3.connect(str(db._DB_PATH) if hasattr(db, "_DB_PATH") else
                                             "/root/openclaw-home/centers/intent/intent.db")
                        for _r in _c.execute(
                            "SELECT lead_id, judge_tier, real_result, note, submitter, created_at "
                            "FROM intent_judge_feedback WHERE campaign_id=? "
                            "ORDER BY id DESC LIMIT 20", (cid,)).fetchall():
                            _fb_rows.append({
                                "lead_id": _r[0], "judge_tier": _r[1],
                                "real_result": _r[2], "note": _r[3],
                                "submitter": _r[4], "created_at": _r[5],
                            })
                        _c.close()
                    except Exception:
                        pass
                    if _fb_rows:
                        optimize_rule_with_llm(cid, trigger="feedback", context={"feedback_list": _fb_rows})
                        print(f"[rule-auto] feedback 后自动优化完成: {cid} (基于 {_total_feedback} 条反馈)")
                except Exception as _e:
                    print(f"[rule-auto] feedback 后自动优化失败: {_e}")
            import threading as _th
            _th.Thread(target=_auto_optimize_feedback, daemon=True).start()
    except Exception as _e:
        print(f"[rule-auto] feedback 后触发优化失败: {_e}")
    return {"success": True, "lead_id": int(lead_id), "record_id": int(rid)}


def get_feedback_stats(campaign_id: str = "") -> dict:
    """获取 AI 辅助分析数据."""
    return db.get_feedback_stats(campaign_id=campaign_id)
