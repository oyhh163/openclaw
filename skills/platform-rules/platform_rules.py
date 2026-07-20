#!/usr/bin/env python3
"""
Platform Rules Manager
跨平台操作安全规则管理器。
加载平台配置文件，校验操作合规性，执行前置检查。
所有平台自动化操作都必须通过此模块。
"""
import json
import os
import time
import re
from datetime import datetime, timedelta
from typing import Optional

RULES_DIR = os.path.dirname(os.path.abspath(__file__))


class PlatformConfig:
    """单一平台的配置对象，提供运行时检查和限速功能。"""

    def __init__(self, platform: str, data: dict):
        self.platform = platform
        self._data = data
        self._state_file = os.path.join(
            RULES_DIR, "states", f"{platform}_state.json"
        )
        self._violations_file = data.get("violation", {}).get(
            "storage_file",
            os.path.join(RULES_DIR, "violations", f"{platform}.json"),
        )
        self._state = self._load_state()
        self._violations = self._load_violations()

    def _load_state(self) -> dict:
        os.makedirs(os.path.dirname(self._state_file), exist_ok=True)
        if os.path.exists(self._state_file):
            try:
                with open(self._state_file, "r") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return {
            "daily_counts": {},
            "hourly_counts": {},
            "last_operations": [],
            "cooldown_until": 0,
            "consecutive_failures": 0,
        }

    def _load_violations(self) -> dict:
        path = self._violations_file
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            try:
                with open(path, "r") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return {"violations": [], "cooldown_until": 0}

    def _save_state(self):
        with open(self._state_file, "w") as f:
            json.dump(self._state, f, indent=2)

    def _save_violations(self):
        with open(self._violations_file, "w") as f:
            json.dump(self._violations, f, indent=2)

    # ---- 基础 Getters ----

    def get_interval(self, section: str, key: str = "interval_min_seconds", default: int = 5) -> int:
        return self._data.get(section, {}).get(key, default)

    def get_jitter(self, section: str, key: str = "interval_jitter_seconds", default: int = 3) -> int:
        return self._data.get(section, {}).get(key, default)

    def get_max_per_hour(self, section: str, account_level: str = "normal_account") -> int:
        max_ph = self._data.get(section, {}).get("max_per_hour", {})
        if isinstance(max_ph, dict):
            return max_ph.get(account_level, max_ph.get("normal_account", 999))
        return int(max_ph)

    def get_max_per_day(self, section: str, account_level: str = "normal_account") -> int:
        max_pd = self._data.get(section, {}).get("max_per_day", {})
        if isinstance(max_pd, dict):
            return max_pd.get(account_level, max_pd.get("normal_account", 999))
        return int(max_pd)

    def get_ban_words(self, section: str, key: str = "content_ban_words") -> list:
        return self._data.get(section, {}).get(key, [])

    def get_terms_alias(self, section: str = "publish", key: str = "content_terms_alias") -> dict:
        return self._data.get(section, {}).get(key, {})

    def get_allowed_hours(self) -> dict:
        return self._data.get("publish", {}).get("allowed_hours", {"start": 0, "end": 23})

    # ---- 前置检查 ----

    def check_cooldown(self) -> Optional[str]:
        """检查是否在冷却期。"""
        until = max(self._state.get("cooldown_until", 0),
                    self._violations.get("cooldown_until", 0))
        if until > time.time():
            remaining = int(until - time.time())
            return f"🔴 账号在冷却期，还需等待 {remaining // 60} 分钟"
        return None

    def check_daily_limit(self, section: str, account_level: str = "normal_account") -> Optional[str]:
        """检查每日限制。"""
        today = datetime.now().strftime("%Y-%m-%d")
        count = self._state.get("daily_counts", {}).get(section, {}).get(today, 0)
        max_daily = self.get_max_per_day(section, account_level)
        if count >= max_daily:
            return f"🔴 {section} 今日已达上限 ({count}/{max_daily})"
        return None

    def check_hourly_limit(self, section: str, account_level: str = "normal_account") -> Optional[str]:
        """检查每小时限制。"""
        now = datetime.now()
        hour_key = now.strftime("%Y-%m-%d-%H")
        count = self._state.get("hourly_counts", {}).get(section, {}).get(hour_key, 0)
        max_hourly = self.get_max_per_hour(section, account_level)
        if count >= max_hourly:
            return f"🔴 {section} 本时已达上限 ({count}/{max_hourly})"
        return None

    def check_content_ban_words(self, content: str, section: str = "comment") -> Optional[str]:
        """检查内容是否包含违禁词。"""
        content_lower = content.lower()
        for word in self.get_ban_words(section):
            if word.lower() in content_lower:
                return f"🔴 内容包含违禁词: {word}"
        return None

    def check_last_operation_interval(self, section: str) -> Optional[str]:
        """检查距离上次操作是否满足间隔。"""
        last_ops = self._state.get("last_operations", [])
        if not last_ops:
            return None
        last_time = last_ops[-1].get("time", 0) if isinstance(last_ops[-1], dict) else 0
        elapsed = time.time() - last_time
        needed = self.get_interval(section)
        if elapsed < needed:
            wait = int(needed - elapsed)
            return f"🔴 操作太快，还需等待 {wait} 秒"
        return None

    def check_dedup(self, feed_id: str) -> Optional[str]:
        """检查是否已经操作过（去重）。"""
        commented = self._state.get("commented_ids", {})
        if feed_id in commented:
            return f"⏭️ 已操作过此内容 (feed_id: {feed_id})"
        return None

    def preflight(self, section: str, content: Optional[str] = None,
                  feed_id: Optional[str] = None,
                  account_level: str = "normal_account") -> list:
        """
        执行操作前所有检查。返回失败列表，空列表表示全部通过。
        """
        errors = []

        check_cooldown = self.check_cooldown()
        if check_cooldown:
            errors.append(check_cooldown)

        check_daily = self.check_daily_limit(section, account_level)
        if check_daily:
            errors.append(check_daily)

        check_hourly = self.check_hourly_limit(section, account_level)
        if check_hourly:
            errors.append(check_hourly)

        check_interval = self.check_last_operation_interval(section)
        if check_interval:
            errors.append(check_interval)

        if content:
            check_ban = self.check_content_ban_words(content, section)
            if check_ban:
                errors.append(check_ban)

        if feed_id:
            check_dedup = self.check_dedup(feed_id)
            if check_dedup:
                errors.append(check_dedup)

        return errors

    # ---- 操作记录 ----

    def record_operation(self, section: str, operation_type: str, details: Optional[dict] = None):
        """记录一次操作，更新计数。"""
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        hour_key = now.strftime("%Y-%m-%d-%H")

        # 更新日计数
        if section not in self._state["daily_counts"]:
            self._state["daily_counts"][section] = {}
        self._state["daily_counts"][section][today] = \
            self._state["daily_counts"][section].get(today, 0) + 1

        # 更新时计数
        if section not in self._state["hourly_counts"]:
            self._state["hourly_counts"][section] = {}
        self._state["hourly_counts"][section][hour_key] = \
            self._state["hourly_counts"][section].get(hour_key, 0) + 1

        # 记录操作
        self._state["last_operations"].append({
            "time": time.time(),
            "section": section,
            "type": operation_type,
            "details": details or {},
        })
        # 只保留最近100条
        self._state["last_operations"] = self._state["last_operations"][-100:]

        # 保存去重记录
        if feed_id := (details or {}).get("feed_id"):
            if "commented_ids" not in self._state:
                self._state["commented_ids"] = {}
            self._state["commented_ids"][feed_id] = {
                "date": today,
                "operation": operation_type,
            }

        self._save_state()

    # ---- 违规处理 ----

    def record_violation(self, violation_type: str, details: Optional[dict] = None):
        """记录一次违规事件，自动触发冷却。"""
        now = time.time()

        self._violations["violations"].append({
            "time": now,
            "type": violation_type,
            "details": details or {},
        })

        violation_config = self._data.get("violation", {}).get("violation_types", {})
        vconf = violation_config.get(violation_type, {})
        cooldown_minutes = vconf.get("auto_cooldown_minutes", 60)

        # 累积升级
        recent = [v for v in self._violations["violations"]
                  if v["time"] > now - 3600]
        threshold = self._data.get("violation", {}).get("accumulation", {}).get(
            "escalation_threshold_per_hour", 3
        )
        if len(recent) >= threshold:
            cooldown_minutes = self._data.get("violation", {}).get("accumulation", {}).get(
                "escalation_cooldown_minutes", 360
            )

        self._violations["cooldown_until"] = now + cooldown_minutes * 60
        self._save_violations()

        return cooldown_minutes

    # ---- 间隔计算（带抖动） ----

    def get_safe_interval(self, section: str, is_after_error: bool = False) -> float:
        """返回带随机抖动的安全等待时间（秒）。"""
        import random
        if is_after_error:
            base = self._data.get(section, {}).get(
                "interval_min_after_error_seconds",
                self.get_interval(section) * 2
            )
            jitter = self._data.get(section, {}).get(
                "interval_jitter_after_error_seconds",
                self.get_jitter(section) * 2
            )
        else:
            base = self.get_interval(section)
            jitter = self.get_jitter(section)
        return base + random.random() * jitter

    # ---- 检查今日整体状态 ----

    def get_today_summary(self) -> dict:
        """返回今日各操作计数汇总。"""
        today = datetime.now().strftime("%Y-%m-%d")
        result = {}
        for section, counts in self._state.get("daily_counts", {}).items():
            result[section] = counts.get(today, 0)
        return result


class PlatformRulesManager:
    """平台规则管理器，加载和管理所有平台的配置。"""

    def __init__(self, rules_dir: str = RULES_DIR):
        self.rules_dir = rules_dir
        self._configs = {}

    def _find_config_file(self, platform: str) -> Optional[str]:
        """查找平台配置文件。"""
        for ext in [".json5", ".json", ".yaml", ".yml"]:
            path = os.path.join(self.rules_dir, f"{platform}{ext}")
            if os.path.exists(path):
                return path
        return None

    def _load_json5(self, path: str) -> dict:
        """加载 JSON5 格式的配置文件（去掉注释后加载 JSON）。"""
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        # 去掉单行注释 #
        text = re.sub(r'(?m)^\s*#.*$', '', text)
        # 去掉行尾注释（需要谨慎）
        text = re.sub(r'(?m)\s+#.*$', '', text)
        return json.loads(text)

    def get_config(self, platform: str) -> PlatformConfig:
        """获取平台配置。已缓存的直接返回。"""
        if platform in self._configs:
            return self._configs[platform]

        config_file = self._find_config_file(platform)
        if not config_file:
            raise FileNotFoundError(
                f"未找到平台 '{platform}' 的配置文件。"
                f"期望路径: {self.rules_dir}/{platform}.json5"
            )

        data = self._load_json5(config_file)
        config = PlatformConfig(platform, data)
        self._configs[platform] = config
        return config

    def list_available_platforms(self) -> list:
        """列出所有可用平台。"""
        platforms = []
        for f in os.listdir(self.rules_dir):
            for ext in [".json5", ".json"]:
                if f.endswith(ext) and f.removesuffix(ext) != "index":
                    platforms.append(f.removesuffix(ext).removesuffix(".json"))
        return sorted(set(platforms))


# ---- 快捷函数 ----

def get_xhs_config() -> PlatformConfig:
    """快捷获取小红书配置。"""
    return PlatformRulesManager().get_config("xiaohongshu")


def preflight_comment(feed_id: str, content: str) -> list:
    """快捷检查小红书评论操作是否合规。"""
    config = get_xhs_config()
    errors = config.preflight("comment", content=content, feed_id=feed_id)
    return errors


# ---- 测试 ----
if __name__ == "__main__":
    manager = PlatformRulesManager()
    print("可用平台:", manager.list_available_platforms())

    config = manager.get_config("xiaohongshu")
    print(f"加载配置: {config.platform}")
    print(f"评论间隔: {config.get_interval('comment')}s")
    print(f"评论日限: {config.get_max_per_day('comment')}")
    print(f"违禁词: {config.get_ban_words('comment')}")

    errors = config.preflight("comment", content="这个方案不错", feed_id="test123")
    if errors:
        print("前置检查失败:", errors)
    else:
        print("✅ 前置检查通过")
        config.record_operation("comment", "post_comment",
                                {"feed_id": "test123", "content": "这个方案不错"})
        print("操作已记录")
        print("今日汇总:", config.get_today_summary())
