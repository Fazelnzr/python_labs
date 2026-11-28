"""Демонстраційна точка входу лабораторної роботи №7 (Варіант 7: Система оцінювання студентів)."""

from __future__ import annotations

from pathlib import Path

from grading.database import SessionLocal, create_sqlite_engine, init_db
from grading.db_api import find_grades_by_student_or_subject, get_raw_sql_aggregates
from grading.exceptions import InvalidGradeError
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.services import GradingService, assign_grades_batch


def run_demo(db_path: Path | None = None) -> None:
    """Запускає повну демонстрацію роботи з БД SQLite, SQLAlchemy ORM, DB-API та транзакціями."""
    target_db = db_path or Path("grading.db")
    db_url = f"sqlite:///{target_db}"
    demo_engine = create_sqlite_engine(db_url, echo=False)
    from grading.models import Base

    Base.metadata.drop_all(demo_engine)
    init_db(demo_engine)

    from sqlalchemy.orm import sessionmaker

    DemoSession = sessionmaker(bind=demo_engine, autoflush=False, expire_on_commit=False)

    print("=" * 78)
    print("ЛАБОРАТОРНА РОБОТА №7 (ВАРІАНТ 7): СИСТЕМА ОЦІНЮВАННЯ СТУДЕНТІВ")
    print("=" * 78)

    with DemoSession() as session:
        student_repo = StudentRepository(session)
        subject_repo = SubjectRepository(session)
        grade_repo = GradeRepository(session)
        service = GradingService(session, passing_threshold=60.0)

        # 1. Створення студентів (CRUD: Create)
        anna = student_repo.create("Коваленко Анна Сергіївна", "ПІ-21", "anna.kovalenko@univ.ua")
        oleh = student_repo.create("Мельник Олег Ігорович", "ПІ-21", "oleh.melnyk@univ.ua")
        iryna = student_repo.create("Бондар Ірина Василівна", "ПІ-22", "iryna.bondar@univ.ua")
        taras = student_repo.create("Шевченко Тарас Григорович", "ПІ-22", "taras.shevchenko@univ.ua")

        # 2. Створення дисциплін (CRUD: Create)
        sub_python = subject_repo.create("CS-101", "Програмування на Python", credits=5)
        sub_db = subject_repo.create("CS-102", "Реляційні бази даних та SQL", credits=4)
        sub_algo = subject_repo.create("CS-103", "Алгоритми і структури даних", credits=5)

        # 3. Транзакційне пакетне виставлення оцінок (commit)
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

        # 4. Оновлення оцінки через Repository (CRUD: Update)
        taras_grades = grade_repo.find_by_student(taras.id)
        if taras_grades:
            grade_repo.update_score(taras_grades[-1].id, 64.0, assessment_type="retake")

        # 5. Демонстрація rollback при помилці в пакетній транзакції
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

        # 6. Виведення рейтингу студентів (сортування за середнім балом)
        print("\nРейтинг студентів за середнім балом (SQL JOIN + GROUP BY + ORDER BY AVG):")
        print(f"{'ID':>3} | {'ПІБ студента':<30} | {'Група':<6} | {'Оцінок':>6} | {'Сер. бал':>8} | {'Мін':>6} | {'Макс':>6} | {'Рівень успішності'}")
        print("-" * 98)
        for item in service.get_students_sorted_by_average(descending=True):
            print(
                f"{item['student_id']:3d} | {item['full_name']:<30} | {item['group_name']:<6} | "
                f"{item['grades_count']:6d} | {item['average_score']:8.2f} | "
                f"{item['min_score']:6.1f} | {item['max_score']:6.1f} | {item['performance_level']}"
            )

        # 7. Пошук студентів із середнім балом вище порога 85.0
        threshold = 85.0
        print(f"\nСтуденти із середнім балом вище порога ({threshold:.1f}):")
        for item in service.find_students_above_threshold(threshold):
            print(f" - {item['full_name']} ({item['group_name']}): середній бал = {item['average_score']:.2f}")

        # 8. Загальна статистика по журналу
        overall = service.get_overall_statistics()
        print(
            f"\nЗагальна статистика БД (ORM): оцінок = {overall['count']}, "
            f"AVG = {overall['average']:.2f}, MIN = {overall['minimum']:.2f}, MAX = {overall['maximum']:.2f}"
        )

    # 9. Демонстрація роботи через Python DB-API (sqlite3) із параметризованими запитами
    print("\nВибірка оцінок студента через Python DB-API (parameterized query WHERE full_name = ?):")
    db_api_rows = find_grades_by_student_or_subject(
        target_db,
        student_name="Коваленко Анна Сергіївна",
    )
    for row in db_api_rows:
        print(
            f" - [{row['subject_code']}] {row['subject_name']}: "
            f"{row['score']:.1f} бал. (семестр {row['semester']}, тип: {row['assessment_type']})"
        )

    raw_agg = get_raw_sql_aggregates(target_db)
    print(
        f"\nАгрегація через чистий SQL (DB-API): COUNT={raw_agg['count']}, "
        f"AVG={raw_agg['average']:.2f}, MIN={raw_agg['minimum']:.2f}, MAX={raw_agg['maximum']:.2f}"
    )
    print("=" * 78)

    demo_engine.dispose()


def main() -> None:
    """Точка входу консольного застосунку."""
    run_demo()


if __name__ == "__main__":
    main()
