"""Паралельна та конкурентна обробка даних оцінювання студентів (Лабораторна робота №9, Варіант 7).

Реалізує:
- низькорівневі потоки `threading.Thread` (`start()`, `join()`);
- демонстрацію `race condition` на спільному лічильнику оброблених оцінок та синхронізацію через `threading.Lock`;
- `ThreadPoolExecutor` для CPU-bound аналітики (демонстрація впливу GIL);
- `ThreadPoolExecutor` для I/O-bound паралельного імпорту кількох CSV-файлів оцінок;
- низькорівневі процеси `multiprocessing.Process` (`start()`, `join()`, `Queue`);
- `ProcessPoolExecutor` для CPU-bound аналітики великого набору оцінок із пакетним розбиттям (batching / chunksize).
"""

from __future__ import annotations

from array import array
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import csv
import math
from multiprocessing import Process, Queue
from pathlib import Path
from threading import Lock, Thread
import time
from typing import Any

from grading.analytics import (
    QUALITY_ITERATIONS,
    VARIANCE_SHIFT,
    GradeDataset,
    build_ranking_and_threshold_python,
)


def _split_ranges(total_size: int, num_chunks: int) -> list[tuple[int, int]]:
    """Розбиває діапазон [0, total_size) на рівномірні інтервали (start, end)."""
    if total_size <= 0:
        return []
    actual_chunks = max(1, min(total_size, num_chunks))
    base, extra = divmod(total_size, actual_chunks)
    ranges: list[tuple[int, int]] = []
    start = 0
    for idx in range(actual_chunks):
        end = start + base + (1 if idx < extra else 0)
        ranges.append((start, end))
        start = end
    return ranges


def _process_chunk_arrays(
    payload: tuple[array, array, array, int, int, int],
) -> dict[str, Any]:
    """Обробляє один чанк оцінок (використовується як worker-функція у потоках та процесах).

    Приймає компактні типізовані буфери `array('i')` та `array('d')`, що мінімізує витрати
    на серіалізацію (pickle) при міжпроцесній взаємодії у Windows.
    """
    st_ids, sub_ids, scores, num_students, num_subjects, quality_iterations = payload
    chunk_len = len(scores)
    if chunk_len == 0:
        return {"count": 0}

    shift = VARIANCE_SHIFT
    sin_fn = math.sin
    cos_fn = math.cos
    sqrt_fn = math.sqrt

    global_sum = 0.0
    global_sum_d = 0.0
    global_sum_d2 = 0.0
    global_min = scores[0]
    global_max = scores[0]
    quality_sum = 0.0

    st_counts = [0] * num_students
    st_sums = [0.0] * num_students
    st_sum_d = [0.0] * num_students
    st_sum_d2 = [0.0] * num_students
    st_mins = [math.inf] * num_students
    st_maxs = [-math.inf] * num_students

    sub_counts = [0] * num_subjects
    sub_sums = [0.0] * num_subjects
    sub_sum_d = [0.0] * num_subjects
    sub_sum_d2 = [0.0] * num_subjects
    sub_mins = [math.inf] * num_subjects
    sub_maxs = [-math.inf] * num_subjects

    for st_id, sub_id, score in zip(st_ids, sub_ids, scores):
        global_sum += score
        d = score - shift
        dd = d * d
        global_sum_d += d
        global_sum_d2 += dd
        if score < global_min:
            global_min = score
        if score > global_max:
            global_max = score

        val = score * 0.01
        for _ in range(quality_iterations):
            val = sin_fn(val) * cos_fn(val * 0.5) + sqrt_fn(abs(val) + 1.0)
        quality_sum += val

        st_counts[st_id] += 1
        st_sums[st_id] += score
        st_sum_d[st_id] += d
        st_sum_d2[st_id] += dd
        if score < st_mins[st_id]:
            st_mins[st_id] = score
        if score > st_maxs[st_id]:
            st_maxs[st_id] = score

        sub_counts[sub_id] += 1
        sub_sums[sub_id] += score
        sub_sum_d[sub_id] += d
        sub_sum_d2[sub_id] += dd
        if score < sub_mins[sub_id]:
            sub_mins[sub_id] = score
        if score > sub_maxs[sub_id]:
            sub_maxs[sub_id] = score

    return {
        "count": chunk_len,
        "global_sum": global_sum,
        "global_sum_d": global_sum_d,
        "global_sum_d2": global_sum_d2,
        "global_min": global_min,
        "global_max": global_max,
        "quality_sum": quality_sum,
        "st_counts": st_counts,
        "st_sums": st_sums,
        "st_sum_d": st_sum_d,
        "st_sum_d2": st_sum_d2,
        "st_mins": st_mins,
        "st_maxs": st_maxs,
        "sub_counts": sub_counts,
        "sub_sums": sub_sums,
        "sub_sum_d": sub_sum_d,
        "sub_sum_d2": sub_sum_d2,
        "sub_mins": sub_mins,
        "sub_maxs": sub_maxs,
    }


def _build_chunk_payloads(
    dataset: GradeDataset,
    num_chunks: int,
    quality_iterations: int,
) -> list[tuple[array, array, array, int, int, int]]:
    """Формує компактні буфери чанків для передавання між потоками або процесами."""
    ranges = _split_ranges(dataset.size, num_chunks)
    payloads: list[tuple[array, array, array, int, int, int]] = []
    for start, end in ranges:
        payloads.append(
            (
                array("i", dataset.student_ids[start:end]),
                array("i", dataset.subject_ids[start:end]),
                array("d", dataset.scores[start:end]),
                dataset.num_students,
                dataset.num_subjects,
                quality_iterations,
            )
        )
    return payloads


def _merge_chunk_results(
    dataset: GradeDataset,
    partials: list[dict[str, Any]],
    *,
    threshold: float,
    top_n: int,
) -> dict[str, Any]:
    """Агрегує часткові результати воркерів у фінальну структуру аналітики Варіанта 7."""
    active_partials = [p for p in partials if p.get("count", 0) > 0]
    if not active_partials:
        return {
            "global": {
                "count": 0.0,
                "average": 0.0,
                "minimum": 0.0,
                "maximum": 0.0,
                "dispersion": 0.0,
                "std": 0.0,
            },
            "quality_index": 0.0,
            "student_averages": [0.0] * dataset.num_students,
            "student_mins": [0.0] * dataset.num_students,
            "student_maxs": [0.0] * dataset.num_students,
            "student_dispersions": [0.0] * dataset.num_students,
            "subject_summary": [],
            "top_ranking": [],
            "threshold": threshold,
            "above_threshold_count": 0,
            "threshold_preview": [],
        }

    total_count = sum(p["count"] for p in active_partials)
    global_sum = sum(p["global_sum"] for p in active_partials)
    global_sum_d = sum(p["global_sum_d"] for p in active_partials)
    global_sum_d2 = sum(p["global_sum_d2"] for p in active_partials)
    global_min = min(p["global_min"] for p in active_partials)
    global_max = max(p["global_max"] for p in active_partials)
    quality_sum = sum(p["quality_sum"] for p in active_partials)

    global_mean_d = global_sum_d / total_count
    global_var = max(0.0, (global_sum_d2 / total_count) - (global_mean_d * global_mean_d))
    global_stats = {
        "count": float(total_count),
        "average": global_sum / total_count,
        "minimum": global_min,
        "maximum": global_max,
        "dispersion": global_var,
        "std": math.sqrt(global_var),
    }

    num_st = dataset.num_students
    st_counts = [0] * num_st
    st_sums = [0.0] * num_st
    st_sum_d = [0.0] * num_st
    st_sum_d2 = [0.0] * num_st
    st_mins = [math.inf] * num_st
    st_maxs = [-math.inf] * num_st

    for p in active_partials:
        p_cnt = p["st_counts"]
        p_sum = p["st_sums"]
        p_sd = p["st_sum_d"]
        p_sd2 = p["st_sum_d2"]
        p_min = p["st_mins"]
        p_max = p["st_maxs"]
        for sid in range(num_st):
            if p_cnt[sid] > 0:
                st_counts[sid] += p_cnt[sid]
                st_sums[sid] += p_sum[sid]
                st_sum_d[sid] += p_sd[sid]
                st_sum_d2[sid] += p_sd2[sid]
                if p_min[sid] < st_mins[sid]:
                    st_mins[sid] = p_min[sid]
                if p_max[sid] > st_maxs[sid]:
                    st_maxs[sid] = p_max[sid]

    st_avgs = [0.0] * num_st
    st_vars = [0.0] * num_st
    for sid in range(num_st):
        cnt = st_counts[sid]
        if cnt > 0:
            st_avgs[sid] = st_sums[sid] / cnt
            md = st_sum_d[sid] / cnt
            st_vars[sid] = max(0.0, (st_sum_d2[sid] / cnt) - (md * md))
        else:
            st_mins[sid] = 0.0
            st_maxs[sid] = 0.0

    num_sub = dataset.num_subjects
    sub_counts = [0] * num_sub
    sub_sums = [0.0] * num_sub
    sub_sum_d = [0.0] * num_sub
    sub_sum_d2 = [0.0] * num_sub
    sub_mins = [math.inf] * num_sub
    sub_maxs = [-math.inf] * num_sub

    for p in active_partials:
        p_cnt = p["sub_counts"]
        p_sum = p["sub_sums"]
        p_sd = p["sub_sum_d"]
        p_sd2 = p["sub_sum_d2"]
        p_min = p["sub_mins"]
        p_max = p["sub_maxs"]
        for sub_id in range(num_sub):
            if p_cnt[sub_id] > 0:
                sub_counts[sub_id] += p_cnt[sub_id]
                sub_sums[sub_id] += p_sum[sub_id]
                sub_sum_d[sub_id] += p_sd[sub_id]
                sub_sum_d2[sub_id] += p_sd2[sub_id]
                if p_min[sub_id] < sub_mins[sub_id]:
                    sub_mins[sub_id] = p_min[sub_id]
                if p_max[sub_id] > sub_maxs[sub_id]:
                    sub_maxs[sub_id] = p_max[sub_id]

    subject_summary: list[dict[str, Any]] = []
    for sub_id in range(num_sub):
        cnt = sub_counts[sub_id]
        if cnt > 0:
            md = sub_sum_d[sub_id] / cnt
            sub_var = max(0.0, (sub_sum_d2[sub_id] / cnt) - (md * md))
            subject_summary.append(
                {
                    "subject_id": sub_id,
                    "subject_name": dataset.subject_names[sub_id],
                    "count": cnt,
                    "average": sub_sums[sub_id] / cnt,
                    "minimum": sub_mins[sub_id],
                    "maximum": sub_maxs[sub_id],
                    "dispersion": sub_var,
                }
            )

    top_ranking, threshold_matches, above_count = build_ranking_and_threshold_python(
        dataset.student_names,
        st_counts,
        st_avgs,
        threshold=threshold,
        top_n=top_n,
    )

    return {
        "global": global_stats,
        "quality_index": quality_sum / total_count,
        "student_averages": st_avgs,
        "student_mins": st_mins,
        "student_maxs": st_maxs,
        "student_dispersions": st_vars,
        "subject_summary": subject_summary,
        "top_ranking": top_ranking,
        "threshold": threshold,
        "above_threshold_count": above_count,
        "threshold_preview": threshold_matches,
    }


def analyze_grades_threading_manual(
    dataset: GradeDataset,
    *,
    workers: int = 4,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
) -> dict[str, Any]:
    """Виконує аналітику оцінок за допомогою низькорівневих потоків `threading.Thread` та `Lock`."""
    payloads = _build_chunk_payloads(dataset, workers, quality_iterations)
    partials: list[dict[str, Any]] = []
    results_lock = Lock()

    def _thread_worker(chunk_payload: tuple[array, array, array, int, int, int]) -> None:
        local_res = _process_chunk_arrays(chunk_payload)
        with results_lock:
            partials.append(local_res)

    threads: list[Thread] = []
    for payload in payloads:
        thread = Thread(target=_thread_worker, args=(payload,))
        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    return _merge_chunk_results(dataset, partials, threshold=threshold, top_n=top_n)


def analyze_grades_threadpool(
    dataset: GradeDataset,
    *,
    workers: int = 4,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
) -> dict[str, Any]:
    """Виконує CPU-bound аналітику оцінок через `ThreadPoolExecutor` (демонстрація обмежень GIL)."""
    payloads = _build_chunk_payloads(dataset, workers, quality_iterations)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        partials = list(executor.map(_process_chunk_arrays, payloads))
    return _merge_chunk_results(dataset, partials, threshold=threshold, top_n=top_n)


def _mp_queue_worker(
    chunk_payload: tuple[array, array, array, int, int, int],
    out_queue: Queue,
) -> None:
    """Цільова функція окремого процесу `multiprocessing.Process`."""
    out_queue.put(_process_chunk_arrays(chunk_payload))


def analyze_grades_multiprocessing_manual(
    dataset: GradeDataset,
    *,
    workers: int = 4,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
) -> dict[str, Any]:
    """Виконує CPU-bound аналітику через низькорівневі процеси `multiprocessing.Process`."""
    payloads = _build_chunk_payloads(dataset, workers, quality_iterations)
    result_queue: Queue = Queue()
    processes: list[Process] = []

    for payload in payloads:
        proc = Process(target=_mp_queue_worker, args=(payload, result_queue))
        processes.append(proc)
        proc.start()

    partials = [result_queue.get() for _ in processes]
    for proc in processes:
        proc.join()

    return _merge_chunk_results(dataset, partials, threshold=threshold, top_n=top_n)


def analyze_grades_processpool(
    dataset: GradeDataset,
    *,
    workers: int = 4,
    chunks_per_worker: int = 2,
    chunksize: int = 1,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
    executor: ProcessPoolExecutor | None = None,
) -> dict[str, Any]:
    """Виконує CPU-bound аналітику оцінок через `ProcessPoolExecutor` на кількох ядрах CPU."""
    effective_workers = max(1, workers)
    num_chunks = max(1, effective_workers * max(1, chunks_per_worker))
    payloads = _build_chunk_payloads(dataset, num_chunks, quality_iterations)

    if executor is not None:
        partials = list(executor.map(_process_chunk_arrays, payloads, chunksize=chunksize))
    else:
        with ProcessPoolExecutor(max_workers=effective_workers) as pool:
            partials = list(pool.map(_process_chunk_arrays, payloads, chunksize=chunksize))

    return _merge_chunk_results(dataset, partials, threshold=threshold, top_n=top_n)


# ============================================================================
# I/O-bound експеримент Варіанта 7: паралельний імпорт кількох файлів оцінок
# ============================================================================


def export_grade_csv_files(
    dataset: GradeDataset,
    target_dir: Path,
    *,
    num_files: int = 24,
    max_records: int = 120_000,
) -> list[Path]:
    """Розбиває набір оцінок на декілька CSV-файлів відомостей для I/O-bound експерименту."""
    target_dir.mkdir(parents=True, exist_ok=True)
    total_to_write = min(dataset.size, max_records)
    ranges = _split_ranges(total_to_write, num_files)
    created_files: list[Path] = []

    for idx, (start, end) in enumerate(ranges):
        file_path = target_dir / f"grades_sheet_{idx + 1:02d}.csv"
        lines = ["student_id,subject_id,score\n"]
        lines.extend(
            f"{dataset.student_ids[pos]},{dataset.subject_ids[pos]},{dataset.scores[pos]:.2f}\n"
            for pos in range(start, end)
        )
        file_path.write_text("".join(lines), encoding="utf-8")
        created_files.append(file_path)

    return created_files


def _import_single_grade_file(
    args: tuple[Path, float],
) -> dict[str, Any]:
    """Читає та парсить один CSV-файл відомості оцінок (із моделюванням I/O затримки сховища)."""
    path, io_latency_sec = args
    if io_latency_sec > 0.0:
        time.sleep(io_latency_sec)

    raw_text = path.read_text(encoding="utf-8")
    reader = csv.reader(raw_text.splitlines())
    next(reader, None)  # skip header

    count = 0
    total_score = 0.0
    min_score = math.inf
    max_score = -math.inf

    for row in reader:
        if not row:
            continue
        score = float(row[2])
        count += 1
        total_score += score
        if score < min_score:
            min_score = score
        if score > max_score:
            max_score = score

    return {
        "file": path.name,
        "count": count,
        "sum": total_score,
        "min": min_score if count > 0 else 0.0,
        "max": max_score if count > 0 else 0.0,
    }


def _aggregate_imported_files(file_summaries: list[dict[str, Any]]) -> dict[str, Any]:
    non_empty = [item for item in file_summaries if item["count"] > 0]
    total_records = sum(item["count"] for item in non_empty)
    if total_records == 0:
        return {
            "files_count": len(file_summaries),
            "records_count": 0,
            "average_score": 0.0,
            "min_score": 0.0,
            "max_score": 0.0,
        }
    total_sum = sum(item["sum"] for item in non_empty)
    return {
        "files_count": len(file_summaries),
        "records_count": total_records,
        "average_score": total_sum / total_records,
        "min_score": min(item["min"] for item in non_empty),
        "max_score": max(item["max"] for item in non_empty),
    }


def import_grade_files_sequential(
    paths: list[Path],
    *,
    io_latency_sec: float = 0.008,
) -> dict[str, Any]:
    """Послідовно імпортує декілька CSV-файлів оцінок (baseline для I/O-bound задачі)."""
    summaries = [_import_single_grade_file((p, io_latency_sec)) for p in paths]
    return _aggregate_imported_files(summaries)


def import_grade_files_threadpool(
    paths: list[Path],
    *,
    workers: int = 8,
    io_latency_sec: float = 0.008,
) -> dict[str, Any]:
    """Паралельно імпортує декілька CSV-файлів оцінок через `ThreadPoolExecutor`."""
    tasks = [(p, io_latency_sec) for p in paths]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        summaries = list(executor.map(_import_single_grade_file, tasks))
    return _aggregate_imported_files(summaries)


# ============================================================================
# Демонстрація Race Condition та Synchronization через threading.Lock
# ============================================================================


def demonstrate_race_condition_and_lock(
    *,
    num_threads: int = 8,
    increments_per_thread: int = 2_000,
) -> dict[str, Any]:
    """Порівнює небезпечне конкурентне оновлення спільного стану (race condition) із захистом `Lock`."""
    expected_total = num_threads * increments_per_thread

    unsafe_counter = 0

    def _unsafe_worker() -> None:
        nonlocal unsafe_counter
        for _ in range(increments_per_thread):
            current = unsafe_counter
            time.sleep(0)  # перемикання контексту між читанням та записом
            unsafe_counter = current + 1

    start_unsafe = time.perf_counter()
    unsafe_threads = [Thread(target=_unsafe_worker) for _ in range(num_threads)]
    for t in unsafe_threads:
        t.start()
    for t in unsafe_threads:
        t.join()
    unsafe_elapsed = time.perf_counter() - start_unsafe

    safe_counter = 0
    counter_lock = Lock()

    def _safe_worker() -> None:
        nonlocal safe_counter
        for _ in range(increments_per_thread):
            with counter_lock:
                current = safe_counter
                time.sleep(0)
                safe_counter = current + 1

    start_safe = time.perf_counter()
    safe_threads = [Thread(target=_safe_worker) for _ in range(num_threads)]
    for t in safe_threads:
        t.start()
    for t in safe_threads:
        t.join()
    safe_elapsed = time.perf_counter() - start_safe

    batched_counter = 0
    batched_lock = Lock()

    def _batched_safe_worker() -> None:
        nonlocal batched_counter
        local_count = 0
        for _ in range(increments_per_thread):
            local_count += 1
        with batched_lock:
            batched_counter += local_count

    start_batched = time.perf_counter()
    batched_threads = [Thread(target=_batched_safe_worker) for _ in range(num_threads)]
    for t in batched_threads:
        t.start()
    for t in batched_threads:
        t.join()
    batched_elapsed = time.perf_counter() - start_batched

    return {
        "expected": expected_total,
        "unsafe_result": unsafe_counter,
        "lost_updates": expected_total - unsafe_counter,
        "unsafe_time_s": unsafe_elapsed,
        "safe_lock_result": safe_counter,
        "safe_lock_time_s": safe_elapsed,
        "batched_lock_result": batched_counter,
        "batched_lock_time_s": batched_elapsed,
    }
