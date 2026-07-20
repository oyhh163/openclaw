"""
小墨 · 统一配置中心
Configuration Center — centralized management for all modules, accounts, and schedules.
"""

import json
import yaml
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from core.config import cfg, AppConfig
from core.database import db, Account, ContentTask, ScheduleRule


class ProfileManager:
    """Manage configuration profiles (sets of settings for different use cases)."""

    PROFILES_DIR = Path("config/profiles")

    def __init__(self):
        self.PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        self._current = "default"

    def list(self) -> list[str]:
        """List all available profiles."""
        profiles = []
        for f in self.PROFILES_DIR.glob("*.yaml"):
            profiles.append(f.stem)
        for f in self.PROFILES_DIR.glob("*.json"):
            if f.stem not in profiles:
                profiles.append(f.stem)
        return profiles or ["default"]

    def load(self, name: str) -> bool:
        """Load a profile."""
        cfg.load_profile(name)
        self._current = name
        logger.info(f"📋 Loaded profile: {name}")
        return True

    def save(self, name: str, config_data: dict) -> bool:
        """Save current config as a new profile."""
        path = self.PROFILES_DIR / f"{name}.yaml"
        try:
            with open(path, "w", encoding="utf-8") as f:
                yaml.dump(config_data, f, allow_unicode=True, default_flow_style=False)
            logger.info(f"💾 Saved profile: {name}")
            return True
        except Exception as e:
            logger.error(f"Failed to save profile: {e}")
            return False

    @property
    def current(self) -> str:
        return self._current


class ModuleConfigurator:
    """Runtime configuration for each module."""

    DEFAULTS = {
        "content_factory": {
            "enabled": True,
            "max_daily_posts": 5,
            "min_interval_hours": 4,
            "default_content_type": "种草推荐",
            "auto_schedule": True,
            "generate_images": False,
            "review_before_publish": True,
        },
        "interaction": {
            "enabled": True,
            "strategy": "balanced",
            "max_sessions_per_day": 3,
            "session_duration_minutes": 25,
            "target_keywords": ["好物推荐", "日常", "教程", "探店"],
            "auto_adjust_strategy": True,
        },
        "health": {
            "enabled": True,
            "check_interval_hours": 6,
            "auto_pause_on_low_score": True,
            "low_score_threshold": 60,
            "generate_reports": True,
        },
        "risk": {
            "enabled": True,
            "proxy_rotation_interval": 300,
            "auto_cooldown": True,
            "max_risk_events_before_pause": 3,
            "monitor_response_patterns": True,
        },
    }

    def __init__(self):
        self._configs: dict[str, dict] = {}
        for module, defaults in self.DEFAULTS.items():
            self._configs[module] = dict(defaults)

    def get(self, module: str, key: str = None, default: Any = None) -> Any:
        """Get a config value."""
        module_config = self._configs.get(module, {})
        if key is None:
            return module_config
        return module_config.get(key, default)

    def set(self, module: str, key: str, value: Any) -> bool:
        """Set a config value."""
        if module not in self._configs:
            return False
        self._configs[module][key] = value
        logger.info(f"⚙️ Config [{module}.{key}] = {value}")
        return True

    def update_module(self, module: str, config: dict) -> bool:
        """Bulk update a module's config."""
        if module not in self._configs:
            return False
        self._configs[module].update(config)
        logger.info(f"⚙️ Config [{module}] updated: {list(config.keys())}")
        return True

    def reset(self, module: str = None):
        """Reset config to defaults."""
        if module:
            self._configs[module] = dict(self.DEFAULTS.get(module, {}))
        else:
            for m in self.DEFAULTS:
                self._configs[m] = dict(self.DEFAULTS[m])
        logger.info("🔄 Config reset to defaults")

    def export(self) -> dict:
        """Export all module configs."""
        return dict(self._configs)

    def import_config(self, data: dict):
        """Import module configs."""
        for module, config in data.items():
            if module in self.DEFAULTS:
                self._configs[module] = dict(self.DEFAULTS[module])
                self._configs[module].update(config)


class AccountManager:
    """Manage platform accounts."""

    def __init__(self):
        logger.info("👤 Account Manager ready")

    def add_account(
        self,
        platform: str,
        user_id: str,
        nickname: str = "",
        cookies: str = "",
    ) -> Optional[int]:
        """Register a new account."""
        session = db.session
        try:
            existing = (
                session.query(Account)
                .filter(Account.platform == platform, Account.user_id == user_id)
                .first()
            )
            if existing:
                logger.warning(f"Account already exists: {platform}/{user_id}")
                session.close()
                return existing.id

            acct = Account(
                platform=platform,
                user_id=user_id,
                nickname=nickname,
                cookies=self._encrypt_cookies(cookies),
                status="active",
                health_score=100.0,
            )
            session.add(acct)
            session.commit()
            session.refresh(acct)
            logger.info(f"✅ Account added: #{acct.id} {platform}/{nickname}")
            session.close()
            return acct.id
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to add account: {e}")
            return None

    def remove_account(self, account_id: int) -> bool:
        """Remove an account."""
        session = db.session
        try:
            acct = session.query(Account).filter(Account.id == account_id).first()
            if acct:
                session.delete(acct)
                session.commit()
                logger.info(f"🗑️ Account removed: #{account_id}")
                session.close()
                return True
            session.close()
            return False
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to remove account: {e}")
            return False

    def get_account(self, account_id: int) -> Optional[dict]:
        """Get account info."""
        session = db.session
        try:
            acct = session.query(Account).filter(Account.id == account_id).first()
            if acct:
                data = {
                    "id": acct.id,
                    "platform": acct.platform,
                    "user_id": acct.user_id,
                    "nickname": acct.nickname,
                    "status": acct.status,
                    "health_score": acct.health_score,
                    "daily_action_count": acct.daily_action_count,
                    "last_active_at": acct.last_active_at.isoformat() if acct.last_active_at else None,
                    "created_at": acct.created_at.isoformat() if acct.created_at else None,
                }
                session.close()
                return data
            session.close()
            return None
        except Exception as e:
            session.close()
            logger.error(f"Failed to get account: {e}")
            return None

    def list_accounts(self, platform: str = "", status: str = "") -> list[dict]:
        """List accounts with optional filters."""
        session = db.session
        try:
            query = session.query(Account)
            if platform:
                query = query.filter(Account.platform == platform)
            if status:
                query = query.filter(Account.status == status)

            accounts = []
            for acct in query.all():
                accounts.append({
                    "id": acct.id,
                    "platform": acct.platform,
                    "user_id": acct.user_id,
                    "nickname": acct.nickname,
                    "status": acct.status,
                    "health_score": acct.health_score,
                    "daily_action_count": acct.daily_action_count,
                    "last_active_at": acct.last_active_at.isoformat() if acct.last_active_at else None,
                })
            session.close()
            return accounts
        except Exception as e:
            session.close()
            logger.error(f"Failed to list accounts: {e}")
            return []

    def _encrypt_cookies(self, cookies: str) -> str:
        """Simple obfuscation for cookies. In production, use real encryption."""
        if not cookies:
            return ""
        return cookies  # TODO: real encryption via cryptography library

    def update_cookies(self, account_id: int, cookies: str) -> bool:
        """Update stored cookies."""
        session = db.session
        try:
            acct = session.query(Account).filter(Account.id == account_id).first()
            if acct:
                acct.cookies = self._encrypt_cookies(cookies)
                session.commit()
                session.close()
                return True
            session.close()
            return False
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to update cookies: {e}")
            return False

    def update_account_status(self, account_id: int, status: str) -> bool:
        """Update account status."""
        session = db.session
        try:
            acct = session.query(Account).filter(Account.id == account_id).first()
            if acct:
                acct.status = status
                session.commit()
                session.close()
                return True
            session.close()
            return False
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to update status: {e}")
            return False


class ScheduleManager:
    """Manage automation schedules (cron jobs)."""

    def __init__(self):
        logger.info("⏰ Schedule Manager ready")

    def add_rule(
        self,
        name: str,
        module: str,
        cron_expr: str = "",
        interval_minutes: int = 0,
        config: dict = None,
    ) -> Optional[int]:
        """Add a scheduled task rule."""
        session = db.session
        try:
            rule = ScheduleRule(
                name=name,
                module=module,
                enabled=True,
                cron_expr=cron_expr,
                interval_minutes=interval_minutes,
                config=json.dumps(config or {}, ensure_ascii=False),
            )
            session.add(rule)
            session.commit()
            session.refresh(rule)
            session.close()
            logger.info(f"✅ Schedule added: '{name}' ({module})")
            return rule.id
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to add schedule: {e}")
            return None

    def remove_rule(self, rule_id: int) -> bool:
        """Remove a schedule rule."""
        session = db.session
        try:
            rule = session.query(ScheduleRule).filter(ScheduleRule.id == rule_id).first()
            if rule:
                session.delete(rule)
                session.commit()
                session.close()
                return True
            session.close()
            return False
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to remove schedule: {e}")
            return False

    def list_rules(self) -> list[dict]:
        """List all schedule rules."""
        session = db.session
        try:
            rules = []
            for r in session.query(ScheduleRule).all():
                rules.append({
                    "id": r.id,
                    "name": r.name,
                    "module": r.module,
                    "enabled": r.enabled,
                    "cron_expr": r.cron_expr,
                    "interval_minutes": r.interval_minutes,
                    "config": json.loads(r.config or "{}"),
                })
            session.close()
            return rules
        except Exception as e:
            session.close()
            logger.error(f"Failed to list schedules: {e}")
            return []

    def toggle(self, rule_id: int) -> Optional[bool]:
        """Toggle a rule on/off."""
        session = db.session
        try:
            rule = session.query(ScheduleRule).filter(ScheduleRule.id == rule_id).first()
            if rule:
                rule.enabled = not rule.enabled
                session.commit()
                state = "enabled" if rule.enabled else "disabled"
                logger.info(f"⏰ Schedule #{rule_id} {state}")
                session.close()
                return rule.enabled
            session.close()
            return None
        except Exception as e:
            session.rollback()
            session.close()
            logger.error(f"Failed to toggle schedule: {e}")
            return None


# Singleton instances
profile_manager = ProfileManager()
module_config = ModuleConfigurator()
account_manager = AccountManager()
schedule_manager = ScheduleManager()
