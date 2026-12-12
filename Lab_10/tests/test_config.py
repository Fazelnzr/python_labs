"""Tests for environment configuration, secret masking, logging, and CLI entrypoint."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from grade_service import __version__
from grade_service.config import Settings, get_settings
from grade_service.logging_config import configure_logging
from grade_service.main import main, run_demo


def test_default_settings() -> None:
    """Verify default `Settings` fields and allowed environment values."""
    settings = Settings(_env_file=None)
    assert settings.environment in {"development", "test", "staging", "production"}
    assert settings.database_url.startswith("sqlite")
    assert settings.log_level == "INFO"
    assert settings.port == 8000
    assert settings.is_production is False
    assert settings.reload_enabled is True
    assert settings.api_secret_token is None


def test_environment_variable_overrides_and_secret_masking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `ENVIRONMENT`/`APP_ENV`, `DATABASE_URL`, `LOG_LEVEL`, and `SecretStr` safety."""
    monkeypatch.setenv("APP_ENV", "PRODUCTION")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///prod_grades.db")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("PASSING_THRESHOLD", "70.0")
    monkeypatch.setenv("API_SECRET_TOKEN", "runtime-only-token")

    get_settings.cache_clear()
    settings = get_settings()
    try:
        assert settings.environment == "production"
        assert settings.is_production is True
        assert settings.reload_enabled is False
        assert settings.database_url == "sqlite:///prod_grades.db"
        assert settings.log_level == "DEBUG"
        assert settings.passing_threshold == pytest.approx(70.0)
        assert settings.api_secret_token is not None
        # SecretStr must never leak raw secret into repr() or str()
        assert "runtime-only-token" not in repr(settings)
        assert "runtime-only-token" not in str(settings.api_secret_token)
        assert settings.api_secret_token.get_secret_value() == "runtime-only-token"
    finally:
        get_settings.cache_clear()


def test_blank_secret_and_logging_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Blank `API_SECRET_TOKEN` normalizes to `None` and `configure_logging` sets level."""
    monkeypatch.setenv("API_SECRET_TOKEN", "   ")
    settings = Settings(_env_file=None)
    assert settings.api_secret_token is None

    pkg_logger = configure_logging("DEBUG")
    assert pkg_logger.level == logging.DEBUG
    configure_logging("INFO")


def test_cli_demo_version_and_server_invocation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `run_demo()`, `grade-service --demo`, `--version`, and Uvicorn startup."""
    demo_db = tmp_path / "cli_demo.db"
    summary = run_demo(demo_db, dataset_size=500)
    assert demo_db.exists()
    assert summary["above_85_count"] == 2

    assert main(["--demo"]) == 0

    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert __version__ == "1.0.0"

    captured_call: dict[str, object] = {}

    def _fake_uvicorn_run(app_path: str, **kwargs: object) -> None:
        captured_call["app_path"] = app_path
        captured_call.update(kwargs)

    monkeypatch.setattr("grade_service.main.uvicorn.run", _fake_uvicorn_run)
    assert main(["--host", "127.0.0.1", "--port", "9001"]) == 0
    assert captured_call["app_path"] == "grade_service.api:app"
    assert captured_call["host"] == "127.0.0.1"
    assert captured_call["port"] == 9001
