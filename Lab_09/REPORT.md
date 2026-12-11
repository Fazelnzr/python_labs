# ЗВІТ З ЛАБОРАТОРНОЇ РОБОТИ №9

**Дисципліна:** «Професійний Python»  
**Тема:** Паралельність, багатопроцесність та оптимізація  
**Виконав:** студент Назар Поцелуйко  
**Індивідуальний варіант:** Варіант 7 — Система оцінювання студентів (`1 000 000+` оцінок)  

---

## 1. Мета роботи

Експериментально дослідити продуктивність системи оцінювання студентів Варіанта 7 на великих наборах даних (`10 000`, `100 000`, `1 000 000` оцінок), виявити вузькі місця за допомогою `cProfile` та `tracemalloc`, порівняти `Python loops`, `threading` / `ThreadPoolExecutor`, `multiprocessing` / `ProcessPoolExecutor`, векторизацію `NumPy` та кешування `@lru_cache` із `cache invalidation`.

---

## 2. Основні експериментальні результати (5 повторів)

| Dataset | Method | Workers | Mean, s | Peak Memory, MB | Speedup |
|---:|---|---:|---:|---:|---:|
| 10,000 | Sequential | 1 | 0.0180 | 0.96 | 1.00× |
| 10,000 | Threads | 4 | 0.0403 | 3.23 | 0.45× |
| 10,000 | Processes | 4 | 0.0290 | 8.00 | 0.62× |
| 10,000 | NumPy | — | 0.0046 | 1.61 | 3.91× |
| 10,000 | NumPy (native) | — | 0.0032 | 1.46 | 5.66× |
| 100,000 | Sequential | 1 | 0.1733 | 1.14 | 1.00× |
| 100,000 | Threads | 4 | 0.2202 | 6.33 | 0.79× |
| 100,000 | Processes | 4 | 0.1034 | 9.80 | 1.68× |
| 100,000 | NumPy | — | 0.0428 | 5.07 | 4.05× |
| 100,000 | NumPy (native) | — | 0.0334 | 3.54 | 5.19× |
| 1,000,000 | Sequential | 1 | 3.8172 | 1.14 | 1.00× |
| 1,000,000 | Threads | 4 | 4.1756 | 20.09 | 0.91× |
| 1,000,000 | Processes | 4 | 0.9505 | 25.47 | 4.02× |
| 1,000,000 | NumPy | — | 0.7609 | 46.16 | 5.02× |
| 1,000,000 | NumPy (native) | — | 0.5691 | 30.90 | 6.71× |

- **Масштабування ProcessPoolExecutor (1 000 000 оцінок):** найкращий результат при `workers=8` — `0.6599 с` (`5.78×`).
- **I/O-bound імпорт 32 CSV-файлів оцінок (`ThreadPoolExecutor`):** прискорення `4.35×` (`0.1793 с`).
- **Економія пам'яті (`tracemalloc`, 1 000 000 записів):** Python lists `76.01 MB` -> NumPy arrays `19.07 MB` (`3.98×` менше).
- **Кешування `@lru_cache` статистики студента:** Cold `79.402 мс` -> Warm `0.00075 мс` (`106153×`), з автоматичним `cache invalidation` після додавання або редагування оцінки.

---

## 3. Результати виконання автоматизованих тестів (`pytest -v`)

```text
============================= test session starts =============================
platform win32 -- Python 3.12.7, pytest-8.4.2, pluggy-1.6.0 -- C:\Users\Назар\AppData\Local\Programs\Python\Python312\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Назар\Desktop\Lab_9
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.12.0, asyncio-1.5.0, cov-7.1.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collecting ... collected 34 items

tests/test_api.py::test_root_and_openapi_metadata PASSED                 [  2%]
tests/test_api.py::test_full_variant7_rest_lifecycle PASSED              [  5%]
tests/test_api.py::test_secondary_endpoints_and_validation_errors PASSED [  8%]
tests/test_api.py::test_custom_exception_handlers_and_session_generator PASSED [ 11%]
tests/test_api.py::test_async_batch_statistics_endpoint_with_httpx PASSED [ 14%]
tests/test_api.py::test_semaphore_concurrency_retry_and_timeout_logic PASSED [ 17%]
tests/test_api.py::test_batch_endpoint_error_mappings PASSED             [ 20%]
tests/test_parallel.py::test_numpy_statistics_matches_python PASSED      [ 23%]
tests/test_parallel.py::test_generate_grades_and_validation PASSED       [ 26%]
tests/test_parallel.py::test_all_parallel_and_numpy_implementations_produce_identical_results PASSED [ 29%]
tests/test_parallel.py::test_empty_dataset_handling PASSED               [ 32%]
tests/test_parallel.py::test_io_bound_parallel_grade_files_import PASSED [ 35%]
tests/test_parallel.py::test_synchronization_lock_prevents_race_condition PASSED [ 38%]
tests/test_parallel.py::test_caching_and_invalidation_after_grade_change PASSED [ 41%]
tests/test_parallel.py::test_profiling_tools_cprofile_timeit_and_tracemalloc PASSED [ 44%]
tests/test_parallel.py::test_benchmark_utilities PASSED                  [ 47%]
tests/test_repositories.py::test_student_crud_and_pagination PASSED      [ 50%]
tests/test_repositories.py::test_subject_crud_and_unique_constraints PASSED [ 52%]
tests/test_repositories.py::test_grade_crud_and_complex_filters PASSED   [ 55%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[95.0-A-True] PASSED [ 58%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[85.0-B-True] PASSED [ 61%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[75.0-C-True] PASSED [ 64%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[65.0-D-True] PASSED [ 67%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[60.0-E-True] PASSED [ 70%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[45.0-FX-False] PASSED [ 73%]
tests/test_repositories.py::test_grade_ects_scale_and_boundaries[20.0-F-False] PASSED [ 76%]
tests/test_repositories.py::test_validation_and_database_constraints PASSED [ 79%]
tests/test_repositories.py::test_cascade_delete_student_removes_grades PASSED [ 82%]
tests/test_repositories.py::test_sql_aggregates_sorting_and_threshold_search PASSED [ 85%]
tests/test_repositories.py::test_empty_database_statistics PASSED        [ 88%]
tests/test_repositories.py::test_batch_transaction_commit_and_rollback PASSED [ 91%]
tests/test_repositories.py::test_db_api_parameterized_queries_and_sql_injection_safety PASSED [ 94%]
tests/test_repositories.py::test_raw_sql_table_creation_and_unit_of_work PASSED [ 97%]
tests/test_repositories.py::test_run_demo_and_optional_branches PASSED   [100%]

============================== warnings summary ===============================
tests/test_api.py::test_custom_exception_handlers_and_session_generator
tests/test_api.py::test_custom_exception_handlers_and_session_generator
  C:\Users\Назар\AppData\Local\Programs\Python\Python312\Lib\site-packages\starlette\_exception_handler.py:59: DeprecationWarning: 'HTTP_422_UNPROCESSABLE_ENTITY' is deprecated. Use 'HTTP_422_UNPROCESSABLE_CONTENT' instead.
    response = await handler(conn, exc)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=============================== tests coverage ================================
_______________ coverage: platform win32, python 3.12.7-final-0 _______________

Name                          Stmts   Miss Branch BrPart  Cover   Missing
-------------------------------------------------------------------------
src\grading\__init__.py          13      0      2      0   100%
src\grading\analytics.py        299     10     82      9    95%   33, 51, 176, 197, 203, 722, 724, 735, 744-745
src\grading\api.py              188      0     40      0   100%
src\grading\database.py          43      1     10      4    91%   24->26, 65, 76->exit, 81->exit
src\grading\db_api.py            46      0     12      0   100%
src\grading\exceptions.py         8      0      0      0   100%
src\grading\external_api.py      51      1     20      1    97%   131
src\grading\main.py             102      1      2      0    99%   198
src\grading\models.py            90      0     28      0   100%
src\grading\parallel.py         307      5     96      7    97%   58, 269->268, 282->280, 370, 415, 459->462, 473, 495
src\grading\profiling.py         63      2      4      2    94%   174, 231->239, 283
src\grading\repositories.py     144      0     38      0   100%
src\grading\schemas.py          114      3      8      3    95%   70, 73, 148
src\grading\services.py          95      0     22      0   100%
-------------------------------------------------------------------------
TOTAL                          1563     23    364     26    97%
Required test coverage of 90.0% reached. Total coverage: 97.46%
======================= 34 passed, 2 warnings in 13.95s =======================
```

Повний оформлений звіт з усіма таблицями, графіками, лістингами коду, аналізом експерименту та відповідями на всі 60 контрольних запитань знаходиться у файлі `report/Lab_09_Report.docx`.
