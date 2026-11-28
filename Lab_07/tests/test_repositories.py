"""Інтеграційні тести для persistence layer (Варіант 7: Система оцінювання студентів).

Перевіряють:
- CRUD для Student, Subject, Grade через Repository Pattern;
- роботу relationships та каскадного видалення (ON DELETE CASCADE + SQLite foreign key enforcement);
- обмеження оцінки [0.0..100.0], семестру [1..12], кредитів (> 0) та UNIQUE constraints;
- SQL-агрегації AVG(), MIN(), MAX(), COUNT(), SUM(), GROUP BY та ORDER BY;
- пошук студентів із середнім балом вище порога (find_students_above_threshold);
- параметризовані запити через Python DB-API (sqlite3);
- транзакційне пакетне виставлення оцінок (assign_grades_batch): успішний commit та rollback при помилці;
- роботу Unit of Work та пагінації.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from grading.database import UnitOfWork, create_sqlite_engine, init_db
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
from grading.models import Grade, Student, Subject
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.services import GradingService, assign_grades_batch, classify_performance


@pytest.mark.integration
def test_student_crud_and_pagination(session: Session) -> None:
    """Перевіряє Create, Read, Update, Delete та пагінацію для StudentRepository."""
    repo = StudentRepository(session)

    # Create
    s1 = repo.create("Коваленко Анна", "ПІ-21", "anna@univ.ua")
    s2 = repo.create("Мельник Олег", "ПІ-21", "oleh@univ.ua")
    s3 = repo.create("Бондар Ірина", "ПІ-22", "iryna@univ.ua")

    assert s1.id is not None
    assert repo.count() == 3

    # Read & Search
    loaded = repo.get_by_id(s1.id)
    assert loaded is not None
    assert loaded.full_name == "Коваленко Анна"
    assert repr(loaded).startswith("Student(")

    found_by_name = repo.find_by_name("Мельник")
    assert len(found_by_name) == 1
    assert found_by_name[0].id == s2.id

    pi21_students = repo.find_by_group("ПІ-21")
    assert len(pi21_students) == 2

    # Pagination
    page = repo.get_all(offset=1, limit=1)
    assert len(page) == 1

    # Update
    updated = repo.update(
        s2.id,
        full_name="Мельник Олег Ігорович",
        group_name="ПІ-22",
        email="oleh.new@univ.ua",
    )
    assert updated is not None
    assert updated.full_name == "Мельник Олег Ігорович"
    assert updated.group_name == "ПІ-22"
    assert updated.email == "oleh.new@univ.ua"
    assert repo.update(999999, full_name="Неіснуючий") is None

    # Delete
    assert repo.delete(s3.id) is True
    assert repo.get_by_id(s3.id) is None
    assert repo.delete(999999) is False
    assert repo.count() == 2


@pytest.mark.integration
def test_subject_crud_and_unique_constraints(session: Session) -> None:
    """Перевіряє CRUD для SubjectRepository та обробку UNIQUE constraints."""
    repo = SubjectRepository(session)

    sub = repo.create("CS-101", "Програмування на Python", credits=5)
    assert sub.id is not None
    assert repr(sub).startswith("Subject(")

    assert repo.get_by_code("CS-101") is not None
    assert repo.get_by_name("Програмування на Python") is not None

    updated = repo.update(sub.id, code="CS-101A", name="Поглиблений Python", credits=6)
    assert updated is not None
    assert updated.code == "CS-101A"
    assert updated.credits == 6
    assert repo.update(999999, credits=3) is None

    # Duplicate code triggers DuplicateEntityError and rollback
    with pytest.raises(DuplicateEntityError):
        repo.create("CS-101A", "Інша назва", credits=4)

    sub2 = repo.create("CS-102", "Бази даних", credits=4)
    with pytest.raises(DuplicateEntityError):
        repo.update(sub2.id, code="CS-101A")

    assert repo.delete(sub2.id) is True


@pytest.mark.integration
def test_grade_crud_and_complex_filters(session: Session) -> None:
    """Перевіряє CRUD для GradeRepository, властивості ECTS та багатокритеріальну фільтрацію."""
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)
    grade_repo = GradeRepository(session)

    student = student_repo.create("Коваленко Анна", "ПІ-21")
    sub1 = subject_repo.create("CS-101", "Python", credits=5)
    sub2 = subject_repo.create("CS-102", "SQL", credits=4)

    g1 = grade_repo.create(student.id, sub1.id, 93.5, semester=1, assessment_type="exam")
    g2 = grade_repo.create(student.id, sub2.id, 76.0, semester=2, assessment_type="coursework")

    assert g1.id is not None
    assert g1.ects_letter == "A"
    assert g1.is_passing is True
    assert g2.ects_letter == "C"
    assert repr(g1).startswith("Grade(")

    assert len(grade_repo.find_by_student(student.id)) == 2
    assert len(grade_repo.find_by_subject(sub1.id)) == 1

    filtered = grade_repo.filter_grades(
        student_id=student.id,
        subject_id=sub1.id,
        semester=1,
        assessment_type="exam",
        min_score=90.0,
        max_score=100.0,
    )
    assert len(filtered) == 1
    assert filtered[0].id == g1.id

    # Update grade score
    updated = grade_repo.update_score(g2.id, 85.0, semester=2, assessment_type="exam")
    assert updated is not None
    assert updated.score == pytest.approx(85.0)
    assert updated.ects_letter == "B"
    assert grade_repo.update_score(999999, 80.0) is None

    # Delete grade
    assert grade_repo.delete(g2.id) is True
    assert grade_repo.get_by_id(g2.id) is None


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
def test_grade_ects_scale_and_boundaries(
    session: Session,
    score: float,
    expected_ects: str,
    expected_passing: bool,
) -> None:
    """Перевіряє шкалу ECTS та поріг складання для оцінок у діапазоні [0..100]."""
    student = StudentRepository(session).create("Тестовий Студент", "ПІ-21")
    subject = SubjectRepository(session).create("CS-100", "Тестова дисципліна", credits=4)
    grade = GradeRepository(session).create(student.id, subject.id, score)

    assert grade.ects_letter == expected_ects
    assert grade.is_passing is expected_passing


@pytest.mark.integration
def test_validation_and_database_constraints(session: Session) -> None:
    """Перевіряє обмеження оцінки (0..100), семестру (1..12), кредитів (>0), UNIQUE email та FK."""
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)
    grade_repo = GradeRepository(session)

    s1 = student_repo.create("Студент 1", "ПІ-21", "dup@univ.ua")
    sub = subject_repo.create("CS-101", "Python", credits=4)

    # Duplicate student email
    with pytest.raises(DuplicateEntityError):
        student_repo.create("Студент 2", "ПІ-21", "dup@univ.ua")

    s2 = student_repo.create("Студент 2", "ПІ-21", "s2@univ.ua")
    with pytest.raises(DuplicateEntityError):
        student_repo.update(s2.id, email="dup@univ.ua")

    # Invalid grade scores (<0, >100, bool, non-numeric, NaN/Inf)
    for bad_score in [-0.01, -50, 100.01, 150.0, True, "90", float("nan"), float("inf")]:
        with pytest.raises(InvalidGradeError):
            grade_repo.create(s1.id, sub.id, bad_score)  # type: ignore[arg-type]

    # Invalid semester
    with pytest.raises(ValueError, match="Semester"):
        grade_repo.create(s1.id, sub.id, 85.0, semester=0)

    # Empty student / subject names or invalid credits
    with pytest.raises(ValueError, match="cannot be empty"):
        student_repo.create("   ", "ПІ-21")
    with pytest.raises(ValueError, match="cannot be empty"):
        subject_repo.create("", "Python")
    with pytest.raises(ValueError, match="credits"):
        subject_repo.create("CS-999", "Bad Credits", credits=0)

    # Foreign Key enforcement in SQLite: non-existent student_id or subject_id
    with pytest.raises(GradingDatabaseError):
        grade_repo.create(999999, sub.id, 88.0)

    # Direct SQL CHECK constraint verification on grades table
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO grades (student_id, subject_id, score, semester, assessment_type) "
                "VALUES (:sid, :subid, 120.0, 1, 'exam')"
            ),
            {"sid": s1.id, "subid": sub.id},
        )
    session.rollback()


@pytest.mark.integration
def test_cascade_delete_student_removes_grades(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
) -> None:
    """Перевіряє каскадне видалення оцінок при видаленні студента."""
    session, students, _ = seeded_session
    student_repo = StudentRepository(session)
    grade_repo = GradeRepository(session)

    anna_id = students["anna"].id
    assert len(grade_repo.find_by_student(anna_id)) == 2

    student_repo.delete(anna_id)
    assert len(grade_repo.find_by_student(anna_id)) == 0


@pytest.mark.integration
def test_sql_aggregates_sorting_and_threshold_search(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
) -> None:
    """Перевіряє SQL AVG(), MIN(), MAX(), сортування студентів та пошук вище порога."""
    session, students, subjects = seeded_session
    service = GradingService(session, passing_threshold=60.0)

    # Overall statistics: 7 grades (95, 91, 82, 78, 90, 88, 55)
    overall = service.get_overall_statistics()
    assert overall["count"] == 7
    assert overall["minimum"] == pytest.approx(55.0)
    assert overall["maximum"] == pytest.approx(95.0)
    assert overall["average"] == pytest.approx((95 + 91 + 82 + 78 + 90 + 88 + 55) / 7)

    # Student statistics (Anna: 95 in 5cr, 91 in 4cr)
    anna_stats = service.get_student_statistics(students["anna"].id)
    assert anna_stats["average_score"] == pytest.approx(93.0)
    assert anna_stats["weighted_average_score"] == pytest.approx((95 * 5 + 91 * 4) / 9)
    assert anna_stats["min_score"] == pytest.approx(91.0)
    assert anna_stats["max_score"] == pytest.approx(95.0)
    assert anna_stats["total_credits"] == 9
    assert anna_stats["is_passing"] is True
    assert anna_stats["performance_level"] == "Відмінно (A)"

    # Student without grades
    new_student = StudentRepository(session).create("Новий Студент", "ПІ-21")
    empty_stats = service.get_student_statistics(new_student.id)
    assert empty_stats["grades_count"] == 0
    assert empty_stats["is_passing"] is False

    with pytest.raises(EntityNotFoundError):
        service.get_student_statistics(999999)

    # Subject statistics (Python: 95, 82, 90, 55)
    py_stats = service.get_subject_statistics(subjects["python"].id)
    assert py_stats["count"] == 4
    assert py_stats["average"] == pytest.approx((95 + 82 + 90 + 55) / 4)
    assert py_stats["minimum"] == pytest.approx(55.0)
    assert py_stats["maximum"] == pytest.approx(95.0)

    with pytest.raises(EntityNotFoundError):
        service.get_subject_statistics(999999)

    # Sorting students by average descending and ascending
    sorted_desc = service.get_students_sorted_by_average(descending=True)
    assert [s["full_name"] for s in sorted_desc] == [
        "Коваленко Анна",  # 93.0
        "Бондар Ірина",    # 89.0
        "Мельник Олег",    # 80.0
        "Шевченко Тарас",  # 55.0
    ]

    sorted_asc = service.get_students_sorted_by_average(descending=False)
    assert sorted_asc[0]["full_name"] == "Шевченко Тарас"

    # Threshold search (above 85.0 -> Anna 93.0, Iryna 89.0)
    above_85 = service.find_students_above_threshold(85.0)
    assert [s["full_name"] for s in above_85] == ["Коваленко Анна", "Бондар Ірина"]

    # Detailed 3-table JOIN journal
    journal = service.get_detailed_grade_journal()
    assert len(journal) == 7
    assert journal[0]["subject_code"].startswith("CS-")


@pytest.mark.integration
def test_empty_database_statistics(session: Session) -> None:
    """Перевіряє роботу агрегацій на порожній БД та класифікацію рівнів успішності."""
    service = GradingService(session)
    overall = service.get_overall_statistics()
    assert overall == {"count": 0, "average": 0.0, "minimum": 0.0, "maximum": 0.0}

    assert classify_performance(92.0) == "Відмінно (A)"
    assert classify_performance(78.0) == "Добре (B/C)"
    assert classify_performance(65.0) == "Задовільно (D/E)"
    assert classify_performance(40.0) == "Незадовільно (FX/F)"


@pytest.mark.integration
def test_batch_transaction_commit_and_rollback(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
) -> None:
    """Перевіряє транзакційне пакетне виставлення оцінок: атомарний commit та повний rollback при помилці."""
    session, students, subjects = seeded_session
    grade_repo = GradeRepository(session)
    initial_count = grade_repo.count()

    # 1. Rollback when one grade in the batch has an invalid score (130.0)
    with pytest.raises(InvalidGradeError):
        assign_grades_batch(
            session,
            [
                {
                    "student_id": students["taras"].id,
                    "subject_id": subjects["db"].id,
                    "score": 74.0,
                    "semester": 1,
                },
                {
                    "student_id": students["taras"].id,
                    "subject_id": subjects["algo"].id,
                    "score": 130.0,  # Некоректна оцінка -> викликає rollback усього пакета
                    "semester": 1,
                },
            ],
        )

    # Перевіряємо Atomicity: перша оцінка (74.0) НЕ повинна залишитися в БД
    assert grade_repo.count() == initial_count
    assert len(grade_repo.find_by_student(students["taras"].id)) == 1

    # 2. Rollback when student or subject does not exist
    with pytest.raises(EntityNotFoundError):
        assign_grades_batch(
            session,
            [
                {"student_id": students["taras"].id, "subject_id": subjects["db"].id, "score": 80.0},
                {"student_id": 999999, "subject_id": subjects["db"].id, "score": 85.0},
            ],
        )
    assert grade_repo.count() == initial_count

    with pytest.raises(EntityNotFoundError):
        assign_grades_batch(
            session,
            [
                {"student_id": students["taras"].id, "subject_id": 999999, "score": 85.0},
            ],
        )
    assert grade_repo.count() == initial_count

    # 3. Successful batch commit
    created = assign_grades_batch(
        session,
        [
            {"student_id": students["taras"].id, "subject_id": subjects["db"].id, "score": 74.0, "semester": 2},
            {"student_id": students["taras"].id, "subject_id": subjects["algo"].id, "score": 81.0, "semester": 2},
        ],
    )
    assert len(created) == 2
    assert grade_repo.count() == initial_count + 2


@pytest.mark.integration
def test_db_api_parameterized_queries_and_sql_injection_safety(
    db_file_session: tuple[Path, Session],
) -> None:
    """Перевіряє роботу Python DB-API (sqlite3), параметризовані запити та захист від SQL injection."""
    db_path, session = db_file_session
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)

    anna = student_repo.create("Коваленко Анна", "ПІ-21")
    oleh = student_repo.create("Мельник Олег", "ПІ-21")
    py_sub = subject_repo.create("CS-101", "Програмування на Python", credits=5)
    db_sub = subject_repo.create("CS-102", "Бази даних", credits=4)

    assign_grades_batch(
        session,
        [
            {"student_id": anna.id, "subject_id": py_sub.id, "score": 95.0, "semester": 1},
            {"student_id": anna.id, "subject_id": db_sub.id, "score": 89.0, "semester": 2},
            {"student_id": oleh.id, "subject_id": py_sub.id, "score": 78.0, "semester": 1},
        ],
    )

    # Filter by student_name via DB-API
    anna_rows = find_grades_by_student_or_subject(db_path, student_name="Коваленко Анна")
    assert len(anna_rows) == 2
    assert anna_rows[0]["score"] == pytest.approx(95.0)

    # Filter by subject_name and semester via DB-API
    py_rows = find_grades_by_student_or_subject(
        db_path,
        subject_name="Програмування на Python",
        semester=1,
    )
    assert len(py_rows) == 2

    # SQL Injection payload is safely treated as a literal string parameter
    injection_attempt = find_grades_by_student_or_subject(
        db_path,
        student_name="' OR '1'='1",
    )
    assert injection_attempt == []

    # Raw SQL aggregates via DB-API
    agg = get_raw_sql_aggregates(db_path, student_id=anna.id, subject_id=py_sub.id)
    assert agg["count"] == 1
    assert agg["average"] == pytest.approx(95.0)

    empty_agg = get_raw_sql_aggregates(db_path, student_id=999999)
    assert empty_agg["count"] == 0


@pytest.mark.integration
def test_raw_sql_table_creation_and_unit_of_work(tmp_path: Path) -> None:
    """Перевіряє створення таблиць через DDL SQL (create_tables_sql) та роботу UnitOfWork."""
    raw_db = tmp_path / "raw_ddl.db"
    create_tables_sql(raw_db)
    assert raw_db.exists()
    assert get_raw_sql_aggregates(raw_db)["count"] == 0

    uow_db = tmp_path / "uow.db"
    engine = create_sqlite_engine(f"sqlite:///{uow_db}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    # Successful UnitOfWork commit
    with UnitOfWork(factory) as uow:
        assert uow.session is not None
        uow.session.add(Student(full_name="Студент UoW", group_name="ПІ-21"))
        uow.commit()

    # Failed UnitOfWork triggers automatic rollback
    with pytest.raises(RuntimeError):
        with UnitOfWork(factory) as uow:
            assert uow.session is not None
            uow.session.add(Student(full_name="Відкочений Студент", group_name="ПІ-21"))
            uow.rollback()
            raise RuntimeError("Simulated UoW failure")

    with factory() as check_session:
        assert StudentRepository(check_session).count() == 1

    engine.dispose()


@pytest.mark.integration
def test_run_demo_and_optional_branches(tmp_path: Path, session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    """Перевіряє виконання демонстраційного сценарію run_demo() та гілки фільтрації/оновлення."""
    from grading.main import run_demo

    demo_db = tmp_path / "demo_run.db"
    run_demo(demo_db)
    captured = capsys.readouterr().out
    assert "СИСТЕМА ОЦІНЮВАННЯ СТУДЕНТІВ" in captured
    assert "Коваленко Анна Сергіївна" in captured
    assert demo_db.exists()

    # Run again when file already exists to test unlink branch
    run_demo(demo_db)

    # Test unfiltered get_all and filter_grades without optional args
    student_repo = StudentRepository(session)
    subject_repo = SubjectRepository(session)
    grade_repo = GradeRepository(session)

    s = student_repo.create("Тест", "ПІ-21")
    sub = subject_repo.create("CS-200", "Тест Дисципліна", credits=4)
    g = grade_repo.create(s.id, sub.id, 80.0, semester=None)

    assert len(student_repo.get_all()) == 1
    assert student_repo.update(s.id, group_name="ПІ-23") is not None
    assert subject_repo.update(sub.id, name="Оновлена Дисципліна") is not None
    assert len(grade_repo.filter_grades()) == 1
    assert grade_repo.update_score(g.id, 88.0) is not None

