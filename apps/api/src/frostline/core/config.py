"""Typed runtime configuration for FROSTLINE API."""

from __future__ import annotations

import json
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_PLACEHOLDER = "replace-with-at-least-32-chars-random-secret-key-for-dev"
_DEV_DB_PLACEHOLDER = "frostline_dev_change_me"


def _resolve_db_urls_from_secrets_manager(secret_arn: str, region: str) -> tuple[str, str]:
    """Resolve RDS JSON secret from AWS Secrets Manager into asyncpg & psycopg URLs."""
    import boto3

    client = boto3.client("secretsmanager", region_name=region)
    resp = client.get_secret_value(SecretId=secret_arn)
    raw = resp.get("SecretString")
    if not raw:
        raise ValueError(f"Secrets Manager secret '{secret_arn}' did not contain SecretString.")
    data = json.loads(raw)
    username = quote_plus(str(data["username"]))
    password = quote_plus(str(data["password"]))
    host = str(data["host"])
    port = int(data.get("port", 5432))
    dbname = str(data.get("dbname", "frostline"))
    async_url = f"postgresql+asyncpg://{username}:{password}@{host}:{port}/{dbname}?ssl=require"
    sync_url = f"postgresql+psycopg://{username}:{password}@{host}:{port}/{dbname}?sslmode=require"
    return async_url, sync_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    frostline_env: str = Field(default="development", alias="FROSTLINE_ENV")
    runtime_role: str = Field(default="api", alias="FROSTLINE_RUNTIME_ROLE")
    log_level: str = Field(default="INFO", alias="FROSTLINE_LOG_LEVEL")

    default_region_code: str = Field(default="IN-HP", alias="FROSTLINE_DEFAULT_REGION_CODE")
    default_district_code: str = Field(default="IN-HP-LS", alias="FROSTLINE_DEFAULT_DISTRICT_CODE")

    db_secret_arn: str | None = Field(default=None, alias="FROSTLINE_DB_SECRET_ARN")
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
    scheduler_mode: str = Field(default="external", alias="FROSTLINE_SCHEDULER_MODE")
    scheduler_shared_token: str | None = Field(
        default=None, alias="FROSTLINE_SCHEDULER_SHARED_TOKEN"
    )
    weather_sync_interval_minutes: int = Field(
        default=30, alias="FROSTLINE_WEATHER_SYNC_INTERVAL_MINUTES"
    )
    weather_fresh_minutes: int = Field(default=60, alias="FROSTLINE_WEATHER_FRESH_MINUTES")
    weather_stale_minutes: int = Field(default=360, alias="FROSTLINE_WEATHER_STALE_MINUTES")

    aws_region: str = Field(default="ap-south-1", alias="AWS_REGION")
    aws_endpoint_url: str | None = Field(default=None, alias="AWS_ENDPOINT_URL")
    cognito_user_pool_id: str | None = Field(default=None, alias="COGNITO_USER_POOL_ID")
    cognito_client_id: str | None = Field(default=None, alias="COGNITO_CLIENT_ID")
    bedrock_model_id: str = Field(
        default="anthropic.claude-3-5-sonnet-20241022-v2:0",
        alias="BEDROCK_MODEL_ID",
    )
    agent_timeout_seconds: float = Field(default=45.0, alias="FROSTLINE_AGENT_TIMEOUT_SECONDS")
    agent_rate_limit_per_minute: int = Field(
        default=12, alias="FROSTLINE_AGENT_RATE_LIMIT_PER_MINUTE"
    )
    agent_max_input_tokens: int = Field(default=1200, alias="FROSTLINE_AGENT_MAX_INPUT_TOKENS")
    agent_max_output_tokens: int = Field(default=1024, alias="FROSTLINE_AGENT_MAX_OUTPUT_TOKENS")
    agent_max_retries: int = Field(default=2, alias="FROSTLINE_AGENT_MAX_RETRIES")
    agent_retry_base_delay_seconds: float = Field(
        default=0.5, alias="FROSTLINE_AGENT_RETRY_BASE_DELAY_SECONDS"
    )
    agent_max_tool_calls_per_turn: int = Field(
        default=8, alias="FROSTLINE_AGENT_MAX_TOOL_CALLS_PER_TURN"
    )

    # Visual Emergency Intelligence (replaceable CV provider + sanitized private media storage)
    vision_provider: str = Field(default="auto", alias="FROSTLINE_VISION_PROVIDER")
    vision_endpoint_url: str | None = Field(default=None, alias="FROSTLINE_VISION_ENDPOINT_URL")
    vision_bedrock_model_id: str = Field(
        default="apac.amazon.nova-lite-v1:0",
        alias="FROSTLINE_VISION_BEDROCK_MODEL_ID",
    )
    vision_confidence_abstention_threshold: float = Field(
        default=0.55, alias="FROSTLINE_VISION_ABSTENTION_THRESHOLD"
    )
    vision_timeout_seconds: float = Field(default=25.0, alias="FROSTLINE_VISION_TIMEOUT_SECONDS")
    media_storage_backend: str = Field(
        default="local", alias="FROSTLINE_MEDIA_STORAGE_BACKEND"
    )
    media_storage_dir: str = Field(
        default="./.frostline_media", alias="FROSTLINE_MEDIA_STORAGE_DIR"
    )
    media_s3_bucket: str | None = Field(
        default=None, alias="FROSTLINE_MEDIA_S3_BUCKET"
    )
    media_s3_prefix: str = Field(
        default="evidence", alias="FROSTLINE_MEDIA_S3_PREFIX"
    )
    media_s3_kms_key_id: str | None = Field(
        default=None, alias="FROSTLINE_MEDIA_S3_KMS_KEY_ID"
    )
    media_presigned_url_ttl_seconds: int = Field(
        default=300, alias="FROSTLINE_MEDIA_PRESIGNED_TTL_SECONDS"
    )
    media_max_upload_bytes: int = Field(
        default=5 * 1024 * 1024, alias="FROSTLINE_MEDIA_MAX_UPLOAD_BYTES"
    )
    media_retention_days: int = Field(default=90, alias="FROSTLINE_MEDIA_RETENTION_DAYS")
    visual_rate_limit_per_minute: int = Field(
        default=15, alias="FROSTLINE_VISUAL_RATE_LIMIT_PER_MIN"
    )

    # Transactional Outbox, EventBridge, SQS & Operational SSE
    eventbridge_bus_name: str | None = Field(
        default=None, alias="FROSTLINE_EVENTBRIDGE_BUS_NAME"
    )
    sqs_queue_url: str | None = Field(default=None, alias="FROSTLINE_SQS_QUEUE_URL")
    sqs_dlq_url: str | None = Field(default=None, alias="FROSTLINE_SQS_DLQ_URL")
    outbox_batch_size: int = Field(default=50, alias="FROSTLINE_OUTBOX_BATCH_SIZE")
    outbox_max_attempts: int = Field(default=5, alias="FROSTLINE_OUTBOX_MAX_ATTEMPTS")
    sse_heartbeat_seconds: float = Field(default=15.0, alias="FROSTLINE_SSE_HEARTBEAT_SECONDS")

    # Security & Observability (Stage 4: Proxy Trust, OpenTelemetry, CloudWatch EMF)
    trusted_proxy_hops: int = Field(default=0, alias="FROSTLINE_TRUSTED_PROXY_HOPS")
    otel_service_name: str = Field(default="frostline-api", alias="OTEL_SERVICE_NAME")
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    cloudwatch_emf_enabled: bool = Field(
        default=False, alias="FROSTLINE_CLOUDWATCH_EMF_ENABLED"
    )
    cloudwatch_namespace: str = Field(
        default="FROSTLINE/API", alias="FROSTLINE_CLOUDWATCH_NAMESPACE"
    )

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_secret_length(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
        return value

    @model_validator(mode="after")
    def validate_production_guards(self) -> Settings:
        if self.runtime_role not in {"api", "worker"}:
            raise ValueError("FROSTLINE_RUNTIME_ROLE must be 'api' or 'worker'.")
        if self.db_secret_arn and _DEV_DB_PLACEHOLDER in self.database_url:
            async_url, sync_url = _resolve_db_urls_from_secrets_manager(
                self.db_secret_arn, self.aws_region
            )
            self.database_url = async_url
            self.database_url_sync = sync_url
        if self.media_storage_backend not in {"local", "s3"}:
            raise ValueError("FROSTLINE_MEDIA_STORAGE_BACKEND must be 'local' or 's3'.")
        if self.scheduler_mode not in {"disabled", "inprocess", "external"}:
            raise ValueError(
                "FROSTLINE_SCHEDULER_MODE must be 'disabled', 'inprocess', or 'external'."
            )
        if self.frostline_env == "production":
            if _DEV_DB_PLACEHOLDER in self.database_url:
                raise ValueError("Production deployment cannot use the default dev DB password.")
            if self.weather_scheduler_enabled and self.scheduler_mode == "inprocess":
                raise ValueError(
                    "Duplicate in-process weather scheduler is forbidden in production; "
                    "use EventBridge Scheduler (FROSTLINE_SCHEDULER_MODE=external)."
                )
            if self.runtime_role == "api":
                if self.jwt_secret_key == _DEV_JWT_PLACEHOLDER:
                    raise ValueError("Production deployment requires a unique JWT_SECRET_KEY.")
                if any(origin == "*" for origin in self.cors_origin_list):
                    raise ValueError("Wildcard CORS origin '*' is forbidden in production.")
                if self.media_storage_backend != "s3" or not self.media_s3_bucket:
                    raise ValueError(
                        "Production deployment requires private S3 evidence storage "
                        "(FROSTLINE_MEDIA_STORAGE_BACKEND=s3 and FROSTLINE_MEDIA_S3_BUCKET)."
                    )
                if not self.media_s3_kms_key_id:
                    raise ValueError(
                        "Production S3 evidence storage requires FROSTLINE_MEDIA_S3_KMS_KEY_ID "
                        "for SSE-KMS encryption."
                    )
        return self

    @property
    def cognito_enabled(self) -> bool:
        return bool(self.cognito_user_pool_id and self.cognito_client_id)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
