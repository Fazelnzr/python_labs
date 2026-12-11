# ЗВІТ З ЛАБОРАТОРНОЇ РОБОТИ №8

**Дисципліна:** «Професійний Python»  
**Тема:** Мережеве та асинхронне програмування. REST API  
**Виконав:** студент Назар Поцелуйко  
**Індивідуальний варіант:** Варіант 7 — Система оцінювання студентів (`students`, `subjects`, `grades`)  

---

## 1. Мета роботи

Ознайомитися з основами мережевого програмування у Python, принципами роботи протоколу HTTP, архітектурним стилем REST та форматом JSON. Навчитися створювати REST API за допомогою `FastAPI`, описувати та перевіряти структуру даних за допомогою `Pydantic v2`, використовувати асинхронне програмування `async`/`await` та `asyncio`, виконувати декілька операцій паралельно за допомогою `asyncio.Task` і `asyncio.gather()`, встановлювати обмеження часу виконання операцій (`timeout`), реалізовувати повторні спроби запитів (`retry`) та обмежувати кількість одночасних операцій за допомогою `asyncio.Semaphore`. Інтегрувати REST API з `persistence layer` попередньої лабораторної роботи №7 (`SQLAlchemy 2.0` + `SQLite` + `Repository` + `Service Layer`) та створити автоматизовані API-тести (`pytest`, `TestClient`, `httpx.AsyncClient`).

---

## 2. Постановка задачі (Варіант №7)

Індивідуальний варіант №7 — **«Система оцінювання студентів»**:
- **Ресурси:** `students`, `subjects`, `grades`.
- **Обов'язкові Endpoints:**
  - `POST /students`
  - `POST /subjects`
  - `POST /grades`
  - `GET /students/{id}/grades`
  - `GET /students/{id}/average`
  - `PATCH /grades/{id}`
  - `DELETE /grades/{id}`
  - `GET /students?min_average={value}`
- **Додаткові можливості підвищеної складності:** пагінація (`offset`, `limit`), фільтрація (`group_name`, `name`, `semester`, `assessment_type`, `min_score`), сортування (`sort_by`, `order`), версіонування API (`/api/v1`), власні обробники винятків (`EntityNotFoundError -> 404`, `DuplicateEntityError -> 409`, `InvalidGradeError -> 422`), `Dependency Injection`, фонові задачі аудиту (`BackgroundTasks`), транзакційний пакетний endpoint `POST /grades/batch`, керування життєвим циклом `httpx.AsyncClient` через `lifespan`, експоненційна затримка (`exponential backoff`) у `retry` та асинхронний пакетний endpoint `POST /students/statistics/batch`.
- **Асинхронне завдання:** паралельно отримувати академічну статистику декількох студентів із `asyncio.Task`, `asyncio.gather()`, `asyncio.Semaphore`, `timeout`, `retry` та `httpx.AsyncClient`.

---

## 3. Таблиця основних Endpoints REST API

| Метод | URL | Статус-коди | Опис |
|---|---|---|---|
| `GET` | `/` | `200` | Перевірка працездатності REST API |
| `POST` | `/students` | `201, 409, 422` | Створення студента |
| `GET` | `/students?min_average={value}` | `200, 422` | Пошук студентів із середнім балом `>= value`, фільтрація за групою/ПІБ, сортування, пагінація |
| `GET` | `/students/{student_id}` | `200, 404` | Отримання студента за ID |
| `PATCH` | `/students/{student_id}` | `200, 404, 409` | Часткове оновлення даних студента |
| `DELETE` | `/students/{student_id}` | `204, 404` | Каскадне видалення студента та його оцінок |
| `GET` | `/students/{student_id}/grades` | `200, 404` | Оцінки студента (з фільтрами `semester`, `assessment_type`, `min_score`) |
| `GET` | `/students/{student_id}/average` | `200, 404` | Академічна статистика студента (`AVG`, `weighted AVG`, `MIN`, `MAX`, кредити, рівень успішності) |
| `POST` | `/students/statistics/batch` | `200, 404, 502, 504` | Паралельне завантаження статистики студентів через `HTTPX` + `Task` + `gather` + `Semaphore` + `timeout` + `retry` |
| `POST` | `/subjects` | `201, 409, 422` | Створення навчальної дисципліни |
| `GET` | `/subjects` | `200` | Список навчальних дисциплін |
| `GET` | `/subjects/{subject_id}/statistics` | `200, 404` | Статистика оцінок з дисципліни |
| `POST` | `/grades` | `201, 404, 422` | Виставлення оцінки студенту + фоновий аудит |
| `POST` | `/grades/batch` | `201, 404, 422` | Транзакційне пакетне виставлення оцінок (`commit` / `rollback`) |
| `GET` | `/grades` | `200` | Фільтрація журналу оцінок |
| `PATCH` | `/grades/{grade_id}` | `200, 400, 404, 422` | Редагування бала, семестру або типу контролю оцінки |
| `DELETE` | `/grades/{grade_id}` | `204, 404` | Видалення оцінки |
| `GET` | `/statistics/overall` | `200` | Загальна статистика оцінок по всій БД |

---

## 4. Результати виконання автоматизованих тестів (`pytest -v`)

```text
============================= test session starts =============================
platform win32 -- Python 3.12.7, pytest-9.2.0, pluggy-1.7.0
collected 25 items

tests/test_api.py::test_root_and_openapi_metadata PASSED                 [  4%]
tests/test_api.py::test_full_variant7_rest_lifecycle PASSED              [  8%]
tests/test_api.py::test_secondary_endpoints_and_validation_errors PASSED [ 12%]
tests/test_api.py::test_custom_exception_handlers_and_session_generator PASSED [ 16%]
tests/test_api.py::test_async_batch_statistics_endpoint_with_httpx PASSED [ 20%]
tests/test_api.py::test_semaphore_concurrency_retry_and_timeout_logic PASSED [ 24%]
tests/test_api.py::test_batch_endpoint_error_mappings PASSED             [ 28%]
tests/test_repositories.py::test_student_crud_and_pagination PASSED      [ 32%]
tests/test_repositories.py::test_subject_crud_and_unique_constraints PASSED [ 36%]
tests/test_repositories.py::test_grade_crud_and_complex_filters PASSED   [ 40%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[95.0-A-True] PASSED [ 44%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[85.0-B-True] PASSED [ 48%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[75.0-C-True] PASSED [ 52%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[65.0-D-True] PASSED [ 56%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[60.0-E-True] PASSED [ 60%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[45.0-FX-False] PASSED [ 64%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[20.0-F-False] PASSED [ 68%]
tests/test_repositories.py::test_validation_and_database_constraints PASSED [ 72%]
tests/test_repositories.py::test_cascade_delete_student_removes_grades PASSED [ 76%]
tests/test_repositories.py::test_sql_aggregates_sorting_and_threshold_search PASSED [ 80%]
tests/test_repositories.py::test_empty_database_statistics PASSED        [ 84%]
tests/test_repositories.py::test_batch_transaction_commit_and_rollback PASSED [ 88%]
tests/test_repositories.py::test_db_api_parameterized_queries_and_sql_injection_safety PASSED [ 92%]
tests/test_repositories.py::test_raw_sql_table_creation_and_unit_of_work PASSED [ 96%]
tests/test_repositories.py::test_run_demo_and_optional_branches PASSED   [100%]

Name                          Stmts   Miss Branch BrPart  Cover   Missing
-------------------------------------------------------------------------
src\grading\__init__.py           9      0      0      0   100%
src\grading\api.py              188      0     40      0   100%
src\grading\database.py          43      1     10      4    91%
src\grading\db_api.py            46      0     12      0   100%
src\grading\exceptions.py         8      0      0      0   100%
src\grading\external_api.py      51      1     20      1    97%
src\grading\main.py              80      1      8      1    98%
src\grading\models.py            90      0     28      0   100%
src\grading\repositories.py     144      0     38      0   100%
src\grading\schemas.py          114      3      8      3    95%
src\grading\services.py          95      0     22      0   100%
-------------------------------------------------------------------------
TOTAL                           868      6    186      9    99%
Required test coverage of 90.0% reached. Total coverage: 98.58%
======================= 25 passed in 3.16s ========================
```

Повний оформлений звіт з усіма лістингами коду, скріншотами та відповідями на 50 контрольних запитань знаходиться у файлі `report/Lab_08_Report.docx`.
