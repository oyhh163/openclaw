"""
小墨 · 数据库核心
SQLAlchemy async engine + session management + base models.
"""

from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text, JSON, Float, Boolean
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Mapped, mapped_column
from loguru import logger

from .config import cfg


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ---------- Core Data Models ----------

class Account(Base, TimestampMixin):
    """Platform account binding."""
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)  # xiaohongshu, douyin, etc.
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    nickname: Mapped[str] = mapped_column(String(128), default="")
    cookies: Mapped[str] = mapped_column(Text, default="")  # encrypted
    status: Mapped[str] = mapped_column(String(32), default="active")  # active, limited, banned
    health_score: Mapped[float] = mapped_column(Float, default=100.0)
    daily_action_count: Mapped[int] = mapped_column(Integer, default=0)
    last_active_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)


class ContentTask(Base, TimestampMixin):
    """Content generation task."""
    __tablename__ = "content_tasks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    task_type: Mapped[str] = mapped_column(String(64))  # post, comment, reply
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending, running, done, failed
    content_type: Mapped[str] = mapped_column(String(64), default="note")  # note, video, image_series
    prompt: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(String(512), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(1024), default="")  # comma-separated
    images: Mapped[str] = mapped_column(Text, default="")  # JSON list of image paths
    platform_post_id: Mapped[str] = mapped_column(String(128), default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    metrics: Mapped[str] = mapped_column(Text, default="{}")  # JSON: likes, views, comments after posting


class InteractionLog(Base, TimestampMixin):
    """Record of automated interaction actions."""
    __tablename__ = "interaction_logs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(64))  # like, comment, follow, collect
    target_id: Mapped[str] = mapped_column(String(128))  # note id / user id
    target_url: Mapped[str] = mapped_column(String(1024), default="")
    content: Mapped[str] = mapped_column(Text, default="")  # comment text if applicable
    status: Mapped[str] = mapped_column(String(32), default="success")
    response_data: Mapped[str] = mapped_column(Text, default="{}")


class RiskEvent(Base, TimestampMixin):
    """Risk/security events tracker."""
    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    platform: Mapped[str] = mapped_column(String(32))
    event_type: Mapped[str] = mapped_column(String(64))  # login_failed, captcha, rate_limited, banned
    severity: Mapped[str] = mapped_column(String(16), default="low")  # low, medium, high, critical
    detail: Mapped[str] = mapped_column(Text, default="")
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(512), default="")


class ScheduleRule(Base, TimestampMixin):
    """Automation schedule configuration."""
    __tablename__ = "schedule_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128))
    module: Mapped[str] = mapped_column(String(64))  # content_factory, interaction, health
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    cron_expr: Mapped[str] = mapped_column(String(64), default="")   # "0 9 * * *"
    interval_minutes: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[str] = mapped_column(Text, default="{}")  # JSON params


# ---------- Engine ----------

class DatabaseManager:
    """Database session and migration manager."""

    _instance = None
    _engine = None
    _SessionLocal = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        self._ready = False

    def init(self, database_url: str | None = None):
        if self._ready:
            return

        url = database_url or cfg.get("database.url", "sqlite:///data/auto_ops.db")
        echo = cfg.get("database.echo", False)
        pool_size = cfg.get("database.pool_size", 10)
        max_overflow = cfg.get("database.max_overflow", 20)

        self._engine = create_engine(
            url,
            echo=echo,
            pool_size=pool_size,
            max_overflow=max_overflow,
        )
        self._SessionLocal = sessionmaker(bind=self._engine)
        
        # Create tables
        Base.metadata.create_all(self._engine)
        self._ready = True
        logger.info(f"🗄️ Database connected: {url}")

    @property
    def session(self):
        if not self._ready:
            self.init()
        return self._SessionLocal()

    def close(self):
        if self._engine:
            self._engine.dispose()
            self._ready = False


db = DatabaseManager()
