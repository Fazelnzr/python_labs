"""Демонстраційна точка входу лабораторної роботи №8 (Варіант 7: Система оцінювання студентів).

Демонструє:
- роботу persistence layer (SQLite + SQLAlchemy 2.0 + Repository + Service Layer);
- асинхронну взаємодію з FastAPI REST API через `httpx.AsyncClient`;
- паралельне отримання академічної статистики декількох студентів (`asyncio.Task`, `asyncio.gather`, `Semaphore`, `timeout`, `retry`).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI
import httpx
from sqlalchemy.orm import Session, sessionmaker

from grading.api import app, get_session
from grading.database import create_sqlite_engine, init_db
from grading.db_api import find_grades_by_student_or_subject, get_raw_sql_aggregates
from grading.exceptions import InvalidGradeError
from grading.external_api import fetch_many_student_statistics
from grading.models import Base
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.services import GradingService, assign_grades_batch


def run_demo(db_path: Path | None = None) -> None:
    """Запускає демонстрацію persistence layer та асинхронного REST API (FastAPI + HTTPX)."""
    target_db = db_path or Path("grading.db")
    db_url = f"sqlite:///{target_db}"
    demo_engine = create_sqlite_engine(db_url, echo=False)

    Base.metadata.drop_all(demo_engine)
    init_db(demo_engine)

    DemoSession = sessionmaker(bind=demo_engine, autoflush=False, expire_on_commit=False)

    print("=" * 84)
    print("ЛАБОРАТОРНА РОБОТА №8 (ВАРІАНТ 7): СИСТЕМА ОЦІНЮВАННЯ СТУДЕНТІВ — REST API")
    print("=" * 84)

    with DemoSession() as session:
        student_repo = StudentRepository(session)
        subject_repo = SubjectRepository(session)
        grade_repo = GradeRepository(session)
        service = GradingService(session, passing_threshold=60.0)

        anna = student_repo.create("Коваленко Анна Сергіївна", "ПІ-21", "anna.kovalenko@univ.ua")
        oleh = student_repo.create("Мельник Олег Ігорович", "ПІ-21", "oleh.melnyk@univ.ua")
        iryna = student_repo.create("Бондар Ірина Василівна", "ПІ-22", "iryna.bondar@univ.ua")
        taras = student_repo.create("Шевченко Тарас Григорович", "ПІ-22", "taras.shevchenko@univ.ua")

        sub_python = subject_repo.create("CS-101", "Програмування на Python", credits=5)
        sub_db = subject_repo.create("CS-102", "Реляційні бази даних та SQL", credits=4)
        sub_algo = subject_repo.create("CS-103", "Алгоритми і структури даних", credits=5)

        batch_entries = [
            {"student_id": anna.id, "subject_id": sub_python.id, "score": 96.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": anna.id, "subject_id": sub_db.id, "score": 92.5, "semester": 1, "assessment_type": "exam"},
            {"student_id": anna.id, "subject_id": sub_algo.id, "score": 94.0, "semester": 1, "assessment_type": "coursework"},
            {"student_id": oleh.id, "subject_id": sub_python.id, "score": 81.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": oleh.id, "subject_id": sub_db.id, "score": 76.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": oleh.id, "subject_id": sub_algo.id, "score": 78.5, "semester": 1, "assessment_type": "coursework"},
            {"student_id": iryna.id, "subject_id": sub_python.id, "score": 91.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": iryna.id, "subject_id": sub_db.id, "score": 88.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": iryna.id, "subject_id": sub_algo.id, "score": 86.5, "semester": 1, "assessment_type": "coursework"},
            {"student_id": taras.id, "subject_id": sub_python.id, "score": 65.0, "semester": 1, "assessment_type": "exam"},
            {"student_id": taras.id, "subject_id": sub_db.id, "score": 58.0, "semester": 1, "assessment_type": "credit"},
        ]
        assign_grades_batch(session, batch_entries)

        taras_grades = grade_repo.find_by_student(taras.id)
        if taras_grades:
            grade_repo.update_score(taras_grades[-1].id, 64.0, assessment_type="retake")

        count_before = grade_repo.count()
        try:
            assign_grades_batch(
                session,
                [
                    {"student_id": taras.id, "subject_id": sub_algo.id, "score": 75.0, "semester": 2},
                    {"student_id": taras.id, "subject_id": sub_python.id, "score": 145.0, "semester": 2},
                ],
            )
        except InvalidGradeError as err:
            print(f"\n[Транзакція Rollback] Перехоплено некоректну оцінку: {err}")
        count_after = grade_repo.count()
        print(f"[Перевірка Atomicity] Кількість оцінок до транзакції: {count_before}, після rollback: {count_after}")

        print("\nРейтинг студентів за середнім балом (SQL JOIN + GROUP BY + ORDER BY AVG):")
        print(f"{'ID':>3} | {'ПІБ студента':<30} | {'Група':<6} | {'Оцінок':>6} | {'Сер. бал':>8} | {'Мін':>6} | {'Макс':>6} | {'Рівень успішності'}")
        print("-" * 98)
        for item in service.get_students_sorted_by_average(descending=True):
            print(
                f"{item['student_id']:3d} | {item['full_name']:<30} | {item['group_name']:<6} | "
                f"{item['grades_count']:6d} | {item['average_score']:8.2f} | "
                f"{item['min_score']:6.1f} | {item['max_score']:6.1f} | {item['performance_level']}"
            )

        student_ids = [anna.id, oleh.id, iryna.id, taras.id]

    async def _run_async_api_demo(target_app: FastAPI, ids: list[int]) -> None:
        def _override_session():
            with DemoSession() as s:
                yield s

        target_app.dependency_overrides[get_session] = _override_session
        try:
            transport = httpx.ASGITransport(app=target_app)
            print("\n[Async HTTPX + Task + gather + Semaphore(3)] Паралельне завантаження статистики студентів:")
            stats_list = await fetch_many_student_statistics(
                ids,
                base_url="http://demo-api",
                max_concurrency=3,
                timeout_seconds=5.0,
                retry_attempts=3,
                transport=transport,
            )
            for st in stats_list:
                print(
                    f" * ID={st['student_id']} {st['full_name']}: "
                    f"AVG={st['average_score']:.2f}, MIN={st['min_score']:.1f}, "
                    f"MAX={st['max_score']:.1f}, Кредити={st['total_credits']}, "
                    f"Рівень={st['performance_level']}"
                )

            async with httpx.AsyncClient(transport=transport, base_url="http://demo-api") as client:
                resp = await client.get("/students", params={"min_average": 85.0})
                top_students = resp.json()
                print("\n[GET /students?min_average=85.0] Відповідь REST API:")
                for ts in top_students:
                    print(f" - {ts['full_name']} ({ts['group_name']}): average_score={ts['average_score']}")
        finally:
            target_app.dependency_overrides.pop(get_session, None)

    asyncio.run(_run_async_api_demo(app, student_ids))

    db_api_rows = find_grades_by_student_or_subject(
        target_db,
        student_name="Коваленко Анна Сергіївна",
    )
    raw_agg = get_raw_sql_aggregates(target_db)
    print(
        f"\n[DB-API Перевірка] Записів Анни Коваленко: {len(db_api_rows)}, "
        f"Загалом у БД: COUNT={raw_agg['count']}, AVG={raw_agg['average']:.2f}"
    )
    print("=" * 84)

    demo_engine.dispose()


def main() -> None:
    """Точка входу консольного застосунку."""
    run_demo()


if __name__ == "__main__":
    main()
