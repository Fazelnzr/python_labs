"""Repository Pattern implementation for `Student`, `Subject`, and `Grade`."""

from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from grade_service.exceptions import DuplicateEntityError, GradingDatabaseError
from grade_service.models import Base, Grade, Student, Subject

ModelT = TypeVar("ModelT", bound=Base)


class GenericRepository(Generic[ModelT]):
    """Generic SQLAlchemy repository providing CRUD operations and pagination."""

    def __init__(self, session: Session, model_cls: type[ModelT]) -> None:
        self.session = session
        self.model_cls = model_cls

    def add(self, entity: ModelT) -> ModelT:
        """Persist a new ORM entity and convert `IntegrityError` to domain error."""
        try:
            self.session.add(entity)
            self.session.commit()
            self.session.refresh(entity)
            return entity
        except IntegrityError as error:
            self.session.rollback()
            raise DuplicateEntityError(
                f"Integrity constraint violated for {self.model_cls.__name__}: {error.orig}"
            ) from error

    def get_by_id(self, entity_id: int) -> ModelT | None:
        """Retrieve an entity by its primary key."""
        return self.session.get(self.model_cls, entity_id)

    def get_all(self, *, offset: int = 0, limit: int | None = None) -> list[ModelT]:
        """Return entities with optional `offset` and `limit` pagination."""
        statement = select(self.model_cls).offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        return list(self.session.scalars(statement))

    def count(self) -> int:
        """Count total rows in the entity table via SQL `COUNT(*)`."""
        statement = select(func.count()).select_from(self.model_cls)
        result = self.session.scalar(statement)
        return int(result or 0)

    def delete(self, entity_id: int) -> bool:
        """Delete an entity by primary key. Return `True` if deleted."""
        entity = self.get_by_id(entity_id)
        if entity is None:
            return False
        self.session.delete(entity)
        self.session.commit()
        return True


class StudentRepository(GenericRepository[Student]):
    """Repository managing `Student` records."""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Student)

    def create(
        self,
        full_name: str,
        group_name: str = "ПІ-21",
        email: str | None = None,
    ) -> Student:
        """Create and persist a new student."""
        student = Student(full_name=full_name, group_name=group_name, email=email)
        return self.add(student)

    def find_by_name(self, name_query: str) -> list[Student]:
        """Find students matching `name_query` (case-insensitive substring)."""
        statement = (
            select(Student)
            .where(Student.full_name.ilike(f"%{name_query.strip()}%"))
            .order_by(Student.full_name.asc())
        )
        return list(self.session.scalars(statement))

    def find_by_group(self, group_name: str) -> list[Student]:
        """Return all students belonging to `group_name`."""
        statement = (
            select(Student)
            .where(Student.group_name == group_name)
            .order_by(Student.full_name.asc())
        )
        return list(self.session.scalars(statement))

    def update(
        self,
        student_id: int,
        *,
        full_name: str | None = None,
        group_name: str | None = None,
        email: str | None = None,
    ) -> Student | None:
        """Partially update a student's fields."""
        student = self.get_by_id(student_id)
        if student is None:
            return None
        try:
            if full_name is not None:
                student.full_name = full_name
            if group_name is not None:
                student.group_name = group_name
            if email is not None:
                student.email = email
            self.session.commit()
            self.session.refresh(student)
            return student
        except IntegrityError as error:
            self.session.rollback()
            raise DuplicateEntityError(f"Duplicate student email: {email}") from error


class SubjectRepository(GenericRepository[Subject]):
    """Repository managing `Subject` records."""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Subject)

    def create(self, code: str, name: str, credits: int = 4) -> Subject:
        """Create and persist a new academic subject."""
        subject = Subject(code=code, name=name, credits=credits)
        return self.add(subject)

    def get_by_code(self, code: str) -> Subject | None:
        """Find a subject by its unique course code."""
        statement = select(Subject).where(Subject.code == code.strip())
        return self.session.scalar(statement)

    def get_by_name(self, name: str) -> Subject | None:
        """Find a subject by its unique title."""
        statement = select(Subject).where(Subject.name == name.strip())
        return self.session.scalar(statement)

    def update(
        self,
        subject_id: int,
        *,
        code: str | None = None,
        name: str | None = None,
        credits: int | None = None,
    ) -> Subject | None:
        """Partially update an academic subject."""
        subject = self.get_by_id(subject_id)
        if subject is None:
            return None
        try:
            if code is not None:
                subject.code = code
            if name is not None:
                subject.name = name
            if credits is not None:
                subject.credits = credits
            self.session.commit()
            self.session.refresh(subject)
            return subject
        except IntegrityError as error:
            self.session.rollback()
            raise DuplicateEntityError("Subject code or name must be unique") from error


class GradeRepository(GenericRepository[Grade]):
    """Repository managing `Grade` records."""

    def __init__(self, session: Session) -> None:
        super().__init__(session, Grade)

    def create(
        self,
        student_id: int,
        subject_id: int,
        score: float,
        *,
        semester: int | None = 1,
        assessment_type: str | None = "exam",
    ) -> Grade:
        """Create and persist a grade record."""
        grade = Grade(
            student_id=student_id,
            subject_id=subject_id,
            score=score,
            semester=semester,
            assessment_type=assessment_type,
        )
        try:
            self.session.add(grade)
            self.session.commit()
            self.session.refresh(grade)
            return grade
        except IntegrityError as error:
            self.session.rollback()
            raise GradingDatabaseError(
                f"Failed to save grade due to database constraint: {error.orig}"
            ) from error

    def find_by_student(self, student_id: int) -> list[Grade]:
        """Return all grades assigned to `student_id`."""
        statement = select(Grade).where(Grade.student_id == student_id).order_by(Grade.id.asc())
        return list(self.session.scalars(statement))

    def find_by_subject(self, subject_id: int) -> list[Grade]:
        """Return all grades recorded for `subject_id` sorted by score descending."""
        statement = select(Grade).where(Grade.subject_id == subject_id).order_by(Grade.score.desc())
        return list(self.session.scalars(statement))

    def filter_grades(
        self,
        *,
        student_id: int | None = None,
        subject_id: int | None = None,
        semester: int | None = None,
        assessment_type: str | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
    ) -> list[Grade]:
        """Multi-criteria grade search sorted by score descending."""
        statement = select(Grade)
        if student_id is not None:
            statement = statement.where(Grade.student_id == student_id)
        if subject_id is not None:
            statement = statement.where(Grade.subject_id == subject_id)
        if semester is not None:
            statement = statement.where(Grade.semester == semester)
        if assessment_type is not None:
            statement = statement.where(Grade.assessment_type == assessment_type)
        if min_score is not None:
            statement = statement.where(Grade.score >= min_score)
        if max_score is not None:
            statement = statement.where(Grade.score <= max_score)
        statement = statement.order_by(Grade.score.desc(), Grade.id.asc())
        return list(self.session.scalars(statement))

    def update_score(
        self,
        grade_id: int,
        new_score: float,
        *,
        semester: int | None = None,
        assessment_type: str | None = None,
    ) -> Grade | None:
        """Update grade score, semester, and/or assessment type."""
        grade = self.get_by_id(grade_id)
        if grade is None:
            return None
        grade.score = new_score
        if semester is not None:
            grade.semester = semester
        if assessment_type is not None:
            grade.assessment_type = assessment_type
        self.session.commit()
        self.session.refresh(grade)
        return grade
