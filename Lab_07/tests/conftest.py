"""Фікстури pytest для ізольованого інтеграційного тестування persistence layer (SQLite)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from grading.database import create_sqlite_engine
from grading.models import Base, Student, Subject
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.services import assign_grades_batch


@pytest.fixture
def session() -> Iterator[Session]:
    """Створює окрему тестову in-memory базу даних SQLite для кожного тесту з PRAGMA foreign_keys=ON."""
    engine = create_sqlite_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with TestSession() as test_session:
        yield test_session

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_file_session(tmp_path: Path) -> Iterator[tuple[Path, Session]]:
    """Створює окрему файлову тестову БД SQLite у tmp_path для інтеграційних тестів DB-API + ORM."""
    db_path = tmp_path / "test_grading.db"
    engine = create_sqlite_engine(f"sqlite:///{db_path}", echo=False)
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with TestSession() as test_session:
        yield db_path, test_session

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def seeded_session(session: Session) -> tuple[Session, dict[str, Student], dict[str, Subject]]:
    """Заповнює тестову БД початковими студентами, дисциплінами та оцінками."""
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)

    students = {
        "anna": student_repo.create("Коваленко Анна", "ПІ-21", "anna@univ.ua"),
        "oleh": student_repo.create("Мельник Олег", "ПІ-21", "oleh@univ.ua"),
        "iryna": student_repo.create("Бондар Ірина", "ПІ-22", "iryna@univ.ua"),
        "taras": student_repo.create("Шевченко Тарас", "ПІ-22", "taras@univ.ua"),
    }

    subjects = {
        "python": subject_repo.create("CS-101", "Програмування на Python", credits=5),
        "db": subject_repo.create("CS-102", "Бази даних та SQL", credits=4),
        "algo": subject_repo.create("CS-103", "Алгоритми і структури даних", credits=5),
    }

    assign_grades_batch(
        session,
        [
            {"student_id": students["anna"].id, "subject_id": subjects["python"].id, "score": 95.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": students["anna"].id, "subject_id": subjects["db"].id, "score": 91.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": students["oleh"].id, "subject_id": subjects["python"].id, "score": 82.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": students["oleh"].id, "subject_id": subjects["db"].id, "score": 78.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": students["iryna"].id, "subject_id": subjects["python"].id, "score": 90.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": students["iryna"].id, "subject_id": subjects["algo"].id, "score": 88.0, "semester": 2, "assessment_type": "coursework"},
            {"student_id": students["taras"].id, "subject_id": subjects["python"].id, "score": 55.0, "semester": 1, "assessment_type": "credit"},
        ],
    )

    return session, students, subjects
