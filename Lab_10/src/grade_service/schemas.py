"""Pydantic v2 request and response schemas for `grade_service` REST API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AssessmentTypeLiteral = Literal["exam", "credit", "coursework", "retake"]


class HealthResponse(BaseModel):
    """Health-check payload returned by `GET /health`."""

    status: str = Field(default="ok", examples=["ok"])
    service: str = Field(examples=["Student Grading System"])
    version: str = Field(examples=["1.0.0"])
    environment: str = Field(examples=["production"])


class StudentCreate(BaseModel):
    """Payload for `POST /students`."""

    full_name: str = Field(
        ...,
        min_length=2,
        max_length=150,
        description="Student full name",
        examples=["Коваленко Анна Сергіївна"],
    )
    group_name: str = Field(
        default="ПІ-21",
        min_length=2,
        max_length=50,
        description="Academic group identifier",
        examples=["ПІ-21"],
    )
    email: str | None = Field(
        default=None,
        min_length=5,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
        description="Unique student email address",
        examples=["anna.kovalenko@univ.ua"],
    )

    @field_validator("full_name", "group_name")
    @classmethod
    def strip_and_validate_non_empty(cls, value: str) -> str:
        """Trim surrounding whitespace and verify minimum length."""
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Field must contain at least 2 non-whitespace characters")
        return cleaned


class StudentUpdate(BaseModel):
    """Payload for `PATCH /students/{student_id}`."""

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    group_name: str | None = Field(default=None, min_length=2, max_length=50)
    email: str | None = Field(
        default=None,
        min_length=5,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )

    @field_validator("full_name", "group_name")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        """Trim optional text fields when provided."""
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Field must contain at least 2 non-whitespace characters")
        return cleaned


class StudentResponse(BaseModel):
    """Serialized student entity."""

    id: int
    full_name: str
    group_name: str
    email: str | None = None

    model_config = ConfigDict(from_attributes=True)


class StudentWithStatsResponse(BaseModel):
    """Student summary enriched with computed academic metrics."""

    id: int
    full_name: str
    group_name: str
    email: str | None = None
    grades_count: int
    average_score: float
    min_score: float
    max_score: float
    performance_level: str


class StudentAcademicStatistics(BaseModel):
    """Detailed academic statistics returned by `GET /students/{student_id}/average`."""

    student_id: int
    full_name: str
    group_name: str
    grades_count: int
    average_score: float
    weighted_average_score: float
    min_score: float
    max_score: float
    total_credits: int
    performance_level: str
    is_passing: bool


class SubjectCreate(BaseModel):
    """Payload for `POST /subjects`."""

    code: str = Field(
        ...,
        min_length=2,
        max_length=30,
        description="Unique subject code",
        examples=["CS-101"],
    )
    name: str = Field(
        ...,
        min_length=2,
        max_length=150,
        description="Unique subject title",
        examples=["Програмування на Python"],
    )
    credits: int = Field(
        default=4,
        gt=0,
        le=30,
        description="ECTS credits",
        examples=[5],
    )

    @field_validator("code", "name")
    @classmethod
    def strip_subject_fields(cls, value: str) -> str:
        """Trim and validate subject code and name."""
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Subject code and name must have at least 2 characters")
        return cleaned


class SubjectResponse(BaseModel):
    """Serialized academic subject entity."""

    id: int
    code: str
    name: str
    credits: int

    model_config = ConfigDict(from_attributes=True)


class SubjectStatisticsResponse(BaseModel):
    """Aggregated grade statistics for a single subject."""

    subject_id: int
    code: str
    name: str
    count: int
    average: float
    minimum: float
    maximum: float


class GradeCreate(BaseModel):
    """Payload for `POST /grades`."""

    student_id: int = Field(..., gt=0, description="Student ID")
    subject_id: int = Field(..., gt=0, description="Subject ID")
    score: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Numeric score in [0.0, 100.0]",
        examples=[92.5],
    )
    semester: int = Field(
        default=1,
        ge=1,
        le=12,
        description="Academic semester [1..12]",
        examples=[1],
    )
    assessment_type: AssessmentTypeLiteral = Field(
        default="exam",
        description="Assessment type (exam, credit, coursework, retake)",
    )


class GradeUpdate(BaseModel):
    """Payload for `PATCH /grades/{grade_id}`."""

    score: float | None = Field(default=None, ge=0.0, le=100.0)
    semester: int | None = Field(default=None, ge=1, le=12)
    assessment_type: AssessmentTypeLiteral | None = Field(default=None)


class GradeResponse(BaseModel):
    """Serialized grade record with computed ECTS letter and passing flag."""

    id: int
    student_id: int
    subject_id: int
    score: float
    semester: int | None = None
    assessment_type: str | None = None
    ects_letter: str
    is_passing: bool

    model_config = ConfigDict(from_attributes=True)


class GradeBatchCreateRequest(BaseModel):
    """Payload for transactional batch grade creation (`POST /grades/batch`)."""

    entries: list[GradeCreate] = Field(
        ...,
        min_length=1,
        description="Grades to save atomically in one database transaction",
    )


class BatchStatisticsRequest(BaseModel):
    """Payload for concurrent HTTPX statistics aggregation (`POST /students/statistics/batch`)."""

    student_ids: list[int] = Field(
        ...,
        min_length=1,
        description="Student IDs to query concurrently",
        examples=[[1, 2, 3]],
    )
    max_concurrency: int = Field(default=3, ge=1, le=20)
    timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)
    retry_attempts: int = Field(default=3, ge=1, le=5)


class BatchStatisticsResponse(BaseModel):
    """Aggregated response for `POST /students/statistics/batch`."""

    requested_count: int
    max_concurrency: int
    results: list[StudentAcademicStatistics]
    overall_batch_average: float


class OverallStatisticsResponse(BaseModel):
    """Global grade summary across all students and subjects."""

    count: int
    average: float
    minimum: float
    maximum: float


class VectorizedAnalyticsRequest(BaseModel):
    """Payload for `POST /analytics/vectorized` (NumPy optimization from Lab_09)."""

    scores: list[float] = Field(
        ...,
        min_length=1,
        description="Numeric grade scores in [0.0, 100.0] to analyze via NumPy",
        examples=[[95.0, 88.0, 76.0, 91.5, 84.0]],
    )
    threshold: float = Field(
        default=85.0,
        ge=0.0,
        le=100.0,
        description="Threshold score for high-performance count",
    )


class VectorizedAnalyticsResponse(BaseModel):
    """Vectorized NumPy statistics summary."""

    count: int
    average: float
    minimum: float
    maximum: float
    dispersion: float
    std: float
    threshold: float
    above_threshold_count: int


class ErrorResponse(BaseModel):
    """Standardized JSON error envelope."""

    error: str
    detail: str
    status_code: int
