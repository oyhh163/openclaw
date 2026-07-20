"""意向采集数据明细页 URL 构建。"""

from __future__ import annotations

from urllib.parse import urlencode


def intent_data_detail_url(campaign_id: str, source_id: str = "main") -> str:
    q = urlencode({"campaign_id": campaign_id, "source": source_id or "main"})
    return f"/intent-data-detail.html?{q}"
