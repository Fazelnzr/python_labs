"""Налаштування підключення до бази даних SQLite, фабрики сесій та патерну Unit of Work."""

from __future__ import annotations

from types import TracebackType
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

DATABASE_URL = "sqlite:///grading.db"


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    """Вмикає примусову перевірку зовнішніх ключів (FOREIGN KEY enforcement) у SQLite."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def create_sqlite_engine(database_url: str = DATABASE_URL, *, echo: bool = False) -> Engine:
    """Створює SQLAlchemy Engine для SQLite з увімкненою підтримкою PRAGMA foreign_keys=ON."""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    db_engine = create_engine(database_url, echo=echo, connect_args=connect_args)
    event.listen(db_engine, "connect", _enable_sqlite_foreign_keys)
    return db_engine


engine = create_sqlite_engine(DATABASE_URL, echo=False)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def init_db(target_engine: Engine = engine) -> None:
    """Створює всі таблиці у базі даних згідно з метаданими ORM-моделей."""
    from grading.models import Base

    Base.metadata.create_all(target_engine)


class UnitOfWork:
    """Реалізація патерну Unit of Work для керування транзакційною сесією бази даних."""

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
        """Фіксує поточну транзакцію."""
        if self.session is not None:
            self.session.commit()

    def rollback(self) -> None:
        """Відкочує поточну транзакцію."""
        if self.session is not None:
            self.session.rollback()
