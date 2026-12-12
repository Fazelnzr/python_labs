# Changelog

All notable changes to `grade-service` (Variant 7 — Student Grading System) are documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-12

### Added
- Production Python packaging (`grade-service` / `src/grade_service`) with `pyproject.toml`, `wheel`, `sdist`, and console entrypoint `grade-service`.
- Environment-based configuration via `pydantic-settings` (`DATABASE_URL`, `ENVIRONMENT` / `APP_ENV`, `LOG_LEVEL`, `HOST`, `PORT`, `PASSING_THRESHOLD`, `API_SECRET_TOKEN` via `SecretStr`) and `.env.example`.
- Structured production logging (`grade_service.logging_config`) replacing raw `print` calls.
- Health-check endpoint `GET /health` returning service status, version, and active environment.
- Vectorized NumPy analytics endpoint `POST /analytics/vectorized` and thread-safe LRU statistics cache with automatic invalidation on grade mutations (preserving `Lab_09` optimizations).
- Multi-stage `Dockerfile` with non-root user (`appuser`), Docker `HEALTHCHECK`, `.dockerignore`, and `docker-compose.yml` with persistent SQLite volume.
- GitHub Actions CI/CD workflow (`.github/workflows/ci.yml`) running `ruff check`, `ruff format --check`, `mypy src`, `pytest --cov`, `python -m build`, artifact upload, and Docker image build & container smoke test across Python 3.11 and 3.12.
