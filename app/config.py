"""Application settings, loaded once from the environment / .env file."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://cadence:cadence@localhost:5432/cadence"
    )
    database_url_sync: str = Field(
        default="postgresql://cadence:cadence@localhost:5432/cadence"
    )

    # Redis / Celery
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Stripe
    stripe_secret_key: str = Field(default="sk_test_xxx")
    stripe_webhook_secret: str = Field(default="whsec_xxx")
    stripe_api_version: str = Field(default="2024-06-20")

    # Object storage
    s3_endpoint_url: str | None = Field(default=None)
    s3_bucket: str = Field(default="cadence-media")
    s3_access_key: str = Field(default="minioadmin")
    s3_secret_key: str = Field(default="minioadmin")
    s3_region: str = Field(default="us-east-1")

    # CDN
    cdn_base_url: str = Field(default="http://localhost:9000/cadence-media")

    # Auth
    jwt_secret: str = Field(default="change-me-in-production")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=60)

    # Business rules
    artist_share_bps: int = Field(default=8800)
    presign_expiry_seconds: int = Field(default=300)
    allowed_upload_content_types: str = Field(
        default="audio/mpeg,audio/wav,audio/flac,audio/x-wav"
    )

    @property
    def allowed_content_types(self) -> set[str]:
        return {c.strip() for c in self.allowed_upload_content_types.split(",") if c.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
