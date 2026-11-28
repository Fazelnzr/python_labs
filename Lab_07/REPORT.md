# ЗВІТ З ЛАБОРАТОРНОЇ РОБОТИ №7

**Дисципліна:** «Професійний Python»  
**Тема:** Робота з базами даних у Python  
**Виконав:** студент Назар Поцелуйко  
**Індивідуальний варіант:** Варіант 7 — Система оцінювання студентів (`Student`, `Subject`, `Grade`)  

---

## 1. Мета роботи

Ознайомитися з основними принципами організації шару зберігання даних (`persistence layer`) у Python-застосунках, навчитися працювати з реляційними базами даних, мовою SQL, СУБД SQLite, стандартом Python DB-API (`sqlite3`), параметризованими запитами, CRUD-операціями, транзакціями, принципами ACID, патерном Repository, SQLAlchemy 2.0 ORM та міграціями бази даних (`Alembic`). Інтегрувати persistence layer у Python-проєкт індивідуального варіанта №7 та перевірити його за допомогою автоматизованих інтеграційних тестів (`pytest`) на окремій тестовій базі даних.

---

## 2. Постановка задачі та опис предметної області (Варіант №7)

Індивідуальний варіант №7 — **«Система оцінювання студентів»**:
1. Продовжити проєкт попередніх лабораторних робіт. Зберігати: ПІБ студента, дисципліну та оцінки.
2. Створити таблиці `students`, `subjects`, `grades` зі зв'язками через зовнішні ключі (`FOREIGN KEY`); реалізувати репозиторії (`StudentRepository`, `SubjectRepository`, `GradeRepository`, `GenericRepository`) для всіх сутностей.
3. Зберегти функції попередніх робіт: обчислення середнього, мінімального і максимального бала, визначення успішності, сортування студентів за середнім балом, пошук студентів із середнім балом вище порога. Додати повний CRUD оцінок, студентів і дисциплін.
4. Через Python DB-API (`sqlite3`) реалізувати параметризований вибір оцінок студента та/або дисципліни. Використати SQL-функції `AVG()`, `MIN()`, `MAX()`, `COUNT()`.
5. Транзакційна операція: пакетне виставлення оцінок (`assign_grades_batch`) із `commit()` та автоматичним `rollback()` при некоректній оцінці або відсутності сутності.
6. Міграція Alembic: додати поля `semester` та `assessment_type` до таблиці `grades`.
7. Integration tests: перевірити CRUD, обмеження оцінки (`CHECK`, `UNIQUE`, `FOREIGN KEY`), агрегації, пошук вище порога та відкат транзакції (`rollback`) на окремій тестовій базі даних.

---

## 3. Структура проєкту (`src-layout`)

```text
Lab_07/
├── pyproject.toml
├── alembic.ini
├── README.md
├── REPORT.md
├── .gitignore
├── report/
│   ├── README.md
│   ├── Lab_07_Report.docx
│   └── screenshots/
│       ├── program_output.png
│       ├── pytest_output.png
│       └── sqlite_queries.png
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
│       ├── database.py
│       ├── db_api.py
│       ├── exceptions.py
│       ├── main.py
│       ├── models.py
│       ├── repositories.py
│       └── services.py
└── tests/
    ├── conftest.py
    └── test_repositories.py
```

---

## 4. Схема бази даних, таблиці, Primary Keys та Foreign Keys

```mermaid
erDiagram
    STUDENTS ||--o{ GRADES : "has (1:N, ON DELETE CASCADE)"
    SUBJECTS ||--o{ GRADES : "includes (1:N, ON DELETE CASCADE)"

    STUDENTS {
        int id PK "PRIMARY KEY AUTOINCREMENT"
        string full_name "NOT NULL"
        string group_name "NOT NULL DEFAULT 'ПІ-21'"
        string email "UNIQUE, NULL"
    }

    SUBJECTS {
        int id PK "PRIMARY KEY AUTOINCREMENT"
        string code "NOT NULL, UNIQUE"
        string name "NOT NULL, UNIQUE"
        int credits "NOT NULL, CHECK (credits > 0)"
    }

    GRADES {
        int id PK "PRIMARY KEY AUTOINCREMENT"
        int student_id FK "FOREIGN KEY -> students(id)"
        int subject_id FK "FOREIGN KEY -> subjects(id)"
        float score "NOT NULL, CHECK (0.0 <= score <= 100.0)"
        int semester "DEFAULT 1, CHECK (1 <= semester <= 12)"
        string assessment_type "DEFAULT 'exam'"
    }
```

### Опис таблиць та полів:
| Таблиця | Поле | Тип SQL / ORM | Обмеження (Constraints) | Опис |
|---|---|---|---|---|
| `students` | `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Первинний ключ студента |
| `students` | `full_name` | `VARCHAR(150)` | `NOT NULL` | ПІБ студента |
| `students` | `group_name` | `VARCHAR(50)` | `NOT NULL DEFAULT 'ПІ-21'` | Академічна група |
| `students` | `email` | `VARCHAR(255)` | `UNIQUE, NULL` | Електронна пошта |
| `subjects` | `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Первинний ключ дисципліни |
| `subjects` | `code` | `VARCHAR(30)` | `NOT NULL, UNIQUE` | Шифр дисципліни (`CS-101`) |
| `subjects` | `name` | `VARCHAR(150)` | `NOT NULL, UNIQUE` | Назва навчальної дисципліни |
| `subjects` | `credits` | `INTEGER` | `NOT NULL, CHECK (credits > 0)` | Кількість кредитів ECTS |
| `grades` | `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Первинний ключ оцінки |
| `grades` | `student_id` | `INTEGER` | `NOT NULL, FOREIGN KEY REFERENCES students(id) ON DELETE CASCADE` | Зовнішній ключ на студента |
| `grades` | `subject_id` | `INTEGER` | `NOT NULL, FOREIGN KEY REFERENCES subjects(id) ON DELETE CASCADE` | Зовнішній ключ на дисципліну |
| `grades` | `score` | `FLOAT` | `NOT NULL, CHECK (score >= 0.0 AND score <= 100.0)` | Бал за 100-бальною шкалою |
| `grades` | `semester` | `INTEGER` | `NULL, DEFAULT 1, CHECK (semester >= 1 AND semester <= 12)` | Номер семестру (додано міграцією) |
| `grades` | `assessment_type` | `VARCHAR(50)` | `NULL, DEFAULT 'exam'` | Вид контролю (`exam`, `credit`, `coursework`, `retake`) |

---

## 5. SQL-команди створення таблиць та Parameterized Queries (Python DB-API)

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    group_name TEXT NOT NULL DEFAULT 'ПІ-21',
    email TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    credits INTEGER NOT NULL DEFAULT 4 CHECK (credits > 0)
);

CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    score REAL NOT NULL CHECK (score >= 0.0 AND score <= 100.0),
    semester INTEGER DEFAULT 1 CHECK (semester >= 1 AND semester <= 12),
    assessment_type TEXT DEFAULT 'exam',
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);
```

Параметризований вибір оцінок студента та/або дисципліни через `sqlite3` (`src/grading/db_api.py`):

```python
with closing(sqlite3.connect(str(database_path))) as connection:
    connection.row_factory = sqlite3.Row
    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT
            grades.id,
            students.full_name,
            students.group_name,
            subjects.code AS subject_code,
            subjects.name AS subject_name,
            grades.score,
            grades.semester,
            grades.assessment_type
        FROM grades
        JOIN students ON grades.student_id = students.id
        JOIN subjects ON grades.subject_id = subjects.id
        WHERE students.full_name = ?
        ORDER BY grades.score DESC, grades.id ASC
        """,
        (student_name,),
    )
    rows = cursor.fetchall()
```

---

## 6. Транзакції, `commit()`, `rollback()` та принципи ACID

Функція `assign_grades_batch(session, entries)` (`src/grading/services.py`) виконує пакетне виставлення оцінок в одній транзакції:
- **Atomicity (Атомарність):** якщо всі записи пакета валідні, викликається `session.commit()`. Якщо хоча б одна оцінка в пакеті некоректна (наприклад, `145.0` або `-10.0`) чи вказано неіснуючий `student_id`/`subject_id`, у блоці `except` виконується `session.rollback()`, і жодна оцінка з пакета не залишається в БД.
- **Consistency (Узгодженість):** БД завжди переходить із одного узгодженого стану в інший завдяки `CHECK` обмеженням (`0.0 <= score <= 100.0`, `credits > 0`), `UNIQUE` ключам, `PRAGMA foreign_keys = ON` та ORM-валідаторам `@validates`.
- **Isolation (Ізольованість):** кожна транзакція виконується в окремій сесії `SessionLocal` з `autoflush=False`, тому проміжні незбережені зміни не впливають на інші запити до моменту `commit()`.
- **Durability (Довговічність):** після виклику `session.commit()` СУБД SQLite гарантовано фіксує зміни у файлі бази даних на диску.

---

## 7. Міграція Alembic

Міграція `migrations/versions/0002_add_semester_and_assessment_type.py` додає поля `semester` та `assessment_type` до таблиці `grades`:

```python
def upgrade() -> None:
    with op.batch_alter_table("grades", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("semester", sa.Integer(), nullable=True, server_default="1")
        )
        batch_op.add_column(
            sa.Column("assessment_type", sa.String(length=50), nullable=True, server_default="exam")
        )


def downgrade() -> None:
    with op.batch_alter_table("grades", schema=None) as batch_op:
        batch_op.drop_column("assessment_type")
        batch_op.drop_column("semester")
```

---

## 8. Результат запуску `pytest -v`

```text
============================= test session starts =============================
platform win32 -- Python 3.12.7, pytest-8.4.2, pluggy-1.6.0
collected 18 items

tests/test_repositories.py::test_student_crud_and_pagination PASSED                        [  5%]
tests/test_repositories.py::test_subject_crud_and_unique_constraints PASSED                [ 11%]
tests/test_repositories.py::test_grade_crud_and_complex_filters PASSED                     [ 16%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[95.0-A-True] PASSED       [ 22%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[85.0-B-True] PASSED       [ 27%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[75.0-C-True] PASSED       [ 33%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[65.0-D-True] PASSED       [ 38%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[60.0-E-True] PASSED       [ 44%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[45.0-FX-False] PASSED     [ 50%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[20.0-F-False] PASSED      [ 55%]
tests/test_repositories.py::test_validation_and_database_constraints PASSED                [ 61%]
tests/test_repositories.py::test_cascade_delete_student_removes_grades PASSED              [ 66%]
tests/test_repositories.py::test_sql_aggregates_sorting_and_threshold_search PASSED        [ 72%]
tests/test_repositories.py::test_empty_database_statistics PASSED                          [ 77%]
tests/test_repositories.py::test_batch_transaction_commit_and_rollback PASSED              [ 83%]
tests/test_repositories.py::test_db_api_parameterized_queries_and_sql_injection_safety PASSED [ 88%]
tests/test_repositories.py::test_raw_sql_table_creation_and_unit_of_work PASSED            [ 94%]
tests/test_repositories.py::test_run_demo_and_optional_branches PASSED                     [100%]

Name                          Stmts   Miss Branch BrPart  Cover   Missing
-------------------------------------------------------------------------
src\grading\__init__.py           7      0      0      0   100%
src\grading\database.py          40      1      8      3    92%   62, 73->exit, 78->exit
src\grading\db_api.py            46      0     12      0   100%
src\grading\exceptions.py         8      0      0      0   100%
src\grading\main.py              64      1      8      1    97%   67->71, 133
src\grading\models.py            90      0     28      0   100%
src\grading\repositories.py     144      0     38      0   100%
src\grading\services.py          95      0     22      0   100%
-------------------------------------------------------------------------
TOTAL                           494      2    116      4    99%
Required test coverage of 90.0% reached. Total coverage: 99.02%
============================= 18 passed in 0.82s ==============================
```

---

## 9. Висновок

У ході виконання лабораторної роботи №7 для Варіанта 7 (Система оцінювання студентів) реалізовано повноцінний шар зберігання даних (`persistence layer`) із використанням СУБД SQLite, стандарту Python DB-API (`sqlite3`), параметризованих запитів, SQLAlchemy 2.0 ORM, патернів `Generic Repository` та `Unit of Work`, транзакційного пакетного виставлення оцінок із підтримкою `commit()`/`rollback()`, міграцій схеми даних `Alembic` та набору з 18 інтеграційних тестів `pytest` на окремій тестовій БД із покриттям коду **99.02%**.
