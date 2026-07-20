"""V2.3 阶段 2: 多标签分类 (0 token, 纯正则).

12 个标签 + 淘汰规则. 详见 docs/intent-judge-dev-spec.md §2.4.
"""
import re

# 每个标签一个正则 (大小写不敏感)
_TAG_PATTERNS = {
    "疑问":    re.compile(r"(吗|\?|怎么|什么|哪|为什么|怎么办|咋)", re.IGNORECASE),
    "需求":    re.compile(r"(需要|想要|求|有.*吗|能不能|有没有)", re.IGNORECASE),
    "求推荐":  re.compile(r"(推荐|求推荐|哪家好|哪里有|哪个.*好)", re.IGNORECASE),
    "求对比":  re.compile(r"(对比|比一比|A还是B|vs\.?|区别|差别)", re.IGNORECASE),
    "代问":    re.compile(r"(帮.*问|帮.*看|帮.*了解|同事|朋友问)", re.IGNORECASE),
    "负向":    re.compile(r"(太贵|算了|不需要|骗子|投诉|没用|坑)", re.IGNORECASE),
    "分享":    re.compile(r"(分享|安利|种草|好用|推荐给)", re.IGNORECASE),
    "价格":    re.compile(r"(多少钱|怎么收费|价格|费用|报价|怎么算钱)", re.IGNORECASE),
    "企业":    re.compile(r"(公司|单位|员工|团队|老板|HR|hr|主管|经理)", re.IGNORECASE),
    "招聘":    re.compile(r"(招人|招\s*HR|招聘|招.*岗位|招.*职|招\s*售|招销售)", re.IGNORECASE),
    "创业":    re.compile(r"(创业|开公司|注册公司|新公司|成立)", re.IGNORECASE),
    "离职":    re.compile(r"(离职|换工作|裸辞|失业|被裁)", re.IGNORECASE),
}


def extract_tags(content: str) -> list:
    """对一段清洗后的 content 抽取 0-12 个标签."""
    if not content:
        return []
    # 归一化: 数字/英文间空白保留, 中文字符间多余空白折叠成 1 个
    # 例: "招 销 售" -> "招 销 售" (避免招聘正则匹配不到)
    import re as _re
    _normalized = content
    while _re.search(r'([一-鿿])\s+([一-鿿])', _normalized):
        _normalized = _re.sub(r'([一-鿿])\s+([一-鿿])', r'\1\2', _normalized)
    out = []
    for tag, pat in _TAG_PATTERNS.items():
        if pat.search(_normalized):
            out.append(tag)
    return out


def is_pure_share_or_spam(tags: list) -> bool:
    """淘汰规则: 无 需求 AND 无 疑问 AND 无 企业 → 踢.

    销售类需求里"分享"和"负向"都不可单独算正向意图.
    """
    if not tags:
        return True
    if "需求" in tags or "疑问" in tags or "企业" in tags:
        return False
    return True
