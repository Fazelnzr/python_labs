# Звіт з лабораторної роботи №10 (Варіант 7)

У цій директорії міститься повний оформлений звіт з лабораторної роботи №10 у форматі Microsoft Word (`.docx`):

- `Lab_10_Report.docx` — повний звіт з лабораторної роботи №10 («Production Python: Docker, CI/CD та захист проєкту», Варіант 7 — Система оцінювання студентів, пакет `grade-service` / `grade_service`), що охоплює всі 35 обов'язкових пунктів розділу 94 методичних вказівок:
  - титульну сторінку, тему, мету роботи, індивідуальний варіант №7 та опис еволюції проєкту (`Lab_01` → `Lab_10`);
  - фінальну `src`-layout структуру проєкту, `pyproject.toml`, package metadata, результати збірки `wheel` і `sdist` та перевірку у чистому віртуальному середовищі;
  - конфігурацію через environment variables (`DATABASE_URL`, `ENVIRONMENT` / `APP_ENV`, `LOG_LEVEL`, `PASSING_THRESHOLD`), `.env.example`, роботу із secrets (`SecretStr`, аудит відсутності секретів у Git/Dockerfile/коді) та `config.py`;
  - multi-stage `Dockerfile` із non-root користувачем `appuser` і `HEALTHCHECK`, `.dockerignore`, `docker-compose.yml`, команди та результати `docker build`, `docker run`, перевірку `GET /health` та Swagger UI (`/docs`);
  - опис та код GitHub Actions CI/CD workflow (`.github/workflows/ci.yml`), результати `ruff check`, `ruff format --check`, `mypy src`, `pytest --cov`, збірки пакета та Docker-образу в CI, скріншот зеленого pipeline;
  - документацію `README.md`, історію логічних Git-комітів, заповнений Production Checklist, вичерпні відповіді на всі **70 контрольних запитань** та висновки.
- `screenshots/` — скріншоти артефактів пакування `dist/`, збірки Docker-образу, запущеного Docker-контейнера й `/health`, інтерактивної документації Swagger UI (`/docs`), перевірок якості (`ruff`, `mypy`, `pytest --cov`) та зеленого CI/CD pipeline у GitHub Actions.
