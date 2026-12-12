"""Custom domain and persistence exceptions for `grade_service`."""

from __future__ import annotations


class GradingDatabaseError(Exception):
    """Base exception for student grading persistence and domain errors."""


class InvalidGradeError(GradingDatabaseError, ValueError):
    """Raised when a grade score is non-numeric or outside `[0.0, 100.0]`."""

    def __init__(self, message: str, *, score: object = None) -> None:
        super().__init__(message)
        self.score = score


class EntityNotFoundError(GradingDatabaseError, LookupError):
    """Raised when a requested student, subject, or grade does not exist."""


class DuplicateEntityError(GradingDatabaseError, ValueError):
    """Raised when a `UNIQUE` database constraint is violated."""
