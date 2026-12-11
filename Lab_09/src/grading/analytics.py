"""Аналітичний модуль системи оцінювання студентів для великих наборів даних (Лабораторна робота №9, Варіант 7).

Реалізує:
- генерацію тестових наборів даних >= 1 000 000 оцінок (ПІБ студента, дисципліна, оцінка);
- baseline-реалізацію на чистих циклах Python:
  * загальний середній бал, minimum, maximum, dispersion (дисперсія), std;
  * середній бал, minimum, maximum і dispersion кожного студента та кожної дисципліни;
  * нелінійний індекс якості успішності (CPU-bound математична модель);
  * формування рейтингу студентів за середнім балом (сортування);
  * пошук студентів із середнім балом вище заданого порога (threshold search);
- векторизовану реалізацію тієї ж аналітики за допомогою NumPy;
- кешування (@lru_cache та @cache) повторної академічної статистики студента і дисципліни
  із підтримкою cache invalidation після додавання або зміни оцінки.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
import math
import random
from typing import Any

import numpy as np
from numpy.typing import NDArray

from grading.exceptions import InvalidGradeError


def _validate_score_fast(score: float | int) -> float:
    """Швидка перевірка оцінки у діапазоні [0.0, 100.0] без імпорту ORM SQLAlchemy."""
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
    """Визначає рівень академічної успішності за середнім балом."""
    if average_score >= 90.0:
        return "Відмінно (A)"
    if average_score >= 75.0:
        return "Добре (B/C)"
    if average_score >= 60.0:
        return "Задовільно (D/E)"
    return "Незадовільно (FX/F)"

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
    "Паралельні та розподілені обчислення",
    "Машинне навчання",
    "Аналіз даних з NumPy",
    "Кібербезпека інформаційних систем",
    "Архітектура комп'ютерів",
    "Хмарні технології",
    "Тестування програмного забезпечення",
    "Системний аналіз",
    "Чисельні методи",
    "Об'єктно-орієнтоване програмування",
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
    "Катерина",
    "Богдан",
    "Юлія",
    "Андрій",
    "Оксана",
    "Максим",
    "Вікторія",
    "Роман",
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
    "Савченко",
    "Лисенко",
    "Марченко",
    "Руденко",
    "Мороз",
    "Павленко",
    "Петренко",
    "Сидоренко",
)

PATRONYMICS: tuple[str, ...] = (
    "Олександрівна",
    "Ігорович",
    "Василівна",
    "Григорович",
    "Сергіївна",
    "Петрович",
    "Андріївна",
    "Миколайович",
)

QUALITY_ITERATIONS: int = 5
VARIANCE_SHIFT: float = 75.0


@dataclass(slots=True)
class GradeDataset:
    """Набір даних оцінок студентів для профілювання та бенчмаркінгу Варіанта 7."""

    student_names: list[str]
    subject_names: list[str]
    student_ids: list[int]
    subject_ids: list[int]
    scores: list[float]

    @property
    def size(self) -> int:
        """Загальна кількість оцінок у наборі даних."""
        return len(self.scores)

    @property
    def num_students(self) -> int:
        """Кількість студентів у наборі даних."""
        return len(self.student_names)

    @property
    def num_subjects(self) -> int:
        """Кількість навчальних дисциплін у наборі даних."""
        return len(self.subject_names)

    def to_numpy(
        self,
    ) -> tuple[NDArray[np.int32], NDArray[np.int32], NDArray[np.float64]]:
        """Перетворює списки Python у типізовані вектори NumPy."""
        return (
            np.asarray(self.student_ids, dtype=np.int32),
            np.asarray(self.subject_ids, dtype=np.int32),
            np.asarray(self.scores, dtype=np.float64),
        )


def generate_grades(count: int, seed: int = 42) -> list[float]:
    """Генерує детермінований список оцінок у діапазоні [50.0, 100.0] за допомогою random."""
    if count <= 0:
        raise ValueError("count must be a positive integer")
    rng = random.Random(seed)
    return [rng.uniform(50.0, 100.0) for _ in range(count)]


def generate_student_names(num_students: int) -> list[str]:
    """Формує список ПІБ студентів заданого розміру."""
    if num_students <= 0:
        raise ValueError("num_students must be positive")
    names: list[str] = []
    for idx in range(num_students):
        last = LAST_NAMES[idx % len(LAST_NAMES)]
        first = FIRST_NAMES[(idx // len(LAST_NAMES)) % len(FIRST_NAMES)]
        patronymic = PATRONYMICS[(idx // 7) % len(PATRONYMICS)]
        names.append(f"{last} {first} {patronymic} #{idx + 1:04d}")
    return names


def generate_grade_dataset(
    count: int = 1_000_000,
    *,
    num_students: int = 5_000,
    num_subjects: int = 20,
    seed: int = 42,
) -> GradeDataset:
    """Створює тестовий набір оцінок (за замовчуванням 1 000 000 записів) для Варіанта 7."""
    if count <= 0:
        raise ValueError("count must be a positive integer")
    if num_students <= 0 or num_subjects <= 0:
        raise ValueError("num_students and num_subjects must be positive integers")

    student_names = generate_student_names(num_students)
    if num_subjects <= len(DEFAULT_SUBJECT_NAMES):
        subject_names = list(DEFAULT_SUBJECT_NAMES[:num_subjects])
    else:
        subject_names = [
            DEFAULT_SUBJECT_NAMES[i % len(DEFAULT_SUBJECT_NAMES)] + f" ({i + 1})"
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


@cache
def cached_ects_grade(rounded_score: int) -> str:
    """Кешоване визначення буквеної оцінки ECTS за цілим округленим балом (@cache)."""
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


def grade_quality_score(grade: float, iterations: int = QUALITY_ITERATIONS) -> float:
    """Нелінійна CPU-bound функція обчислення індексу якості оцінки."""
    val = grade * 0.01
    for _ in range(iterations):
        val = math.sin(val) * math.cos(val * 0.5) + math.sqrt(abs(val) + 1.0)
    return val


def statistics_python(values: list[float]) -> dict[str, float]:
    """Базова статистична обробка списку оцінок на чистому Python (average, min, max, dispersion, std)."""
    count = len(values)
    if count == 0:
        return {
            "count": 0.0,
            "average": 0.0,
            "minimum": 0.0,
            "maximum": 0.0,
            "dispersion": 0.0,
            "std": 0.0,
        }

    total = 0.0
    minimum = values[0]
    maximum = values[0]
    for val in values:
        total += val
        if val < minimum:
            minimum = val
        if val > maximum:
            maximum = val

    average = total / count
    dispersion_sum = 0.0
    for val in values:
        diff = val - average
        dispersion_sum += diff * diff

    dispersion = dispersion_sum / count
    return {
        "count": float(count),
        "average": average,
        "minimum": minimum,
        "maximum": maximum,
        "dispersion": dispersion,
        "std": math.sqrt(dispersion),
    }


def statistics_numpy(values: list[float] | NDArray[np.float64]) -> dict[str, float]:
    """Векторизована статистична обробка масиву оцінок за допомогою NumPy."""
    array = np.asarray(values, dtype=np.float64)
    if array.size == 0:
        return {
            "count": 0.0,
            "average": 0.0,
            "minimum": 0.0,
            "maximum": 0.0,
            "dispersion": 0.0,
            "std": 0.0,
        }

    dispersion = float(array.var())
    return {
        "count": float(array.size),
        "average": float(array.mean()),
        "minimum": float(array.min()),
        "maximum": float(array.max()),
        "dispersion": dispersion,
        "std": float(math.sqrt(dispersion)),
    }


def compute_quality_index_python(
    scores: list[float],
    iterations: int = QUALITY_ITERATIONS,
) -> float:
    """Послідовно обчислює середній нелінійний індекс якості по всіх оцінках (CPU-bound bottleneck)."""
    if not scores:
        return 0.0
    total_quality = 0.0
    sin_fn = math.sin
    cos_fn = math.cos
    sqrt_fn = math.sqrt
    for score in scores:
        val = score * 0.01
        for _ in range(iterations):
            val = sin_fn(val) * cos_fn(val * 0.5) + sqrt_fn(abs(val) + 1.0)
        total_quality += val
    return total_quality / len(scores)


def aggregate_entities_python(
    entity_ids: list[int],
    scores: list[float],
    num_entities: int,
) -> tuple[list[int], list[float], list[float], list[float], list[float]]:
    """Обчислює count, average, minimum, maximum, dispersion для кожного студента або дисципліни."""
    counts = [0] * num_entities
    sums = [0.0] * num_entities
    sum_d = [0.0] * num_entities
    sum_d2 = [0.0] * num_entities
    mins = [math.inf] * num_entities
    maxs = [-math.inf] * num_entities

    shift = VARIANCE_SHIFT
    for eid, score in zip(entity_ids, scores):
        counts[eid] += 1
        sums[eid] += score
        d = score - shift
        sum_d[eid] += d
        sum_d2[eid] += d * d
        if score < mins[eid]:
            mins[eid] = score
        if score > maxs[eid]:
            maxs[eid] = score

    averages = [0.0] * num_entities
    dispersions = [0.0] * num_entities
    for eid in range(num_entities):
        cnt = counts[eid]
        if cnt > 0:
            averages[eid] = sums[eid] / cnt
            mean_d = sum_d[eid] / cnt
            var_val = (sum_d2[eid] / cnt) - (mean_d * mean_d)
            dispersions[eid] = var_val if var_val > 0.0 else 0.0
        else:
            mins[eid] = 0.0
            maxs[eid] = 0.0

    return counts, averages, mins, maxs, dispersions


def build_ranking_and_threshold_python(
    student_names: list[str],
    counts: list[int],
    averages: list[float],
    threshold: float,
    top_n: int = 10,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Формує рейтинг студентів за середнім балом та виконує threshold search."""
    active_students = [
        (sid, averages[sid], counts[sid])
        for sid in range(len(student_names))
        if counts[sid] > 0
    ]
    active_students.sort(key=lambda item: (-item[1], item[0]))

    top_ranking = [
        {
            "rank": rank_idx + 1,
            "student_id": sid,
            "student_name": student_names[sid],
            "grades_count": cnt,
            "average_score": avg,
            "performance_level": _classify_performance_fast(avg),
        }
        for rank_idx, (sid, avg, cnt) in enumerate(active_students[:top_n])
    ]

    above_threshold = [
        (sid, avg, cnt) for sid, avg, cnt in active_students if avg >= threshold
    ]
    threshold_preview = [
        {
            "student_id": sid,
            "student_name": student_names[sid],
            "grades_count": cnt,
            "average_score": avg,
        }
        for sid, avg, cnt in above_threshold[:top_n]
    ]
    return top_ranking, threshold_preview, len(above_threshold)


def analyze_grades_python(
    dataset: GradeDataset,
    *,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
) -> dict[str, Any]:
    """Повний baseline-пайплайн аналізу оцінок Варіанта 7 на чистому Python."""
    global_stats = statistics_python(dataset.scores)
    quality_index = compute_quality_index_python(
        dataset.scores,
        iterations=quality_iterations,
    )

    st_counts, st_avgs, st_mins, st_maxs, st_vars = aggregate_entities_python(
        dataset.student_ids,
        dataset.scores,
        dataset.num_students,
    )
    sub_counts, sub_avgs, sub_mins, sub_maxs, sub_vars = aggregate_entities_python(
        dataset.subject_ids,
        dataset.scores,
        dataset.num_subjects,
    )

    top_ranking, threshold_matches, above_count = build_ranking_and_threshold_python(
        dataset.student_names,
        st_counts,
        st_avgs,
        threshold=threshold,
        top_n=top_n,
    )

    subject_summary = [
        {
            "subject_id": sub_id,
            "subject_name": dataset.subject_names[sub_id],
            "count": sub_counts[sub_id],
            "average": sub_avgs[sub_id],
            "minimum": sub_mins[sub_id],
            "maximum": sub_maxs[sub_id],
            "dispersion": sub_vars[sub_id],
        }
        for sub_id in range(dataset.num_subjects)
        if sub_counts[sub_id] > 0
    ]

    return {
        "global": global_stats,
        "quality_index": quality_index,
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


def analyze_grades_numpy(
    dataset: GradeDataset,
    *,
    threshold: float = 85.0,
    top_n: int = 10,
    quality_iterations: int = QUALITY_ITERATIONS,
    preconverted_arrays: tuple[
        NDArray[np.int32],
        NDArray[np.int32],
        NDArray[np.float64],
    ]
    | None = None,
) -> dict[str, Any]:
    """Векторизований пайплайн аналізу оцінок Варіанта 7 за допомогою NumPy."""
    if preconverted_arrays is not None:
        st_ids, sub_ids, scores = preconverted_arrays
    else:
        st_ids, sub_ids, scores = dataset.to_numpy()

    if scores.size == 0:
        return analyze_grades_python(
            dataset,
            threshold=threshold,
            top_n=top_n,
            quality_iterations=quality_iterations,
        )

    global_dispersion = float(scores.var())
    global_stats = {
        "count": float(scores.size),
        "average": float(scores.mean()),
        "minimum": float(scores.min()),
        "maximum": float(scores.max()),
        "dispersion": global_dispersion,
        "std": float(math.sqrt(global_dispersion)),
    }

    val = scores * 0.01
    for _ in range(quality_iterations):
        val = np.sin(val) * np.cos(val * 0.5) + np.sqrt(np.abs(val) + 1.0)
    quality_index = float(val.mean())

    d = scores - VARIANCE_SHIFT
    d2 = d * d

    # Векторизована статистика за студентами
    num_st = dataset.num_students
    st_counts = np.bincount(st_ids, minlength=num_st)
    safe_st_counts = np.maximum(st_counts, 1)
    st_sums = np.bincount(st_ids, weights=scores, minlength=num_st)
    st_avgs = np.where(st_counts > 0, st_sums / safe_st_counts, 0.0)

    st_sum_d = np.bincount(st_ids, weights=d, minlength=num_st)
    st_sum_d2 = np.bincount(st_ids, weights=d2, minlength=num_st)
    st_mean_d = st_sum_d / safe_st_counts
    st_vars = np.where(
        st_counts > 0,
        np.maximum(0.0, (st_sum_d2 / safe_st_counts) - (st_mean_d * st_mean_d)),
        0.0,
    )

    st_mins_arr = np.full(num_st, np.inf, dtype=np.float64)
    st_maxs_arr = np.full(num_st, -np.inf, dtype=np.float64)
    np.minimum.at(st_mins_arr, st_ids, scores)
    np.maximum.at(st_maxs_arr, st_ids, scores)
    st_mins_arr = np.where(st_counts > 0, st_mins_arr, 0.0)
    st_maxs_arr = np.where(st_counts > 0, st_maxs_arr, 0.0)

    # Векторизована статистика за дисциплінами
    num_sub = dataset.num_subjects
    sub_counts = np.bincount(sub_ids, minlength=num_sub)
    safe_sub_counts = np.maximum(sub_counts, 1)
    sub_sums = np.bincount(sub_ids, weights=scores, minlength=num_sub)
    sub_avgs = np.where(sub_counts > 0, sub_sums / safe_sub_counts, 0.0)

    sub_sum_d = np.bincount(sub_ids, weights=d, minlength=num_sub)
    sub_sum_d2 = np.bincount(sub_ids, weights=d2, minlength=num_sub)
    sub_mean_d = sub_sum_d / safe_sub_counts
    sub_vars = np.where(
        sub_counts > 0,
        np.maximum(0.0, (sub_sum_d2 / safe_sub_counts) - (sub_mean_d * sub_mean_d)),
        0.0,
    )

    sub_mins_arr = np.full(num_sub, np.inf, dtype=np.float64)
    sub_maxs_arr = np.full(num_sub, -np.inf, dtype=np.float64)
    np.minimum.at(sub_mins_arr, sub_ids, scores)
    np.maximum.at(sub_maxs_arr, sub_ids, scores)
    sub_mins_arr = np.where(sub_counts > 0, sub_mins_arr, 0.0)
    sub_maxs_arr = np.where(sub_counts > 0, sub_maxs_arr, 0.0)

    # Формування рейтингу та threshold search
    active_ids = np.flatnonzero(st_counts > 0)
    active_avgs = st_avgs[active_ids]
    order = np.lexsort((active_ids, -active_avgs))
    sorted_ids = active_ids[order]
    sorted_avgs = st_avgs[sorted_ids]
    sorted_counts = st_counts[sorted_ids]

    top_slice = sorted_ids[:top_n]
    top_ranking = [
        {
            "rank": idx + 1,
            "student_id": int(sid),
            "student_name": dataset.student_names[int(sid)],
            "grades_count": int(sorted_counts[idx]),
            "average_score": float(sorted_avgs[idx]),
            "performance_level": _classify_performance_fast(float(sorted_avgs[idx])),
        }
        for idx, sid in enumerate(top_slice)
    ]

    above_mask = sorted_avgs >= threshold
    above_ids = sorted_ids[above_mask]
    above_avgs = sorted_avgs[above_mask]
    above_counts = sorted_counts[above_mask]

    threshold_preview = [
        {
            "student_id": int(above_ids[i]),
            "student_name": dataset.student_names[int(above_ids[i])],
            "grades_count": int(above_counts[i]),
            "average_score": float(above_avgs[i]),
        }
        for i in range(min(top_n, above_ids.size))
    ]

    subject_summary = [
        {
            "subject_id": sub_id,
            "subject_name": dataset.subject_names[sub_id],
            "count": int(sub_counts[sub_id]),
            "average": float(sub_avgs[sub_id]),
            "minimum": float(sub_mins_arr[sub_id]),
            "maximum": float(sub_maxs_arr[sub_id]),
            "dispersion": float(sub_vars[sub_id]),
        }
        for sub_id in range(num_sub)
        if int(sub_counts[sub_id]) > 0
    ]

    return {
        "global": global_stats,
        "quality_index": quality_index,
        "student_averages": st_avgs.tolist(),
        "student_mins": st_mins_arr.tolist(),
        "student_maxs": st_maxs_arr.tolist(),
        "student_dispersions": st_vars.tolist(),
        "subject_summary": subject_summary,
        "top_ranking": top_ranking,
        "threshold": threshold,
        "above_threshold_count": int(above_ids.size),
        "threshold_preview": threshold_preview,
    }


class CachedAcademicStatistics:
    """Сервіс кешування повторної академічної статистики студента та дисципліни (@lru_cache).

    Підтримує два механізми cache invalidation:
    1) версіонований ключ кешу (`version` інкрементується після додавання або зміни оцінки);
    2) явне очищення кешу через `invalidate_cache()` (`cache_clear()`).
    """

    def __init__(self, dataset: GradeDataset, *, maxsize: int = 256) -> None:
        self.dataset = dataset
        self.version: int = 1

        @lru_cache(maxsize=maxsize)
        def _student_stats_cached(student_id: int, version: int) -> dict[str, Any]:
            _ = version
            return self._compute_student_stats_raw(student_id)

        @lru_cache(maxsize=maxsize)
        def _subject_stats_cached(subject_id: int, version: int) -> dict[str, Any]:
            _ = version
            return self._compute_subject_stats_raw(subject_id)

        self._student_stats_cached = _student_stats_cached
        self._subject_stats_cached = _subject_stats_cached

    def _compute_student_stats_raw(self, student_id: int) -> dict[str, Any]:
        if student_id < 0 or student_id >= self.dataset.num_students:
            raise IndexError(f"Student index {student_id} out of range")
        matched = [
            score
            for sid, score in zip(self.dataset.student_ids, self.dataset.scores)
            if sid == student_id
        ]
        stats = statistics_python(matched)
        avg = stats["average"]
        return {
            "student_id": student_id,
            "student_name": self.dataset.student_names[student_id],
            "count": int(stats["count"]),
            "average": avg,
            "minimum": stats["minimum"],
            "maximum": stats["maximum"],
            "dispersion": stats["dispersion"],
            "std": stats["std"],
            "ects": cached_ects_grade(round(avg)) if matched else "N/A",
            "performance_level": _classify_performance_fast(avg) if matched else "Немає оцінок",
            "version": self.version,
        }

    def _compute_subject_stats_raw(self, subject_id: int) -> dict[str, Any]:
        if subject_id < 0 or subject_id >= self.dataset.num_subjects:
            raise IndexError(f"Subject index {subject_id} out of range")
        matched = [
            score
            for sub_id, score in zip(self.dataset.subject_ids, self.dataset.scores)
            if sub_id == subject_id
        ]
        stats = statistics_python(matched)
        return {
            "subject_id": subject_id,
            "subject_name": self.dataset.subject_names[subject_id],
            "count": int(stats["count"]),
            "average": stats["average"],
            "minimum": stats["minimum"],
            "maximum": stats["maximum"],
            "dispersion": stats["dispersion"],
            "std": stats["std"],
            "version": self.version,
        }

    def get_student_statistics(self, student_id: int) -> dict[str, Any]:
        """Повертає академічну статистику студента (з LRU-кешу при повторному запиті)."""
        return dict(self._student_stats_cached(student_id, self.version))

    def get_subject_statistics(self, subject_id: int) -> dict[str, Any]:
        """Повертає академічну статистику дисципліни (з LRU-кешу при повторному запиті)."""
        return dict(self._subject_stats_cached(subject_id, self.version))

    def add_grade(self, student_id: int, subject_id: int, score: float) -> int:
        """Додає нову оцінку та виконує cache invalidation."""
        if student_id < 0 or student_id >= self.dataset.num_students:
            raise IndexError(f"Student index {student_id} out of range")
        if subject_id < 0 or subject_id >= self.dataset.num_subjects:
            raise IndexError(f"Subject index {subject_id} out of range")
        validated = _validate_score_fast(score)
        self.dataset.student_ids.append(student_id)
        self.dataset.subject_ids.append(subject_id)
        self.dataset.scores.append(validated)
        self.invalidate_cache()
        return len(self.dataset.scores) - 1

    def update_grade(self, record_index: int, new_score: float) -> None:
        """Змінює існуючу оцінку за індексом запису та виконує cache invalidation."""
        if record_index < 0 or record_index >= len(self.dataset.scores):
            raise IndexError(f"Grade index {record_index} out of range")
        validated = _validate_score_fast(new_score)
        self.dataset.scores[record_index] = validated
        self.invalidate_cache()

    def invalidate_cache(self, *, clear_entries: bool = False) -> None:
        """Інвалідує кеш збільшенням версії стану (та опційно викликає cache_clear())."""
        self.version += 1
        if clear_entries:
            self._student_stats_cached.cache_clear()
            self._subject_stats_cached.cache_clear()

    def clear_cache(self) -> None:
        """Повністю очищає записи LRU-кешу студентів і дисциплін."""
        self._student_stats_cached.cache_clear()
        self._subject_stats_cached.cache_clear()

    def cache_info(self) -> dict[str, Any]:
        """Повертає статистику hits/misses для кешу студентів та дисциплін."""
        st_info = self._student_stats_cached.cache_info()
        sub_info = self._subject_stats_cached.cache_info()
        return {
            "version": self.version,
            "student_cache": {
                "hits": st_info.hits,
                "misses": st_info.misses,
                "maxsize": st_info.maxsize,
                "currsize": st_info.currsize,
            },
            "subject_cache": {
                "hits": sub_info.hits,
                "misses": sub_info.misses,
                "maxsize": sub_info.maxsize,
                "currsize": sub_info.currsize,
            },
        }
