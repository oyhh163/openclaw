"""V2.3 阶段 0: 数据清洗 (0 token, 纯正则).

10 条规则 (详见 docs/intent-judge-dev-spec.md §2.2):
  1. content+user_id+note_id 去重
  2. 空内容过滤
  3. 纯链接过滤
  4. 纯表情过滤
  5. 少于 5 字过滤
  6. 广告模板过滤
  7. URL 清洗
  8. @用户清洗
  9. #话题清洗
 10. 多余空白清洗
"""
import re

URL_RE = re.compile(r"^[a-zA-Z0-9]+://")
URL_INLINE_RE = re.compile(r"http\S+")
MENTION_RE = re.compile(r"@\S+")
HASH_RE = re.compile(r"#\S+")
WS_RE = re.compile(r"\s+")
AD_RE = re.compile(
    r"(联系我\s*VX|加微信|加我\s*V|VX[:：]?\s*\d|wechat[:：]?\s*\d|电话\s*\d{11,})",
    re.IGNORECASE,
)

# 简易 emoji 范围 (含大部分常用 emoji 区段)
_EMOJI_RANGES = (
    (0x1F300, 0x1F5FF),   # symbols & pictographs
    (0x1F600, 0x1F64F),   # emoticons
    (0x1F680, 0x1F6FF),   # transport
    (0x1F700, 0x1F77F),
    (0x1F900, 0x1F9FF),
    (0x2600, 0x26FF),     # misc symbols
    (0x2700, 0x27BF),     # dingbats
)


def _is_emoji(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _EMOJI_RANGES)


def _strip_emoji(s: str) -> str:
    return "".join(ch for ch in s if not _is_emoji(ch))


def _is_ad(text: str) -> bool:
    return bool(AD_RE.search(text))


def _norm_text(s: str) -> str:
    s = URL_INLINE_RE.sub("", s)
    s = MENTION_RE.sub("", s)
    s = HASH_RE.sub("", s)
    s = WS_RE.sub(" ", s).strip()
    return s


def clean_lead(lead: dict) -> dict:
    """对单条 lead 清洗, 返回 {clean_content, is_dirty, dirty_reason}."""
    content = (lead.get("content") or "").strip()
    if not content:
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "empty"}
    if URL_RE.match(content):
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "url_only"}
    no_emoji = _strip_emoji(content).strip()
    if len(no_emoji) < 3:
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "emoji_only"}
    if len(content) < 5:
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "too_short"}
    if _is_ad(content):
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "ad_template"}
    cleaned = _norm_text(content)
    if len(cleaned) < 5:
        return {"clean_content": "", "is_dirty": True, "dirty_reason": "too_short_after_clean"}
    return {"clean_content": cleaned, "is_dirty": False, "dirty_reason": ""}


def clean_batch(leads: list) -> tuple:
    """批量清洗. 返回 (通过的 leads, 被踢的 leads).

    通过的 lead 会带 clean_content 字段.
    """
    seen: set = set()
    passed: list = []
    kicked: list = []
    for lead in leads:
        key = (lead.get("content") or "", lead.get("user_id") or "", lead.get("note_id") or "")
        if key in seen:
            kicked.append({**lead, "dirty_reason": "duplicate"})
            continue
        seen.add(key)
        result = clean_lead(lead)
        if result["is_dirty"]:
            kicked.append({**lead, "dirty_reason": result["dirty_reason"]})
        else:
            passed.append({**lead, "clean_content": result["clean_content"]})
    return passed, kicked
