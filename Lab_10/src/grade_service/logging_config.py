"""Centralized production logging configuration for `grade_service`."""

from __future__ import annotations

import logging
import os

from grade_service.config import get_settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(level: str | None = None) -> logging.Logger:
    """Configure root and package loggers using `LOG_LEVEL` from settings.

    Args:
        level: Optional explicit logging level name overriding environment.

    Returns:
        Configured package `logging.Logger` for `grade_service`.
    """
    effective_level_name = (
        (level or os.getenv("LOG_LEVEL") or get_settings().log_level).strip().upper()
    )
    numeric_level = getattr(logging, effective_level_name, logging.INFO)

    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(level=numeric_level, format=LOG_FORMAT)
    else:
        root_logger.setLevel(numeric_level)

    package_logger = logging.getLogger("grade_service")
    package_logger.setLevel(numeric_level)
    return package_logger
