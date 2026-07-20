"""
词库中心 · Vocab Center
========================
业务词库集中管理，按业务领域分库。

词库是业务层面的概念，与平台解耦。
一个词库描述一个垂直业务（如中央空调获客），
包含该业务专用的搜索关键词、意向判定关键词、排除词等，
可在任何平台上使用。

结构：
  vocab/
    central_ac.json       ← 「中央空调获客」业务词库
    social_security.json  ← 「社保代缴」业务词库（待扩展）

每个词库包含：
  - 业务元信息（名称、描述、版本、行业）
  - search_keywords: 该业务的搜索关键词列表（全平台通用）
  - keywords: 意向判定关键词（high/medium/low/ban）
  - title_filters: 标题过滤器
  - platform_hints（可选）: 各平台的应用提示（不影响关键词逻辑）

使用：
    from centers.vocab import VocabCenter
    vc = VocabCenter()
    vc.list()                          → ['central_ac', ...]
    vc.load('central_ac')              → 加载词库对象
    vc.search_keywords('central_ac')   → ['中央空调 多少钱', ...]
    vc.keywords('central_ac')          → {'high': {...}, 'medium': {...}, ...}
    vc.ban_keywords('central_ac')      → ['装好了', ...]
    vc.title_filters('central_ac')     → ['中央空调', ...]

    # 平台提示（仅参考，不影响逻辑）
    vc.platform_hints('central_ac', 'douyin')
"""

import os, json
import re
from datetime import datetime

_VOCAB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)))


class VocabCenter:
    """词库中心 — 业务词库的加载与查询"""

    def __init__(self):
        self._cache = {}

    def list(self):
        """列出所有可用词库"""
        vocab_names = []
        if not os.path.isdir(_VOCAB_DIR):
            return vocab_names
        for fn in sorted(os.listdir(_VOCAB_DIR)):
            if fn.endswith(".json") and not fn.startswith("_"):
                name = fn.replace(".json", "")
                vocab_names.append(name)
        return vocab_names

    def load(self, name):
        """加载一个词库到缓存"""
        path = os.path.join(_VOCAB_DIR, f"{name}.json")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"词库不存在: {name}")
        with open(path, "r", encoding="utf-8") as f:
            vocab = json.load(f)
        self._cache[name] = vocab
        return vocab

    def get(self, name, key, default=None):
        """读取词库中某个字段的值"""
        if name not in self._cache:
            try:
                self.load(name)
            except FileNotFoundError:
                return default
        return self._cache[name].get(key, default)

    def search_keywords(self, name):
        """获取该业务的所有搜索关键词（平台无关）"""
        return self.get(name, "search_keywords", default=[])

    def keywords(self, name):
        """获取该业务的所有意向判定关键词"""
        return self.get(name, "keywords", default={})

    def ban_keywords(self, name):
        """获取排除词列表"""
        kws = self.keywords(name)
        return kws.get("ban", [])

    def title_filters(self, name):
        """获取标题过滤器"""
        return self.get(name, "title_filters", default=[])

    def platform_hints(self, name, platform=None):
        """获取平台应用参考提示（仅信息性，不影响逻辑）"""
        hints = self.get(name, "platform_hints", default={})
        if platform:
            return hints.get(platform, {})
        return hints

    def to_dict(self):
        """导出所有词库摘要（为看板 API 准备）"""
        result = {}
        for name in self.list():
            try:
                v = self.load(name)
                kws = v.get("keywords", {})
                result[name] = {
                    "name": v.get("name", name),
                    "description": v.get("description", ""),
                    "version": v.get("version", "1.0"),
                    "business": v.get("business", ""),
                    "search_keywords_count": len(v.get("search_keywords", [])),
                    "keywords_count": {
                        "high": len(kws.get("high", {})),
                        "medium": len(kws.get("medium", {})),
                        "low": len(kws.get("low", {})),
                        "ban": len(kws.get("ban", [])),
                    },
                    "has_platform_hints": "platform_hints" in v,
                }
            except Exception as e:
                result[name] = {"error": str(e)}
        return result

    def save(self, name: str, vocab: dict, *, overwrite: bool = False) -> dict:
        """保存词库 JSON。使用原子写入 + 备份机制防止数据丢失。"""
        name = (name or "").strip()
        if not name or not re.match(r"^[\w\-]+$", name):
            raise ValueError("词库 ID 仅允许字母、数字、下划线、连字符")
        path = os.path.join(_VOCAB_DIR, f"{name}.json")
        if os.path.isfile(path) and not overwrite:
            raise ValueError(f"词库已存在: {name}，请更换 ID 或勾选覆盖")
        data = dict(vocab or {})
        data["last_updated"] = datetime.now().strftime("%Y-%m-%d")
        # 原子写入：先写临时文件，再 rename，防止写入中途崩溃导致数据丢失
        tmp_path = path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            # 写入成功后，备份旧文件
            if os.path.isfile(path):
                bak_path = path + ".bak"
                try:
                    import shutil
                    shutil.copy2(path, bak_path)
                except OSError:
                    pass
            os.replace(tmp_path, path)
        except Exception:
            # 清理临时文件
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        self._cache[name] = data
        return {"success": True, "vocab_id": name, "path": path}

    def keyword_stats(self, name, realtime_path):
        """统计词库中每个搜索关键词贡献的意向用户数
        Args:
            name: 词库名称
            realtime_path: 实时数据 JSON 文件路径
        Returns:
            dict: { search_keyword: { high, medium, low, total }, ... }
        """
        search_kws = self.search_keywords(name)
        if not search_kws:
            return {}
        if not os.path.isfile(realtime_path):
            return {}
        try:
            with open(realtime_path, "r", encoding="utf-8") as f:
                realtime = json.load(f)
        except:
            return {}
        # 初始化统计
        stats = {}
        for kw in search_kws:
            stats[kw] = {"high": 0, "medium": 0, "low": 0, "total": 0}
        stats["(未匹配)"] = {"high": 0, "medium": 0, "low": 0, "total": 0}
        # 逐条统计
        for level in ["high", "medium", "low"]:
            for u in realtime.get(level, []):
                kw = u.get("search_keyword", "") or ""
                if kw not in stats:
                    # 有值但不在搜索词列表里，可能是之前的词
                    stats[kw] = {"high": 0, "medium": 0, "low": 0, "total": 0}
                stats[kw][level] = stats[kw].get(level, 0) + 1
                stats[kw]["total"] = stats[kw].get("total", 0) + 1
        # 按高意向排序
        sorted_stats = dict(sorted(stats.items(), key=lambda x: -x[1]["high"]))
        return sorted_stats


# 单例
VC = VocabCenter()
