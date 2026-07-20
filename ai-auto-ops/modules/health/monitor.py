"""
小墨 · 账号健康度监控
Account Health Monitor — tracks scores, detects anomalies, generates health reports.
"""

import json
import time
from datetime import datetime, timedelta
from typing import Optional

from loguru import logger

from core.ai_engine import ai, PromptTemplates
from core.database import db, Account, InteractionLog, RiskEvent, ContentTask
from platforms.xiaohongshu.client import XHSClient, XHSAccountInfo


# ---------- Health Scoring ----------

class HealthScorer:
    """
    健康度评分器 · Health Score Calculator
    
    Scores accounts across multiple dimensions:
    - Content quality (10 pts)
    - Interaction health (25 pts)
    - Account stability (25 pts)
    - Risk history (25 pts)
    - Activity consistency (15 pts)
    """

    WEIGHTS = {
        "content_quality": 0.10,
        "interaction_health": 0.25,
        "account_stability": 0.25,
        "risk_history": 0.25,
        "activity_consistency": 0.15,
    }

    def __init__(self):
        self._anomaly_threshold = 60  # Below this = needs intervention

    def score_content_quality(self, account_id: int, days: int = 7) -> tuple[float, list[str]]:
        """Score based on content performance and consistency."""
        session = db.session
        score = 7.0  # Start at 7/10
        notes = []
        reasons = []

        try:
            # Count posts in period
            cutoff = datetime.utcnow() - timedelta(days=days)
            tasks = (
                session.query(ContentTask)
                .filter(
                    ContentTask.account_id == account_id,
                    ContentTask.task_type == "post",
                    ContentTask.status == "done",
                    ContentTask.created_at >= cutoff,
                )
                .all()
            )

            if not tasks:
                score -= 2
                reasons.append("⚠️ 近7天无内容发布")

            # Check posting frequency (at least every other day)
            unique_days = len(set(t.created_at.date() for t in tasks if t.created_at))
            expected = min(days // 2, len(tasks))
            if unique_days < expected * 0.5:
                score -= 1
                reasons.append("📉 发布频率偏低")

            # Content length diversity
            if tasks:
                avg_len = sum(len(t.body or "") for t in tasks) / len(tasks)
                if avg_len < 100:
                    score -= 1
                    reasons.append("📝 内容篇幅偏短")
                elif avg_len > 500:
                    score += 0.5
                    reasons.append("✅ 内容质量较高")

        except Exception as e:
            logger.error(f"Content scoring error: {e}")
        finally:
            session.close()

        return max(0, min(10, score)), reasons

    def score_interaction_health(self, account_id: int, days: int = 7) -> tuple[float, list[str]]:
        """Score based on interaction patterns and responses."""
        session = db.session
        score = 17.5  # Start at 17.5/25
        reasons = []

        try:
            cutoff = datetime.utcnow() - timedelta(days=days)
            logs = (
                session.query(InteractionLog)
                .filter(
                    InteractionLog.account_id == account_id,
                    InteractionLog.created_at >= cutoff,
                )
                .all()
            )

            if not logs:
                score -= 5
                reasons.append("⚠️ 近7天无互动记录")

            # Check success rate
            total = len(logs)
            if total > 0:
                failed = sum(1 for l in logs if l.status == "failed")
                fail_rate = failed / total
                if fail_rate > 0.3:
                    score -= 5
                    reasons.append(f"🚨 互动失败率偏高 ({fail_rate:.0%})")

                # Check action diversity
                actions = set(l.action for l in logs)
                if len(actions) < 2:
                    score -= 2
                    reasons.append("📋 互动类型单一")

                # Check for too many actions (bot-like)
                if total > 200:
                    score -= 3
                    reasons.append(f"⚠️ 互动频率过高 ({total}/周)")

        except Exception as e:
            logger.error(f"Interaction scoring error: {e}")
        finally:
            session.close()

        return max(0, min(25, score)), reasons

    def score_account_stability(self, account_id: int, days: int = 7) -> tuple[float, list[str]]:
        """Score based on account age, login stability, and profile completeness."""
        session = db.session
        score = 17.5  # Start at 17.5/25
        reasons = []

        try:
            acct = session.query(Account).filter(Account.id == account_id).first()
            if not acct:
                return 0, ["❌ 账号不存在"]

            # Account status
            if acct.status == "banned":
                score -= 20
                reasons.append("🚫 账号已被封禁")
            elif acct.status == "limited":
                score -= 10
                reasons.append("⚠️ 账号被限制")

            # Profile completeness
            if acct.nickname:
                score += 2
                reasons.append("✅ 已设置昵称")
            else:
                score -= 2
                reasons.append("❌ 未设置昵称")

            # Last active
            if acct.last_active_at:
                days_inactive = (datetime.utcnow() - acct.last_active_at).days
                if days_inactive > 7:
                    score -= 3
                    reasons.append(f"📅 近{days_inactive}天未活跃")

        except Exception as e:
            logger.error(f"Stability scoring error: {e}")
        finally:
            session.close()

        return max(0, min(25, score)), reasons

    def score_risk_history(self, account_id: int, days: int = 30) -> tuple[float, list[str]]:
        """Score based on past risk events."""
        session = db.session
        score = 25.0  # Start at 25/25 (perfect)
        reasons = []

        try:
            cutoff = datetime.utcnow() - timedelta(days=days)
            events = (
                session.query(RiskEvent)
                .filter(
                    RiskEvent.account_id == account_id,
                    RiskEvent.created_at >= cutoff,
                )
                .all()
            )

            severity_penalties = {
                "low": 2,
                "medium": 5,
                "high": 10,
                "critical": 20,
            }

            for event in events:
                penalty = severity_penalties.get(event.severity, 2)
                score -= penalty
                reasons.append(f"🚨 {event.event_type} (severity: {event.severity})")

            if not events:
                reasons.append("✅ 近期无风险事件")

        except Exception as e:
            logger.error(f"Risk scoring error: {e}")
        finally:
            session.close()

        return max(0, min(25, score)), reasons

    def score_activity_consistency(self, account_id: int, days: int = 14) -> tuple[float, list[str]]:
        """Score based on daily activity patterns (should look human)."""
        session = db.session
        score = 10.5  # Start at 10.5/15
        reasons = []

        try:
            cutoff = datetime.utcnow() - timedelta(days=days)
            logs = (
                session.query(InteractionLog)
                .filter(
                    InteractionLog.account_id == account_id,
                    InteractionLog.created_at >= cutoff,
                )
                .all()
            )

            if not logs:
                score -= 5
                reasons.append("⚠️ 无近期活动数据")
            else:
                # Check daily activity (shouldn't be all same, shouldn't be gap)
                daily_counts: dict[str, int] = {}
                for log in logs:
                    day_key = log.created_at.strftime("%Y-%m-%d")
                    daily_counts[day_key] = daily_counts.get(day_key, 0) + 1

                active_days = len(daily_counts)
                if active_days < days * 0.3:
                    score -= 3
                    reasons.append(f"📉 活跃天数偏低 ({active_days}/{days})")

                # Check for uniform activity (bot signature)
                counts = list(daily_counts.values())
                if len(counts) > 2:
                    avg = sum(counts) / len(counts)
                    variance = sum((c - avg) ** 2 for c in counts) / len(counts)
                    if variance < 5:  # Too uniform
                        score -= 2
                        reasons.append("🤖 活动模式过于规律")

        except Exception as e:
            logger.error(f"Activity scoring error: {e}")
        finally:
            session.close()

        return max(0, min(15, score)), reasons

    def calculate_total(self, account_id: int) -> dict:
        """Calculate overall health score with breakdown."""
        results = {}
        total_score = 0.0
        all_reasons = []

        for dimension, method in [
            ("content_quality", self.score_content_quality),
            ("interaction_health", self.score_interaction_health),
            ("account_stability", self.score_account_stability),
            ("risk_history", self.score_risk_history),
            ("activity_consistency", self.score_activity_consistency),
        ]:
            raw_score, reasons = method(account_id)
            weighted = raw_score * self.WEIGHTS[dimension] * 10  # Scale to 100
            total_score += weighted
            all_reasons.extend(reasons)
            results[dimension] = {
                "raw_score": raw_score,
                "max_score": int(10 / self.WEIGHTS[dimension]),
                "weight": self.WEIGHTS[dimension],
                "weighted_score": round(weighted, 1),
                "reasons": reasons,
            }

        # Detect anomalies
        anomaly = total_score < self._anomaly_threshold
        severity = "normal"
        if total_score < 40:
            severity = "critical"
        elif total_score < 60:
            severity = "high"
        elif total_score < 80:
            severity = "medium"

        return {
            "account_id": account_id,
            "total_score": round(total_score, 1),
            "severity": severity,
            "anomaly_detected": anomaly,
            "breakdown": results,
            "reasons": all_reasons,
            "scored_at": datetime.utcnow().isoformat(),
        }


class HealthMonitor:
    """
    健康度监控器 · Health Monitor
    
    Continuously monitors account health, triggers alerts, and
    recommends actions when scores drop.
    """

    def __init__(self):
        self.scorer = HealthScorer()
        self._alert_callbacks: list = []
        logger.info("💚 Health Monitor initialized")

    def check_account(self, account_id: int) -> dict:
        """Run a full health check on an account."""
        logger.info(f"🏥 Checking account health: #{account_id}")
        result = self.scorer.calculate_total(account_id)
        self._update_account_status(account_id, result)
        self._check_alerts(account_id, result)
        return result

    def check_account_remotely(self, client: XHSClient, account_id: int) -> dict:
        """
        Remote health check — fetches account data from platform,
        then combines with local scoring.
        """
        try:
            overview = client.get_account_overview()
            logger.info(f"🌐 Remote check: {overview.nickname} | "
                       f"Fans: {overview.fans_total} | Notes: {overview.notes_total}")
        except Exception as e:
            logger.error(f"Remote check failed: {e}")
            overview = XHSAccountInfo(user_id="", nickname="")

        local_score = self.check_account(account_id)
        
        # Cross-reference with platform data
        return {
            **local_score,
            "platform_data": overview.model_dump() if hasattr(overview, "model_dump") else overview.__dict__,
        }

    def check_all_active(self) -> list[dict]:
        """Check all active accounts."""
        session = db.session
        results = []
        try:
            accounts = session.query(Account).filter(Account.status == "active").all()
            for acct in accounts:
                result = self.check_account(acct.id)
                results.append(result)
        finally:
            session.close()
        return results

    def _update_account_status(self, account_id: int, health_result: dict):
        """Update account health score in database."""
        try:
            session = db.session
            acct = session.query(Account).filter(Account.id == account_id).first()
            if acct:
                acct.health_score = health_result["total_score"]
                if health_result["severity"] == "critical" and acct.status == "active":
                    acct.status = "limited"
                    logger.warning(f"🚨 Account #{account_id} auto-limited due to critical health")
                session.commit()
            session.close()
        except Exception as e:
            logger.error(f"Failed to update account status: {e}")

    def _check_alerts(self, account_id: int, result: dict):
        """Trigger alert callbacks if score is critical."""
        if result["anomaly_detected"]:
            for callback in self._alert_callbacks:
                try:
                    callback(account_id, result)
                except Exception as e:
                    logger.error(f"Alert callback failed: {e}")

    def on_alert(self, callback):
        """Register an alert callback."""
        self._alert_callbacks.append(callback)

    def generate_report(self, account_id: int) -> str:
        """Generate a human-readable health report (AI-enhanced)."""
        result = self.check_account(account_id)
        try:
            report = ai.generate_text(
                system_prompt=PromptTemplates.HEALTH_SYSTEM,
                user_prompt=(
                    f"请为以下小红书账号生成一份健康度分析报告。\n\n"
                    f"总分: {result['total_score']}/100\n"
                    f"严重程度: {result['severity']}\n"
                    f"维度分解: {json.dumps(result['breakdown'], ensure_ascii=False, indent=2)}\n"
                    f"问题列表: {json.dumps(result['reasons'], ensure_ascii=False)}\n\n"
                    f"请输出包含：1.整体评价 2.各维度分析 3.改进建议 4.风险预警"
                ),
                temperature=0.7,
            )
            return report
        except Exception as e:
            logger.error(f"Report generation failed: {e}")
            return f"Health Score: {result['total_score']}/100 | Status: {result['severity']}"

    def get_stats(self) -> dict:
        return {
            "thresholds": {"anomaly": self.scorer._anomaly_threshold},
            "dimensions": list(HealthScorer.WEIGHTS.keys()),
        }


health_monitor = HealthMonitor()
