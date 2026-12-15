from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_CAPABILITIES: tuple[str, ...] = (
    "credit_purchase.custom_installments.v1",
    "credit_purchase.installment_anticipation.v1",
    "loan.partial_anticipation.v1",
    "recurring.calendar_policy.v1",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="production", alias="APP_ENV")
    database_url: str = Field(
        default="postgresql+psycopg://financas:change_me@postgres:5432/financas",
        alias="DATABASE_URL",
    )
    app_origin: str = Field(default="https://financas.home.arpa", alias="APP_ORIGIN")
    allowed_origins: str = Field(default="", alias="ALLOWED_ORIGINS")
    financial_timezone: str = Field(default="America/Sao_Paulo", alias="FINANCIAL_TIMEZONE")

    session_cookie_name: str = Field(default="financas_session", alias="SESSION_COOKIE_NAME")
    csrf_cookie_name: str = Field(default="financas_csrf", alias="CSRF_COOKIE_NAME")
    cookie_secure: bool = Field(default=True, alias="COOKIE_SECURE")
    session_ttl_hours: int = Field(default=24, ge=1, le=720, alias="SESSION_TTL_HOURS")

    pairing_default_ttl_seconds: int = Field(default=300, ge=60, le=900, alias="PAIRING_DEFAULT_TTL_SECONDS")
    max_request_body_bytes: int = Field(default=10 * 1024 * 1024, ge=4096, alias="MAX_REQUEST_BODY_BYTES")

    login_rate_limit_max: int = Field(default=10, ge=1, alias="LOGIN_RATE_LIMIT_MAX")
    login_rate_limit_window_seconds: int = Field(default=300, ge=10, alias="LOGIN_RATE_LIMIT_WINDOW_SECONDS")
    pair_rate_limit_max: int = Field(default=10, ge=1, alias="PAIR_RATE_LIMIT_MAX")
    pair_rate_limit_window_seconds: int = Field(default=300, ge=10, alias="PAIR_RATE_LIMIT_WINDOW_SECONDS")

    protocol_version: int = 1
    schema_version: int = 1

    @field_validator("app_origin")
    @classmethod
    def normalize_origin(cls, value: str) -> str:
        clean = value.strip().rstrip("/")
        if not (clean.startswith("https://") or clean.startswith("http://")):
            raise ValueError("APP_ORIGIN deve iniciar com https:// ou http://")
        return clean

    @field_validator("financial_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Fuso horário inválido: {value}") from exc
        return value

    def trusted_origins(self) -> set[str]:
        origins = {self.app_origin}
        if self.allowed_origins.strip():
            for item in self.allowed_origins.split(","):
                clean = item.strip().rstrip("/")
                if clean:
                    origins.add(clean)
        return origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
