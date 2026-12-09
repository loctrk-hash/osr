from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # LINE Messaging API
    line_channel_secret: str = ""
    line_channel_access_token: str = ""
    line_api_base_url: str = "https://api.line.me"

    # Redis
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: str = ""
    redis_prefix: str = "osr:"

    # MySQL (osr_DB)
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "osr_pyuser"
    mysql_password: str = ""
    mysql_database: str = "osr_DB"

    # Application
    app_host: str = "0.0.0.0"
    app_port: int = 3030
    welcome_message: str = "welcome"
    session_ttl_seconds: int = 86400
    user_data_ttl_seconds: int = 7776000  # 90 days
    webhook_dedupe_ttl_seconds: int = 600
    log_level: str = "INFO"

    # Rich Menu IDs (optional; if empty, skip linking)
    rich_menu_id_guest: str = ""
    rich_menu_id_manager: str = ""
    rich_menu_id_foh: str = ""
    rich_menu_id_cashier: str = ""
    rich_menu_id_host: str = ""

    @field_validator("redis_prefix")
    @classmethod
    def normalize_redis_prefix(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        return value if value.endswith(":") else f"{value}:"

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.strip().upper()


@lru_cache
def get_settings() -> Settings:
    return Settings()
