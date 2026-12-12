"""SQLAlchemy 2.0 database engine, session factory, and Unit of Work pattern."""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from grade_service.config import get_settings


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    """Enforce `PRAGMA foreign_keys=ON` on every new SQLite connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def _ensure_sqlite_directory(database_url: str) -> None:
    """Create parent directory for file-backed SQLite databases if needed."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        db_file = Path(url.database)
        if db_file.parent and str(db_file.parent) not in {".", ""}:
            db_file.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str | None = None, *, echo: bool = False) -> Engine:
    """Create a SQLAlchemy `Engine` configured from `DATABASE_URL`.

    Args:
        database_url: Optional explicit connection URL; defaults to
            `get_settings().database_url`.
        echo: Whether to echo generated SQL statements.

    Returns:
        Configured SQLAlchemy `Engine` instance.
    """
    resolved_url = database_url if database_url is not None else get_settings().database_url
    connect_args: dict[str, Any] = {}
    is_sqlite = resolved_url.startswith("sqlite")
    if is_sqlite:
        _ensure_sqlite_directory(resolved_url)
        connect_args["check_same_thread"] = False

    db_engine = create_engine(resolved_url, echo=echo, connect_args=connect_args)
    if is_sqlite:
        event.listen(db_engine, "connect", _enable_sqlite_foreign_keys)
    return db_engine


# Keep backwards-compatible alias used in previous labs
create_sqlite_engine = create_db_engine

engine: Engine = create_db_engine()

SessionLocal: sessionmaker[Session] = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def init_db(target_engine: Engine | None = None) -> None:
    """Initialize all ORM tables on the given engine (or default engine)."""
    from grade_service.models import Base

    active_engine = target_engine if target_engine is not None else engine
    Base.metadata.create_all(active_engine)


class UnitOfWork:
    """Transactional Unit of Work context manager over SQLAlchemy `Session`."""

    def __init__(self, session_factory: sessionmaker[Session] = SessionLocal) -> None:
        self._session_factory = session_factory
        self.session: Session | None = None

    def __enter__(self) -> UnitOfWork:
        self.session = self._session_factory()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self.session is None:
            return
        try:
            if exc_type is not None:
                self.session.rollback()
            else:
                self.session.commit()
        finally:
            self.session.close()

    def commit(self) -> None:
        """Commit the active session transaction."""
        if self.session is not None:
            self.session.commit()

    def rollback(self) -> None:
        """Roll back the active session transaction."""
        if self.session is not None:
            self.session.rollback()
