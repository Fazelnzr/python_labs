"""Production FastAPI REST API for the Student Grading System (`grade-service`, Variant 7)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Path,
    Query,
    Request,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from grade_service.analytics import statistics_numpy
from grade_service.config import get_settings
from grade_service.database import SessionLocal, init_db
from grade_service.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    GradingDatabaseError,
    InvalidGradeError,
)
from grade_service.external_api import fetch_many_student_statistics
from grade_service.logging_config import configure_logging
from grade_service.models import Grade, Student, Subject
from grade_service.repositories import GradeRepository, StudentRepository, SubjectRepository
from grade_service.schemas import (
    AssessmentTypeLiteral,
    BatchStatisticsRequest,
    BatchStatisticsResponse,
    ErrorResponse,
    GradeBatchCreateRequest,
    GradeCreate,
    GradeResponse,
    GradeUpdate,
    HealthResponse,
    OverallStatisticsResponse,
    StudentAcademicStatistics,
    StudentCreate,
    StudentResponse,
    StudentUpdate,
    StudentWithStatsResponse,
    SubjectCreate,
    SubjectResponse,
    SubjectStatisticsResponse,
    VectorizedAnalyticsRequest,
    VectorizedAnalyticsResponse,
)
from grade_service.services import STATS_CACHE, GradingService, assign_grades_batch

logger = configure_logging()

AUDIT_EVENTS: list[str] = []


def record_audit_event(message: str) -> None:
    """Background task recording grade mutation events to audit log and logger."""
    AUDIT_EVENTS.append(message)
    logger.info("Audit event recorded: %s", message)


def get_session() -> Generator[Session, None, None]:
    """Dependency-injected SQLAlchemy database session per HTTP request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize database schema, logging, and shared internal `httpx.AsyncClient`."""
    current_settings = get_settings()
    configure_logging(current_settings.log_level)
    logger.info(
        "Starting %s v%s in '%s' environment",
        current_settings.app_name,
        current_settings.app_version,
        current_settings.environment,
    )
    init_db()
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://internal-grading-api",
        timeout=10.0,
    ) as shared_http_client:
        application.state.http_client = shared_http_client
        yield
    logger.info("Shutting down %s", current_settings.app_name)


router = APIRouter()


@router.post(
    "/students",
    response_model=StudentResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Students"],
    summary="Create a new student",
    responses={409: {"model": ErrorResponse, "description": "Duplicate student email"}},
)
async def create_student(payload: StudentCreate, session: SessionDep) -> Student:
    """Create a student record in the database."""
    student = StudentRepository(session).create(
        full_name=payload.full_name,
        group_name=payload.group_name,
        email=payload.email,
    )
    STATS_CACHE.invalidate()
    logger.info("Created student id=%s full_name=%s", student.id, student.full_name)
    return student


@router.get(
    "/students",
    response_model=list[StudentWithStatsResponse],
    tags=["Students"],
    summary="List students with min_average filter, group filter, sorting, and pagination",
)
async def list_students(
    session: SessionDep,
    min_average: Annotated[
        float | None,
        Query(ge=0.0, le=100.0, description="Minimum average score threshold"),
    ] = None,
    group_name: Annotated[
        str | None,
        Query(min_length=1, max_length=50, description="Filter by academic group"),
    ] = None,
    name: Annotated[
        str | None,
        Query(min_length=1, max_length=150, description="Substring search by student name"),
    ] = None,
    sort_by: Annotated[
        Literal["average_score", "full_name", "id"],
        Query(description="Sort key"),
    ] = "average_score",
    order: Annotated[
        Literal["asc", "desc"],
        Query(description="Sort direction"),
    ] = "desc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[StudentWithStatsResponse]:
    """Return students enriched with `average/min/max` and `performance_level`."""
    student_repo = StudentRepository(session)
    service = GradingService(session, use_cache=True)

    if name is not None:
        candidates = student_repo.find_by_name(name)
    elif group_name is not None:
        candidates = student_repo.find_by_group(group_name)
    else:
        candidates = student_repo.get_all()

    if group_name is not None and name is not None:
        candidates = [s for s in candidates if s.group_name == group_name]

    enriched: list[StudentWithStatsResponse] = []
    for student in candidates:
        stats = service.get_student_statistics(student.id)
        avg_val = float(stats["average_score"])
        grades_cnt = int(stats["grades_count"])

        if min_average is not None and (grades_cnt == 0 or avg_val < min_average):
            continue

        enriched.append(
            StudentWithStatsResponse(
                id=student.id,
                full_name=student.full_name,
                group_name=student.group_name,
                email=student.email,
                grades_count=grades_cnt,
                average_score=round(avg_val, 2),
                min_score=float(stats["min_score"]),
                max_score=float(stats["max_score"]),
                performance_level=str(stats["performance_level"]),
            )
        )

    reverse_flag = order == "desc"
    if sort_by == "average_score":
        enriched.sort(key=lambda item: (item.average_score, -item.id), reverse=reverse_flag)
    elif sort_by == "full_name":
        enriched.sort(key=lambda item: item.full_name.lower(), reverse=reverse_flag)
    else:
        enriched.sort(key=lambda item: item.id, reverse=reverse_flag)

    return enriched[offset : offset + limit]


@router.get(
    "/students/{student_id}",
    response_model=StudentResponse,
    tags=["Students"],
    summary="Get student by ID",
    responses={404: {"model": ErrorResponse, "description": "Student not found"}},
)
async def get_student(
    student_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> Student:
    """Retrieve a single student by primary key."""
    student = StudentRepository(session).get_by_id(student_id)
    if student is None:
        raise EntityNotFoundError(f"Student with id={student_id} not found")
    return student


@router.patch(
    "/students/{student_id}",
    response_model=StudentResponse,
    tags=["Students"],
    summary="Partially update student details",
    responses={
        404: {"model": ErrorResponse, "description": "Student not found"},
        409: {"model": ErrorResponse, "description": "Duplicate email"},
    },
)
async def update_student(
    student_id: Annotated[int, Path(gt=0)],
    payload: StudentUpdate,
    session: SessionDep,
) -> Student:
    """Update student name, group, or email."""
    updated = StudentRepository(session).update(
        student_id,
        full_name=payload.full_name,
        group_name=payload.group_name,
        email=payload.email,
    )
    if updated is None:
        raise EntityNotFoundError(f"Student with id={student_id} not found")
    STATS_CACHE.invalidate()
    return updated


@router.delete(
    "/students/{student_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Students"],
    summary="Delete student and cascade grades",
    responses={404: {"model": ErrorResponse, "description": "Student not found"}},
)
async def delete_student(
    student_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> None:
    """Delete a student by primary key (`ON DELETE CASCADE` removes grades)."""
    deleted = StudentRepository(session).delete(student_id)
    if not deleted:
        raise EntityNotFoundError(f"Student with id={student_id} not found")
    STATS_CACHE.invalidate()


@router.get(
    "/students/{student_id}/grades",
    response_model=list[GradeResponse],
    tags=["Students", "Grades"],
    summary="List student grades with optional semester, type, and score filters",
    responses={404: {"model": ErrorResponse, "description": "Student not found"}},
)
async def get_student_grades(
    student_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
    semester: Annotated[int | None, Query(ge=1, le=12)] = None,
    assessment_type: Annotated[AssessmentTypeLiteral | None, Query()] = None,
    min_score: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
) -> list[Grade]:
    """Return all grades belonging to a student."""
    if StudentRepository(session).get_by_id(student_id) is None:
        raise EntityNotFoundError(f"Student with id={student_id} not found")

    grade_repo = GradeRepository(session)
    if semester is None and assessment_type is None and min_score is None:
        return grade_repo.find_by_student(student_id)
    return grade_repo.filter_grades(
        student_id=student_id,
        semester=semester,
        assessment_type=assessment_type,
        min_score=min_score,
    )


@router.get(
    "/students/{student_id}/average",
    response_model=StudentAcademicStatistics,
    tags=["Students", "Statistics"],
    summary="Calculate student average, min, max, credits, and performance level",
    responses={404: {"model": ErrorResponse, "description": "Student not found"}},
)
async def get_student_average(
    student_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> StudentAcademicStatistics:
    """Return full academic statistics for a student (`GET /students/{id}/average`)."""
    stats = GradingService(session, use_cache=True).get_student_statistics(student_id)
    return StudentAcademicStatistics(
        student_id=int(stats["student_id"]),
        full_name=str(stats["full_name"]),
        group_name=str(stats["group_name"]),
        grades_count=int(stats["grades_count"]),
        average_score=round(float(stats["average_score"]), 2),
        weighted_average_score=round(float(stats["weighted_average_score"]), 2),
        min_score=float(stats["min_score"]),
        max_score=float(stats["max_score"]),
        total_credits=int(stats["total_credits"]),
        performance_level=str(stats["performance_level"]),
        is_passing=bool(stats["is_passing"]),
    )


@router.post(
    "/students/statistics/batch",
    response_model=BatchStatisticsResponse,
    tags=["Async Operations", "Statistics"],
    summary="Concurrently fetch academic statistics for multiple students via HTTPX",
    responses={
        404: {"model": ErrorResponse, "description": "One of the students was not found"},
        502: {"model": ErrorResponse, "description": "Upstream HTTP failure"},
        504: {"model": ErrorResponse, "description": "Batch request timed out"},
    },
)
async def batch_student_statistics(
    payload: BatchStatisticsRequest,
    request: Request,
) -> BatchStatisticsResponse:
    """Fetch multiple student statistics concurrently using `Task` + `gather` + `Semaphore`."""
    shared_client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    transport = None if shared_client is not None else httpx.ASGITransport(app=request.app)

    try:
        raw_results = await fetch_many_student_statistics(
            payload.student_ids,
            base_url="http://internal-grading-api",
            max_concurrency=payload.max_concurrency,
            timeout_seconds=payload.timeout_seconds,
            retry_attempts=payload.retry_attempts,
            transport=transport,
            client=shared_client,
        )
    except TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"Batch statistics operation timed out after {payload.timeout_seconds}s",
        ) from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == status.HTTP_404_NOT_FOUND:
            detail_msg = exc.response.json().get("detail", "Requested student not found")
            raise EntityNotFoundError(str(detail_msg)) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream HTTP error during batch fetch: {exc.response.status_code}",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Network error during batch fetch: {exc}",
        ) from exc

    parsed_results = [StudentAcademicStatistics(**item) for item in raw_results]
    overall_avg = (
        round(sum(item.average_score for item in parsed_results) / len(parsed_results), 2)
        if parsed_results
        else 0.0
    )
    return BatchStatisticsResponse(
        requested_count=len(payload.student_ids),
        max_concurrency=payload.max_concurrency,
        results=parsed_results,
        overall_batch_average=overall_avg,
    )


@router.post(
    "/subjects",
    response_model=SubjectResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Subjects"],
    summary="Create a new academic subject",
    responses={409: {"model": ErrorResponse, "description": "Duplicate subject code or title"}},
)
async def create_subject(payload: SubjectCreate, session: SessionDep) -> Subject:
    """Create a new subject record."""
    subject = SubjectRepository(session).create(
        code=payload.code,
        name=payload.name,
        credits=payload.credits,
    )
    STATS_CACHE.invalidate()
    logger.info("Created subject id=%s code=%s", subject.id, subject.code)
    return subject


@router.get(
    "/subjects",
    response_model=list[SubjectResponse],
    tags=["Subjects"],
    summary="List all academic subjects",
)
async def list_subjects(
    session: SessionDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[Subject]:
    """Return paginated list of subjects."""
    return SubjectRepository(session).get_all(offset=offset, limit=limit)


@router.get(
    "/subjects/{subject_id}",
    response_model=SubjectResponse,
    tags=["Subjects"],
    summary="Get subject by ID",
    responses={404: {"model": ErrorResponse, "description": "Subject not found"}},
)
async def get_subject(
    subject_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> Subject:
    """Retrieve a subject by primary key."""
    subject = SubjectRepository(session).get_by_id(subject_id)
    if subject is None:
        raise EntityNotFoundError(f"Subject with id={subject_id} not found")
    return subject


@router.get(
    "/subjects/{subject_id}/statistics",
    response_model=SubjectStatisticsResponse,
    tags=["Subjects", "Statistics"],
    summary="Get grade statistics for a subject",
    responses={404: {"model": ErrorResponse, "description": "Subject not found"}},
)
async def get_subject_statistics(
    subject_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> SubjectStatisticsResponse:
    """Return `COUNT`, `AVG`, `MIN`, and `MAX` for a subject."""
    stats = GradingService(session, use_cache=True).get_subject_statistics(subject_id)
    return SubjectStatisticsResponse(
        subject_id=int(stats["subject_id"]),
        code=str(stats["code"]),
        name=str(stats["name"]),
        count=int(stats["count"]),
        average=round(float(stats["average"]), 2),
        minimum=float(stats["minimum"]),
        maximum=float(stats["maximum"]),
    )


@router.post(
    "/grades",
    response_model=GradeResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Grades"],
    summary="Assign a grade to a student",
    responses={404: {"model": ErrorResponse, "description": "Student or subject not found"}},
)
async def create_grade(
    payload: GradeCreate,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> Grade:
    """Create a grade record, invalidate statistics cache, and log audit event."""
    if StudentRepository(session).get_by_id(payload.student_id) is None:
        raise EntityNotFoundError(f"Student with id={payload.student_id} not found")
    if SubjectRepository(session).get_by_id(payload.subject_id) is None:
        raise EntityNotFoundError(f"Subject with id={payload.subject_id} not found")

    grade = GradeRepository(session).create(
        student_id=payload.student_id,
        subject_id=payload.subject_id,
        score=payload.score,
        semester=payload.semester,
        assessment_type=payload.assessment_type,
    )
    STATS_CACHE.invalidate()
    background_tasks.add_task(
        record_audit_event,
        f"GRADE_CREATED:id={grade.id}:student={grade.student_id}:subject={grade.subject_id}:score={grade.score}",
    )
    return grade


@router.post(
    "/grades/batch",
    response_model=list[GradeResponse],
    status_code=status.HTTP_201_CREATED,
    tags=["Grades"],
    summary="Atomically create multiple grades in one transaction",
    responses={404: {"model": ErrorResponse, "description": "Student or subject not found"}},
)
async def create_grades_batch(
    payload: GradeBatchCreateRequest,
    session: SessionDep,
) -> list[Grade]:
    """Persist a batch of grades atomically with full rollback on error."""
    entries = [item.model_dump() for item in payload.entries]
    return assign_grades_batch(session, entries)


@router.get(
    "/grades",
    response_model=list[GradeResponse],
    tags=["Grades"],
    summary="List grades with multi-criteria filtering",
)
async def list_grades(
    session: SessionDep,
    student_id: Annotated[int | None, Query(gt=0)] = None,
    subject_id: Annotated[int | None, Query(gt=0)] = None,
    semester: Annotated[int | None, Query(ge=1, le=12)] = None,
    assessment_type: Annotated[AssessmentTypeLiteral | None, Query()] = None,
    min_score: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
    max_score: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
) -> list[Grade]:
    """Filter grades by student, subject, semester, type, and score bounds."""
    return GradeRepository(session).filter_grades(
        student_id=student_id,
        subject_id=subject_id,
        semester=semester,
        assessment_type=assessment_type,
        min_score=min_score,
        max_score=max_score,
    )


@router.patch(
    "/grades/{grade_id}",
    response_model=GradeResponse,
    tags=["Grades"],
    summary="Update an existing grade",
    responses={
        400: {"model": ErrorResponse, "description": "Empty update payload"},
        404: {"model": ErrorResponse, "description": "Grade not found"},
    },
)
async def update_grade(
    grade_id: Annotated[int, Path(gt=0)],
    payload: GradeUpdate,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> Grade:
    """Update grade score, semester, or assessment type."""
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one field (score, semester, assessment_type) must be provided",
        )

    repo = GradeRepository(session)
    existing = repo.get_by_id(grade_id)
    if existing is None:
        raise EntityNotFoundError(f"Grade with id={grade_id} not found")

    target_score = (
        float(updates["score"])
        if "score" in updates and updates["score"] is not None
        else existing.score
    )
    updated = repo.update_score(
        grade_id,
        target_score,
        semester=updates.get("semester"),
        assessment_type=updates.get("assessment_type"),
    )
    assert updated is not None
    STATS_CACHE.invalidate()
    background_tasks.add_task(
        record_audit_event,
        f"GRADE_UPDATED:id={updated.id}:score={updated.score}",
    )
    return updated


@router.delete(
    "/grades/{grade_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Grades"],
    summary="Delete a grade by ID",
    responses={404: {"model": ErrorResponse, "description": "Grade not found"}},
)
async def delete_grade(
    grade_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> None:
    """Delete a grade record and invalidate cached statistics."""
    deleted = GradeRepository(session).delete(grade_id)
    if not deleted:
        raise EntityNotFoundError(f"Grade with id={grade_id} not found")
    STATS_CACHE.invalidate()
    background_tasks.add_task(record_audit_event, f"GRADE_DELETED:id={grade_id}")


@router.get(
    "/statistics/overall",
    response_model=OverallStatisticsResponse,
    tags=["Statistics"],
    summary="Get overall grade statistics across all students and subjects",
)
async def get_overall_statistics(session: SessionDep) -> OverallStatisticsResponse:
    """Return global `COUNT`, `AVG`, `MIN`, and `MAX`."""
    stats = GradingService(session).get_overall_statistics()
    return OverallStatisticsResponse(
        count=int(stats["count"]),
        average=round(float(stats["average"]), 2),
        minimum=float(stats["minimum"]),
        maximum=float(stats["maximum"]),
    )


@router.post(
    "/analytics/vectorized",
    response_model=VectorizedAnalyticsResponse,
    tags=["Statistics"],
    summary="Compute vectorized grade analytics via NumPy (Lab_09 optimization)",
)
async def compute_vectorized_analytics(
    payload: VectorizedAnalyticsRequest,
) -> VectorizedAnalyticsResponse:
    """Run vectorized NumPy statistics (`mean`, `min`, `max`, `var`, `std`, threshold count)."""
    stats = statistics_numpy(payload.scores, threshold=payload.threshold)
    return VectorizedAnalyticsResponse(
        count=int(stats["count"]),
        average=round(float(stats["average"]), 4),
        minimum=float(stats["minimum"]),
        maximum=float(stats["maximum"]),
        dispersion=round(float(stats["dispersion"]), 4),
        std=round(float(stats["std"]), 4),
        threshold=payload.threshold,
        above_threshold_count=int(stats["above_threshold_count"]),
    )


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description=(
        "Production-ready Student Grading System REST API (Lab 10, Variant 7). "
        "Integrates FastAPI, Pydantic Settings, SQLAlchemy 2.0 persistence, "
        "NumPy vectorized analytics, LRU caching, Docker, and GitHub Actions CI/CD."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    openapi_tags=[
        {"name": "System", "description": "Service metadata and container health checks"},
        {"name": "Students", "description": "Student CRUD, threshold filtering, and sorting"},
        {"name": "Subjects", "description": "Academic subject management"},
        {"name": "Grades", "description": "Grade assignment, updates, and ACID batches"},
        {"name": "Statistics", "description": "SQL and vectorized NumPy academic analytics"},
        {"name": "Async Operations", "description": "Concurrent HTTPX batch statistics"},
    ],
)


@app.exception_handler(EntityNotFoundError)
async def entity_not_found_handler(_request: Request, exc: EntityNotFoundError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={
            "error": "EntityNotFoundError",
            "detail": str(exc),
            "status_code": status.HTTP_404_NOT_FOUND,
        },
    )


@app.exception_handler(DuplicateEntityError)
async def duplicate_entity_handler(_request: Request, exc: DuplicateEntityError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "error": "DuplicateEntityError",
            "detail": str(exc),
            "status_code": status.HTTP_409_CONFLICT,
        },
    )


@app.exception_handler(InvalidGradeError)
async def invalid_grade_handler(_request: Request, exc: InvalidGradeError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": "InvalidGradeError",
            "detail": str(exc),
            "status_code": 422,
        },
    )


@app.exception_handler(GradingDatabaseError)
async def database_error_handler(_request: Request, exc: GradingDatabaseError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "error": "GradingDatabaseError",
            "detail": str(exc),
            "status_code": status.HTTP_400_BAD_REQUEST,
        },
    )


@app.get(
    "/",
    tags=["System"],
    summary="Root service metadata endpoint",
)
async def root() -> dict[str, str]:
    """Return service metadata and documentation links."""
    active_settings = get_settings()
    return {
        "service": active_settings.app_name,
        "package": "grade-service",
        "variant": "7",
        "version": active_settings.app_version,
        "environment": active_settings.environment,
        "status": "running",
        "health_url": "/health",
        "docs_url": "/docs",
    }


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Production health-check endpoint for Docker and orchestrators",
)
async def health() -> HealthResponse:
    """Return liveness status and active environment (`GET /health`)."""
    active_settings = get_settings()
    return HealthResponse(
        status="ok",
        service=active_settings.app_name,
        version=active_settings.app_version,
        environment=active_settings.environment,
    )


app.include_router(router)
app.include_router(router, prefix="/api/v1")
