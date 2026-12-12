"""Business logic, SQL aggregations, ACID batch transactions, and statistics cache."""

from __future__ import annotations

import threading
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from grade_service.config import get_settings
from grade_service.exceptions import EntityNotFoundError
from grade_service.models import Grade, Student, Subject, validate_grade_score


class ServiceStatisticsCache:
    """Thread-safe versioned cache for database-backed student/subject statistics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._version = 1
        self._student_cache: dict[tuple[int, int, float], dict[str, float | int | str | bool]] = {}
        self._subject_cache: dict[tuple[int, int], dict[str, float | int | str]] = {}

    @property
    def version(self) -> int:
        """Current cache generation counter."""
        return self._version

    def invalidate(self) -> None:
        """Invalidate all cached statistics after any database write."""
        with self._lock:
            self._version += 1
            self._student_cache.clear()
            self._subject_cache.clear()

    def get_student(
        self,
        student_id: int,
        threshold: float,
    ) -> dict[str, float | int | str | bool] | None:
        """Retrieve cached student statistics if valid for current version."""
        with self._lock:
            cached = self._student_cache.get((student_id, self._version, threshold))
            return dict(cached) if cached is not None else None

    def set_student(
        self,
        student_id: int,
        threshold: float,
        payload: dict[str, float | int | str | bool],
    ) -> None:
        """Store computed student statistics for the current version."""
        with self._lock:
            self._student_cache[(student_id, self._version, threshold)] = dict(payload)

    def get_subject(self, subject_id: int) -> dict[str, float | int | str] | None:
        """Retrieve cached subject statistics if valid for current version."""
        with self._lock:
            cached = self._subject_cache.get((subject_id, self._version))
            return dict(cached) if cached is not None else None

    def set_subject(self, subject_id: int, payload: dict[str, float | int | str]) -> None:
        """Store computed subject statistics for the current version."""
        with self._lock:
            self._subject_cache[(subject_id, self._version)] = dict(payload)


STATS_CACHE = ServiceStatisticsCache()


def classify_performance(average_score: float) -> str:
    """Classify academic standing tier based on 100-point average score."""
    if average_score >= 90.0:
        return "Відмінно (A)"
    if average_score >= 75.0:
        return "Добре (B/C)"
    if average_score >= 60.0:
        return "Задовільно (D/E)"
    return "Незадовільно (FX/F)"


def assign_grades_batch(
    session: Session,
    entries: list[dict[str, Any]],
) -> list[Grade]:
    """Atomically assign a batch of grades with `commit()` and full `rollback()` on error.

    Args:
        session: Active SQLAlchemy database session.
        entries: List of grade dictionaries (`student_id`, `subject_id`, `score`, etc.).

    Returns:
        List of persisted `Grade` ORM instances.

    Raises:
        EntityNotFoundError: If any referenced student or subject does not exist.
        InvalidGradeError: If any grade score is invalid.
    """
    created_grades: list[Grade] = []
    try:
        for item in entries:
            student_id = int(item["student_id"])
            subject_id = int(item["subject_id"])
            raw_score = item["score"]
            semester = item.get("semester", 1)
            assessment_type = item.get("assessment_type", "exam")

            student = session.get(Student, student_id)
            if student is None:
                raise EntityNotFoundError(f"Student with id={student_id} not found")

            subject = session.get(Subject, subject_id)
            if subject is None:
                raise EntityNotFoundError(f"Subject with id={subject_id} not found")

            validated_score = validate_grade_score(raw_score)

            grade = Grade(
                student_id=student_id,
                subject_id=subject_id,
                score=validated_score,
                semester=semester,
                assessment_type=assessment_type,
            )
            session.add(grade)
            created_grades.append(grade)

        session.commit()
        for grade in created_grades:
            session.refresh(grade)
        STATS_CACHE.invalidate()
        return created_grades
    except Exception:
        session.rollback()
        raise


class GradingService:
    """Domain service calculating student averages, rankings, and threshold filters."""

    def __init__(
        self,
        session: Session,
        *,
        passing_threshold: float | None = None,
        use_cache: bool = False,
    ) -> None:
        self.session = session
        default_threshold = get_settings().passing_threshold
        resolved_threshold = default_threshold if passing_threshold is None else passing_threshold
        self.passing_threshold = validate_grade_score(resolved_threshold)
        self.use_cache = use_cache

    def get_overall_statistics(self) -> dict[str, float | int]:
        """Compute global `COUNT`, `AVG`, `MIN`, and `MAX` across all grades."""
        statement = select(
            func.count(Grade.id),
            func.avg(Grade.score),
            func.min(Grade.score),
            func.max(Grade.score),
        )
        row = self.session.execute(statement).one()
        count_val = int(row[0] or 0)
        if count_val == 0:
            return {
                "count": 0,
                "average": 0.0,
                "minimum": 0.0,
                "maximum": 0.0,
            }
        return {
            "count": count_val,
            "average": float(row[1]),
            "minimum": float(row[2]),
            "maximum": float(row[3]),
        }

    def get_student_statistics(self, student_id: int) -> dict[str, float | int | str | bool]:
        """Compute average, weighted average, min, max, credits, and performance level."""
        if self.use_cache:
            cached = STATS_CACHE.get_student(student_id, self.passing_threshold)
            if cached is not None:
                return cached

        student = self.session.get(Student, student_id)
        if student is None:
            raise EntityNotFoundError(f"Student with id={student_id} not found")

        statement = (
            select(
                func.count(Grade.id),
                func.avg(Grade.score),
                func.min(Grade.score),
                func.max(Grade.score),
                func.sum(Subject.credits),
                func.sum(Grade.score * Subject.credits),
            )
            .join(Subject, Grade.subject_id == Subject.id)
            .where(Grade.student_id == student_id)
        )
        row = self.session.execute(statement).one()
        grades_count = int(row[0] or 0)
        if grades_count == 0:
            empty_result: dict[str, float | int | str | bool] = {
                "student_id": student.id,
                "full_name": student.full_name,
                "group_name": student.group_name,
                "grades_count": 0,
                "average_score": 0.0,
                "weighted_average_score": 0.0,
                "min_score": 0.0,
                "max_score": 0.0,
                "total_credits": 0,
                "performance_level": "Немає оцінок",
                "is_passing": False,
            }
            if self.use_cache:
                STATS_CACHE.set_student(student_id, self.passing_threshold, empty_result)
            return empty_result

        avg_score = float(row[1])
        min_score = float(row[2])
        max_score = float(row[3])
        total_credits = int(row[4] or 0)
        weighted_sum = float(row[5] or 0.0)
        weighted_avg = weighted_sum / total_credits if total_credits > 0 else avg_score

        result: dict[str, float | int | str | bool] = {
            "student_id": student.id,
            "full_name": student.full_name,
            "group_name": student.group_name,
            "grades_count": grades_count,
            "average_score": avg_score,
            "weighted_average_score": weighted_avg,
            "min_score": min_score,
            "max_score": max_score,
            "total_credits": total_credits,
            "performance_level": classify_performance(avg_score),
            "is_passing": min_score >= self.passing_threshold,
        }
        if self.use_cache:
            STATS_CACHE.set_student(student_id, self.passing_threshold, result)
        return result

    def get_subject_statistics(self, subject_id: int) -> dict[str, float | int | str]:
        """Compute `COUNT`, `AVG`, `MIN`, and `MAX` for a single subject."""
        if self.use_cache:
            cached = STATS_CACHE.get_subject(subject_id)
            if cached is not None:
                return cached

        subject = self.session.get(Subject, subject_id)
        if subject is None:
            raise EntityNotFoundError(f"Subject with id={subject_id} not found")

        statement = select(
            func.count(Grade.id),
            func.avg(Grade.score),
            func.min(Grade.score),
            func.max(Grade.score),
        ).where(Grade.subject_id == subject_id)

        row = self.session.execute(statement).one()
        count_val = int(row[0] or 0)
        result: dict[str, float | int | str] = {
            "subject_id": subject.id,
            "code": subject.code,
            "name": subject.name,
            "count": count_val,
            "average": float(row[1]) if count_val > 0 else 0.0,
            "minimum": float(row[2]) if count_val > 0 else 0.0,
            "maximum": float(row[3]) if count_val > 0 else 0.0,
        }
        if self.use_cache:
            STATS_CACHE.set_subject(subject_id, result)
        return result

    def get_students_sorted_by_average(
        self,
        *,
        descending: bool = True,
    ) -> list[dict[str, Any]]:
        """Return students sorted by their SQL `AVG(score)`."""
        avg_expr = func.avg(Grade.score).label("avg_score")
        min_expr = func.min(Grade.score).label("min_score")
        max_expr = func.max(Grade.score).label("max_score")
        count_expr = func.count(Grade.id).label("grades_count")

        order_clause = avg_expr.desc() if descending else avg_expr.asc()

        statement = (
            select(
                Student.id,
                Student.full_name,
                Student.group_name,
                count_expr,
                avg_expr,
                min_expr,
                max_expr,
            )
            .join(Grade, Grade.student_id == Student.id)
            .group_by(Student.id, Student.full_name, Student.group_name)
            .order_by(order_clause, Student.id.asc())
        )

        rows = self.session.execute(statement).all()
        return [
            {
                "student_id": int(r.id),
                "full_name": str(r.full_name),
                "group_name": str(r.group_name),
                "grades_count": int(r.grades_count),
                "average_score": float(r.avg_score),
                "min_score": float(r.min_score),
                "max_score": float(r.max_score),
                "performance_level": classify_performance(float(r.avg_score)),
            }
            for r in rows
        ]

    def find_students_above_threshold(
        self,
        threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        """Find students with `AVG(score) >= threshold` using `GROUP BY` + `HAVING`."""
        target_threshold = (
            self.passing_threshold if threshold is None else validate_grade_score(threshold)
        )
        avg_expr = func.avg(Grade.score).label("avg_score")
        count_expr = func.count(Grade.id).label("grades_count")

        statement = (
            select(
                Student.id,
                Student.full_name,
                Student.group_name,
                count_expr,
                avg_expr,
            )
            .join(Grade, Grade.student_id == Student.id)
            .group_by(Student.id, Student.full_name, Student.group_name)
            .having(avg_expr >= target_threshold)
            .order_by(avg_expr.desc(), Student.id.asc())
        )

        rows = self.session.execute(statement).all()
        return [
            {
                "student_id": int(r.id),
                "full_name": str(r.full_name),
                "group_name": str(r.group_name),
                "grades_count": int(r.grades_count),
                "average_score": float(r.avg_score),
                "performance_level": classify_performance(float(r.avg_score)),
            }
            for r in rows
        ]

    def get_detailed_grade_journal(self) -> list[dict[str, Any]]:
        """Execute 3-table `JOIN` (`students` + `grades` + `subjects`) grade journal."""
        statement = (
            select(
                Grade.id,
                Student.full_name,
                Student.group_name,
                Subject.code,
                Subject.name,
                Subject.credits,
                Grade.score,
                Grade.semester,
                Grade.assessment_type,
            )
            .join(Student, Grade.student_id == Student.id)
            .join(Subject, Grade.subject_id == Subject.id)
            .order_by(Student.full_name.asc(), Subject.code.asc())
        )
        rows = self.session.execute(statement).all()
        return [
            {
                "grade_id": int(r.id),
                "student_name": str(r.full_name),
                "group_name": str(r.group_name),
                "subject_code": str(r.code),
                "subject_name": str(r.name),
                "credits": int(r.credits),
                "score": float(r.score),
                "semester": r.semester,
                "assessment_type": r.assessment_type,
            }
            for r in rows
        ]
