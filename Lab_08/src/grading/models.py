"""ORM-моделі SQLAlchemy 2.0 для системи оцінювання студентів (Варіант 7).

Таблиці:
- students: інформація про студентів (id, full_name, group_name, email)
- subjects: навчальні дисципліни (id, code, name, credits)
- grades: оцінки студентів із дисциплін (id, student_id, subject_id, score, semester, assessment_type)
"""

from __future__ import annotations

import math

from sqlalchemy import CheckConstraint, Float, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

from grading.exceptions import InvalidGradeError


def validate_grade_score(score: float | int) -> float:
    """Перевіряє, що оцінка є скінченним числом у межах [0.0, 100.0]."""
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise InvalidGradeError("Grade score must be a numeric value", score=score)
    numeric = float(score)
    if not math.isfinite(numeric):
        raise InvalidGradeError("Grade score must be a finite number", score=score)
    if numeric < 0.0 or numeric > 100.0:
        raise InvalidGradeError(
            f"Grade score must be between 0.0 and 100.0, got {numeric}",
            score=numeric,
        )
    return numeric


class Base(DeclarativeBase):
    """Базовий декларативний клас для всіх ORM-моделей."""


class Student(Base):
    """ORM-модель студента (таблиця students)."""

    __tablename__ = "students"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    full_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )
    group_name: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="ПІ-21",
    )
    email: Mapped[str | None] = mapped_column(
        String(255),
        unique=True,
        nullable=True,
    )

    grades: Mapped[list[Grade]] = relationship(
        back_populates="student",
        cascade="all, delete-orphan",
    )

    @validates("full_name", "group_name")
    def _validate_non_empty_text(self, key: str, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Field '{key}' cannot be empty")
        return value.strip()

    def __repr__(self) -> str:
        return (
            f"Student(id={self.id!r}, full_name={self.full_name!r}, "
            f"group_name={self.group_name!r})"
        )


class Subject(Base):
    """ORM-модель навчальної дисципліни (таблиця subjects)."""

    __tablename__ = "subjects"
    __table_args__ = (
        CheckConstraint("credits > 0", name="ck_subjects_credits_positive"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(150),
        unique=True,
        nullable=False,
    )
    credits: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=4,
    )

    grades: Mapped[list[Grade]] = relationship(
        back_populates="subject",
        cascade="all, delete-orphan",
    )

    @validates("code", "name")
    def _validate_subject_text(self, key: str, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Subject '{key}' cannot be empty")
        return value.strip()

    @validates("credits")
    def _validate_credits(self, _key: str, value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("Subject credits must be a positive integer")
        return value

    def __repr__(self) -> str:
        return (
            f"Subject(id={self.id!r}, code={self.code!r}, "
            f"name={self.name!r}, credits={self.credits!r})"
        )


class Grade(Base):
    """ORM-модель оцінки студента з дисципліни (таблиця grades).

    Поля semester та assessment_type додані міграцією Alembic згідно з Варіантом 7.
    """

    __tablename__ = "grades"
    __table_args__ = (
        CheckConstraint("score >= 0.0 AND score <= 100.0", name="ck_grades_score_range"),
        CheckConstraint("semester >= 1 AND semester <= 12", name="ck_grades_semester_range"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=False,
    )
    score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )
    semester: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=1,
    )
    assessment_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default="exam",
    )

    student: Mapped[Student] = relationship(
        back_populates="grades",
    )
    subject: Mapped[Subject] = relationship(
        back_populates="grades",
    )

    @validates("score")
    def _validate_score(self, _key: str, value: float | int) -> float:
        return validate_grade_score(value)

    @validates("semester")
    def _validate_semester(self, _key: str, value: int | None) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 12:
            raise ValueError("Semester must be an integer between 1 and 12")
        return value

    @property
    def ects_letter(self) -> str:
        """Обчислює буквену оцінку за шкалою ECTS."""
        if self.score >= 90.0:
            return "A"
        if self.score >= 82.0:
            return "B"
        if self.score >= 74.0:
            return "C"
        if self.score >= 64.0:
            return "D"
        if self.score >= 60.0:
            return "E"
        if self.score >= 35.0:
            return "FX"
        return "F"

    @property
    def is_passing(self) -> bool:
        """Перевіряє, чи складено дисципліну (score >= 60.0)."""
        return self.score >= 60.0

    def __repr__(self) -> str:
        return (
            f"Grade(id={self.id!r}, student_id={self.student_id!r}, "
            f"subject_id={self.subject_id!r}, score={self.score!r}, "
            f"semester={self.semester!r}, assessment_type={self.assessment_type!r})"
        )
