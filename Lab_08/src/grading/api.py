"""FastAPI REST API для системи оцінювання студентів (Варіант 7).

Архітектура:
HTTP Client -> FastAPI REST API -> Pydantic Schemas -> Service Layer -> Repository Layer -> SQLite DB.

Основні можливості:
- Ресурси: students, subjects, grades;
- Варіант 7 endpoints:
  * POST   /students
  * GET    /students?min_average={value}&group_name=...&name=...&sort_by=...&order=...&offset=...&limit=...
  * GET    /students/{student_id}
  * PATCH  /students/{student_id}
  * DELETE /students/{student_id}
  * GET    /students/{student_id}/grades
  * GET    /students/{student_id}/average
  * POST   /students/statistics/batch  (асинхронне паралельне отримання статистики через Task + gather + Semaphore + HTTPX + timeout + retry)
  * POST   /subjects
  * GET    /subjects
  * GET    /subjects/{subject_id}
  * GET    /subjects/{subject_id}/statistics
  * POST   /grades
  * POST   /grades/batch               (транзакційне виставлення оцінок із commit/rollback)
  * GET    /grades
  * PATCH  /grades/{grade_id}
  * DELETE /grades/{grade_id}
  * GET    /statistics/overall
- API Versioning: дублювання маршрутів під префіксом `/api/v1` через `APIRouter`;
- Custom Exception Handlers для `EntityNotFoundError`, `DuplicateEntityError`, `InvalidGradeError`, `GradingDatabaseError`;
- Lifecycle management (`lifespan`) для ініціалізації схеми БД та спільного `httpx.AsyncClient`.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException, Path, Query, Request, status
from fastapi.responses import JSONResponse
import httpx
from sqlalchemy.orm import Session

from grading.database import SessionLocal, init_db
from grading.exceptions import (
    DuplicateEntityError,
    EntityNotFoundError,
    GradingDatabaseError,
    InvalidGradeError,
)
from grading.external_api import fetch_many_student_statistics
from grading.models import Grade, Student, Subject
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.schemas import (
    AssessmentTypeLiteral,
    BatchStatisticsRequest,
    BatchStatisticsResponse,
    ErrorResponse,
    GradeBatchCreateRequest,
    GradeCreate,
    GradeResponse,
    GradeUpdate,
    OverallStatisticsResponse,
    StudentAcademicStatistics,
    StudentCreate,
    StudentResponse,
    StudentUpdate,
    StudentWithStatsResponse,
    SubjectCreate,
    SubjectResponse,
    SubjectStatisticsResponse,
)
from grading.services import GradingService, assign_grades_batch

AUDIT_EVENTS: list[str] = []


def record_audit_event(message: str) -> None:
    """Фонове завдання (BackgroundTask) для журналювання подій змін оцінок."""
    AUDIT_EVENTS.append(message)


def get_session() -> Generator[Session, None, None]:
    """Dependency Injection генератор сесії SQLAlchemy для кожного HTTP-запиту."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Керує життєвим циклом застосунку: ініціалізує БД та повторно використовуваний `httpx.AsyncClient`."""
    init_db()
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://internal-grading-api",
        timeout=10.0,
    ) as shared_http_client:
        application.state.http_client = shared_http_client
        yield


router = APIRouter()


# ---------------------------------------------------------------------------
# STUDENTS ENDPOINTS
# ---------------------------------------------------------------------------


@router.post(
    "/students",
    response_model=StudentResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Students"],
    summary="Створити нового студента",
    responses={409: {"model": ErrorResponse, "description": "Дублікат email студента"}},
)
async def create_student(
    payload: StudentCreate,
    session: SessionDep,
) -> Student:
    """Створює нового студента в базі даних."""
    repo = StudentRepository(session)
    return repo.create(
        full_name=payload.full_name,
        group_name=payload.group_name,
        email=payload.email,
    )


@router.get(
    "/students",
    response_model=list[StudentWithStatsResponse],
    tags=["Students"],
    summary="Отримати список студентів із фільтрацією за min_average, групою, сортуванням і пагінацією",
)
async def list_students(
    session: SessionDep,
    min_average: Annotated[
        float | None,
        Query(
            ge=0.0,
            le=100.0,
            description="Мінімальний середній бал студента (пошук студентів із середнім балом вище/рівним заданому)",
        ),
    ] = None,
    group_name: Annotated[
        str | None,
        Query(min_length=1, max_length=50, description="Фільтрація за назвою академічної групи"),
    ] = None,
    name: Annotated[
        str | None,
        Query(min_length=1, max_length=150, description="Пошук за частиною ПІБ студента"),
    ] = None,
    sort_by: Annotated[
        Literal["average_score", "full_name", "id"],
        Query(description="Поле сортування студентів"),
    ] = "average_score",
    order: Annotated[
        Literal["asc", "desc"],
        Query(description="Напрямок сортування (asc або desc)"),
    ] = "desc",
    offset: Annotated[
        int,
        Query(ge=0, description="Зміщення для пагінації (offset)"),
    ] = 0,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Максимальна кількість записів (limit)"),
    ] = 50,
) -> list[StudentWithStatsResponse]:
    """Повертає список студентів разом з їхніми академічними показниками.

    Підтримує:
    - `GET /students?min_average={value}` (Варіант 7: пошук студентів із середнім балом >= value);
    - фільтрацію за `group_name` та пошук за `name`;
    - сортування студентів за `average_score`, `full_name` або `id` (`asc`/`desc`);
    - пагінацію (`offset`, `limit`).
    """
    student_repo = StudentRepository(session)
    service = GradingService(session)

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

        if min_average is not None:
            if grades_cnt == 0 or avg_val < min_average:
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
    summary="Отримати дані студента за ID",
    responses={404: {"model": ErrorResponse, "description": "Студента не знайдено"}},
)
async def get_student(
    student_id: Annotated[int, Path(gt=0, description="Унікальний ідентифікатор студента")],
    session: SessionDep,
) -> Student:
    """Повертає студента за його первинним ключем."""
    student = StudentRepository(session).get_by_id(student_id)
    if student is None:
        raise EntityNotFoundError(f"Student with id={student_id} not found")
    return student


@router.patch(
    "/students/{student_id}",
    response_model=StudentResponse,
    tags=["Students"],
    summary="Частково оновити інформацію про студента",
    responses={
        404: {"model": ErrorResponse, "description": "Студента не знайдено"},
        409: {"model": ErrorResponse, "description": "Дублікат email"},
    },
)
async def update_student(
    student_id: Annotated[int, Path(gt=0)],
    payload: StudentUpdate,
    session: SessionDep,
) -> Student:
    """Частково оновлює ПІБ, групу або email студента."""
    repo = StudentRepository(session)
    updated = repo.update(
        student_id,
        full_name=payload.full_name,
        group_name=payload.group_name,
        email=payload.email,
    )
    if updated is None:
        raise EntityNotFoundError(f"Student with id={student_id} not found")
    return updated


@router.delete(
    "/students/{student_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Students"],
    summary="Видалити студента та всі його оцінки (каскадно)",
    responses={404: {"model": ErrorResponse, "description": "Студента не знайдено"}},
)
async def delete_student(
    student_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> None:
    """Видаляє студента за ID (оцінки видаляються автоматично завдяки ON DELETE CASCADE)."""
    deleted = StudentRepository(session).delete(student_id)
    if not deleted:
        raise EntityNotFoundError(f"Student with id={student_id} not found")


@router.get(
    "/students/{student_id}/grades",
    response_model=list[GradeResponse],
    tags=["Students", "Grades"],
    summary="Отримати оцінки студента з можливістю фільтрації за семестром і типом контролю",
    responses={404: {"model": ErrorResponse, "description": "Студента не знайдено"}},
)
async def get_student_grades(
    student_id: Annotated[int, Path(gt=0, description="ID студента")],
    session: SessionDep,
    semester: Annotated[int | None, Query(ge=1, le=12, description="Фільтр за номером семестру")] = None,
    assessment_type: Annotated[
        AssessmentTypeLiteral | None,
        Query(description="Фільтр за видом контролю (exam, credit, coursework, retake)"),
    ] = None,
    min_score: Annotated[float | None, Query(ge=0.0, le=100.0, description="Мінімальний бал")] = None,
) -> list[Grade]:
    """Повертає всі оцінки студента (Варіант 7: `GET /students/{id}/grades`)."""
    student = StudentRepository(session).get_by_id(student_id)
    if student is None:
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
    summary="Обчислити середній, мінімальний, максимальний бал та рівень успішності студента",
    responses={404: {"model": ErrorResponse, "description": "Студента не знайдено"}},
)
async def get_student_average(
    student_id: Annotated[int, Path(gt=0, description="ID студента")],
    session: SessionDep,
) -> StudentAcademicStatistics:
    """Повертає академічну статистику студента (Варіант 7: `GET /students/{id}/average`)."""
    stats = GradingService(session).get_student_statistics(student_id)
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
    summary="Асинхронно та паралельно отримати академічну статистику декількох студентів",
    responses={
        404: {"model": ErrorResponse, "description": "Одного зі студентів не знайдено"},
        502: {"model": ErrorResponse, "description": "Помилка HTTP-взаємодії після повторних спроб"},
        504: {"model": ErrorResponse, "description": "Перевищено час очікування (timeout)"},
    },
)
async def batch_student_statistics(
    payload: BatchStatisticsRequest,
    request: Request,
) -> BatchStatisticsResponse:
    """Асинхронне завдання Варіанта 7:

    Паралельно отримує академічну статистику декількох студентів через HTTPX (`httpx.AsyncClient`),
    плануючи кожен запит як `asyncio.Task`, об'єднуючи їх через `asyncio.gather()`,
    обмежуючи паралелізм за допомогою `asyncio.Semaphore`, контролюючи час виконання через `timeout`
    та виконуючи повторні спроби `retry` у разі тимчасових збоїв.
    """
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
    except asyncio.TimeoutError as exc:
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


# ---------------------------------------------------------------------------
# SUBJECTS ENDPOINTS
# ---------------------------------------------------------------------------


@router.post(
    "/subjects",
    response_model=SubjectResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Subjects"],
    summary="Створити нову навчальну дисципліну",
    responses={409: {"model": ErrorResponse, "description": "Дублікат шифру або назви дисципліни"}},
)
async def create_subject(
    payload: SubjectCreate,
    session: SessionDep,
) -> Subject:
    """Створює нову навчальну дисципліну (Варіант 7: `POST /subjects`)."""
    repo = SubjectRepository(session)
    return repo.create(
        code=payload.code,
        name=payload.name,
        credits=payload.credits,
    )


@router.get(
    "/subjects",
    response_model=list[SubjectResponse],
    tags=["Subjects"],
    summary="Отримати список усіх навчальних дисциплін",
)
async def list_subjects(
    session: SessionDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[Subject]:
    """Повертає список дисциплін із пагінацією."""
    return SubjectRepository(session).get_all(offset=offset, limit=limit)


@router.get(
    "/subjects/{subject_id}",
    response_model=SubjectResponse,
    tags=["Subjects"],
    summary="Отримати дисципліну за ID",
    responses={404: {"model": ErrorResponse, "description": "Дисципліну не знайдено"}},
)
async def get_subject(
    subject_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> Subject:
    """Повертає інформацію про дисципліну за її первинним ключем."""
    subject = SubjectRepository(session).get_by_id(subject_id)
    if subject is None:
        raise EntityNotFoundError(f"Subject with id={subject_id} not found")
    return subject


@router.get(
    "/subjects/{subject_id}/statistics",
    response_model=SubjectStatisticsResponse,
    tags=["Subjects", "Statistics"],
    summary="Отримати статистику оцінок з дисципліни",
    responses={404: {"model": ErrorResponse, "description": "Дисципліну не знайдено"}},
)
async def get_subject_statistics(
    subject_id: Annotated[int, Path(gt=0)],
    session: SessionDep,
) -> SubjectStatisticsResponse:
    """Обчислює COUNT, AVG, MIN, MAX оцінок з обраної дисципліни."""
    stats = GradingService(session).get_subject_statistics(subject_id)
    return SubjectStatisticsResponse(
        subject_id=int(stats["subject_id"]),
        code=str(stats["code"]),
        name=str(stats["name"]),
        count=int(stats["count"]),
        average=round(float(stats["average"]), 2),
        minimum=float(stats["minimum"]),
        maximum=float(stats["maximum"]),
    )


# ---------------------------------------------------------------------------
# GRADES ENDPOINTS
# ---------------------------------------------------------------------------


@router.post(
    "/grades",
    response_model=GradeResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Grades"],
    summary="Виставити нову оцінку студенту з дисципліни",
    responses={404: {"model": ErrorResponse, "description": "Студента або дисципліну не знайдено"}},
)
async def create_grade(
    payload: GradeCreate,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> Grade:
    """Виставляє оцінку студенту (Варіант 7: `POST /grades`) та записує аудит-подію у фоні."""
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
    summary="Транзакційне пакетне виставлення оцінок (ACID commit / rollback)",
    responses={404: {"model": ErrorResponse, "description": "Студента або дисципліну не знайдено"}},
)
async def create_grades_batch(
    payload: GradeBatchCreateRequest,
    session: SessionDep,
) -> list[Grade]:
    """Використовує транзакційну функцію `assign_grades_batch` із Lab_07."""
    entries = [item.model_dump() for item in payload.entries]
    return assign_grades_batch(session, entries)


@router.get(
    "/grades",
    response_model=list[GradeResponse],
    tags=["Grades"],
    summary="Отримати список оцінок із багатокритеріальною фільтрацією",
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
    """Повертає відфільтрований список оцінок."""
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
    summary="Редагувати виставлену оцінку студента",
    responses={
        400: {"model": ErrorResponse, "description": "Не передано жодного поля для оновлення"},
        404: {"model": ErrorResponse, "description": "Оцінку не знайдено"},
    },
)
async def update_grade(
    grade_id: Annotated[int, Path(gt=0, description="ID оцінки")],
    payload: GradeUpdate,
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> Grade:
    """Оновлює бал, семестр або тип контролю оцінки (Варіант 7: `PATCH /grades/{id}`)."""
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

    target_score = float(updates["score"]) if "score" in updates and updates["score"] is not None else existing.score
    updated = repo.update_score(
        grade_id,
        target_score,
        semester=updates.get("semester"),
        assessment_type=updates.get("assessment_type"),
    )
    assert updated is not None
    background_tasks.add_task(
        record_audit_event,
        f"GRADE_UPDATED:id={updated.id}:score={updated.score}",
    )
    return updated


@router.delete(
    "/grades/{grade_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Grades"],
    summary="Видалити оцінку за ID",
    responses={404: {"model": ErrorResponse, "description": "Оцінку не знайдено"}},
)
async def delete_grade(
    grade_id: Annotated[int, Path(gt=0, description="ID оцінки")],
    session: SessionDep,
    background_tasks: BackgroundTasks,
) -> None:
    """Видаляє оцінку студента з бази даних (Варіант 7: `DELETE /grades/{id}`)."""
    deleted = GradeRepository(session).delete(grade_id)
    if not deleted:
        raise EntityNotFoundError(f"Grade with id={grade_id} not found")
    background_tasks.add_task(record_audit_event, f"GRADE_DELETED:id={grade_id}")


@router.get(
    "/statistics/overall",
    response_model=OverallStatisticsResponse,
    tags=["Statistics"],
    summary="Отримати загальну статистику оцінок по всій базі даних",
)
async def get_overall_statistics(session: SessionDep) -> OverallStatisticsResponse:
    """Повертає загальну кількість оцінок, середній, мінімальний та максимальний бал."""
    stats = GradingService(session).get_overall_statistics()
    return OverallStatisticsResponse(
        count=int(stats["count"]),
        average=round(float(stats["average"]), 2),
        minimum=float(stats["minimum"]),
        maximum=float(stats["maximum"]),
    )


# ---------------------------------------------------------------------------
# FASTAPI APPLICATION & CUSTOM EXCEPTION HANDLERS
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Student Grading System REST API",
    description=(
        "Асинхронний REST API системи оцінювання студентів (Лабораторна робота №8, Варіант 7). "
        "Інтегрує FastAPI, Pydantic v2, SQLAlchemy 2.0 Repository/Service Layers, HTTPX та asyncio "
        "(Task, gather, Semaphore, timeout, retry)."
    ),
    version="0.8.0",
    lifespan=lifespan,
    openapi_tags=[
        {"name": "System", "description": "Перевірка стану REST API"},
        {"name": "Students", "description": "Управління студентами, фільтрація за min_average та сортування"},
        {"name": "Subjects", "description": "Управління навчальними дисциплінами"},
        {"name": "Grades", "description": "Виставлення, редагування, видалення та транзакційні пакети оцінок"},
        {"name": "Statistics", "description": "Академічна успішність студентів та агрегована аналітика"},
        {"name": "Async Operations", "description": "Паралельні асинхронні запити з Task, gather, Semaphore, HTTPX, timeout і retry"},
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
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "InvalidGradeError",
            "detail": str(exc),
            "status_code": status.HTTP_422_UNPROCESSABLE_ENTITY,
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
    summary="Кореневий endpoint перевірки працездатності API",
)
async def root() -> dict[str, str]:
    """Повертає інформацію про стан сервісу та посилання на документацію."""
    return {
        "service": "Student Grading System REST API",
        "variant": "7",
        "version": "0.8.0",
        "status": "running",
        "docs_url": "/docs",
    }


app.include_router(router)
app.include_router(router, prefix="/api/v1")
