"""Add workflow_executions.rerun_of_execution_id

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-07

Additive only: a nullable column the previous release neither reads nor writes.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Link a rerun to the execution it replays."""
    op.add_column(
        "workflow_executions",
        sa.Column(
            "rerun_of_execution_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workflow_executions.id"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Drop the rerun link."""
    op.drop_column("workflow_executions", "rerun_of_execution_id")
