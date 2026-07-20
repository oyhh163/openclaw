"""V2.3 手动精判 worker (judge_worker.py).

不启 APScheduler 后台循环 (避免部署风险).
提供手动触发函数: run_judge_cycle(campaign_id, batch_size, force_rejudge)
"""
from __future__ import annotations
import json
import time
from typing import Any

from centers.intent import db
from centers.intent.judger import get_judger


def run_judge_cycle(campaign_id: str = "", batch_size: int = 200,
                    force_rejudge: bool = False,
                    target_lead_ids: list[int] | None = None) -> dict:
    """手动跑一次精判.

    流程:
      1. db.get_unjudged_leads 拿 batch_size 条
      2. 对每条跑 judge_full_pipeline
      3. db.mark_leads_judged 批量写回
      4. 统计 tier 分布返回

    Returns: {processed, judged, tier_dist, elapsed_ms, cost_estimate, errors}

    target_lead_ids: 指定 lead id 列表时, 强制重跑这些 (覆盖已有精判结果)
    """
    t0 = time.time()
    if target_lead_ids:
        # 指定 ID 列表: 不走 get_unjudged_leads, 直接拿, 强制重跑 (覆盖 judge_status / judge_summary 等)
        leads = db.get_leads_by_ids(target_lead_ids, campaign_id=campaign_id)
    else:
        leads = db.get_unjudged_leads(campaign_id=campaign_id, limit=batch_size)
    if not leads:
        return {
            "processed": 0, "judged": 0, "tier_dist": {},
            "elapsed_ms": int((time.time() - t0) * 1000),
            "cost_estimate": 0.0, "errors": [],
        }
    judger = get_judger()
    results = []
    errors = []
    for lead in leads:
        try:
            r = judger.judge_lead(lead)
            results.append(r)
        except Exception as e:
            errors.append({"lead_id": lead.get("id"), "error": str(e)})
    # 写回 DB
    db_dicts = []
    for r in results:
        if r.status and r.status != "failed":
            d = r.to_db_dict()
            d["id"] = r.lead_id
            db_dicts.append(d)
    n_written = 0
    if db_dicts:
        n_written = db.mark_leads_judged([d["id"] for d in db_dicts], db_dicts)
    # tier 分布
    tier_dist: dict = {}
    judged = 0
    for r in results:
        if r.status and r.status != "failed" and r.tier:
            tier_dist[r.tier] = tier_dist.get(r.tier, 0) + 1
            judged += 1
    return {
        "processed": len(leads),
        "judged": judged,
        "written": n_written,
        "tier_dist": tier_dist,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "cost_estimate": round(judged * 0.05, 3),  # 粗估
        "errors": errors[:10],  # 只返前 10 个
    }
