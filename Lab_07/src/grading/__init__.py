"""Лабораторна робота №7 (Варіант 7): Система оцінювання студентів із SQLite та SQLAlchemy ORM."""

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
    "assign_grades_batch",
    "create_sqlite_engine",
    "create_tables_sql",
    "engine",
    "find_grades_by_student_or_subject",
    "get_raw_sql_aggregates",
    "init_db",
    "validate_grade_score",
]
