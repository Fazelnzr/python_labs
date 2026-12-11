"""Автоматизовані тести паралельності, багатопроцесності, векторизації NumPy, кешування та профілювання (ЛР №9, Варіант 7)."""

from __future__ import annotations

from pathlib import Path
import pytest

from benchmarks.benchmark import (
    benchmark,
    benchmark_repeated,
    calculate_speedup,
    verify_results_equivalence,
)
from grading.analytics import (
    CachedAcademicStatistics,
    GradeDataset,
    analyze_grades_numpy,
    analyze_grades_python,
    cached_ects_grade,
    generate_grade_dataset,
    generate_grades,
    grade_quality_score,
    statistics_numpy,
    statistics_python,
)
from grading.exceptions import InvalidGradeError
from grading.parallel import (
    analyze_grades_multiprocessing_manual,
    analyze_grades_processpool,
    analyze_grades_threading_manual,
    analyze_grades_threadpool,
    demonstrate_race_condition_and_lock,
    export_grade_csv_files,
    import_grade_files_sequential,
    import_grade_files_threadpool,
)
from grading.profiling import (
    compare_python_vs_numpy_memory,
    measure_with_perf_counter,
    measure_with_timeit,
    profile_memory_with_tracemalloc,
    profile_with_cprofile,
)


def test_numpy_statistics_matches_python() -> None:
    """Перевіряє збіг базової статистики Python та NumPy (average, min, max, dispersion, std)."""
    values = [64.0, 75.5, 82.0, 91.5, 98.0, 100.0]
    py_res = statistics_python(values)
    np_res = statistics_numpy(values)

    for key in ("count", "average", "minimum", "maximum", "dispersion", "std"):
        assert np_res[key] == pytest.approx(py_res[key], rel=1e-12, abs=1e-12)

    assert statistics_python([])["count"] == 0.0
    assert statistics_numpy([])["count"] == 0.0


def test_generate_grades_and_validation() -> None:
    """Перевіряє генерацію оцінок та обробку некоректних аргументів."""
    grades = generate_grades(250, seed=7)
    assert len(grades) == 250
    assert all(50.0 <= g <= 100.0 for g in grades)
    assert grade_quality_score(85.0) > 0.0

    with pytest.raises(ValueError):
        generate_grades(0)
    with pytest.raises(ValueError):
        generate_grade_dataset(0)


def test_all_parallel_and_numpy_implementations_produce_identical_results() -> None:
    """Перевіряє еквівалентність результатів Sequential, Thread, ThreadPool, Process, ProcessPool та NumPy."""
    dataset = generate_grade_dataset(6_000, num_students=120, num_subjects=8, seed=123)
    pre_arrays = dataset.to_numpy()

    baseline = analyze_grades_python(dataset, threshold=82.0, top_n=10)
    res_numpy = analyze_grades_numpy(dataset, threshold=82.0, top_n=10)
    res_numpy_native = analyze_grades_numpy(
        dataset,
        threshold=82.0,
        top_n=10,
        preconverted_arrays=pre_arrays,
    )
    res_threads_manual = analyze_grades_threading_manual(
        dataset,
        workers=3,
        threshold=82.0,
        top_n=10,
    )
    res_threadpool = analyze_grades_threadpool(
        dataset,
        workers=4,
        threshold=82.0,
        top_n=10,
    )
    res_mp_manual = analyze_grades_multiprocessing_manual(
        dataset,
        workers=2,
        threshold=82.0,
        top_n=10,
    )
    res_processpool = analyze_grades_processpool(
        dataset,
        workers=2,
        threshold=82.0,
        top_n=10,
    )

    candidates = [
        ("NumPy", res_numpy),
        ("NumPyNative", res_numpy_native),
        ("ManualThreads", res_threads_manual),
        ("ThreadPool", res_threadpool),
        ("ManualMultiprocessing", res_mp_manual),
        ("ProcessPool", res_processpool),
    ]

    for name, cand in candidates:
        verify_results_equivalence(baseline, cand, name)
        assert cand["student_averages"] == pytest.approx(baseline["student_averages"], abs=1e-9)
        assert cand["student_mins"] == pytest.approx(baseline["student_mins"], abs=1e-9)
        assert cand["student_maxs"] == pytest.approx(baseline["student_maxs"], abs=1e-9)
        assert cand["student_dispersions"] == pytest.approx(baseline["student_dispersions"], abs=1e-8)
        assert [r["student_id"] for r in cand["top_ranking"]] == [
            r["student_id"] for r in baseline["top_ranking"]
        ]
        assert len(cand["subject_summary"]) == len(baseline["subject_summary"])


def test_empty_dataset_handling() -> None:
    """Перевіряє коректну обробку порожнього набору оцінок."""
    empty_ds = GradeDataset(
        student_names=["Студент 1"],
        subject_names=["Python"],
        student_ids=[],
        subject_ids=[],
        scores=[],
    )
    py_empty = analyze_grades_python(empty_ds)
    np_empty = analyze_grades_numpy(empty_ds)
    th_empty = analyze_grades_threadpool(empty_ds, workers=2)
    assert py_empty["global"]["count"] == 0.0
    assert np_empty["global"]["count"] == 0.0
    assert th_empty["global"]["count"] == 0.0


def test_io_bound_parallel_grade_files_import(tmp_path: Path) -> None:
    """Перевіряє паралельний імпорт CSV-файлів оцінок через ThreadPoolExecutor."""
    dataset = generate_grade_dataset(4_000, num_students=80, num_subjects=6, seed=99)
    csv_files = export_grade_csv_files(dataset, tmp_path, num_files=8, max_records=4_000)
    assert len(csv_files) == 8

    seq_time, seq_res = measure_with_perf_counter(
        import_grade_files_sequential,
        csv_files,
        io_latency_sec=0.015,
    )
    par_time, par_res = measure_with_perf_counter(
        import_grade_files_threadpool,
        csv_files,
        workers=8,
        io_latency_sec=0.015,
    )

    assert par_res["files_count"] == seq_res["files_count"] == 8
    assert par_res["records_count"] == seq_res["records_count"] == 4_000
    assert par_res["average_score"] == pytest.approx(seq_res["average_score"], abs=1e-9)
    assert par_res["min_score"] == pytest.approx(seq_res["min_score"], abs=1e-9)
    assert par_res["max_score"] == pytest.approx(seq_res["max_score"], abs=1e-9)
    assert par_time < seq_time


def test_synchronization_lock_prevents_race_condition() -> None:
    """Перевіряє, що threading.Lock усуває втрату оновлень при конкурентному доступі."""
    sync = demonstrate_race_condition_and_lock(num_threads=6, increments_per_thread=400)
    assert sync["expected"] == 2_400
    assert sync["safe_lock_result"] == 2_400
    assert sync["batched_lock_result"] == 2_400
    assert sync["unsafe_result"] <= sync["expected"]


def test_caching_and_invalidation_after_grade_change() -> None:
    """Перевіряє роботу @lru_cache та @cache, підрахунок hits/misses і cache invalidation після зміни оцінки."""
    dataset = generate_grade_dataset(2_000, num_students=25, num_subjects=5, seed=11)
    cache_svc = CachedAcademicStatistics(dataset, maxsize=64)

    first_st = cache_svc.get_student_statistics(0)
    second_st = cache_svc.get_student_statistics(0)
    assert first_st == second_st

    first_sub = cache_svc.get_subject_statistics(0)
    second_sub = cache_svc.get_subject_statistics(0)
    assert first_sub == second_sub

    info = cache_svc.cache_info()
    assert info["student_cache"]["misses"] == 1
    assert info["student_cache"]["hits"] == 1
    assert info["subject_cache"]["misses"] == 1
    assert info["subject_cache"]["hits"] == 1

    # Додаємо нову оцінку 100.0 -> автоматичний cache invalidation
    old_count = first_st["count"]
    record_idx = cache_svc.add_grade(student_id=0, subject_id=0, score=100.0)
    after_add = cache_svc.get_student_statistics(0)
    assert after_add["count"] == old_count + 1
    assert after_add["version"] == first_st["version"] + 1

    # Змінюємо оцінку зі 100.0 на 50.0 -> повторний cache invalidation
    cache_svc.update_grade(record_idx, 50.0)
    after_update = cache_svc.get_student_statistics(0)
    assert after_update["version"] == after_add["version"] + 1
    assert after_update["average"] < after_add["average"]

    # Перевірка очищення кешу та валідації
    cache_svc.clear_cache()
    assert cache_svc.cache_info()["student_cache"]["currsize"] == 0

    assert cached_ects_grade(95) == "A"
    assert cached_ects_grade(85) == "B"
    assert cached_ects_grade(76) == "C"
    assert cached_ects_grade(68) == "D"
    assert cached_ects_grade(61) == "E"
    assert cached_ects_grade(40) == "FX"
    assert cached_ects_grade(20) == "F"

    with pytest.raises(InvalidGradeError):
        cache_svc.add_grade(0, 0, 125.0)
    with pytest.raises(IndexError):
        cache_svc.get_student_statistics(999)
    with pytest.raises(IndexError):
        cache_svc.get_subject_statistics(999)


def test_profiling_tools_cprofile_timeit_and_tracemalloc(tmp_path: Path) -> None:
    """Перевіряє коректну роботу timeit, perf_counter, cProfile та tracemalloc."""
    dataset = generate_grade_dataset(5_000, num_students=50, num_subjects=5, seed=55)

    avg_time = measure_with_timeit(statistics_python, dataset.scores, number=3)
    assert avg_time > 0.0

    prof_file = tmp_path / "test_profile.prof"
    cprof = profile_with_cprofile(
        analyze_grades_python,
        dataset,
        top_limit=8,
        save_prof_path=prof_file,
    )
    assert prof_file.exists()
    assert cprof["bottleneck"] is not None
    assert "ncalls" in cprof["formatted_stats"]
    assert cprof["result"]["global"]["count"] == 5_000.0

    mem_prof = profile_memory_with_tracemalloc(analyze_grades_numpy, dataset, top_limit=5)
    assert mem_prof["peak_bytes"] > 0
    assert len(mem_prof["top_allocations"]) > 0

    mem_cmp = compare_python_vs_numpy_memory(20_000)
    assert mem_cmp["python_current_mb"] > mem_cmp["numpy_current_mb"]
    assert mem_cmp["memory_reduction_ratio"] > 1.2


def test_benchmark_utilities(capsys: pytest.CaptureFixture[str]) -> None:
    """Перевіряє допоміжні функції обчислення speedup, пакетний імпорт та run_full_profiling_report."""
    import grading
    from grading.profiling import run_full_profiling_report

    assert grading.analyze_grades_numpy is analyze_grades_numpy
    with pytest.raises(AttributeError):
        _ = grading.non_existent_symbol_xyz

    report = run_full_profiling_report(2_000)
    assert "ПРОФІЛЮВАННЯ" in capsys.readouterr().out
    assert report["baseline_cprofile"]["bottleneck"] is not None

    assert calculate_speedup(4.0, 1.0) == pytest.approx(4.0)
    assert calculate_speedup(4.0, 0.0) == 0.0

    name, elapsed, res = benchmark("sum-test", sum, [1, 2, 3, 4])
    assert name == "sum-test"
    assert elapsed >= 0.0
    assert res == 10

    runs, rep_res = benchmark_repeated(sum, [10, 20, 30], repeats=4)
    assert len(runs) == 4
    assert rep_res == 60
