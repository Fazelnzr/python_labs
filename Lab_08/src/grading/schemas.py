"""Pydantic-схеми запитів і відповідей REST API системи оцінювання студентів (Варіант 7).

Забезпечують:
- сувору валідацію вхідних даних (ПІБ, група, email, дисципліна, кредити, оцінка 0..100, семестр 1..12);
- серіалізацію ORM-моделей SQLAlchemy 2.0 (`from_attributes=True`);
- документування структури JSON у Swagger UI / OpenAPI.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


AssessmentTypeLiteral = Literal["exam", "credit", "coursework", "retake"]


class StudentCreate(BaseModel):
    """Схема створення нового студента (POST /students)."""

    full_name: str = Field(
        ...,
        min_length=2,
        max_length=150,
        description="Прізвище, ім'я та по батькові студента",
        examples=["Коваленко Анна Сергіївна"],
    )
    group_name: str = Field(
        default="ПІ-21",
        min_length=2,
        max_length=50,
        description="Назва академічної групи",
        examples=["ПІ-21"],
    )
    email: str | None = Field(
        default=None,
        min_length=5,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
        description="Електронна пошта студента (унікальна)",
        examples=["anna.kovalenko@univ.ua"],
    )

    @field_validator("full_name", "group_name")
    @classmethod
    def strip_and_validate_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Field must contain at least 2 non-whitespace characters")
        return cleaned


class StudentUpdate(BaseModel):
    """Схема часткового оновлення даних студента (PATCH /students/{student_id})."""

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
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Field must contain at least 2 non-whitespace characters")
        return cleaned


class StudentResponse(BaseModel):
    """Схема відповіді з інформацією про студента."""

    id: int
    full_name: str
    group_name: str
    email: str | None = None

    model_config = ConfigDict(from_attributes=True)


class StudentWithStatsResponse(BaseModel):
    """Схема студента з академічними показниками (для списку, сортування та фільтрації за min_average)."""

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
    """Повна академічна статистика студента (GET /students/{student_id}/average)."""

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
    """Схема створення навчальної дисципліни (POST /subjects)."""

    code: str = Field(
        ...,
        min_length=2,
        max_length=30,
        description="Унікальний шифр дисципліни",
        examples=["CS-101"],
    )
    name: str = Field(
        ...,
        min_length=2,
        max_length=150,
        description="Унікальна назва навчальної дисципліни",
        examples=["Програмування на Python"],
    )
    credits: int = Field(
        default=4,
        gt=0,
        le=30,
        description="Кількість кредитів ECTS (додатне ціле число)",
        examples=[5],
    )

    @field_validator("code", "name")
    @classmethod
    def strip_subject_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Subject code and name must have at least 2 characters")
        return cleaned


class SubjectResponse(BaseModel):
    """Схема відповіді з інформацією про навчальну дисципліну."""

    id: int
    code: str
    name: str
    credits: int

    model_config = ConfigDict(from_attributes=True)


class SubjectStatisticsResponse(BaseModel):
    """Статистика оцінок з окремої дисципліни."""

    subject_id: int
    code: str
    name: str
    count: int
    average: float
    minimum: float
    maximum: float


class GradeCreate(BaseModel):
    """Схема виставлення нової оцінки студенту (POST /grades)."""

    student_id: int = Field(..., gt=0, description="ID студента")
    subject_id: int = Field(..., gt=0, description="ID навчальної дисципліни")
    score: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Оцінка за 100-бальною шкалою [0.0..100.0]",
        examples=[92.5],
    )
    semester: int = Field(
        default=1,
        ge=1,
        le=12,
        description="Номер семестру [1..12]",
        examples=[1],
    )
    assessment_type: AssessmentTypeLiteral = Field(
        default="exam",
        description="Вид контролю (exam, credit, coursework, retake)",
    )


class GradeUpdate(BaseModel):
    """Схема редагування оцінки студента (PATCH /grades/{grade_id})."""

    score: float | None = Field(default=None, ge=0.0, le=100.0)
    semester: int | None = Field(default=None, ge=1, le=12)
    assessment_type: AssessmentTypeLiteral | None = Field(default=None)


class GradeResponse(BaseModel):
    """Схема відповіді з інформацією про оцінку та автоматично обчисленим рівнем ECTS."""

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
    """Схема пакетного транзакційного виставлення оцінок (POST /grades/batch)."""

    entries: list[GradeCreate] = Field(
        ...,
        min_length=1,
        description="Список оцінок для атомарного збереження в одній транзакції",
    )


class BatchStatisticsRequest(BaseModel):
    """Схема запиту на паралельне отримання академічної статистики декількох студентів."""

    student_ids: list[int] = Field(
        ...,
        min_length=1,
        description="Список ID студентів для паралельного опитування через asyncio.Task + gather + Semaphore + HTTPX",
        examples=[[1, 2, 3]],
    )
    max_concurrency: int = Field(
        default=3,
        ge=1,
        le=20,
        description="Максимальна кількість одночасних HTTP-запитів (asyncio.Semaphore)",
    )
    timeout_seconds: float = Field(
        default=5.0,
        gt=0.0,
        le=30.0,
        description="Максимальний час очікування виконання операції (timeout)",
    )
    retry_attempts: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Кількість спроб повторного запиту при тимчасовій помилці (retry)",
    )


class BatchStatisticsResponse(BaseModel):
    """Результат асинхронної пакетної агрегації статистики декількох студентів."""

    requested_count: int
    max_concurrency: int
    results: list[StudentAcademicStatistics]
    overall_batch_average: float


class OverallStatisticsResponse(BaseModel):
    """Загальна статистика оцінок по всій системі."""

    count: int
    average: float
    minimum: float
    maximum: float


class ErrorResponse(BaseModel):
    """Структурована JSON-відповідь про помилку."""

    error: str
    detail: str
    status_code: int
