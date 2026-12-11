"""Інструменти профілювання часу виконання та пам'яті (Лабораторна робота №9, Варіант 7).

Реалізує:
- мікробенчмаркінг через `timeit.timeit`;
- вимірювання часу великих операцій через `time.perf_counter`;
- профілювання викликів функцій через `cProfile` + `pstats` (`ncalls`, `tottime`, `percall`, `cumtime`)
  та автоматичне визначення bottleneck до і після оптимізації;
- аналіз використання пам'яті через `tracemalloc` (`get_traced_memory()`, `take_snapshot()`, peak memory)
  та порівняння споживання пам'яті списками Python проти масивів NumPy.
"""

from __future__ import annotations

from collections.abc import Callable
import cProfile
import io
from pathlib import Path
import pstats
from time import perf_counter
from timeit import timeit
import tracemalloc
from typing import Any

import numpy as np

from grading.analytics import (
    analyze_grades_numpy,
    analyze_grades_python,
    generate_grade_dataset,
    statistics_numpy,
    statistics_python,
)


def measure_with_timeit(
    func: Callable[..., Any],
    *args: Any,
    number: int = 5,
    **kwargs: Any,
) -> float:
    """Вимірює середній час одного виклику функції за допомогою `timeit.timeit`."""
    if number <= 0:
        raise ValueError("number must be positive")
    total_elapsed = timeit(lambda: func(*args, **kwargs), number=number)
    return total_elapsed / number


def measure_with_perf_counter(
    func: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> tuple[float, Any]:
    """Вимірює точний час виконання операції через `time.perf_counter()`."""
    start = perf_counter()
    result = func(*args, **kwargs)
    elapsed = perf_counter() - start
    return elapsed, result


def profile_with_cprofile(
    func: Callable[..., Any],
    *args: Any,
    top_limit: int = 15,
    save_prof_path: Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Виконує профілювання функції через `cProfile` та визначає основний bottleneck."""
    profiler = cProfile.Profile()
    start = perf_counter()
    profiler.enable()
    result = func(*args, **kwargs)
    profiler.disable()
    wall_time = perf_counter() - start

    if save_prof_path is not None:
        save_prof_path.parent.mkdir(parents=True, exist_ok=True)
        profiler.dump_stats(str(save_prof_path))

    buffer = io.StringIO()
    stats = pstats.Stats(profiler, stream=buffer)
    stats.strip_dirs()
    stats.sort_stats("cumulative")
    stats.print_stats(top_limit)
    report_text = buffer.getvalue()

    entries: list[dict[str, Any]] = []
    total_tt = float(getattr(stats, "total_tt", wall_time) or wall_time)

    for (filename, lineno, func_name), (cc, nc, tt, ct, _callers) in stats.stats.items():
        entries.append(
            {
                "file": filename,
                "lineno": lineno,
                "function": func_name,
                "primitive_calls": cc,
                "ncalls": nc,
                "tottime": float(tt),
                "percall_tottime": float(tt / nc) if nc else 0.0,
                "cumtime": float(ct),
                "percall_cumtime": float(ct / cc) if cc else 0.0,
                "tottime_share_pct": (float(tt) / total_tt * 100.0) if total_tt > 0 else 0.0,
                "cumtime_share_pct": (float(ct) / total_tt * 100.0) if total_tt > 0 else 0.0,
            }
        )

    entries_by_tottime = sorted(entries, key=lambda item: item["tottime"], reverse=True)
    user_functions = [
        e
        for e in entries_by_tottime
        if not e["function"].startswith("<") and e["file"] != "~"
    ]
    bottleneck = user_functions[0] if user_functions else (entries_by_tottime[0] if entries_by_tottime else None)

    entries_by_cumtime = sorted(entries, key=lambda item: item["cumtime"], reverse=True)

    return {
        "total_time_s": total_tt,
        "wall_time_s": wall_time,
        "bottleneck": bottleneck,
        "top_by_cumtime": entries_by_cumtime[:top_limit],
        "top_by_tottime": entries_by_tottime[:top_limit],
        "formatted_stats": report_text,
        "result": result,
    }


def profile_memory_with_tracemalloc(
    func: Callable[..., Any],
    *args: Any,
    top_limit: int = 10,
    **kwargs: Any,
) -> dict[str, Any]:
    """Вимірює поточну та пікову пам'ять через `tracemalloc` і знаходить джерела алокацій."""
    was_tracing = tracemalloc.is_tracing()
    if was_tracing:
        tracemalloc.stop()

    tracemalloc.start()
    try:
        start = perf_counter()
        result = func(*args, **kwargs)
        elapsed = perf_counter() - start
        snapshot = tracemalloc.take_snapshot()
        current_bytes, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    top_stats = snapshot.statistics("lineno")[:top_limit]
    allocations = [
        {
            "location": str(stat.traceback),
            "size_kb": stat.size / 1024.0,
            "count": stat.count,
        }
        for stat in top_stats
    ]

    return {
        "elapsed_s": elapsed,
        "current_bytes": current_bytes,
        "peak_bytes": peak_bytes,
        "current_kb": current_bytes / 1024.0,
        "peak_kb": peak_bytes / 1024.0,
        "current_mb": current_bytes / (1024.0 * 1024.0),
        "peak_mb": peak_bytes / (1024.0 * 1024.0),
        "top_allocations": allocations,
        "result": result,
    }


def compare_python_vs_numpy_memory(count: int = 1_000_000) -> dict[str, Any]:
    """Порівнює споживання пам'яті списками Python та типізованими масивами NumPy."""
    if tracemalloc.is_tracing():
        tracemalloc.stop()

    tracemalloc.start()
    py_scores = [75.25 + (i % 25) * 0.5 for i in range(count)]
    py_students = [i % 5000 for i in range(count)]
    py_subjects = [i % 20 for i in range(count)]
    py_current, py_peak = tracemalloc.get_traced_memory()
    del py_scores, py_students, py_subjects
    tracemalloc.stop()

    tracemalloc.start()
    idx = np.arange(count, dtype=np.int32)
    np_scores = 75.25 + (idx % 25).astype(np.float64) * 0.5
    np_students = (idx % 5000).astype(np.int32)
    np_subjects = (idx % 20).astype(np.int32)
    _ = (np_scores, np_students, np_subjects)
    np_current, np_peak = tracemalloc.get_traced_memory()
    del idx, np_scores, np_students, np_subjects
    tracemalloc.stop()

    return {
        "count": count,
        "python_current_mb": py_current / (1024.0 * 1024.0),
        "python_peak_mb": py_peak / (1024.0 * 1024.0),
        "numpy_current_mb": np_current / (1024.0 * 1024.0),
        "numpy_peak_mb": np_peak / (1024.0 * 1024.0),
        "memory_reduction_ratio": (py_current / np_current) if np_current > 0 else 0.0,
    }


def run_full_profiling_report(count: int = 1_000_000) -> dict[str, Any]:
    """Запускає повний цикл профілювання Варіанта 7 на наборі з 1 000 000 оцінок."""
    print("=" * 88)
    print(f"ПРОФІЛЮВАННЯ СИСТЕМИ ОЦІНЮВАННЯ СТУДЕНТІВ (ВАРІАНТ 7) — {count:,} ОЦІНОК")
    print("=" * 88)

    gen_time, dataset = measure_with_perf_counter(generate_grade_dataset, count)
    print(
        f"[Dataset] Згенеровано {dataset.size:,} оцінок "
        f"({dataset.num_students:,} студентів, {dataset.num_subjects} дисциплін) за {gen_time:.3f} с"
    )

    # 1. timeit на базовій статистиці (підмножина 100 000 оцінок)
    sample_scores = dataset.scores[:100_000]
    py_timeit = measure_with_timeit(statistics_python, sample_scores, number=5)
    np_timeit = measure_with_timeit(statistics_numpy, sample_scores, number=5)
    print(
        f"\n[timeit, 100 000 оцінок, 5 повторів] "
        f"statistics_python: {py_timeit:.6f} с | statistics_numpy: {np_timeit:.6f} с "
        f"(Speedup: {py_timeit / np_timeit:.2f}x)"
    )

    # 2. cProfile ДО оптимізації (Baseline Python)
    print("\n[cProfile ДО оптимізації — Baseline Python на повному датасеті]:")
    baseline_prof = profile_with_cprofile(analyze_grades_python, dataset, top_limit=12)
    print(baseline_prof["formatted_stats"])
    bn = baseline_prof["bottleneck"]
    if bn:
        print(
            f">>> Виявлений bottleneck: функція `{bn['function']}` ({bn['file']}:{bn['lineno']}) — "
            f"tottime={bn['tottime']:.4f} с ({bn['tottime_share_pct']:.1f}% загального часу), "
            f"cumtime={bn['cumtime']:.4f} с ({bn['cumtime_share_pct']:.1f}%)"
        )

    # 3. cProfile ПІСЛЯ оптимізації (NumPy vectorization)
    print("\n[cProfile ПІСЛЯ оптимізації — NumPy Vectorization на повному датасеті]:")
    numpy_prof = profile_with_cprofile(analyze_grades_numpy, dataset, top_limit=10)
    print(numpy_prof["formatted_stats"])
    print(
        f">>> Загальний час cProfile зменшився з {baseline_prof['wall_time_s']:.4f} с "
        f"до {numpy_prof['wall_time_s']:.4f} с "
        f"(Speedup: {baseline_prof['wall_time_s'] / numpy_prof['wall_time_s']:.2f}x)"
    )

    # 4. tracemalloc аналіз пам'яті
    mem_baseline = profile_memory_with_tracemalloc(analyze_grades_python, dataset, top_limit=5)
    mem_numpy = profile_memory_with_tracemalloc(analyze_grades_numpy, dataset, top_limit=5)
    mem_structures = compare_python_vs_numpy_memory(count)

    print("\n[tracemalloc — Використання пам'яті під час виконання аналітики]:")
    print(
        f" * Baseline Python : Current = {mem_baseline['current_mb']:.2f} MB, "
        f"Peak = {mem_baseline['peak_mb']:.2f} MB"
    )
    print(
        f" * NumPy Vectorized: Current = {mem_numpy['current_mb']:.2f} MB, "
        f"Peak = {mem_numpy['peak_mb']:.2f} MB"
    )
    print(
        f" * Зберігання {count:,} записів у пам'яті: "
        f"Python lists = {mem_structures['python_current_mb']:.2f} MB vs "
        f"NumPy arrays = {mem_structures['numpy_current_mb']:.2f} MB "
        f"(економія у {mem_structures['memory_reduction_ratio']:.2f} раза)"
    )
    print("=" * 88)

    return {
        "timeit_python_100k_s": py_timeit,
        "timeit_numpy_100k_s": np_timeit,
        "baseline_cprofile": baseline_prof,
        "numpy_cprofile": numpy_prof,
        "baseline_memory": mem_baseline,
        "numpy_memory": mem_numpy,
        "structure_memory": mem_structures,
    }


def main() -> None:
    """Консольна точка входу модуля профілювання."""
    run_full_profiling_report(1_000_000)


if __name__ == "__main__":
    main()
