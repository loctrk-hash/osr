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
    # Rich menu (and other binary content) uploads use the data API host.
    line_api_data_base_url: str = "https://api-data.line.me"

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

    # Opened by the "進入店內" rich menu item. Empty -> reply with the item label.
    shop_web_base_url: str = ""

    # Guest invitations (Phase 3)
    invite_code_ttl_days: int = 7
    invite_code_length: int = 8
    invite_conversation_ttl_seconds: int = 600

    # Platform manager auth
    platform_session_ttl_seconds: int = 86400
    platform_argon2_memory_cost: int = 65536
    platform_argon2_time_cost: int = 3
    platform_argon2_parallelism: int = 4
    # Cap concurrent Argon2 hashing (each verify needs ~64 MiB).
    argon2_max_concurrency: int = 2

    # Login throttling for the platform manager endpoints.
    login_max_attempts: int = 5
    login_attempt_window_seconds: int = 900
    login_max_attempts_per_ip: int = 20
    login_failure_delay_ms: int = 400
    login_blocked_delay_ms: int = 1000
    # ngrok (and most reverse proxies) set X-Forwarded-For; disable only when
    # the app is reached directly and clients could spoof the header.
    trust_forwarded_for: bool = True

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

    @field_validator("shop_web_base_url")
    @classmethod
    def normalize_shop_web_base_url(cls, value: str) -> str:
        return value.strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
