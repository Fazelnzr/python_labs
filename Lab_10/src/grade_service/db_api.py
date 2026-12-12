"""Parameterized Python DB-API (`sqlite3`) utilities preserved from Lab_07."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

DDL_CREATE_TABLES = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    group_name TEXT NOT NULL DEFAULT 'ПІ-21',
    email TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    credits INTEGER NOT NULL DEFAULT 4 CHECK (credits > 0)
);

CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject_id INTEGER NOT NULL,
    score REAL NOT NULL CHECK (score >= 0.0 AND score <= 100.0),
    semester INTEGER DEFAULT 1 CHECK (semester >= 1 AND semester <= 12),
    assessment_type TEXT DEFAULT 'exam',
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);
"""


def create_tables_sql(database_path: str | Path) -> None:
    """Create `students`, `subjects`, and `grades` tables using raw DDL SQL."""
    with closing(sqlite3.connect(str(database_path))) as connection:
        cursor = connection.cursor()
        cursor.executescript(DDL_CREATE_TABLES)
        connection.commit()


def find_grades_by_student_or_subject(
    database_path: str | Path,
    *,
    student_name: str | None = None,
    subject_name: str | None = None,
    semester: int | None = None,
) -> list[dict[str, Any]]:
    """Query joined grade records using parameterized DB-API placeholders (`?`)."""
    query = """
        SELECT
            grades.id,
            students.full_name,
            students.group_name,
            subjects.code AS subject_code,
            subjects.name AS subject_name,
            grades.score,
            grades.semester,
            grades.assessment_type
        FROM grades
        JOIN students ON grades.student_id = students.id
        JOIN subjects ON grades.subject_id = subjects.id
        WHERE 1 = 1
    """
    params: list[Any] = []

    if student_name is not None:
        query += " AND students.full_name = ?"
        params.append(student_name)

    if subject_name is not None:
        query += " AND subjects.name = ?"
        params.append(subject_name)

    if semester is not None:
        query += " AND grades.semester = ?"
        params.append(semester)

    query += " ORDER BY grades.score DESC, grades.id ASC"

    with closing(sqlite3.connect(str(database_path))) as connection:
        connection.row_factory = sqlite3.Row
        cursor = connection.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


def get_raw_sql_aggregates(
    database_path: str | Path,
    *,
    student_id: int | None = None,
    subject_id: int | None = None,
) -> dict[str, float | int]:
    """Compute `COUNT()`, `AVG()`, `MIN()`, and `MAX()` via SQLite DB-API."""
    query = """
        SELECT
            COUNT(score) AS count_grades,
            AVG(score) AS avg_score,
            MIN(score) AS min_score,
            MAX(score) AS max_score
        FROM grades
        WHERE 1 = 1
    """
    params: list[Any] = []

    if student_id is not None:
        query += " AND student_id = ?"
        params.append(student_id)

    if subject_id is not None:
        query += " AND subject_id = ?"
        params.append(subject_id)

    with closing(sqlite3.connect(str(database_path))) as connection:
        cursor = connection.cursor()
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        if row is None or row[0] == 0:
            return {
                "count": 0,
                "average": 0.0,
                "minimum": 0.0,
                "maximum": 0.0,
            }
        return {
            "count": int(row[0]),
            "average": float(row[1]),
            "minimum": float(row[2]),
            "maximum": float(row[3]),
        }
