"""High-performance NumPy vectorized analytics, LRU caching, and parallel CSV I/O.

Preserves the winning production optimizations selected after `Lab_09` benchmarking:
1. NumPy vectorized computation (`statistics_numpy`, `analyze_grades_numpy`) achieving
   ~19x speedup over pure Python loops on 1,000,000+ grade records.
2. Versioned `@lru_cache` / `@cache` academic statistics (`CachedAcademicStatistics`)
   with automatic cache invalidation on grade mutations and `threading.Lock` safety.
3. `ThreadPoolExecutor` parallel I/O import for multi-file CSV grade sheets.
"""

from __future__ import annotations

import csv
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from grade_service.exceptions import InvalidGradeError

DEFAULT_SUBJECT_NAMES: tuple[str, ...] = (
    "Програмування на Python",
    "Алгоритми і структури даних",
    "Реляційні бази даних та SQL",
    "Операційні системи",
    "Комп'ютерні мережі",
    "Вища математика",
    "Теорія ймовірностей та статистика",
    "Дискретна математика",
    "Інженерія програмного забезпечення",
    "Вебтехнології та REST API",
)

FIRST_NAMES: tuple[str, ...] = (
    "Анна",
    "Олег",
    "Ірина",
    "Тарас",
    "Марія",
    "Дмитро",
    "Софія",
    "Назар",
)

LAST_NAMES: tuple[str, ...] = (
    "Коваленко",
    "Мельник",
    "Бондар",
    "Шевченко",
    "Ткаченко",
    "Кравченко",
    "Олійник",
    "Поліщук",
)


def _validate_score_fast(score: float | int) -> float:
    """Validate score in `[0.0, 100.0]` without ORM overhead."""
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise InvalidGradeError("Grade score must be a numeric value", score=score)
    numeric = float(score)
    if not math.isfinite(numeric) or numeric < 0.0 or numeric > 100.0:
        raise InvalidGradeError(
            f"Grade score must be between 0.0 and 100.0, got {numeric}",
            score=numeric,
        )
    return numeric


def _classify_performance_fast(average_score: float) -> str:
    """Classify academic performance tier from average score."""
    if average_score >= 90.0:
        return "Відмінно (A)"
    if average_score >= 75.0:
        return "Добре (B/C)"
    if average_score >= 60.0:
        return "Задовільно (D/E)"
    return "Незадовільно (FX/F)"


@cache
def cached_ects_grade(rounded_score: int) -> str:
    """Memoized ECTS letter mapping for rounded integer scores (`@cache`)."""
    if rounded_score >= 90:
        return "A"
    if rounded_score >= 82:
        return "B"
    if rounded_score >= 74:
        return "C"
    if rounded_score >= 64:
        return "D"
    if rounded_score >= 60:
        return "E"
    if rounded_score >= 35:
        return "FX"
    return "F"


@dataclass(slots=True)
class GradeDataset:
    """Typed in-memory dataset of student grades for vectorized analytics."""

    student_names: list[str]
    subject_names: list[str]
    student_ids: list[int]
    subject_ids: list[int]
    scores: list[float]

    @property
    def size(self) -> int:
        """Total number of grade records."""
        return len(self.scores)

    @property
    def num_students(self) -> int:
        """Total number of students."""
        return len(self.student_names)

    @property
    def num_subjects(self) -> int:
        """Total number of academic subjects."""
        return len(self.subject_names)

    def to_numpy(
        self,
    ) -> tuple[NDArray[np.int32], NDArray[np.int32], NDArray[np.float64]]:
        """Convert Python lists into contiguous NumPy arrays."""
        return (
            np.asarray(self.student_ids, dtype=np.int32),
            np.asarray(self.subject_ids, dtype=np.int32),
            np.asarray(self.scores, dtype=np.float64),
        )


def generate_grade_dataset(
    count: int = 10_000,
    *,
    num_students: int = 500,
    num_subjects: int = 10,
    seed: int = 42,
) -> GradeDataset:
    """Generate a deterministic synthetic dataset of student grades."""
    if count <= 0 or num_students <= 0 or num_subjects <= 0:
        raise ValueError("count, num_students, and num_subjects must be positive integers")

    student_names = [
        (
            f"{LAST_NAMES[i % len(LAST_NAMES)]} "
            f"{FIRST_NAMES[(i // len(LAST_NAMES)) % len(FIRST_NAMES)]} #{i + 1:04d}"
        )
        for i in range(num_students)
    ]
    subject_names = [
        DEFAULT_SUBJECT_NAMES[i % len(DEFAULT_SUBJECT_NAMES)]
        if i < len(DEFAULT_SUBJECT_NAMES)
        else f"{DEFAULT_SUBJECT_NAMES[i % len(DEFAULT_SUBJECT_NAMES)]} ({i + 1})"
        for i in range(num_subjects)
    ]

    rng = np.random.default_rng(seed)
    student_talent = rng.uniform(-10.0, 12.0, size=num_students)
    subject_difficulty = rng.uniform(-5.0, 5.0, size=num_subjects)

    st_ids_arr = rng.integers(0, num_students, size=count, dtype=np.int32)
    sub_ids_arr = rng.integers(0, num_subjects, size=count, dtype=np.int32)
    raw_scores = (
        76.0
        + student_talent[st_ids_arr]
        + subject_difficulty[sub_ids_arr]
        + rng.normal(0.0, 6.5, size=count)
    )
    clipped_scores = np.round(np.clip(raw_scores, 50.0, 100.0), 2)

    return GradeDataset(
        student_names=student_names,
        subject_names=subject_names,
        student_ids=st_ids_arr.tolist(),
        subject_ids=sub_ids_arr.tolist(),
        scores=clipped_scores.tolist(),
    )


def statistics_numpy(
    scores: list[float] | NDArray[np.float64],
    *,
    threshold: float = 85.0,
) -> dict[str, float | int]:
    """Compute vectorized grade statistics and threshold count using NumPy.

    Args:
        scores: Sequence or NumPy array of numeric scores in `[0.0, 100.0]`.
        threshold: Score threshold for counting high-performing assessments.

    Returns:
        Dictionary with `count`, `average`, `minimum`, `maximum`, `dispersion`,
        `std`, and `above_threshold_count`.
    """
    arr = np.asarray(scores, dtype=np.float64)
    if arr.size == 0:
        return {
            "count": 0,
            "average": 0.0,
            "minimum": 0.0,
            "maximum": 0.0,
            "dispersion": 0.0,
            "std": 0.0,
            "above_threshold_count": 0,
        }
    if bool(np.any(~np.isfinite(arr))) or bool(np.any((arr < 0.0) | (arr > 100.0))):
        raise InvalidGradeError("All scores must be finite numbers in [0.0, 100.0]")

    variance = float(np.var(arr))
    return {
        "count": int(arr.size),
        "average": float(np.mean(arr)),
        "minimum": float(np.min(arr)),
        "maximum": float(np.max(arr)),
        "dispersion": variance,
        "std": float(np.sqrt(variance)),
        "above_threshold_count": int(np.count_nonzero(arr >= threshold)),
    }


def analyze_grades_numpy(
    dataset: GradeDataset,
    *,
    threshold: float = 85.0,
    top_n: int = 10,
) -> dict[str, Any]:
    """Vectorized NumPy analytics pipeline for students and subjects (`Lab_09`)."""
    st_ids, sub_ids, scores_arr = dataset.to_numpy()
    global_stats = statistics_numpy(scores_arr, threshold=threshold)

    num_st = dataset.num_students
    st_counts = np.bincount(st_ids, minlength=num_st).astype(np.int64)
    st_sums = np.bincount(st_ids, weights=scores_arr, minlength=num_st)
    active_mask = st_counts > 0
    st_avgs = np.zeros(num_st, dtype=np.float64)
    st_avgs[active_mask] = st_sums[active_mask] / st_counts[active_mask]

    active_ids = np.flatnonzero(active_mask)
    order = np.lexsort((active_ids, -st_avgs[active_ids]))
    sorted_ids = active_ids[order]
    sorted_avgs = st_avgs[sorted_ids]
    sorted_counts = st_counts[sorted_ids]

    top_ranking = [
        {
            "rank": idx + 1,
            "student_id": int(sid),
            "student_name": dataset.student_names[int(sid)],
            "grades_count": int(sorted_counts[idx]),
            "average_score": round(float(sorted_avgs[idx]), 2),
            "performance_level": _classify_performance_fast(float(sorted_avgs[idx])),
        }
        for idx, sid in enumerate(sorted_ids[:top_n])
    ]

    num_sub = dataset.num_subjects
    sub_counts = np.bincount(sub_ids, minlength=num_sub).astype(np.int64)
    sub_sums = np.bincount(sub_ids, weights=scores_arr, minlength=num_sub)
    sub_active = sub_counts > 0
    sub_avgs = np.zeros(num_sub, dtype=np.float64)
    sub_avgs[sub_active] = sub_sums[sub_active] / sub_counts[sub_active]

    above_students = int(np.count_nonzero(sorted_avgs >= threshold))
    return {
        "global": global_stats,
        "top_ranking": top_ranking,
        "subject_averages": [
            {
                "subject_id": idx,
                "subject_name": dataset.subject_names[idx],
                "count": int(sub_counts[idx]),
                "average": round(float(sub_avgs[idx]), 2),
            }
            for idx in range(num_sub)
            if int(sub_counts[idx]) > 0
        ],
        "threshold": threshold,
        "students_above_threshold": above_students,
    }


def import_grade_csv_files_parallel(
    csv_paths: list[Path],
    *,
    workers: int = 4,
) -> dict[str, float | int]:
    """Read and aggregate multiple CSV grade sheets concurrently via `ThreadPoolExecutor`."""
    lock = threading.Lock()
    total_records = 0
    total_score_sum = 0.0

    def _read_single_csv(file_path: Path) -> tuple[int, float]:
        local_count = 0
        local_sum = 0.0
        with file_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                score = _validate_score_fast(float(row["score"]))
                local_count += 1
                local_sum += score
        with lock:
            nonlocal total_records, total_score_sum
            total_records += local_count
            total_score_sum += local_sum
        return local_count, local_sum

    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        list(executor.map(_read_single_csv, csv_paths))

    return {
        "files_processed": len(csv_paths),
        "records_count": total_records,
        "average_score": (total_score_sum / total_records) if total_records > 0 else 0.0,
    }


class CachedAcademicStatistics:
    """Thread-safe `@lru_cache` academic statistics service with versioned invalidation."""

    def __init__(self, dataset: GradeDataset, *, maxsize: int = 256) -> None:
        self.dataset = dataset
        self.version: int = 1
        self._lock = threading.Lock()

        @lru_cache(maxsize=maxsize)
        def _student_stats_cached(student_id: int, version: int) -> dict[str, Any]:
            _ = version
            return self._compute_student_stats_raw(student_id)

        self._student_stats_cached = _student_stats_cached

    def _compute_student_stats_raw(self, student_id: int) -> dict[str, Any]:
        if student_id < 0 or student_id >= self.dataset.num_students:
            raise IndexError(f"Student index {student_id} out of range")
        matched = [
            score
            for sid, score in zip(self.dataset.student_ids, self.dataset.scores, strict=False)
            if sid == student_id
        ]
        stats = statistics_numpy(matched)
        avg = float(stats["average"])
        return {
            "student_id": student_id,
            "student_name": self.dataset.student_names[student_id],
            "count": int(stats["count"]),
            "average": avg,
            "minimum": float(stats["minimum"]),
            "maximum": float(stats["maximum"]),
            "dispersion": float(stats["dispersion"]),
            "ects": cached_ects_grade(round(avg)) if matched else "N/A",
            "performance_level": _classify_performance_fast(avg) if matched else "Немає оцінок",
            "version": self.version,
        }

    def get_student_statistics(self, student_id: int) -> dict[str, Any]:
        """Return cached student statistics for the current dataset version."""
        with self._lock:
            current_version = self.version
        return dict(self._student_stats_cached(student_id, current_version))

    def add_grade(self, student_id: int, subject_id: int, score: float) -> int:
        """Append a validated grade and invalidate cached statistics."""
        if student_id < 0 or student_id >= self.dataset.num_students:
            raise IndexError(f"Student index {student_id} out of range")
        if subject_id < 0 or subject_id >= self.dataset.num_subjects:
            raise IndexError(f"Subject index {subject_id} out of range")
        validated = _validate_score_fast(score)
        with self._lock:
            self.dataset.student_ids.append(student_id)
            self.dataset.subject_ids.append(subject_id)
            self.dataset.scores.append(validated)
            self.version += 1
            return len(self.dataset.scores) - 1

    def invalidate_cache(self, *, clear_entries: bool = False) -> None:
        """Increment cache version and optionally purge LRU cache entries."""
        with self._lock:
            self.version += 1
            if clear_entries:
                self._student_stats_cached.cache_clear()

    def cache_info(self) -> dict[str, int | None]:
        """Inspect LRU cache hit/miss counters."""
        info = self._student_stats_cached.cache_info()
        return {
            "version": self.version,
            "hits": info.hits,
            "misses": info.misses,
            "maxsize": info.maxsize,
            "currsize": info.currsize,
        }
