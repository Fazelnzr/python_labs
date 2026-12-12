"""Pytest fixtures for isolated SQLite persistence and FastAPI testing."""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from grade_service.api import AUDIT_EVENTS, app, get_session
from grade_service.database import _enable_sqlite_foreign_keys, create_db_engine
from grade_service.models import Base, Student, Subject
from grade_service.repositories import StudentRepository, SubjectRepository
from grade_service.services import STATS_CACHE, assign_grades_batch


@pytest.fixture
def session() -> Iterator[Session]:
    """Provide an isolated in-memory SQLite session with `PRAGMA foreign_keys=ON`."""
    STATS_CACHE.invalidate()
    db_engine = create_engine(
        "sqlite:///:memory:",
        echo=False,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(db_engine, "connect", _enable_sqlite_foreign_keys)
    Base.metadata.create_all(db_engine)
    test_session_factory = sessionmaker(
        bind=db_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with test_session_factory() as test_session:
        yield test_session

    Base.metadata.drop_all(db_engine)
    db_engine.dispose()
    STATS_CACHE.invalidate()


@pytest.fixture
def db_file_session(tmp_path: Path) -> Iterator[tuple[Path, Session]]:
    """Provide a file-backed SQLite database session in `tmp_path`."""
    STATS_CACHE.invalidate()
    db_path = tmp_path / "nested_dir" / "test_grades.db"
    db_engine = create_db_engine(f"sqlite:///{db_path}", echo=False)
    Base.metadata.create_all(db_engine)
    test_session_factory = sessionmaker(
        bind=db_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with test_session_factory() as test_session:
        yield db_path, test_session

    Base.metadata.drop_all(db_engine)
    db_engine.dispose()


@pytest.fixture
def seeded_session(
    session: Session,
) -> tuple[Session, dict[str, Student], dict[str, Subject]]:
    """Populate test database with Variant 7 students, subjects, and grades."""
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
            {
                "student_id": students["anna"].id,
                "subject_id": subjects["python"].id,
                "score": 95.0,
                "semester": 1,
                "assessment_type": "exam",
            },
            {
                "student_id": students["anna"].id,
                "subject_id": subjects["db"].id,
                "score": 91.0,
                "semester": 1,
                "assessment_type": "exam",
            },
            {
                "student_id": students["oleh"].id,
                "subject_id": subjects["python"].id,
                "score": 82.0,
                "semester": 1,
                "assessment_type": "exam",
            },
            {
                "student_id": students["oleh"].id,
                "subject_id": subjects["db"].id,
                "score": 78.0,
                "semester": 1,
                "assessment_type": "exam",
            },
            {
                "student_id": students["iryna"].id,
                "subject_id": subjects["python"].id,
                "score": 90.0,
                "semester": 1,
                "assessment_type": "exam",
            },
            {
                "student_id": students["iryna"].id,
                "subject_id": subjects["algo"].id,
                "score": 88.0,
                "semester": 2,
                "assessment_type": "coursework",
            },
            {
                "student_id": students["taras"].id,
                "subject_id": subjects["python"].id,
                "score": 55.0,
                "semester": 1,
                "assessment_type": "credit",
            },
        ],
    )
    return session, students, subjects


@pytest.fixture
def api_client(session: Session) -> Iterator[TestClient]:
    """Synchronous FastAPI `TestClient` wired to the isolated test session."""
    AUDIT_EVENTS.clear()
    STATS_CACHE.invalidate()

    def _override_get_session() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_session] = _override_get_session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    AUDIT_EVENTS.clear()
    STATS_CACHE.invalidate()


@pytest.fixture
async def async_api_client(session: Session) -> AsyncIterator[AsyncClient]:
    """Async `httpx.AsyncClient` bound to FastAPI via `ASGITransport`."""
    AUDIT_EVENTS.clear()
    STATS_CACHE.invalidate()

    def _override_get_session() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        app.state.http_client = client
        yield client
    app.state.http_client = None
    app.dependency_overrides.clear()
    AUDIT_EVENTS.clear()
    STATS_CACHE.invalidate()
