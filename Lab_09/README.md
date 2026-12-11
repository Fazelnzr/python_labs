# Лабораторна робота №9. Паралельність, багатопроцесність та оптимізація

## Варіант 7 — Система оцінювання студентів (`students`, `subjects`, `grades`)

Продовження індивідуального проєкту Варіанта 7 попередніх лабораторних робіт (`SQLAlchemy 2.0` + `SQLite` + `FastAPI` + `HTTPX`), розширене підсистемою профілювання, багатопоточності, багатопроцесності, векторизації `NumPy` та кешування на наборах даних від **1 000 000 оцінок**.

### Реалізована функціональність ЛР №9
1. **Аналітика та векторизація NumPy (`src/grading/analytics.py`)**:
   - Генерація детермінованих наборів `10 000`, `100 000` та `1 000 000+` оцінок для `5 000` студентів і `20` дисциплін.
   - Baseline на циклах Python та векторизована реалізація `NumPy` (`np.bincount`, `np.minimum.at`, `np.maximum.at`, `np.var`, `np.lexsort`, булева фільтрація): середній бал студентів і дисциплін, `minimum`, `maximum`, `dispersion`, нелінійний індекс якості успішності, рейтинг та `threshold search`.
   - Сервіс `CachedAcademicStatistics` (`@lru_cache`, `@cache`) для повторної статистики студента і дисципліни з автоматичним `cache invalidation` після додавання або зміни оцінки.
2. **Паралельність, багатопроцесність та синхронізація (`src/grading/parallel.py`)**:
   - `threading.Thread` та `ThreadPoolExecutor` для CPU-bound аналітики (демонстрація впливу GIL) і для **I/O-bound паралельного імпорту десятків CSV-файлів оцінок**.
   - Демонстрація `race condition` на спільному лічильнику та її виправлення через `threading.Lock`.
   - `multiprocessing.Process` (`Queue`) та `ProcessPoolExecutor` із компактними типізованими буферами чанків для багатоядерного прискорення.
3. **Профілювання часу та пам'яті (`src/grading/profiling.py`)**:
   - `timeit`, `perf_counter`, `cProfile` + `pstats` (до та після оптимізації, автовизначення bottleneck), `tracemalloc` (пікова пам'ять та порівняння `Python list` проти `NumPy ndarray`).
4. **Фреймворк бенчмарків та графіків (`benchmarks/benchmark.py`, `benchmarks/plot_results.py`)**:
   - Серійні вимірювання (5 повторів) на 3 розмірах датасету, дослідження `1, 2, 4, 8 workers`, автоматичний експорт CSV-таблиць у `benchmarks/results/` та побудова графіків у `report/screenshots/`.
5. **Збережена функціональність попередніх робіт**:
   - Повністю працюють ORM-моделі, репозиторії, сервісний шар, транзакції та асинхронний FastAPI REST API з покриттям тестами понад **95%**.

---

## Структура проєкту

```text
Lab_09/
├── pyproject.toml
├── alembic.ini
├── README.md
├── REPORT.md
├── benchmarks/
│   ├── __init__.py
│   ├── benchmark.py
│   ├── plot_results.py
│   └── results/
│       ├── benchmark_results.csv
│       ├── workers_scaling.csv
│       ├── io_benchmark.csv
│       └── summary.json
├── report/
│   ├── README.md
│   ├── Lab_09_Report.docx
│   └── screenshots/
│       ├── execution_time.png
│       ├── speedup_chart.png
│       ├── io_and_memory.png
│       ├── profiling_terminal.png
│       └── pytest_output.png
├── src/
│   └── grading/
│       ├── __init__.py
│       ├── analytics.py
│       ├── parallel.py
│       ├── profiling.py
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
    ├── test_parallel.py
    └── test_repositories.py
```

---

## Запуск демонстрації, профілювання, бенчмарків і тестів

```powershell
$env:PYTHONPATH = "src;."

# 1. Комплексна демонстрація на 1 000 000 оцінок
python -m grading.main

# 2. Профілювання cProfile + timeit + tracemalloc
python -m grading.profiling

# 3. Повний запуск бенчмарків і генерація графіків
python -m benchmarks.benchmark
python -m benchmarks.plot_results

# 4. Автоматизовані тести з перевіркою покриття
pytest -v --cov=grading --cov-branch --cov-report=term-missing
```
