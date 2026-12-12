"""Environment-driven application configuration via Pydantic Settings.

All runtime configuration and optional secrets are read from environment
variables (or a local `.env` file during development) rather than hardcoded
in source files.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EnvironmentName = Literal["development", "test", "staging", "production"]
LogLevelName = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Typed configuration settings for the `grade-service` application.

    Attributes:
        app_name: Human-readable service title shown in OpenAPI and `/health`.
        app_version: Semantic version string of the release.
        environment: Deployment environment (`ENVIRONMENT` or `APP_ENV`).
        database_url: SQLAlchemy connection URL (`DATABASE_URL`).
        log_level: Standard Python logging level (`LOG_LEVEL`).
        host: Network interface to bind Uvicorn server (`HOST`).
        port: TCP port to bind Uvicorn server (`PORT`).
        passing_threshold: Minimum passing grade score in `[0.0, 100.0]`.
        api_secret_token: Optional API secret wrapped in `SecretStr` so it is
            never exposed in logs or string representations.
    """

    app_name: str = Field(
        default="Student Grading System",
        description="Human-readable application name",
    )
    app_version: str = Field(
        default="1.0.0",
        description="Semantic version of grade-service",
    )
    environment: EnvironmentName = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "APP_ENV", "environment"),
        description="Runtime environment (development, test, staging, production)",
    )
    database_url: str = Field(
        default="sqlite:///grades.db",
        description="SQLAlchemy database connection URL",
    )
    log_level: LogLevelName = Field(
        default="INFO",
        description="Application log verbosity level",
    )
    host: str = Field(
        default="0.0.0.0",
        description="HTTP server bind host",
    )
    port: int = Field(
        default=8000,
        ge=1,
        le=65535,
        description="HTTP server bind port",
    )
    passing_threshold: float = Field(
        default=60.0,
        ge=0.0,
        le=100.0,
        description="Default passing score threshold",
    )
    api_secret_token: SecretStr | None = Field(
        default=None,
        description="Optional secret token injected via environment/CI secrets",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        populate_by_name=True,
        extra="ignore",
    )

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, value: object) -> object:
        """Normalize environment string to lowercase."""
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        """Normalize log level string to uppercase."""
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("api_secret_token", mode="before")
    @classmethod
    def empty_secret_to_none(cls, value: object) -> object:
        """Treat blank `API_SECRET_TOKEN=` entries as unset (`None`)."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_production(self) -> bool:
        """Return `True` when running in production mode."""
        return self.environment == "production"

    @property
    def reload_enabled(self) -> bool:
        """Enable Uvicorn auto-reload only in development environment."""
        return self.environment == "development"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton `Settings` instance loaded from environment."""
    return Settings()
