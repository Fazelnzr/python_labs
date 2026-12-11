"""Лабораторна робота №8 (Варіант 7): Асинхронний REST API системи оцінювання студентів."""

from grading.api import app, get_session
from grading.database import (
    DATABASE_URL,
    SessionLocal,
    UnitOfWork,
    create_sqlite_engine,
    engine,
    init_db,
)
from grading.db_api import (
    create_tables_sql,
    find_grades_by_student_or_subject,
    get_raw_sql_aggregates,
)
from grading.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    GradingDatabaseError,
    InvalidGradeError,
)
from grading.external_api import (
    fetch_many_student_statistics,
    fetch_student_average,
    fetch_with_retry,
)
from grading.models import Base, Grade, Student, Subject, validate_grade_score
from grading.repositories import (
    GenericRepository,
    GradeRepository,
    StudentRepository,
    SubjectRepository,
)
from grading.services import GradingService, assign_grades_batch

__all__ = [
    "DATABASE_URL",
    "Base",
    "DuplicateEntityError",
    "EntityNotFoundError",
    "GenericRepository",
    "Grade",
    "GradeRepository",
    "GradingDatabaseError",
    "GradingService",
    "InvalidGradeError",
    "SessionLocal",
    "Student",
    "StudentRepository",
    "Subject",
    "SubjectRepository",
    "UnitOfWork",
    "app",
    "assign_grades_batch",
    "create_sqlite_engine",
    "create_tables_sql",
    "engine",
    "fetch_many_student_statistics",
    "fetch_student_average",
    "fetch_with_retry",
    "find_grades_by_student_or_subject",
    "get_raw_sql_aggregates",
    "get_session",
    "init_db",
    "validate_grade_score",
]
