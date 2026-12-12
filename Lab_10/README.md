# Grade Service — Student Grading System (Lab 10, Variant 7)

Production-oriented Python REST API package (`grade-service` / `grade_service`) completing the Variant 7 engineering lifecycle (**Lab 01 → Lab 10**): modular `src`-layout architecture, SQLAlchemy 2.0 persistence with SQLite/Alembic, FastAPI + Pydantic v2 asynchronous REST API, NumPy vectorized analytics & thread-safe LRU caching, environment-based configuration without hardcoded secrets, multi-stage non-root Docker containerization, and automated GitHub Actions CI/CD.

---

## Description

**Grade Service** manages university **students**, **academic subjects**, and **grades** (`0..100` scale with ECTS letter mapping `A`–`F`), computes `average / min / max` and weighted credit statistics, classifies student academic performance, sorts student rankings, filters students above a target threshold (`GET /students?min_average=85`), executes atomic ACID batch grade transactions, and provides high-speed vectorized `NumPy` analytics.

## Features

- **Domain Functionality (Variant 7)**:
  - Student, Subject, and Grade CRUD (`students`, `subjects`, `grades` tables with `ON DELETE CASCADE` and `CHECK` constraints).
  - Grade assignment (`POST /grades`) and transactional ACID batch assignment (`POST /grades/batch` with automatic `rollback()` on validation or foreign-key failure).
  - Academic performance analytics: `average`, `weighted_average`, `minimum`, `maximum`, `total_credits`, ECTS grade (`A`..`F`), and standing tier (`Відмінно (A)` .. `Незадовільно (FX/F)`).
  - Sorting student rankings by average score, name, or ID (`sort_by`, `order`) and threshold search (`GET /students?min_average={value}`).
- **Preserved Lab 07–09 Architecture & Optimizations**:
  - SQLAlchemy 2.0 Repository Pattern + Service Layer + Unit of Work + Alembic migrations + parameterized DB-API (`sqlite3`).
  - Concurrent `HTTPX` batch aggregation (`asyncio.Task` + `gather` + `Semaphore` + `timeout` + `retry`).
  - Vectorized `NumPy` grade statistics (`POST /analytics/vectorized`) and thread-safe versioned LRU caching (`STATS_CACHE` / `CachedAcademicStatistics`) with automatic cache invalidation on writes.
- **Production Engineering (Lab 10)**:
  - Installable PEP 621 package (`grade-service` v`1.0.0`), `wheel` and `sdist` distributions, CLI entrypoint `grade-service`.
  - Environment configuration via `pydantic-settings` (`DATABASE_URL`, `ENVIRONMENT` / `APP_ENV`, `LOG_LEVEL`, `PASSING_THRESHOLD`, `SecretStr` for `API_SECRET_TOKEN`), `.env.example`, zero secrets in source/Git/Docker.
  - Structured logging (`logging` configured via `LOG_LEVEL`) and `GET /health` endpoint.
  - Multi-stage `Dockerfile` running as non-root `appuser`, Docker `HEALTHCHECK`, `.dockerignore`, and `docker-compose.yml` with persistent volume.
  - GitHub Actions CI/CD matrix (`Python 3.11`, `Python 3.12`): `ruff check`, `ruff format --check`, `mypy src` (`strict = true`), `pytest --cov` (`>= 85%`), `python -m build`, clean venv wheel install check, artifact upload, and Docker image build + live `/health` smoke test.

---

## Requirements

- **Python** `>= 3.11` (`3.11` or `3.12`)
- **Docker** `>= 24.0` (optional, for containerized deployment)

---

## Installation

### Development installation (editable mode)

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -e ".[dev]"
```

### Building & installing production `wheel` / `sdist`

```bash
python -m build
# Produces:
#   dist/grade_service-1.0.0-py3-none-any.whl
#   dist/grade_service-1.0.0.tar.gz

pip install dist/grade_service-1.0.0-py3-none-any.whl
grade-service --version
grade-service --demo
```

---

## Configuration

All configuration is injected via environment variables (or a local `.env` file excluded from Git by `.gitignore`). Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_NAME` | `Student Grading System` | Service title displayed in OpenAPI & `/health` |
| `ENVIRONMENT` / `APP_ENV` | `development` | Runtime mode (`development`, `test`, `staging`, `production`) |
| `DATABASE_URL` | `sqlite:///grades.db` | SQLAlchemy database connection URL |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |
| `HOST` | `0.0.0.0` | HTTP bind host |
| `PORT` | `8000` | HTTP bind port |
| `PASSING_THRESHOLD` | `60.0` | Minimum passing score (`0.0..100.0`) |
| `API_SECRET_TOKEN` | *(unset)* | Optional secret token (`SecretStr`, never committed to Git) |

---

## Running Locally

```bash
# Via Uvicorn directly:
uvicorn grade_service.api:app --host 127.0.0.1 --port 8000 --reload

# Or via installed CLI entrypoint:
grade-service --host 127.0.0.1 --port 8000

# Run Variant 7 persistence + NumPy demonstration:
grade-service --demo
```

Interactive API documentation:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI Schema**: http://localhost:8000/openapi.json
- **Health Check**: http://localhost:8000/health

---

## Running with Docker

### Build multi-stage Docker image

```bash
docker build -t grade-service:1.0.0 .
```

### Run container with environment variables and persistent SQLite volume

```bash
docker run --rm -p 8000:8000 \
  -e ENVIRONMENT=production \
  -e LOG_LEVEL=INFO \
  -e DATABASE_URL=sqlite:////app/data/grades.db \
  -v grade_data:/app/data \
  grade-service:1.0.0
```

### Run with Docker Compose

```bash
docker compose up --build -d
curl http://localhost:8000/health
docker compose down
```

---

## API Endpoints (Variant 7)

All domain endpoints are available both at root (`/students`) and versioned under `/api/v1` (`/api/v1/students`):

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service liveness check (`status`, `service`, `version`, `environment`) |
| `GET` | `/` | Root service metadata and documentation URLs |
| `POST` | `/students` | Create a new student |
| `GET` | `/students` | List students (`min_average`, `group_name`, `name`, `sort_by`, `order`, `offset`, `limit`) |
| `GET` | `/students/{id}` | Get student details by ID |
| `PATCH` | `/students/{id}` | Update student full name, group, or email |
| `DELETE` | `/students/{id}` | Delete student (cascades grades) |
| `GET` | `/students/{id}/grades` | List student's grades (`semester`, `assessment_type`, `min_score`) |
| `GET` | `/students/{id}/average` | Student `average`, `weighted_average`, `min`, `max`, `total_credits`, `performance_level` |
| `POST` | `/students/statistics/batch` | Async concurrent HTTPX batch statistics (`Task` + `gather` + `Semaphore` + `retry`) |
| `POST` | `/subjects` | Create a new academic subject (`code`, `name`, `credits`) |
| `GET` | `/subjects` | List all subjects |
| `GET` | `/subjects/{id}` | Get subject by ID |
| `GET` | `/subjects/{id}/statistics` | Subject grade statistics (`count`, `average`, `minimum`, `maximum`) |
| `POST` | `/grades` | Assign a grade (`0..100`) to a student |
| `POST` | `/grades/batch` | Transactional ACID batch grade assignment |
| `GET` | `/grades` | Filter grades by student, subject, semester, type, `min_score`, `max_score` |
| `PATCH` | `/grades/{id}` | Update grade score, semester, or assessment type |
| `DELETE` | `/grades/{id}` | Delete grade by ID |
| `GET` | `/statistics/overall` | Global grade statistics across the database |
| `POST` | `/analytics/vectorized` | NumPy vectorized `average/min/max/dispersion/std` & threshold count |

---

## Testing & Quality Control

```bash
# Lint & formatting check
ruff check .
ruff format --check .

# Strict static type checking
mypy src

# Test suite with branch coverage (>= 85% required)
pytest -v --cov=grade_service --cov-report=term-missing --cov-fail-under=85
```

---

## Project Structure

```text
Lab_10/
├── .github/
│   └── workflows/
│       └── ci.yml                  # Automated CI/CD pipeline
├── migrations/                     # Alembic schema migrations
│   ├── versions/
│   │   ├── 0001_initial_schema.py
│   │   └── 0002_add_semester_and_assessment_type.py
│   ├── env.py
│   └── script.py.mako
├── report/
│   ├── Lab_10_Report.docx          # Full laboratory report (DOCX)
│   └── screenshots/                # Verification screenshots
├── src/
│   └── grade_service/
│       ├── __init__.py
│       ├── py.typed
│       ├── analytics.py            # NumPy vectorization, LRU cache, parallel CSV I/O
│       ├── api.py                  # FastAPI REST endpoints & /health
│       ├── config.py               # Pydantic Settings environment config
│       ├── database.py             # SQLAlchemy 2.0 Engine, SessionLocal, UnitOfWork
│       ├── db_api.py               # Parameterized SQLite DB-API queries
│       ├── exceptions.py           # Domain exception hierarchy
│       ├── external_api.py         # Async HTTPX client with Semaphore & retry
│       ├── logging_config.py       # Production logging setup
│       ├── main.py                 # CLI entrypoint (`grade-service`)
│       ├── models.py               # Student, Subject, Grade ORM models
│       ├── repositories.py         # Generic & domain repositories
│       ├── schemas.py              # Pydantic v2 validation schemas
│       └── services.py             # GradingService, ACID batch, cache invalidation
├── tests/
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_config.py
│   ├── test_repositories.py
│   └── test_services_and_analytics.py
├── .dockerignore
├── .env.example
├── .gitignore
├── alembic.ini
├── CHANGELOG.md
├── docker-compose.yml
├── Dockerfile
├── LICENSE
├── pyproject.toml
└── README.md
```

---

## Defense Demonstration Scenario (Variant 7)

1. **Quality & Packaging**:
   ```bash
   ruff check . && ruff format --check . && mypy src
   pytest -v --cov=grade_service
   python -m build
   ```
2. **Docker Build & Container Run**:
   ```bash
   docker build -t grade-service:1.0.0 .
   docker run -d --name grade-demo -p 8000:8000 -e ENVIRONMENT=production grade-service:1.0.0
   ```
3. **Verify Health & Domain Endpoints**:
   ```bash
   curl http://localhost:8000/health
   curl -X POST http://localhost:8000/students -H "Content-Type: application/json" \
     -d '{"full_name":"Коваленко Анна Сергіївна","group_name":"ПІ-21","email":"anna@univ.ua"}'
   curl -X POST http://localhost:8000/subjects -H "Content-Type: application/json" \
     -d '{"code":"CS-101","name":"Програмування на Python","credits":5}'
   curl -X POST http://localhost:8000/grades -H "Content-Type: application/json" \
     -d '{"student_id":1,"subject_id":1,"score":95.0,"semester":1,"assessment_type":"exam"}'
   curl http://localhost:8000/students/1/average
   curl "http://localhost:8000/students?min_average=85"
   docker stop grade-demo && docker rm grade-demo
   ```

---

## Author

- **Nazar Potseluiko** — Variant 7 (*Student Grading System*)
