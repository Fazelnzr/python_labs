# Лабораторна робота №7. Робота з базами даних у Python

## Варіант 7 — Система оцінювання студентів (`Student`, `Subject`, `Grade`)

### Мета та реалізована функціональність
1. **Проєктування реляційної бази даних SQLite (`students`, `subjects`, `grades`)**:
   - Визначено первинні ключі (`PRIMARY KEY AUTOINCREMENT`), зовнішні ключі (`FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE`, `FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE`), обмеження унікальності (`UNIQUE`) та перевірки цілісності (`CHECK (score >= 0.0 AND score <= 100.0)`, `CHECK (credits > 0)`, `CHECK (semester >= 1 AND semester <= 12)`).
   - Увімкнено примусову перевірку зовнішніх ключів у SQLite (`PRAGMA foreign_keys = ON`) через подію підключення SQLAlchemy Engine.
2. **SQLAlchemy 2.0 ORM (`src/grading/models.py`, `src/grading/database.py`)**:
   - Декларативні моделі `Student`, `Subject`, `Grade` з типізованими полями `Mapped[...]` та `mapped_column(...)`.
   - Двонаправлені зв'язки `relationship(..., back_populates=..., cascade="all, delete-orphan")` (зв'язок `one-to-many` між студентом і його оцінками та між дисципліною і виставленими оцінками).
   - Фабрика сесій `SessionLocal` та контекстний менеджер `UnitOfWork`.
3. **Repository Pattern та Persistence Layer (`src/grading/repositories.py`)**:
   - Узагальнений репозиторій `GenericRepository[ModelT]` (CRUD, підрахунок `COUNT()`, пагінація `offset`/`limit`, перехоплення `IntegrityError`).
   - Спеціалізовані репозиторії `StudentRepository`, `SubjectRepository`, `GradeRepository` з методами пошуку та багатокритеріальної фільтрації.
4. **Сервісний шар та SQL-агрегації (`src/grading/services.py`)**:
   - Збережено та розширено бізнес-логіку попередніх лабораторних робіт Варіанта 7: обчислення середнього (`AVG()`), мінімального (`MIN()`) і максимального (`MAX()`) балів, підрахунок кредитів (`SUM()`), визначення рівня успішності, сортування студентів за середнім балом (`GROUP BY` + `ORDER BY AVG(score)`) та пошук студентів із середнім балом вище порога (`HAVING AVG(score) >= threshold`).
5. **Транзакції та принципи ACID (`assign_grades_batch`)**:
   - Транзакційне пакетне виставлення оцінок із `session.commit()` у разі успіху та повним відкатом `session.rollback()` у разі некоректної оцінки або відсутності студента/дисципліни.
6. **Python DB-API (`src/grading/db_api.py`)**:
   - Параметризований SQL-запит (`WHERE students.full_name = ? AND subjects.name = ?`) із використанням `sqlite3.connect()`, `Cursor`, `JOIN` та агрегатних функцій `COUNT()`, `AVG()`, `MIN()`, `MAX()` із захистом від SQL Injection.
7. **Міграції Alembic (`alembic.ini`, `migrations/`)**:
   - Початкова міграція `0001_initial_schema` та міграція `0002_add_semester_and_type`, яка додає поля `semester` і `assessment_type` до таблиці `grades` (підтримує як `upgrade`, так і `downgrade` у batch-режимі SQLite).
8. **Інтеграційне тестування (`tests/conftest.py`, `tests/test_repositories.py`)**:
   - 18 інтеграційних тестів на окремій ізольованій тестовій базі даних SQLite (`sqlite:///:memory:` та тимчасовий файл `tmp_path`).
   - Покриття коду (**statement + branch coverage**): **99.02%**.

---

## Структура проєкту (`src-layout`)

```text
Lab_07/
├── pyproject.toml
├── alembic.ini
├── README.md
├── REPORT.md
├── .gitignore
├── report/
│   ├── README.md
│   └── Lab_07_Report.docx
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

## Запуск програми, міграцій та тестів

```powershell
# 1. Застосування міграцій Alembic
$env:PYTHONPATH = "src"
python -m alembic upgrade head
python -m alembic current

# 2. Запуск демонстраційного сценарію
python -m grading.main

# 3. Запуск інтеграційних тестів зі звітом про покриття
pytest -v --cov=grading --cov-branch --cov-report=term-missing
```
