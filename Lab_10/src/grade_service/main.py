"""CLI entrypoint for `grade-service` (server startup and Variant 7 demo)."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from sqlalchemy.orm import sessionmaker

from grade_service import __version__
from grade_service.analytics import (
    CachedAcademicStatistics,
    analyze_grades_numpy,
    generate_grade_dataset,
)
from grade_service.config import get_settings
from grade_service.database import create_db_engine, init_db
from grade_service.logging_config import configure_logging
from grade_service.models import Base
from grade_service.repositories import StudentRepository, SubjectRepository
from grade_service.services import GradingService, assign_grades_batch


def run_demo(db_path: Path | None = None, *, dataset_size: int = 10_000) -> dict[str, object]:
    """Execute an end-to-end Variant 7 demonstration using structured logging.

    Args:
        db_path: Optional SQLite file path; uses in-memory SQLite when omitted.
        dataset_size: Number of synthetic grades for vectorized NumPy check.

    Returns:
        Summary dictionary of computed academic metrics.
    """
    logger = configure_logging()
    db_url = f"sqlite:///{db_path}" if db_path is not None else "sqlite:///:memory:"
    demo_engine = create_db_engine(db_url, echo=False)
    Base.metadata.drop_all(demo_engine)
    init_db(demo_engine)
    session_factory = sessionmaker(bind=demo_engine, autoflush=False, expire_on_commit=False)

    with session_factory() as session:
        student_repo = StudentRepository(session)
        subject_repo = SubjectRepository(session)
        service = GradingService(session, use_cache=True)

        anna = student_repo.create("Коваленко Анна Сергіївна", "ПІ-21", "anna@univ.ua")
        oleh = student_repo.create("Мельник Олег Ігорович", "ПІ-21", "oleh@univ.ua")
        iryna = student_repo.create("Бондар Ірина Василівна", "ПІ-22", "iryna@univ.ua")

        sub_py = subject_repo.create("CS-101", "Програмування на Python", credits=5)
        sub_db = subject_repo.create("CS-102", "Реляційні бази даних", credits=4)

        assign_grades_batch(
            session,
            [
                {"student_id": anna.id, "subject_id": sub_py.id, "score": 96.0},
                {"student_id": anna.id, "subject_id": sub_db.id, "score": 92.0},
                {"student_id": oleh.id, "subject_id": sub_py.id, "score": 81.0},
                {"student_id": oleh.id, "subject_id": sub_db.id, "score": 77.0},
                {"student_id": iryna.id, "subject_id": sub_py.id, "score": 90.0},
                {"student_id": iryna.id, "subject_id": sub_db.id, "score": 88.0},
            ],
        )

        ranking = service.get_students_sorted_by_average(descending=True)
        above_85 = service.find_students_above_threshold(85.0)
        overall = service.get_overall_statistics()
        logger.info(
            "ORM Demo completed: students=%d, overall_avg=%.2f, above_85=%d",
            len(ranking),
            float(overall["average"]),
            len(above_85),
        )

    demo_engine.dispose()

    dataset = generate_grade_dataset(dataset_size, num_students=200, num_subjects=10)
    np_summary = analyze_grades_numpy(dataset, threshold=85.0)
    cached_stats = CachedAcademicStatistics(dataset, maxsize=128)
    first_call = cached_stats.get_student_statistics(0)
    _ = cached_stats.get_student_statistics(0)
    cached_stats.add_grade(0, 0, 100.0)
    after_invalidation = cached_stats.get_student_statistics(0)

    logger.info(
        "NumPy & LRU Cache Demo: records=%d, global_avg=%.2f, cache_version=%s->%s",
        dataset.size,
        float(np_summary["global"]["average"]),
        first_call["version"],
        after_invalidation["version"],
    )
    return {
        "ranking": ranking,
        "above_85_count": len(above_85),
        "overall": overall,
        "numpy_global": np_summary["global"],
        "cache_info": cached_stats.cache_info(),
    }


def build_parser() -> argparse.ArgumentParser:
    """Create command-line argument parser for `grade-service`."""
    parser = argparse.ArgumentParser(
        prog="grade-service",
        description="Student Grading System production service (Variant 7).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"grade-service {__version__}",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run Variant 7 persistence & vectorized analytics demonstration and exit.",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Override HTTP bind host (defaults to HOST env var).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Override HTTP bind port (defaults to PORT env var).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Main console script entrypoint (`grade-service`)."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    settings = get_settings()
    logger = configure_logging(settings.log_level)

    if args.demo:
        run_demo()
        return 0

    bind_host = args.host if args.host is not None else settings.host
    bind_port = args.port if args.port is not None else settings.port
    logger.info(
        "Launching Uvicorn server on %s:%d (env=%s, reload=%s)",
        bind_host,
        bind_port,
        settings.environment,
        settings.reload_enabled,
    )
    uvicorn.run(
        "grade_service.api:app",
        host=bind_host,
        port=bind_port,
        reload=settings.reload_enabled,
        log_level=settings.log_level.lower(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
