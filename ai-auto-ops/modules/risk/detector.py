"""
小墨 · 风控检测引擎
Risk Detection Engine — monitors for bans, limits, captchas,
and adapts behavior to stay under the radar.
"""

import json
import random
import time
import hashlib
from datetime import datetime, timedelta
from typing import Optional

import requests
from loguru import logger

from core.ai_engine import ai, PromptTemplates
from core.database import db, RiskEvent, Account, InteractionLog
from core.config import cfg


# ---------- Risk Event Types ----------

RISK_EVENT_TYPES = {
    "login_failed": "登录失败",
    "login_blocked": "登录拦截",
    "captcha_triggered": "触发验证码",
    "action_limited": "操作受限",
    "note_deleted": "笔记被删",
    "note_flagged": "笔记违规",
    "comment_blocked": "评论被屏蔽",
    "follow_limit": "关注被限制",
    "like_limit": "点赞受限",
    "temporary_ban": "临时封禁",
    "permanent_ban": "永久封禁",
    "device_flagged": "设备异常",
    "ip_flagged": "IP异常",
    "behavior_anomaly": "行为异常",
}


class ProxyManager:
    """
    代理管理器 · Proxy Manager
    Manages proxy pool, rotation, and quality testing.
    """

    def __init__(self):
        self._proxies: list[dict] = []
        self._current_index = -1
        self._test_url = cfg.get("proxy.test_url", "https://httpbin.org/ip")
        self._timeout = cfg.get("proxy.timeout", 10)
        self._enabled = cfg.get("proxy.enabled", False)
        self._last_rotation = time.time()
        self._rotation_interval = 300  # 5 minutes min between rotations

    def load_from_pool(self, pool_url: str = None) -> int:
        """Fetch proxies from a proxy pool service."""
        url = pool_url or cfg.get("proxy.pool_url", "http://localhost:5010")
        try:
            resp = requests.get(f"{url}/get_all", timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                self._proxies = [
                    {"ip": p.get("ip", ""), "port": p.get("port", 0),
                     "type": p.get("type", "http"), "score": p.get("score", 100)}
                    for p in data.get("proxies", data) if isinstance(p, dict)
                ]
                logger.info(f"🌐 Loaded {len(self._proxies)} proxies from pool")
                return len(self._proxies)
        except Exception as e:
            logger.error(f"Failed to load proxy pool: {e}")
        return 0

    def add_proxy(self, ip: str, port: int, proxy_type: str = "http", score: int = 100):
        """Manually add a proxy."""
        self._proxies.append({
            "ip": ip, "port": port, "type": proxy_type, "score": score
        })

    def get_proxy(self, force_new: bool = False) -> Optional[str]:
        """Get a proxy URL. Rotates if needed."""
        if not self._proxies or not self._enabled:
            return None

        # Rotation check
        if force_new or (time.time() - self._last_rotation > self._rotation_interval):
            self._current_index = (self._current_index + 1) % len(self._proxies)
            self._last_rotation = time.time()

        proxy = self._proxies[self._current_index]
        return f"{proxy['type']}://{proxy['ip']}:{proxy['port']}"

    def test_proxy(self, proxy_url: str) -> bool:
        """Test if a proxy is working."""
        try:
            resp = requests.get(
                self._test_url,
                proxies={"http": proxy_url, "https": proxy_url},
                timeout=self._timeout,
            )
            if resp.status_code == 200:
                logger.debug(f"✅ Proxy OK: {proxy_url}")
                return True
        except Exception:
            pass
        logger.warning(f"❌ Proxy failed: {proxy_url}")
        return False

    def mark_bad(self, proxy_url: str):
        """Mark a proxy as bad and remove it."""
        self._proxies = [p for p in self._proxies
                        if f"{p['type']}://{p['ip']}:{p['port']}" != proxy_url]
        logger.info(f"🚫 Removed bad proxy: {proxy_url}")

    @property
    def count(self) -> int:
        return len(self._proxies)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        logger.info(f"{'✅' if enabled else '❌'} Proxy {'enabled' if enabled else 'disabled'}")


class BehaviorSimulator:
    """
    行为模拟器 · Behavior Simulator
    Ensures all automated actions look human-like by adding:
    - Random delays with realistic distributions
    - Mouse-like movement patterns (for browser automation)
    - Session-based activity bursts
    - Variable pacing throughout the day
    """

    # Human activity patterns by hour (24h format)
    # 0.0 = no activity, 1.0 = peak activity
    ACTIVITY_PROFILE = {
        0: 0.02, 1: 0.01, 2: 0.01, 3: 0.01, 4: 0.01,
        5: 0.02, 6: 0.05, 7: 0.15, 8: 0.40, 9: 0.60,
        10: 0.75, 11: 0.70, 12: 0.50, 13: 0.55, 14: 0.65,
        15: 0.70, 16: 0.65, 17: 0.50, 18: 0.45, 19: 0.55,
        20: 0.70, 21: 0.80, 22: 0.65, 23: 0.30,
    }

    def __init__(self, risk_level: str = "low"):
        self.risk_level = risk_level  # low, medium, high
        self._typing_speed = {"min": 0.05, "max": 0.3}  # seconds per character

    def get_delay(self, action_type: str) -> float:
        """
        Get a natural-looking delay before an action.
        Uses truncated normal distribution.
        """
        base_delays = {
            "view": (1.0, 4.0),
            "scroll": (0.5, 2.0),
            "like": (0.5, 2.0),
            "comment": (2.0, 8.0),
            "follow": (1.0, 5.0),
            "publish": (3.0, 15.0),
            "upload": (1.0, 5.0),
            "search": (0.5, 3.0),
        }
        min_d, max_d = base_delays.get(action_type, (0.5, 3.0))

        # Adjust based on risk level
        if self.risk_level == "high":
            min_d *= 2
            max_d *= 2
        elif self.risk_level == "medium":
            min_d *= 1.3
            max_d *= 1.3

        return random.uniform(min_d, max_d)

    def get_typing_delay(self, text: str) -> float:
        """
        Simulate human typing — returns total time to "type" a text.
        """
        char_count = len(text)
        per_char = random.uniform(self._typing_speed["min"], self._typing_speed["max"])
        return char_count * per_char

    def is_good_time_to_act(self) -> bool:
        """
        Check if current time matches natural activity patterns.
        Returns False in low-activity hours to avoid bot detection.
        """
        hour = datetime.now().hour
        activity_level = self.ACTIVITY_PROFILE.get(hour, 0.1)

        # Add randomness — sometimes act in off-hours but rarely
        threshold = activity_level * (1.5 if self.risk_level == "high" else 1.0)

        return random.random() < max(0.05, threshold)

    def should_take_break(self, actions_performed: int) -> bool:
        """
        Decide if a break is needed after N actions.
        Mimics natural fatigue / phone-checking behavior.
        """
        if actions_performed > 50:
            return True
        if actions_performed > 20:
            return random.random() < 0.2
        if actions_performed > 10:
            return random.random() < 0.05
        return False

    def get_break_duration(self) -> float:
        """Get a realistic break duration in seconds."""
        return random.choice([
            random.uniform(300, 900),   # 5-15 min
            random.uniform(900, 3600),  # 15-60 min
            random.uniform(3600, 14400),  # 1-4 hours (less frequent)
        ])


class RiskDetector:
    """
    风控检测器 · Risk Detector
    
    Monitors for risk signals and adapts behavior:
    - Detects captcha, rate limits, bans
    - Analyzes response patterns for subtle risk signals
    - Manages action cool-down periods
    - Suggests safe action limits per account
    """

    def __init__(self):
        self.proxy_manager = ProxyManager()
        self.behavior = BehaviorSimulator()
        self._cooled_accounts: dict[int, float] = {}  # account_id -> cool_until
        self._risk_level_overrides: dict[int, str] = {}
        logger.info("🛡️ Risk Detector initialized")

    # ========== Risk Analysis ==========

    def analyze_response(self, response: dict, action: str, account_id: int) -> dict:
        """
        Analyze an API response for risk signals.
        Returns risk assessment.
        """
        risk_signals = []

        # Check response for risk indicators
        msg = response.get("msg", response.get("message", "")).lower()
        status = response.get("success", False)

        # Known XHS risk response patterns
        if not status:
            if any(w in msg for w in ["验证码", "captcha", "验证"]):
                risk_signals.append({
                    "event_type": "captcha_triggered",
                    "severity": "medium",
                    "detail": f"触发验证码: {msg}",
                })
            elif any(w in msg for w in ["频繁", "太快", "操作太", "限制"]):
                risk_signals.append({
                    "event_type": "action_limited",
                    "severity": "high",
                    "detail": f"操作受限: {msg}",
                })
            elif any(w in msg for w in ["登录", "token", "过期"]):
                risk_signals.append({
                    "event_type": "login_failed",
                    "severity": "high",
                    "detail": f"登录失效: {msg}",
                })
            elif any(w in msg for w in ["封禁", "违规", "禁止"]):
                risk_signals.append({
                    "event_type": "permanent_ban",
                    "severity": "critical",
                    "detail": f"封禁: {msg}",
                })

        # Rate limit detection
        if response.get("status_code") == 429 or any(
            w in msg for w in ["too many", "rate limit", "429"]
        ):
            risk_signals.append({
                "event_type": "action_limited",
                "severity": "medium",
                "detail": "触发了频率限制",
            })

        # Log and take action on risk signals
        for signal in risk_signals:
            self._log_risk_event(account_id, signal)
            self._adjust_behavior(account_id, signal)

        risk_count = len(risk_signals)
        assessment = {
            "safe": risk_count == 0,
            "risk_signals": risk_count,
            "signals": [s["event_type"] for s in risk_signals],
            "max_severity": max((s["severity"] for s in risk_signals), default="none"),
            "should_pause": risk_count > 0,
        }

        if risk_count > 0:
            logger.warning(f"⚠️ Risk detected for account {account_id}: {assessment}")

        return assessment

    def daily_risk_assessment(self, account_id: int) -> dict:
        """Full daily risk review for an account."""
        session = db.session
        risks = []
        assessment = {"safe": True}

        try:
            # Recent events
            cutoff = datetime.utcnow() - timedelta(days=1)
            events = (
                session.query(RiskEvent)
                .filter(
                    RiskEvent.account_id == account_id,
                    RiskEvent.created_at >= cutoff,
                )
                .all()
            )

            # Categorize
            event_types = [e.event_type for e in events]
            severities = [e.severity for e in events]

            assessment = {
                "account_id": account_id,
                "events_24h": len(events),
                "event_types": event_types,
                "max_severity": max(severities) if severities else "none",
                "needs_cooldown": any(s in ("high", "critical") for s in severities),
                "remaining_actions_estimate": self._estimate_safe_actions(events),
            }

        except Exception as e:
            logger.error(f"Daily risk assessment error: {e}")
        finally:
            session.close()

        return assessment

    def _estimate_safe_actions(self, recent_events: list) -> dict:
        """Estimate safe daily action limits based on recent risk events."""
        base_limits = {"likes": 200, "comments": 50, "follows": 30}

        penalties = {"low": 0.1, "medium": 0.3, "high": 0.5, "critical": 0.8}
        penalty = max(
            (penalties.get(e.severity, 0) for e in recent_events),
            default=0,
        )

        for event in recent_events:
            if event.event_type == "action_limited":
                penalty = max(penalty, 0.5)
            elif event.event_type == "captcha_triggered":
                penalty = max(penalty, 0.3)

        return {
            action: int(limit * (1 - penalty))
            for action, limit in base_limits.items()
        }

    # ========== Cooldown Management ==========

    def is_cooled_down(self, account_id: int) -> bool:
        """Check if account is past its cooldown period."""
        cool_until = self._cooled_accounts.get(account_id, 0)
        if time.time() >= cool_until:
            return True
        logger.info(f"⏳ Account #{account_id} in cooldown until "
                   f"{datetime.fromtimestamp(cool_until).strftime('%H:%M:%S')}")
        return False

    def apply_cooldown(self, account_id: int, duration_minutes: int = None):
        """Apply a cooldown period to an account."""
        if duration_minutes is None:
            # Escalating cooldown based on risk level
            level = self._risk_level_overrides.get(account_id, "low")
            durations = {"low": 30, "medium": 120, "high": 480, "critical": 1440}
            duration_minutes = durations.get(level, 60)

        cooldown_until = time.time() + (duration_minutes * 60)
        self._cooled_accounts[account_id] = cooldown_until
        logger.info(f"🧊 Account #{account_id} cooled for {duration_minutes}min "
                   f"(until {datetime.fromtimestamp(cooldown_until).strftime('%H:%M:%S')})")

    def _adjust_behavior(self, account_id: int, signal: dict):
        """Dynamically adjust risk level based on signals."""
        severity = signal.get("severity", "low")
        level_map = {"low": "low", "medium": "medium", "high": "high", "critical": "critical"}
        new_level = level_map.get(severity, "high")

        old_level = self._risk_level_overrides.get(account_id, "low")
        if new_level != old_level:
            self._risk_level_overrides[account_id] = new_level
            self.behavior.risk_level = new_level
            logger.info(f"📊 Account #{account_id} risk level: {old_level} → {new_level}")

            # Auto-cooldown for serious signals
            if severity in ("high", "critical"):
                self.apply_cooldown(account_id)

    # ========== Risk Logging ==========

    def _log_risk_event(self, account_id: int, signal: dict):
        """Log a risk event to the database."""
        try:
            event = RiskEvent(
                account_id=account_id,
                platform="xiaohongshu",
                event_type=signal.get("event_type", "unknown"),
                severity=signal.get("severity", "low"),
                detail=signal.get("detail", ""),
                ip_address="",
                user_agent="",
            )
            session = db.session
            session.add(event)

            # Update account status for critical events
            if signal.get("severity") == "critical":
                acct = session.query(Account).filter(Account.id == account_id).first()
                if acct:
                    acct.status = "limited"
                    logger.warning(f"🚨 Account #{account_id} auto-limited due to critical risk event")

            session.commit()
            session.close()
        except Exception as e:
            logger.error(f"Failed to log risk event: {e}")

    # ========== Safety Checks ==========

    def get_safe_action_budget(self, account_id: int) -> dict:
        """Get the recommended daily action limits for an account."""
        return self._estimate_safe_actions([])

    def pre_action_check(self, account_id: int, action: str) -> tuple[bool, str]:
        """
        Pre-action safety check — returns (allowed, reason).
        Should be called before every automated action.
        """
        # Cooldown check
        if not self.is_cooled_down(account_id):
            return False, "Account in cooldown"

        # Time check
        if not self.behavior.is_good_time_to_act():
            return False, "Not a good time for activity"

        # Risk level specific
        level = self._risk_level_overrides.get(account_id, "low")
        if level == "critical":
            return False, "Account at critical risk level"
        if level == "high" and action in ("follow", "publish_note"):
            return False, f"Action '{action}' not allowed at high risk level"

        return True, "OK"

    def generate_risk_report(self, account_id: int) -> str:
        """AI-generated risk analysis report."""
        session = db.session
        try:
            cutoff = datetime.utcnow() - timedelta(days=7)
            events = (
                session.query(RiskEvent)
                .filter(
                    RiskEvent.account_id == account_id,
                    RiskEvent.created_at >= cutoff,
                )
                .all()
            )

            events_data = [
                {"type": e.event_type, "severity": e.severity,
                 "time": e.created_at.isoformat(), "detail": e.detail}
                for e in events
            ]

            report = ai.generate_text(
                system_prompt=PromptTemplates.RISK_SYSTEM,
                user_prompt=(
                    f"请分析以下小红书账号的风险事件记录，给出风控评估和改进建议。\n\n"
                    f"账号ID: {account_id}\n"
                    f"近期事件: {json.dumps(events_data, ensure_ascii=False, indent=2)}\n\n"
                    f"请输出：1.风险评级 2.主要风险点 3.改进建议 4.安全操作指南"
                ),
                temperature=0.7,
            )
            return report
        except Exception as e:
            logger.error(f"Risk report generation failed: {e}")
            return "Risk report generation failed"
        finally:
            session.close()

    def get_stats(self) -> dict:
        return {
            "proxy_count": self.proxy_manager.count,
            "proxy_enabled": self.proxy_manager.enabled,
            "risk_level": self.behavior.risk_level,
            "cooled_accounts": len(self._cooled_accounts),
        }


risk_detector = RiskDetector()
