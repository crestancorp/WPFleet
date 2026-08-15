"""0002_collapse_job_succeeded_status

Collapse duplicate 'succeeded' status to 'completed' in jobs and job_steps tables.

Revision ID: 0002_collapse_job_succeeded_status
Revises: 0001_initial
Create Date: 2026-08-15 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0002_collapse_job_succeeded_status"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Update any legacy 'succeeded' job status to 'completed'
    op.execute("UPDATE jobs SET status = 'completed' WHERE status = 'succeeded'")
    # Update any legacy 'succeeded' job_steps status to 'completed'
    op.execute("UPDATE job_steps SET status = 'completed' WHERE status = 'succeeded'")


def downgrade() -> None:
    # No-op on downgrade since 'completed' is the canonical success status
    pass
