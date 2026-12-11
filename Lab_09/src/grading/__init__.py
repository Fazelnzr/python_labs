"""Лабораторна робота №9 (Варіант 7): Паралельність, багатопроцесність та оптимізація — Система оцінювання студентів.

Використовує лінивий імпорт (PEP 562 `__getattr__`) важких веб/ORM-залежностей (FastAPI, SQLAlchemy, HTTPX),
щоб дочірні процеси `multiprocessing` / `ProcessPoolExecutor` у Windows запускалися без зайвого overhead.
"""

from __future__ import annotations

import importlib
from typing import Any

_SYMBOL_TO_MODULE: dict[str, str] = {
    # analytics
    "CachedAcademicStatistics": "grading.analytics",
    "GradeDataset": "grading.analytics",
    "aggregate_entities_python": "grading.analytics",
    "analyze_grades_numpy": "grading.analytics",
    "analyze_grades_python": "grading.analytics",
    "cached_ects_grade": "grading.analytics",
    "compute_quality_index_python": "grading.analytics",
    "generate_grade_dataset": "grading.analytics",
    "generate_grades": "grading.analytics",
    "grade_quality_score": "grading.analytics",
    "statistics_numpy": "grading.analytics",
    "statistics_python": "grading.analytics",
    # parallel
    "analyze_grades_multiprocessing_manual": "grading.parallel",
    "analyze_grades_processpool": "grading.parallel",
    "analyze_grades_threading_manual": "grading.parallel",
    "analyze_grades_threadpool": "grading.parallel",
    "demonstrate_race_condition_and_lock": "grading.parallel",
    "export_grade_csv_files": "grading.parallel",
    "import_grade_files_sequential": "grading.parallel",
    "import_grade_files_threadpool": "grading.parallel",
    # profiling
    "compare_python_vs_numpy_memory": "grading.profiling",
    "measure_with_perf_counter": "grading.profiling",
    "measure_with_timeit": "grading.profiling",
    "profile_memory_with_tracemalloc": "grading.profiling",
    "profile_with_cprofile": "grading.profiling",
    "run_full_profiling_report": "grading.profiling",
    # exceptions & models
    "DuplicateEntityError": "grading.exceptions",
    "EntityNotFoundError": "grading.exceptions",
    "GradingDatabaseError": "grading.exceptions",
    "InvalidGradeError": "grading.exceptions",
    "Base": "grading.models",
    "Grade": "grading.models",
    "Student": "grading.models",
    "Subject": "grading.models",
    "validate_grade_score": "grading.models",
    # database & db_api
    "DATABASE_URL": "grading.database",
    "SessionLocal": "grading.database",
    "UnitOfWork": "grading.database",
    "create_sqlite_engine": "grading.database",
    "engine": "grading.database",
    "init_db": "grading.database",
    "create_tables_sql": "grading.db_api",
    "find_grades_by_student_or_subject": "grading.db_api",
    "get_raw_sql_aggregates": "grading.db_api",
    # repositories & services
    "GenericRepository": "grading.repositories",
    "GradeRepository": "grading.repositories",
    "StudentRepository": "grading.repositories",
    "SubjectRepository": "grading.repositories",
    "GradingService": "grading.services",
    "assign_grades_batch": "grading.services",
    "classify_performance": "grading.services",
    # api & external_api
    "app": "grading.api",
    "get_session": "grading.api",
    "fetch_many_student_statistics": "grading.external_api",
    "fetch_student_average": "grading.external_api",
    "fetch_with_retry": "grading.external_api",
}

__all__ = sorted(_SYMBOL_TO_MODULE.keys())


def __getattr__(name: str) -> Any:
    module_name = _SYMBOL_TO_MODULE.get(name)
    if module_name is None:
        raise AttributeError(f"module 'grading' has no attribute {name!r}")
    module = importlib.import_module(module_name)
    value = getattr(module, name)
    globals()[name] = value
    return value
