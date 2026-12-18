"""Typed runtime configuration for FROSTLINE API."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_PLACEHOLDER = "replace-with-at-least-32-chars-random-secret-key-for-dev"
_DEV_DB_PLACEHOLDER = "frostline_dev_change_me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    frostline_env: str = Field(default="development", alias="FROSTLINE_ENV")
    log_level: str = Field(default="INFO", alias="FROSTLINE_LOG_LEVEL")

    default_region_code: str = Field(default="IN-HP", alias="FROSTLINE_DEFAULT_REGION_CODE")
    default_district_code: str = Field(default="IN-HP-LS", alias="FROSTLINE_DEFAULT_DISTRICT_CODE")

    database_url: str = Field(
        default="postgresql+asyncpg://frostline:frostline_dev_change_me@localhost:5439/frostline",
        alias="DATABASE_URL",
    )
    database_url_sync: str = Field(
        default="postgresql+psycopg://frostline:frostline_dev_change_me@localhost:5439/frostline",
        alias="DATABASE_URL_SYNC",
    )
    db_pool_size: int = Field(default=10, alias="FROSTLINE_DB_POOL_SIZE")
    db_max_overflow: int = Field(default=20, alias="FROSTLINE_DB_MAX_OVERFLOW")
    db_pool_recycle_seconds: int = Field(default=1800, alias="FROSTLINE_DB_POOL_RECYCLE_SECONDS")

    jwt_secret_key: str = Field(
        default=_DEV_JWT_PLACEHOLDER,
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_access_token_expire_minutes: int = Field(
        default=15, alias="JWT_ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    jwt_refresh_token_expire_days: int = Field(
        default=14, alias="JWT_REFRESH_TOKEN_EXPIRE_DAYS"
    )

    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    rate_limit_enabled: bool = Field(default=True, alias="FROSTLINE_RATE_LIMIT_ENABLED")
    auth_rate_limit_per_minute: int = Field(default=30, alias="FROSTLINE_AUTH_RATE_LIMIT_PER_MIN")
    community_rate_limit_per_minute: int = Field(
        default=30, alias="FROSTLINE_COMMUNITY_RATE_LIMIT_PER_MIN"
    )

    weather_scheduler_enabled: bool = Field(
        default=False, alias="FROSTLINE_WEATHER_SCHEDULER_ENABLED"
    )
    weather_sync_interval_minutes: int = Field(
        default=30, alias="FROSTLINE_WEATHER_SYNC_INTERVAL_MINUTES"
    )
    weather_fresh_minutes: int = Field(default=60, alias="FROSTLINE_WEATHER_FRESH_MINUTES")
    weather_stale_minutes: int = Field(default=360, alias="FROSTLINE_WEATHER_STALE_MINUTES")

    aws_region: str = Field(default="ap-south-1", alias="AWS_REGION")
    bedrock_model_id: str = Field(
        default="anthropic.claude-3-5-sonnet-20241022-v2:0",
        alias="BEDROCK_MODEL_ID",
    )
    agent_timeout_seconds: float = Field(default=45.0, alias="FROSTLINE_AGENT_TIMEOUT_SECONDS")
    agent_rate_limit_per_minute: int = Field(
        default=12, alias="FROSTLINE_AGENT_RATE_LIMIT_PER_MINUTE"
    )

    # Visual Emergency Intelligence (replaceable CV provider + sanitized private media storage)
    vision_provider: str = Field(default="auto", alias="FROSTLINE_VISION_PROVIDER")
    vision_endpoint_url: str | None = Field(default=None, alias="FROSTLINE_VISION_ENDPOINT_URL")
    vision_bedrock_model_id: str = Field(
        default="anthropic.claude-3-5-sonnet-20241022-v2:0",
        alias="FROSTLINE_VISION_BEDROCK_MODEL_ID",
    )
    vision_confidence_abstention_threshold: float = Field(
        default=0.55, alias="FROSTLINE_VISION_ABSTENTION_THRESHOLD"
    )
    vision_timeout_seconds: float = Field(default=25.0, alias="FROSTLINE_VISION_TIMEOUT_SECONDS")
    media_storage_dir: str = Field(
        default="./.frostline_media", alias="FROSTLINE_MEDIA_STORAGE_DIR"
    )
    media_max_upload_bytes: int = Field(
        default=5 * 1024 * 1024, alias="FROSTLINE_MEDIA_MAX_UPLOAD_BYTES"
    )
    media_retention_days: int = Field(default=90, alias="FROSTLINE_MEDIA_RETENTION_DAYS")
    visual_rate_limit_per_minute: int = Field(
        default=15, alias="FROSTLINE_VISUAL_RATE_LIMIT_PER_MIN"
    )

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_secret_length(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        return value

    @model_validator(mode="after")
    def validate_production_guards(self) -> Settings:
        if self.frostline_env == "production":
            if self.jwt_secret_key == _DEV_JWT_PLACEHOLDER:
                raise ValueError("Production deployment requires a unique JWT_SECRET_KEY.")
            if _DEV_DB_PLACEHOLDER in self.database_url:
                raise ValueError("Production deployment cannot use the default dev DB password.")
            if any(origin == "*" for origin in self.cors_origin_list):
                raise ValueError("Wildcard CORS origin '*' is forbidden in production.")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
