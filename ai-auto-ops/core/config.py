"""
小墨 · 配置管理核心
Central configuration management with hot-reload support.
"""

import os
import json
import yaml
from pathlib import Path
from typing import Any, Optional
from pydantic import BaseModel, Field
from loguru import logger


class DatabaseConfig(BaseModel):
    url: str = "sqlite:///data/auto_ops.db"
    echo: bool = False
    pool_size: int = 10
    max_overflow: int = 20


class AIProviderConfig(BaseModel):
    provider: str = "openai"
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o"
    temperature: float = 0.8
    max_tokens: int = 2048


class ProxyConfig(BaseModel):
    enabled: bool = False
    pool_url: str = "http://localhost:5010"
    test_url: str = "https://httpbin.org/ip"
    timeout: int = 10


class WebConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8080
    secret_key: str = "change-me"
    debug: bool = False


class LogConfig(BaseModel):
    level: str = "INFO"
    file: str = "logs/auto_ops.log"
    rotation: str = "10 MB"
    retention: str = "30 days"


class AppConfig(BaseModel):
    """Root configuration model — the single source of truth."""

    env: str = "development"
    data_dir: str = "data"
    database: DatabaseConfig = DatabaseConfig()
    ai: AIProviderConfig = AIProviderConfig()
    proxy: ProxyConfig = ProxyConfig()
    web: WebConfig = WebConfig()
    log: LogConfig = LogConfig()
    max_accounts_per_platform: int = 10

    class Config:
        extra = "allow"


class ConfigManager:
    """
    配置中心 · Configuration Center
    
    Supports:
    - YAML/JSON file loading
    - Environment variable overrides
    - Hot reload via file watch
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._config = AppConfig()
        self._profile_name = "default"
        self._loaded_files: list[Path] = []
        logger.info("🖋️ 小墨配置中心启动")

    @property
    def config(self) -> AppConfig:
        return self._config

    def load_env(self):
        """Override config from environment variables with _ prefix convention."""
        mapping = {
            "DATABASE_URL": ("database", "url"),
            "AI_PROVIDER": ("ai", "provider"),
            "OPENAI_API_KEY": ("ai", "api_key"),
            "OPENAI_BASE_URL": ("ai", "base_url"),
            "AI_MODEL": ("ai", "model"),
            "PROXY_ENABLED": ("proxy", "enabled"),
            "PROXY_POOL_URL": ("proxy", "pool_url"),
            "WEB_HOST": ("web", "host"),
            "WEB_PORT": ("web", "port"),
            "WEB_SECRET_KEY": ("web", "secret_key"),
            "LOG_LEVEL": ("log", "level"),
            "LOG_FILE": ("log", "file"),
        }
        for env_key, (section, field) in mapping.items():
            value = os.getenv(env_key)
            if value is not None:
                section_obj = getattr(self._config, section)
                # Type coercion for booleans
                if isinstance(getattr(section_obj, field), bool):
                    value = value.lower() in ("true", "1", "yes")
                elif isinstance(getattr(section_obj, field), int):
                    value = int(value)
                setattr(section_obj, field, value)
                logger.debug(f"Config override [{section}.{field}] = {value}")

    def load_file(self, path: str) -> bool:
        """Load config from YAML or JSON file."""
        p = Path(path)
        if not p.exists():
            logger.warning(f"Config file not found: {path}")
            return False

        try:
            content = p.read_text(encoding="utf-8")
            if p.suffix in (".yaml", ".yml"):
                data = yaml.safe_load(content)
            elif p.suffix == ".json":
                data = json.loads(content)
            else:
                logger.error(f"Unsupported config format: {p.suffix}")
                return False

            if not data:
                return True

            # Merge into config (simple shallow merge for now)
            for section, values in data.items():
                if hasattr(self._config, section):
                    section_obj = getattr(self._config, section)
                    if isinstance(section_obj, BaseModel) and isinstance(values, dict):
                        for k, v in values.items():
                            if hasattr(section_obj, k):
                                setattr(section_obj, k, v)

            self._loaded_files.append(p)
            logger.info(f"Loaded config: {path}")
            return True

        except Exception as e:
            logger.error(f"Failed to load config {path}: {e}")
            return False

    def load_profile(self, profile_name: str = "default"):
        """Load a named profile from config/profiles/."""
        self._profile_name = profile_name
        profile_path = Path(f"config/profiles/{profile_name}.yaml")
        if profile_path.exists():
            self.load_file(str(profile_path))
        else:
            profile_json = Path(f"config/profiles/{profile_name}.json")
            if profile_json.exists():
                self.load_file(str(profile_json))
            else:
                logger.info(f"Profile '{profile_name}' not found, using defaults")

    def get(self, key: str, default: Any = None) -> Any:
        """Dot-notation access: config.get('ai.api_key')"""
        parts = key.split(".")
        obj = self._config
        for part in parts:
            if isinstance(obj, BaseModel):
                obj = getattr(obj, part, None)
            elif isinstance(obj, dict):
                obj = obj.get(part)
            else:
                return default
            if obj is None:
                return default
        return obj

    def reload(self):
        """Hot reload — re-read all loaded files."""
        loaded = self._loaded_files.copy()
        self._loaded_files.clear()
        self._config = AppConfig()
        self.load_env()
        for f in loaded:
            self.load_file(str(f))
        logger.info("🔄 Config hot-reloaded")


# Singleton accessor
cfg = ConfigManager()
