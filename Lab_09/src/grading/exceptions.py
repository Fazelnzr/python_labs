"""Власна ієрархія винятків шару збереження даних системи оцінювання студентів."""

from __future__ import annotations


class GradingDatabaseError(Exception):
    """Базовий виняток для помилок системи оцінювання студентів."""


class InvalidGradeError(GradingDatabaseError, ValueError):
    """Виняток при спробі зберегти некоректну оцінку (поза діапазоном 0..100 або нечислову)."""

    def __init__(self, message: str, *, score: object = None) -> None:
        super().__init__(message)
        self.score = score


class EntityNotFoundError(GradingDatabaseError, LookupError):
    """Виняток, коли студента, дисципліну або оцінку не знайдено у базі даних."""


class DuplicateEntityError(GradingDatabaseError, ValueError):
    """Виняток при порушенні обмеження унікальності (UNIQUE constraint)."""
