"""Сервісний шар (Business Logic) та транзакційні операції системи оцінювання студентів (Варіант 7).

Реалізує:
- обчислення середнього, мінімального і максимального бала (SQL AVG(), MIN(), MAX());
- визначення рівня успішності та загальної статистики групи;
- сортування студентів за середнім балом;
- пошук студентів із середнім балом вище заданого порога (GROUP BY + HAVING AVG(score) >= threshold);
- кредитну статистику (SUM кредитів та середньозважений бал);
- транзакційне пакетне виставлення оцінок (assign_grades_batch) із commit() та rollback() при помилці.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from grading.exceptions import EntityNotFoundError, InvalidGradeError
from grading.models import Grade, Student, Subject, validate_grade_score


def classify_performance(average_score: float) -> str:
    """Визначає рівень академічної успішності за середнім балом."""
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
    """Транзакційна операція: пакетне виставлення оцінок із commit() та rollback().

    Кожен елемент `entries` має містити ключі:
    - `student_id`: int
    - `subject_id`: int
    - `score`: float | int
    - (опційно) `semester`: int
    - (опційно) `assessment_type`: str

    Демонструє властивість Atomicity (ACID):
    якщо хоча б один студент чи дисципліна не існують, або оцінка виходить за межі [0, 100],
    виконується `session.rollback()`, і жодна оцінка з пакета не зберігається у БД.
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
        return created_grades
    except Exception:
        session.rollback()
        raise


class GradingService:
    """Сервіс аналітики, звітності та бізнес-логіки оцінювання студентів."""

    def __init__(self, session: Session, *, passing_threshold: float = 60.0) -> None:
        self.session = session
        self.passing_threshold = validate_grade_score(passing_threshold)

    def get_overall_statistics(self) -> dict[str, float | int]:
        """Повертає загальну статистику оцінок по всій базі даних за допомогою SQL COUNT, AVG, MIN, MAX."""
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
        """Обчислює середній, мінімальний і максимальний бал студента, суму кредитів та рівень успішності."""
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
            return {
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

        avg_score = float(row[1])
        min_score = float(row[2])
        max_score = float(row[3])
        total_credits = int(row[4] or 0)
        weighted_sum = float(row[5] or 0.0)
        weighted_avg = weighted_sum / total_credits if total_credits > 0 else avg_score

        return {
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

    def get_subject_statistics(self, subject_id: int) -> dict[str, float | int | str]:
        """Обчислює статистику успішності з окремої дисципліни (COUNT, AVG, MIN, MAX)."""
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
        return {
            "subject_id": subject.id,
            "code": subject.code,
            "name": subject.name,
            "count": count_val,
            "average": float(row[1]) if count_val > 0 else 0.0,
            "minimum": float(row[2]) if count_val > 0 else 0.0,
            "maximum": float(row[3]) if count_val > 0 else 0.0,
        }

    def get_students_sorted_by_average(
        self,
        *,
        descending: bool = True,
    ) -> list[dict[str, Any]]:
        """Сортує студентів за їхнім середнім балом (JOIN + GROUP BY + ORDER BY AVG(score))."""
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
        """Пошук студентів із середнім балом вище (або рівним) заданого порога (GROUP BY + HAVING)."""
        target_threshold = (
            self.passing_threshold
            if threshold is None
            else validate_grade_score(threshold)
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
        """Виконує складний JOIN трьох таблиць (students + grades + subjects) для відомості оцінок."""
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
