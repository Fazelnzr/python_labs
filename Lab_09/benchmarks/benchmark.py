"""Комплексний фреймворк бенчмаркінгу для лабораторної роботи №9 (Варіант 7: Система оцінювання студентів).

Виконує:
1. Основний CPU-bound експеримент для 3 розмірів датасету (10 000, 100 000, 1 000 000 оцінок)
   із 5 повторами кожного методу (Run 1..Run 5, Mean, Median, Peak Memory MB, Speedup):
   - Python Baseline (Sequential loops)
   - ThreadPoolExecutor (workers=4)
   - ProcessPoolExecutor (workers=4)
   - NumPy Vectorization (із конвертацією Python list -> ndarray)
   - NumPy Native Arrays (чисті векторизовані операції над ndarray)
2. Дослідження масштабованості (scaling) за кількістю workers = 1, 2, 4, 8
   для ThreadPoolExecutor та ProcessPoolExecutor на 1 000 000 оцінок.
3. I/O-bound експеримент Варіанта 7: паралельний імпорт 32 CSV-файлів оцінок
   через Sequential I/O та ThreadPoolExecutor (workers = 2, 4, 8).
4. Benchmark кешування (@lru_cache): Cold Cache vs Warm Cache vs Cache Invalidation.
5. Автоматичне збереження результатів у `benchmarks/results/*.csv` та `summary.json`.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
import csv
import json
import os
from pathlib import Path
import shutil
from statistics import mean, median
from tempfile import mkdtemp
from time import perf_counter
import tracemalloc
from typing import Any

from grading.analytics import (
    CachedAcademicStatistics,
    GradeDataset,
    analyze_grades_numpy,
    analyze_grades_python,
    generate_grade_dataset,
)
from grading.parallel import (
    analyze_grades_processpool,
    analyze_grades_threadpool,
    demonstrate_race_condition_and_lock,
    export_grade_csv_files,
    import_grade_files_sequential,
    import_grade_files_threadpool,
)
from grading.profiling import (
    compare_python_vs_numpy_memory,
    profile_with_cprofile,
)


def calculate_speedup(baseline_time: float, optimized_time: float) -> float:
    """Обчислює коефіцієнт прискорення Speedup = T_baseline / T_optimized."""
    if optimized_time <= 0.0:
        return 0.0
    return baseline_time / optimized_time


def benchmark(
    name: str,
    function: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> tuple[str, float, Any]:
    """Виконує одиничний вимір часу функції за допомогою `perf_counter()`."""
    start = perf_counter()
    result = function(*args, **kwargs)
    elapsed = perf_counter() - start
    print(f"{name:32} {elapsed:10.6f} s")
    return name, elapsed, result


def benchmark_repeated(
    function: Callable[..., Any],
    *args: Any,
    repeats: int = 5,
    **kwargs: Any,
) -> tuple[list[float], Any]:
    """Виконує серію повторних вимірювань функції (repeats разів) і повертає список часів та результат."""
    times: list[float] = []
    last_result: Any = None
    for _ in range(repeats):
        start = perf_counter()
        last_result = function(*args, **kwargs)
        elapsed = perf_counter() - start
        times.append(elapsed)
    return times, last_result


def measure_peak_memory_mb(
    function: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> float:
    """Вимірює пікове споживання пам'яті (MB) одного виклику функції через `tracemalloc`."""
    if tracemalloc.is_tracing():
        tracemalloc.stop()
    tracemalloc.start()
    try:
        function(*args, **kwargs)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return peak / (1024.0 * 1024.0)


def verify_results_equivalence(reference: dict[str, Any], candidate: dict[str, Any], label: str) -> None:
    """Перевіряє еквівалентність результатів оптимізованої реалізації відносно baseline."""
    for key in ("count", "average", "minimum", "maximum", "dispersion", "std"):
        ref_val = reference["global"][key]
        cand_val = candidate["global"][key]
        if abs(ref_val - cand_val) > 1e-6:
            raise AssertionError(
                f"[{label}] Розбіжність у global[{key}]: baseline={ref_val}, candidate={cand_val}"
            )
    if abs(reference["quality_index"] - candidate["quality_index"]) > 1e-6:
        raise AssertionError(
            f"[{label}] Розбіжність у quality_index: "
            f"{reference['quality_index']} != {candidate['quality_index']}"
        )
    if reference["above_threshold_count"] != candidate["above_threshold_count"]:
        raise AssertionError(
            f"[{label}] Розбіжність у above_threshold_count: "
            f"{reference['above_threshold_count']} != {candidate['above_threshold_count']}"
        )


def run_all_benchmarks(
    results_dir: Path | None = None,
    *,
    dataset_sizes: tuple[int, ...] = (10_000, 100_000, 1_000_000),
    repeats: int = 5,
    worker_counts: tuple[int, ...] = (1, 2, 4, 8),
) -> dict[str, Any]:
    """Запускає повну програму експериментів ЛР №9 та зберігає таблиці результатів."""
    out_dir = results_dir or (Path(__file__).resolve().parent / "results")
    out_dir.mkdir(parents=True, exist_ok=True)

    cpu_count = os.cpu_count() or 4
    print("=" * 96)
    print(f"BENCHMARK SUITE — ЛАБОРАТОРНА РОБОТА №9 (ВАРІАНТ 7) | Logical CPUs: {cpu_count}")
    print("=" * 96)

    main_rows: list[dict[str, Any]] = []
    datasets_cache: dict[int, GradeDataset] = {}

    for size in dataset_sizes:
        print(f"\n--- Експеримент 1: CPU-bound аналітика для датасету {size:,} оцінок ({repeats} повторів) ---")
        ds = generate_grade_dataset(size, num_students=5_000, num_subjects=20, seed=42)
        datasets_cache[size] = ds
        pre_arrays = ds.to_numpy()

        with ProcessPoolExecutor(max_workers=4) as shared_pool:
            list(shared_pool.map(int, range(4)))

            methods: list[tuple[str, str, Callable[[], dict[str, Any]]]] = [
                ("Sequential", "1", lambda ds=ds: analyze_grades_python(ds, threshold=85.0)),
                ("Threads", "4", lambda ds=ds: analyze_grades_threadpool(ds, workers=4, threshold=85.0)),
                (
                    "Processes",
                    "4",
                    lambda ds=ds, p=shared_pool: analyze_grades_processpool(
                        ds, workers=4, threshold=85.0, executor=p
                    ),
                ),
                ("NumPy", "—", lambda ds=ds: analyze_grades_numpy(ds, threshold=85.0)),
                (
                    "NumPy (native)",
                    "—",
                    lambda ds=ds, arr=pre_arrays: analyze_grades_numpy(
                        ds, threshold=85.0, preconverted_arrays=arr
                    ),
                ),
            ]

            baseline_mean = 0.0
            reference_result: dict[str, Any] | None = None

            for method_name, workers_str, fn in methods:
                runs, result = benchmark_repeated(fn, repeats=repeats)
                peak_mem = measure_peak_memory_mb(fn)
                mean_t = mean(runs)
                median_t = median(runs)

                if reference_result is None:
                    reference_result = result
                    baseline_mean = mean_t
                else:
                    verify_results_equivalence(reference_result, result, f"{size}:{method_name}")

                speedup = calculate_speedup(baseline_mean, mean_t)
                row = {
                    "dataset": size,
                    "method": method_name,
                    "workers": workers_str,
                    "run1": round(runs[0], 6),
                    "run2": round(runs[1], 6),
                    "run3": round(runs[2], 6),
                    "run4": round(runs[3], 6),
                    "run5": round(runs[4], 6),
                    "mean_s": round(mean_t, 6),
                    "median_s": round(median_t, 6),
                    "peak_memory_mb": round(peak_mem, 3),
                    "speedup": round(speedup, 2),
                }
                main_rows.append(row)
                print(
                    f"  {method_name:<16} | workers={workers_str:<2} | "
                    f"Mean={mean_t:8.4f} s | Median={median_t:8.4f} s | "
                    f"PeakMem={peak_mem:6.2f} MB | Speedup={speedup:6.2f}x"
                )

    # Збереження основної таблиці benchmark_results.csv
    main_csv_path = out_dir / "benchmark_results.csv"
    with main_csv_path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(main_rows[0].keys()))
        writer.writeheader()
        writer.writerows(main_rows)

    # Експеримент 2: Дослідження кількості workers (1, 2, 4, 8) на найбільшому датасеті
    largest_size = max(dataset_sizes)
    large_ds = datasets_cache[largest_size]
    baseline_large = next(
        r["mean_s"]
        for r in main_rows
        if r["dataset"] == largest_size and r["method"] == "Sequential"
    )

    print(f"\n--- Експеримент 2: Масштабованість за workers {worker_counts} ({largest_size:,} оцінок) ---")
    scaling_rows: list[dict[str, Any]] = []
    for w in worker_counts:
        th_runs, th_res = benchmark_repeated(
            analyze_grades_threadpool,
            large_ds,
            repeats=3,
            workers=w,
            threshold=85.0,
        )
        with ProcessPoolExecutor(max_workers=w) as w_pool:
            list(w_pool.map(int, range(w)))
            mp_runs, mp_res = benchmark_repeated(
                analyze_grades_processpool,
                large_ds,
                repeats=3,
                workers=w,
                threshold=85.0,
                executor=w_pool,
            )
        _ = (th_res, mp_res)
        th_mean = mean(th_runs)
        mp_mean = mean(mp_runs)
        s_row = {
            "dataset": largest_size,
            "workers": w,
            "threadpool_s": round(th_mean, 6),
            "threadpool_speedup": round(calculate_speedup(baseline_large, th_mean), 2),
            "processpool_s": round(mp_mean, 6),
            "processpool_speedup": round(calculate_speedup(baseline_large, mp_mean), 2),
        }
        scaling_rows.append(s_row)
        print(
            f"  Workers={w:<2} | ThreadPool: {th_mean:8.4f} s ({s_row['threadpool_speedup']:.2f}x) | "
            f"ProcessPool: {mp_mean:8.4f} s ({s_row['processpool_speedup']:.2f}x)"
        )

    scaling_csv_path = out_dir / "workers_scaling.csv"
    with scaling_csv_path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(scaling_rows[0].keys()))
        writer.writeheader()
        writer.writerows(scaling_rows)

    # Експеримент 3: I/O-bound імпорт 32 CSV-файлів оцінок
    print("\n--- Експеримент 3: I/O-bound паралельний імпорт 32 CSV-файлів оцінок ---")
    io_rows: list[dict[str, Any]] = []
    temp_io_dir = Path(mkdtemp(prefix="bench_io_"))
    try:
        csv_files = export_grade_csv_files(large_ds, temp_io_dir, num_files=32, max_records=160_000)
        seq_io_runs, seq_io_res = benchmark_repeated(
            import_grade_files_sequential,
            csv_files,
            repeats=3,
            io_latency_sec=0.008,
        )
        seq_io_mean = mean(seq_io_runs)
        io_rows.append(
            {
                "method": "Sequential I/O",
                "workers": 1,
                "files": len(csv_files),
                "records": seq_io_res["records_count"],
                "mean_s": round(seq_io_mean, 6),
                "speedup": 1.0,
            }
        )
        print(f"  Sequential I/O           | workers=1 | Mean={seq_io_mean:8.4f} s | Speedup=1.00x")

        for w in (2, 4, 8, 16):
            par_io_runs, par_io_res = benchmark_repeated(
                import_grade_files_threadpool,
                csv_files,
                repeats=3,
                workers=w,
                io_latency_sec=0.008,
            )
            assert par_io_res["records_count"] == seq_io_res["records_count"]
            par_io_mean = mean(par_io_runs)
            sp = calculate_speedup(seq_io_mean, par_io_mean)
            io_rows.append(
                {
                    "method": f"ThreadPoolExecutor (w={w})",
                    "workers": w,
                    "files": len(csv_files),
                    "records": par_io_res["records_count"],
                    "mean_s": round(par_io_mean, 6),
                    "speedup": round(sp, 2),
                }
            )
            print(f"  ThreadPoolExecutor (w={w:<2}) | workers={w:<2}| Mean={par_io_mean:8.4f} s | Speedup={sp:.2f}x")
    finally:
        shutil.rmtree(temp_io_dir, ignore_errors=True)

    io_csv_path = out_dir / "io_benchmark.csv"
    with io_csv_path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(io_rows[0].keys()))
        writer.writeheader()
        writer.writerows(io_rows)

    # Експеримент 4: Caching (@lru_cache) та Cache Invalidation
    print("\n--- Експеримент 4: Caching (@lru_cache) статистики студента/дисципліни ---")
    cache_ds = generate_grade_dataset(largest_size, num_students=5_000, num_subjects=20, seed=42)
    cache_svc = CachedAcademicStatistics(cache_ds, maxsize=256)

    cold_student_times: list[float] = []
    for sid in range(5):
        t0 = perf_counter()
        cache_svc.get_student_statistics(sid)
        cold_student_times.append(perf_counter() - t0)
    cold_student_mean = mean(cold_student_times)

    warm_student_times: list[float] = []
    for _ in range(100):
        for sid in range(5):
            t0 = perf_counter()
            cache_svc.get_student_statistics(sid)
            warm_student_times.append(perf_counter() - t0)
    warm_student_mean = mean(warm_student_times)

    t0 = perf_counter()
    cache_svc.get_subject_statistics(0)
    cold_subject_s = perf_counter() - t0

    t0 = perf_counter()
    for _ in range(200):
        cache_svc.get_subject_statistics(0)
    warm_subject_s = (perf_counter() - t0) / 200.0

    before_inv = cache_svc.get_student_statistics(0)
    info_before_inv = cache_svc.cache_info()
    added_idx = cache_svc.add_grade(0, 0, 100.0)
    t0 = perf_counter()
    after_add = cache_svc.get_student_statistics(0)
    recalc_after_inv_s = perf_counter() - t0
    cache_svc.update_grade(added_idx, 60.0)
    after_update = cache_svc.get_student_statistics(0)
    info_after_inv = cache_svc.cache_info()

    cache_summary = {
        "cold_student_mean_s": cold_student_mean,
        "warm_student_mean_s": warm_student_mean,
        "student_cache_speedup": calculate_speedup(cold_student_mean, warm_student_mean),
        "cold_subject_s": cold_subject_s,
        "warm_subject_s": warm_subject_s,
        "subject_cache_speedup": calculate_speedup(cold_subject_s, warm_subject_s),
        "recalc_after_invalidation_s": recalc_after_inv_s,
        "student_0_avg_before": round(before_inv["average"], 4),
        "student_0_avg_after_add_100": round(after_add["average"], 4),
        "student_0_avg_after_update_60": round(after_update["average"], 4),
        "cache_info_before_invalidation": info_before_inv,
        "cache_info_after_invalidation": info_after_inv,
    }
    print(
        f"  Student stats: Cold={cold_student_mean * 1000:.3f} ms | "
        f"Warm={warm_student_mean * 1000:.5f} ms | "
        f"Speedup={cache_summary['student_cache_speedup']:.1f}x"
    )
    print(
        f"  Subject stats: Cold={cold_subject_s * 1000:.3f} ms | "
        f"Warm={warm_subject_s * 1000:.5f} ms | "
        f"Speedup={cache_summary['subject_cache_speedup']:.1f}x"
    )

    # Експеримент 5: Профілювання cProfile, пам'ять Python list vs NumPy, та Race Condition
    cprof_baseline = profile_with_cprofile(analyze_grades_python, large_ds, top_limit=10)
    cprof_numpy = profile_with_cprofile(analyze_grades_numpy, large_ds, top_limit=10)
    mem_comparison = compare_python_vs_numpy_memory(largest_size)
    sync_summary = demonstrate_race_condition_and_lock(num_threads=8, increments_per_thread=2_000)

    summary_payload = {
        "cpu_count": cpu_count,
        "main_results": main_rows,
        "workers_scaling": scaling_rows,
        "io_results": io_rows,
        "cache_results": cache_summary,
        "memory_comparison": mem_comparison,
        "synchronization_results": sync_summary,
        "cprofile_baseline": {
            "wall_time_s": round(cprof_baseline["wall_time_s"], 6),
            "bottleneck": cprof_baseline["bottleneck"],
            "top_by_tottime": cprof_baseline["top_by_tottime"][:8],
            "formatted_stats": cprof_baseline["formatted_stats"],
        },
        "cprofile_numpy": {
            "wall_time_s": round(cprof_numpy["wall_time_s"], 6),
            "bottleneck": cprof_numpy["bottleneck"],
            "top_by_tottime": cprof_numpy["top_by_tottime"][:8],
            "formatted_stats": cprof_numpy["formatted_stats"],
        },
    }

    summary_json_path = out_dir / "summary.json"
    summary_json_path.write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nРезультати збережено у: {out_dir}")
    print("=" * 96)
    return summary_payload


def main() -> None:
    """Запуск повного набору бенчмарків."""
    run_all_benchmarks()


if __name__ == "__main__":
    main()
