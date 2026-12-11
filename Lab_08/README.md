# Лабораторна робота №8. Мережеве та асинхронне програмування. REST API

## Варіант 7 — Система оцінювання студентів (`students`, `subjects`, `grades`)

### Мета та реалізована функціональність
1. **Асинхронний REST API на базі FastAPI (`src/grading/api.py`)**:
   - Реалізовано всі обов'язкові endpoints Варіанта 7 та розширені маршрути для повного CRUD і аналітики:
     - `POST /students` — створення студента (`201 Created`);
     - `GET /students?min_average={value}` — список студентів з підтримкою фільтрації за мінімальним середнім балом, групою (`group_name`), пошуком за ПІБ (`name`), сортуванням (`sort_by`, `order`) та пагінацією (`offset`, `limit`);
     - `GET /students/{student_id}`, `PATCH /students/{student_id}`, `DELETE /students/{student_id}` — перегляд, часткове оновлення та каскадне видалення студента;
     - `GET /students/{student_id}/grades` — отримання оцінок студента з фільтрацією за семестром, типом контролю та мінімальним балом;
     - `GET /students/{student_id}/average` — обчислення середнього (`AVG`), середньозваженого за кредитами, мінімального (`MIN`), максимального (`MAX`) бала, суми кредитів та рівня успішності;
     - `POST /students/statistics/batch` — асинхронне паралельне отримання академічної статистики декількох студентів;
     - `POST /subjects`, `GET /subjects`, `GET /subjects/{subject_id}`, `GET /subjects/{subject_id}/statistics` — управління навчальними дисциплінами та їхня статистика;
     - `POST /grades` — виставлення оцінки з фоновим журналюванням (`BackgroundTasks`);
     - `POST /grades/batch` — транзакційне пакетне виставлення оцінок із підтримкою `commit()` та `rollback()` (інтеграція з `Lab_07`);
     - `GET /grades`, `PATCH /grades/{grade_id}`, `DELETE /grades/{grade_id}` — фільтрація, редагування та видалення оцінок;
     - `GET /statistics/overall` — загальна статистика системи оцінювання;
     - версіонування маршрутів за префіксом `/api/v1`.
2. **Pydantic v2 схеми та валідація (`src/grading/schemas.py`)**:
   - Моделі запитів і відповідей (`StudentCreate`, `StudentUpdate`, `StudentResponse`, `StudentWithStatsResponse`, `StudentAcademicStatistics`, `SubjectCreate`, `SubjectResponse`, `GradeCreate`, `GradeUpdate`, `GradeResponse`, `BatchStatisticsRequest`, `BatchStatisticsResponse`, `ErrorResponse`).
   - Перевірка діапазону оцінок `[0.0..100.0]`, семестру `[1..12]`, кредитів `(0..30]`, формату email та непорожніх рядків.
3. **Асинхронне програмування та HTTPX (`src/grading/external_api.py`)**:
   - Використання `async def` / `await`, створення задач через `asyncio.create_task()` (`asyncio.Task`) та конкурентне виконання через `asyncio.gather()`;
   - Обмеження кількості одночасних запитів за допомогою `asyncio.Semaphore`;
   - Контроль часу очікування через `asyncio.wait_for(..., timeout=...)`;
   - Повторні спроби запитів (`retry`) із експоненційною затримкою (`exponential backoff`) при тимчасових помилках `HTTP 5xx`/`429` та `httpx.RequestError`;
   - Керування життєвим циклом `httpx.AsyncClient` через FastAPI `lifespan`.
4. **Інтеграція з Persistence Layer (`Lab_07`)**:
   - Повна взаємодія через `Dependency Injection` (`Depends(get_session)`) із `StudentRepository`, `SubjectRepository`, `GradeRepository`, `GradingService` та базою даних SQLite (`SQLAlchemy 2.0` + `Alembic`).
5. **Автоматизоване тестування (`tests/test_api.py`, `tests/test_repositories.py`)**:
   - 25 автоматизованих тестів (`TestClient`, `httpx.AsyncClient` з `ASGITransport`, `httpx.MockTransport` для перевірки `Semaphore`, `retry` і `timeout`, а також тести репозиторіїв і транзакцій) з покриттям коду понад **98%**.

---

## Структура проєкту (`src-layout`)

```text
Lab_08/
├── pyproject.toml
├── alembic.ini
├── README.md
├── REPORT.md
├── .gitignore
├── report/
│   ├── README.md
│   ├── Lab_08_Report.docx
│   └── screenshots/
│       ├── swagger_ui.png
│       ├── endpoints_execution.png
│       └── pytest_output.png
├── migrations/
│   ├── env.py
│   ├── README
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial_schema.py
│       └── 0002_add_semester_and_assessment_type.py
├── src/
│   └── grading/
│       ├── __init__.py
│       ├── api.py
│       ├── database.py
│       ├── db_api.py
│       ├── exceptions.py
│       ├── external_api.py
│       ├── main.py
│       ├── models.py
│       ├── repositories.py
│       ├── schemas.py
│       └── services.py
└── tests/
    ├── conftest.py
    ├── test_api.py
    └── test_repositories.py
```

---

## Запуск REST API, демонстрації та тестів

```powershell
# 1. Запуск FastAPI сервера (Swagger UI буде доступний на http://127.0.0.1:8000/docs)
$env:PYTHONPATH = "src"
uvicorn grading.api:app --reload

# 2. Запуск демонстраційного сценарію (ORM + Async HTTPX + Task/gather/Semaphore)
python -m grading.main

# 3. Запуск усіх автоматизованих тестів зі звітом покриття
pytest -v --cov=grading --cov-branch --cov-report=term-missing
```
