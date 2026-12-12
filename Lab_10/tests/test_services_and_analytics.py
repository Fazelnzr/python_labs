"""Tests for `GradingService`, ACID batches, NumPy vectorization, and LRU caching."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from grade_service.analytics import (
    CachedAcademicStatistics,
    analyze_grades_numpy,
    cached_ects_grade,
    generate_grade_dataset,
    import_grade_csv_files_parallel,
    statistics_numpy,
)
from grade_service.exceptions import EntityNotFoundError, InvalidGradeError
from grade_service.models import Student, Subject
from grade_service.repositories import GradeRepository, StudentRepository
from grade_service.services import (
    STATS_CACHE,
    GradingService,
    assign_grades_batch,
    classify_performance,
)


def test_service_aggregates_sorting_threshold_and_cache(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
) -> None:
    """Verify SQL aggregations, ranking sort, threshold filter, and cache hit/invalidation."""
    session, students, subjects = seeded_session
    service = GradingService(session, passing_threshold=60.0, use_cache=True)

    overall = service.get_overall_statistics()
    assert overall["count"] == 7
    assert overall["minimum"] == pytest.approx(55.0)
    assert overall["maximum"] == pytest.approx(95.0)

    # First call populates cache; second call hits cache
    anna_stats = service.get_student_statistics(students["anna"].id)
    anna_cached = service.get_student_statistics(students["anna"].id)
    assert anna_stats == anna_cached
    assert anna_stats["average_score"] == pytest.approx(93.0)
    assert anna_stats["performance_level"] == "Відмінно (A)"

    new_student = StudentRepository(session).create("Без Оцінок", "ПІ-21")
    empty_stats = service.get_student_statistics(new_student.id)
    assert empty_stats["grades_count"] == 0
    assert service.get_student_statistics(new_student.id)["grades_count"] == 0

    py_stats = service.get_subject_statistics(subjects["python"].id)
    assert service.get_subject_statistics(subjects["python"].id) == py_stats
    assert py_stats["count"] == 4

    with pytest.raises(EntityNotFoundError):
        service.get_student_statistics(999999)
    with pytest.raises(EntityNotFoundError):
        service.get_subject_statistics(999999)

    sorted_desc = service.get_students_sorted_by_average(descending=True)
    assert [s["full_name"] for s in sorted_desc] == [
        "Коваленко Анна",
        "Бондар Ірина",
        "Мельник Олег",
        "Шевченко Тарас",
    ]
    assert service.get_students_sorted_by_average(descending=False)[0]["full_name"] == (
        "Шевченко Тарас"
    )

    above_85 = service.find_students_above_threshold(85.0)
    assert [s["full_name"] for s in above_85] == ["Коваленко Анна", "Бондар Ірина"]
    assert len(service.get_detailed_grade_journal()) == 7


def test_empty_db_and_batch_atomicity(
    seeded_session: tuple[Session, dict[str, Student], dict[str, Subject]],
    session: Session,
) -> None:
    """Verify ACID rollback when batch grade creation encounters invalid data."""
    _, students, subjects = seeded_session
    grade_repo = GradeRepository(session)
    initial_count = grade_repo.count()
    prev_cache_ver = STATS_CACHE.version

    with pytest.raises(InvalidGradeError):
        assign_grades_batch(
            session,
            [
                {
                    "student_id": students["taras"].id,
                    "subject_id": subjects["db"].id,
                    "score": 80.0,
                },
                {
                    "student_id": students["taras"].id,
                    "subject_id": subjects["algo"].id,
                    "score": 140.0,
                },
            ],
        )
    assert grade_repo.count() == initial_count
    assert STATS_CACHE.version == prev_cache_ver

    with pytest.raises(EntityNotFoundError):
        assign_grades_batch(
            session,
            [{"student_id": 999999, "subject_id": subjects["db"].id, "score": 80.0}],
        )

    assert classify_performance(91.0) == "Відмінно (A)"
    assert classify_performance(78.0) == "Добре (B/C)"
    assert classify_performance(62.0) == "Задовільно (D/E)"
    assert classify_performance(45.0) == "Незадовільно (FX/F)"


def test_numpy_vectorization_lru_cache_and_parallel_csv(tmp_path: Path) -> None:
    """Verify Lab_09 optimizations: NumPy analytics, `@lru_cache` invalidation, parallel CSV I/O."""
    assert statistics_numpy([])["count"] == 0
    with pytest.raises(InvalidGradeError):
        statistics_numpy([90.0, 120.0])

    with pytest.raises(ValueError, match="positive"):
        generate_grade_dataset(0)

    dataset = generate_grade_dataset(2_000, num_students=50, num_subjects=12, seed=7)
    assert dataset.size == 2_000
    assert dataset.num_students == 50
    assert dataset.num_subjects == 12

    summary = analyze_grades_numpy(dataset, threshold=85.0, top_n=5)
    assert summary["global"]["count"] == 2_000
    assert len(summary["top_ranking"]) == 5
    assert len(summary["subject_averages"]) == 12

    cache_svc = CachedAcademicStatistics(dataset, maxsize=64)
    first = cache_svc.get_student_statistics(0)
    second = cache_svc.get_student_statistics(0)
    assert first == second
    assert cache_svc.cache_info()["hits"] == 1

    cache_svc.add_grade(0, 0, 100.0)
    updated = cache_svc.get_student_statistics(0)
    assert updated["version"] == first["version"] + 1
    assert updated["count"] == first["count"] + 1

    cache_svc.invalidate_cache(clear_entries=True)
    assert cache_svc.cache_info()["currsize"] == 0

    with pytest.raises(IndexError):
        cache_svc.get_student_statistics(999)
    with pytest.raises(IndexError):
        cache_svc.add_grade(999, 0, 90.0)
    with pytest.raises(IndexError):
        cache_svc.add_grade(0, 999, 90.0)

    for score_int, letter in [
        (92, "A"),
        (84, "B"),
        (75, "C"),
        (66, "D"),
        (60, "E"),
        (40, "FX"),
        (10, "F"),
    ]:
        assert cached_ects_grade(score_int) == letter

    csv_files: list[Path] = []
    for idx in range(4):
        csv_path = tmp_path / f"sheet_{idx}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["student_id", "subject_id", "score"])
            writer.writerow([1, 1, 80.0])
            writer.writerow([2, 1, 90.0])
        csv_files.append(csv_path)

    imported = import_grade_csv_files_parallel(csv_files, workers=4)
    assert imported["files_processed"] == 4
    assert imported["records_count"] == 8
    assert imported["average_score"] == pytest.approx(85.0)
