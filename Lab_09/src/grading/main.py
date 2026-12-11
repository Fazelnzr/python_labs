"""Демонстраційна точка входу лабораторної роботи №9 (Варіант 7: Система оцінювання студентів).

Демонструє:
1. Базові можливості системи оцінювання студентів (середній, мінімальний, максимальний бал,
   рівень успішності, сортування рейтингу, пошук студентів вище порога у SQLAlchemy/SQLite + FastAPI).
2. Аналітику на великому наборі даних (1 000 000 оцінок):
   Python Baseline vs ThreadPoolExecutor vs ProcessPoolExecutor vs NumPy Vectorization.
3. I/O-bound паралельний імпорт кількох CSV-файлів оцінок за допомогою ThreadPoolExecutor.
4. Демонстрацію Race Condition та синхронізацію потоків через threading.Lock.
5. Кешування (@lru_cache) повторної статистики студента і дисципліни з cache invalidation після зміни оцінки.
"""

from __future__ import annotations

import shutil
from tempfile import mkdtemp
from time import perf_counter
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from grading.analytics import (
    CachedAcademicStatistics,
    analyze_grades_numpy,
    analyze_grades_python,
    generate_grade_dataset,
)
from grading.database import create_sqlite_engine, init_db
from grading.models import Base
from grading.parallel import (
    analyze_grades_processpool,
    analyze_grades_threadpool,
    demonstrate_race_condition_and_lock,
    export_grade_csv_files,
    import_grade_files_sequential,
    import_grade_files_threadpool,
)
from grading.repositories import GradeRepository, StudentRepository, SubjectRepository
from grading.services import GradingService, assign_grades_batch


def run_demo(db_path: Path | None = None, *, dataset_size: int | None = None) -> None:
    """Запускає комплексну демонстрацію лабораторної роботи №9 (Варіант 7)."""
    effective_size = dataset_size if dataset_size is not None else (5_000 if db_path is not None else 1_000_000)
    print("=" * 92)
    print("ЛАБОРАТОРНА РОБОТА №9 (ВАРІАНТ 7): СИСТЕМА ОЦІНЮВАННЯ СТУДЕНТІВ — ПАРАЛЕЛЬНІСТЬ ТА ОПТИМІЗАЦІЯ")
    print("=" * 92)

    # 1. Збережені базові можливості Варіанта 7 (ORM + Service Layer)
    target_db_url = f"sqlite:///{db_path}" if db_path is not None else "sqlite:///:memory:"
    demo_engine = create_sqlite_engine(target_db_url, echo=False)
    Base.metadata.drop_all(demo_engine)
    init_db(demo_engine)
    DemoSession = sessionmaker(bind=demo_engine, autoflush=False, expire_on_commit=False)

    with DemoSession() as session:
        st_repo = StudentRepository(session)
        sub_repo = SubjectRepository(session)
        gr_repo = GradeRepository(session)
        service = GradingService(session, passing_threshold=60.0)

        anna = st_repo.create("Коваленко Анна Сергіївна", "ПІ-21", "anna@univ.ua")
        oleh = st_repo.create("Мельник Олег Ігорович", "ПІ-21", "oleh@univ.ua")
        iryna = st_repo.create("Бондар Ірина Василівна", "ПІ-22", "iryna@univ.ua")

        s_py = sub_repo.create("CS-101", "Програмування на Python", credits=5)
        s_par = sub_repo.create("CS-109", "Паралельні обчислення", credits=4)

        assign_grades_batch(
            session,
            [
                {"student_id": anna.id, "subject_id": s_py.id, "score": 96.0},
                {"student_id": anna.id, "subject_id": s_par.id, "score": 93.0},
                {"student_id": oleh.id, "subject_id": s_py.id, "score": 81.0},
                {"student_id": oleh.id, "subject_id": s_par.id, "score": 77.0},
                {"student_id": iryna.id, "subject_id": s_py.id, "score": 89.0},
                {"student_id": iryna.id, "subject_id": s_par.id, "score": 91.0},
            ],
        )
        _ = gr_repo
        print("\n[1] Базові можливості проєкту (рейтинг студентів та threshold >= 85.0):")
        for row in service.get_students_sorted_by_average(descending=True):
            print(
                f"  * {row['full_name']:<28} | Сер. бал: {row['average_score']:.2f} "
                f"(min={row['min_score']:.1f}, max={row['max_score']:.1f}) — {row['performance_level']}"
            )
        above_85 = service.find_students_above_threshold(85.0)
        print(f"  Студентів із середнім балом >= 85.0: {len(above_85)}")

    demo_engine.dispose()

    # 2. CPU-bound експеримент на оцінках
    print(f"\n[2] Генерація тестового набору з {effective_size:,} оцінок...")
    t0 = perf_counter()
    dataset = generate_grade_dataset(effective_size)
    print(
        f"  Створено {dataset.size:,} оцінок ({dataset.num_students:,} студентів, "
        f"{dataset.num_subjects} дисциплін) за {perf_counter() - t0:.3f} с."
    )

    t0 = perf_counter()
    res_py = analyze_grades_python(dataset, threshold=85.0)
    time_py = perf_counter() - t0

    t0 = perf_counter()
    res_th = analyze_grades_threadpool(dataset, workers=4, threshold=85.0)
    time_th = perf_counter() - t0

    t0 = perf_counter()
    res_mp = analyze_grades_processpool(dataset, workers=4, threshold=85.0)
    time_mp = perf_counter() - t0

    t0 = perf_counter()
    res_np = analyze_grades_numpy(dataset, threshold=85.0)
    time_np = perf_counter() - t0

    assert abs(res_py["global"]["average"] - res_np["global"]["average"]) < 1e-9
    assert abs(res_py["global"]["dispersion"] - res_mp["global"]["dispersion"]) < 1e-7
    assert res_py["above_threshold_count"] == res_np["above_threshold_count"] == res_th["above_threshold_count"]

    print(f"\n  Порівняння CPU-bound аналітики ({dataset.size:,} оцінок):")
    print(f"  - Python Baseline (loops)   : {time_py:8.4f} с | Speedup: 1.00x")
    print(f"  - ThreadPoolExecutor (w=4)  : {time_th:8.4f} с | Speedup: {time_py / time_th:.2f}x (обмеження GIL)")
    print(f"  - ProcessPoolExecutor (w=4) : {time_mp:8.4f} с | Speedup: {time_py / time_mp:.2f}x")
    print(f"  - NumPy Vectorization       : {time_np:8.4f} с | Speedup: {time_py / time_np:.2f}x")
    print(
        f"  Перевірка результату: AVG={res_np['global']['average']:.4f}, "
        f"MIN={res_np['global']['minimum']:.2f}, MAX={res_np['global']['maximum']:.2f}, "
        f"Dispersion={res_np['global']['dispersion']:.4f}, студентів >= 85.0: {res_np['above_threshold_count']}"
    )

    # 3. I/O-bound експеримент: імпорт 24 CSV-файлів оцінок
    temp_dir = Path(mkdtemp(prefix="grading_io_"))
    try:
        csv_files = export_grade_csv_files(dataset, temp_dir, num_files=24, max_records=120_000)
        t0 = perf_counter()
        io_seq = import_grade_files_sequential(csv_files, io_latency_sec=0.008)
        time_io_seq = perf_counter() - t0

        t0 = perf_counter()
        io_par = import_grade_files_threadpool(csv_files, workers=8, io_latency_sec=0.008)
        time_io_par = perf_counter() - t0

        assert io_seq["records_count"] == io_par["records_count"]
        print(f"\n[3] I/O-bound імпорт {len(csv_files)} CSV-файлів ({io_par['records_count']:,} оцінок):")
        print(f"  - Sequential I/O            : {time_io_seq:8.4f} с | Speedup: 1.00x")
        print(f"  - ThreadPoolExecutor (w=8)  : {time_io_par:8.4f} с | Speedup: {time_io_seq / time_io_par:.2f}x")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # 4. Synchronization & Race Condition
    sync_demo = demonstrate_race_condition_and_lock(num_threads=8, increments_per_thread=1_500)
    print("\n[4] Конкурентне оновлення лічильника оцінок (Race Condition vs threading.Lock):")
    print(
        f"  - Без синхронізації : отримано {sync_demo['unsafe_result']:,} із {sync_demo['expected']:,} "
        f"(втрачено оновлень: {sync_demo['lost_updates']:,})"
    )
    print(
        f"  - З threading.Lock  : отримано {sync_demo['safe_lock_result']:,} із {sync_demo['expected']:,} "
        f"(втрачено оновлень: 0)"
    )

    # 5. Caching & Cache Invalidation
    cache_service = CachedAcademicStatistics(dataset, maxsize=256)
    t0 = perf_counter()
    cold_st = cache_service.get_student_statistics(0)
    cold_time = perf_counter() - t0

    t0 = perf_counter()
    warm_st = cache_service.get_student_statistics(0)
    warm_time = perf_counter() - t0

    new_idx = cache_service.add_grade(student_id=0, subject_id=0, score=100.0)
    updated_st = cache_service.get_student_statistics(0)
    cache_service.update_grade(new_idx, 99.0)
    reupdated_st = cache_service.get_student_statistics(0)

    print("\n[5] Caching (@lru_cache) статистики студента та Cache Invalidation:")
    print(f"  - Cold cache (перший виклик) : {cold_time * 1000:.3f} мс | AVG={cold_st['average']:.4f}")
    print(
        f"  - Warm cache (другий виклик) : {warm_time * 1000:.5f} мс | AVG={warm_st['average']:.4f} "
        f"(Speedup: {cold_time / max(warm_time, 1e-9):.1f}x)"
    )
    print(
        f"  - Після додавання оцінки 100 : version={updated_st['version']}, count={updated_st['count']}, "
        f"новий AVG={updated_st['average']:.4f}"
    )
    print(
        f"  - Після зміни оцінки на 99   : version={reupdated_st['version']}, "
        f"оновлений AVG={reupdated_st['average']:.4f}"
    )
    print(f"  - Cache info: {cache_service.cache_info()['student_cache']}")
    print("=" * 92)


def main() -> None:
    """Точка входу консольного застосунку."""
    run_demo(dataset_size=1_000_000)


if __name__ == "__main__":
    main()
