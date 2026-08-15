"""0004_add_permission_gaps_to_jobs

Add permission_gaps_json column to jobs table to track structured AWS IAM permission gaps.

Revision ID: 0004_add_permission_gaps_to_jobs
Revises: 0003_mark_absent_inventory_stale
Create Date: 2026-08-15 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0004_add_permission_gaps_to_jobs"
down_revision: Union[str, None] = "0003_mark_absent_inventory_stale"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column("permission_gaps_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("jobs", "permission_gaps_json")
