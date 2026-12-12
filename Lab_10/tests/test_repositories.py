"""Integration tests for SQLAlchemy persistence layer, repositories, and DB-API."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from grade_service.database import UnitOfWork, create_db_engine, init_db
from grade_service.db_api import (
    create_tables_sql,
    find_grades_by_student_or_subject,
    get_raw_sql_aggregates,
)
from grade_service.exceptions import (
    DuplicateEntityError,
    GradingDatabaseError,
    InvalidGradeError,
)
from grade_service.models import Student, Subject
from grade_service.repositories import GradeRepository, StudentRepository, SubjectRepository
from grade_service.services import assign_grades_batch


@pytest.mark.integration
def test_student_crud_and_pagination(session: Session) -> None:
    """Verify Create, Read, Update, Delete, search, and pagination for `StudentRepository`."""
    repo = StudentRepository(session)

    s1 = repo.create("Коваленко Анна", "ПІ-21", "anna@univ.ua")
    s2 = repo.create("Мельник Олег", "ПІ-21", "oleh@univ.ua")
    s3 = repo.create("Бондар Ірина", "ПІ-22", "iryna@univ.ua")

    assert s1.id is not None
    assert repo.count() == 3

    loaded = repo.get_by_id(s1.id)
    assert loaded is not None
    assert loaded.full_name == "Коваленко Анна"
    assert repr(loaded).startswith("Student(")

    assert len(repo.find_by_name("Мельник")) == 1
    assert len(repo.find_by_group("ПІ-21")) == 2
    assert len(repo.get_all(offset=1, limit=1)) == 1

    updated = repo.update(
        s2.id,
        full_name="Мельник Олег Ігорович",
        group_name="ПІ-22",
        email="oleh.new@univ.ua",
    )
    assert updated is not None
    assert updated.group_name == "ПІ-22"
    assert repo.update(999999, full_name="Неіснуючий") is None

    assert repo.delete(s3.id) is True
    assert repo.delete(999999) is False
    assert repo.count() == 2


@pytest.mark.integration
def test_subject_crud_and_unique_constraints(session: Session) -> None:
    """Verify CRUD and `UNIQUE` constraint enforcement for `SubjectRepository`."""
    repo = SubjectRepository(session)

    sub = repo.create("CS-101", "Програмування на Python", credits=5)
    assert repr(sub).startswith("Subject(")
    assert repo.get_by_code("CS-101") is not None
    assert repo.get_by_name("Програмування на Python") is not None

    updated = repo.update(sub.id, code="CS-101A", name="Поглиблений Python", credits=6)
    assert updated is not None
    assert updated.credits == 6
    assert repo.update(999999, credits=3) is None

    with pytest.raises(DuplicateEntityError):
        repo.create("CS-101A", "Інша назва", credits=4)

    sub2 = repo.create("CS-102", "Бази даних", credits=4)
    with pytest.raises(DuplicateEntityError):
        repo.update(sub2.id, code="CS-101A")

    assert repo.delete(sub2.id) is True


@pytest.mark.integration
@pytest.mark.parametrize(
    ("score", "expected_ects", "expected_passing"),
    [
        (95.0, "A", True),
        (85.0, "B", True),
        (75.0, "C", True),
        (65.0, "D", True),
        (60.0, "E", True),
        (45.0, "FX", False),
        (20.0, "F", False),
    ],
)
def test_grade_ects_scale_and_filters(
    session: Session,
    score: float,
    expected_ects: str,
    expected_passing: bool,
) -> None:
    """Verify ECTS letter grading boundaries and multi-criteria filtering."""
    student = StudentRepository(session).create("Тестовий Студент", "ПІ-21")
    subject = SubjectRepository(session).create("CS-100", "Тестова дисципліна", credits=4)
    grade_repo = GradeRepository(session)
    grade = grade_repo.create(student.id, subject.id, score, semester=1, assessment_type="exam")

    assert grade.ects_letter == expected_ects
    assert grade.is_passing is expected_passing
    assert repr(grade).startswith("Grade(")
    assert len(grade_repo.find_by_subject(subject.id)) == 1

    filtered = grade_repo.filter_grades(
        student_id=student.id,
        subject_id=subject.id,
        semester=1,
        assessment_type="exam",
        min_score=0.0,
        max_score=100.0,
    )
    assert len(filtered) == 1


@pytest.mark.integration
def test_validation_constraints_and_cascade_delete(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
) -> None:
    """Verify domain validations, foreign keys, SQL CHECK constraints, and cascade delete."""
    session, students, subjects = seeded_session
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)
    grade_repo = GradeRepository(session)

    with pytest.raises(DuplicateEntityError):
        student_repo.create("Дублікат", "ПІ-21", "anna@univ.ua")

    with pytest.raises(DuplicateEntityError):
        student_repo.update(students["oleh"].id, email="anna@univ.ua")

    for bad_score in [-0.1, 100.1, True, "90", float("nan"), float("inf")]:
        with pytest.raises(InvalidGradeError):
            grade_repo.create(
                students["anna"].id,
                subjects["python"].id,
                bad_score,  # type: ignore[arg-type]
            )

    with pytest.raises(ValueError, match="Semester"):
        grade_repo.create(students["anna"].id, subjects["python"].id, 85.0, semester=13)
    with pytest.raises(ValueError, match="cannot be empty"):
        student_repo.create("   ", "ПІ-21")
    with pytest.raises(ValueError, match="cannot be empty"):
        subject_repo.create("", "Python")
    with pytest.raises(ValueError, match="credits"):
        subject_repo.create("CS-999", "Bad Credits", credits=0)

    with pytest.raises(GradingDatabaseError):
        grade_repo.create(999999, subjects["python"].id, 88.0)

    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO grades (student_id, subject_id, score, semester, assessment_type) "
                "VALUES (:sid, :subid, 120.0, 1, 'exam')"
            ),
            {"sid": students["anna"].id, "subid": subjects["python"].id},
        )
    session.rollback()

    anna_id = students["anna"].id
    assert len(grade_repo.find_by_student(anna_id)) == 2
    student_repo.delete(anna_id)
    assert len(grade_repo.find_by_student(anna_id)) == 0


@pytest.mark.integration
def test_db_api_and_unit_of_work(
    db_file_session: tuple[Path, Session],
    tmp_path: Path,
) -> None:
    """Verify parameterized DB-API queries, SQL injection safety, and `UnitOfWork`."""
    db_path, session = db_file_session
    anna = StudentRepository(session).create("Коваленко Анна", "ПІ-21")
    py_sub = SubjectRepository(session).create("CS-101", "Програмування на Python", credits=5)
    assign_grades_batch(
        session,
        [{"student_id": anna.id, "subject_id": py_sub.id, "score": 94.0, "semester": 1}],
    )

    rows = find_grades_by_student_or_subject(
        db_path,
        student_name="Коваленко Анна",
        subject_name="Програмування на Python",
        semester=1,
    )
    assert len(rows) == 1
    assert find_grades_by_student_or_subject(db_path, student_name="' OR '1'='1") == []

    agg = get_raw_sql_aggregates(db_path, student_id=anna.id, subject_id=py_sub.id)
    assert agg["average"] == pytest.approx(94.0)
    assert get_raw_sql_aggregates(db_path, student_id=999999)["count"] == 0

    raw_db = tmp_path / "raw.db"
    create_tables_sql(raw_db)
    assert raw_db.exists()

    uow_db = tmp_path / "uow.db"
    uow_engine = create_db_engine(f"sqlite:///{uow_db}")
    init_db(uow_engine)
    factory = sessionmaker(bind=uow_engine, autoflush=False, expire_on_commit=False)

    with UnitOfWork(factory) as uow:
        assert uow.session is not None
        uow.session.add(Student(full_name="Студент UoW", group_name="ПІ-21"))
        uow.commit()

    with pytest.raises(RuntimeError), UnitOfWork(factory) as uow:
        assert uow.session is not None
        uow.session.add(Student(full_name="Відкочений", group_name="ПІ-21"))
        uow.rollback()
        raise RuntimeError("boom")

    with factory() as check_sess:
        assert StudentRepository(check_sess).count() == 1
    uow_engine.dispose()
