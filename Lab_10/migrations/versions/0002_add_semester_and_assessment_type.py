"""Add semester and assessment_type to grades table (Variant 7 migration).

Revision ID: 0002_add_semester_and_type
Revises: 0001_initial_schema
Create Date: 2026-11-28 22:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_add_semester_and_type"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add semester and assessment_type columns to grades."""
    with op.batch_alter_table("grades", schema=None) as batch_op:
        batch_op.add_column(sa.Column("semester", sa.Integer(), nullable=True, server_default="1"))
        batch_op.add_column(
            sa.Column(
                "assessment_type",
                sa.String(length=50),
                nullable=True,
                server_default="exam",
            )
        )


def downgrade() -> None:
    """Remove assessment_type and semester columns from grades."""
    with op.batch_alter_table("grades", schema=None) as batch_op:
        batch_op.drop_column("assessment_type")
        batch_op.drop_column("semester")
