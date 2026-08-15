"""0003_mark_absent_inventory_stale

Add inventory_state, last_seen_at, and updated_at columns to ALB and RDS inventory tables.

Revision ID: 0003_mark_absent_inventory_stale
Revises: 0002_collapse_job_succeeded_status
Create Date: 2026-08-15 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003_mark_absent_inventory_stale"
down_revision: Union[str, None] = "0002_collapse_job_succeeded_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. albs
    op.add_column(
        "albs",
        sa.Column("inventory_state", sa.String(length=20), server_default="present", nullable=False),
    )
    op.add_column(
        "albs",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "albs",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # 2. alb_listeners
    op.add_column(
        "alb_listeners",
        sa.Column("inventory_state", sa.String(length=20), server_default="present", nullable=False),
    )
    op.add_column(
        "alb_listeners",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "alb_listeners",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # 3. alb_rules
    op.add_column(
        "alb_rules",
        sa.Column("inventory_state", sa.String(length=20), server_default="present", nullable=False),
    )
    op.add_column(
        "alb_rules",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "alb_rules",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # 4. target_groups
    op.add_column(
        "target_groups",
        sa.Column("inventory_state", sa.String(length=20), server_default="present", nullable=False),
    )
    op.add_column(
        "target_groups",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "target_groups",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # 5. rds_instances
    op.add_column(
        "rds_instances",
        sa.Column("inventory_state", sa.String(length=20), server_default="present", nullable=False),
    )
    op.add_column(
        "rds_instances",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    # 5. rds_instances
    op.drop_column("rds_instances", "last_seen_at")
    op.drop_column("rds_instances", "inventory_state")

    # 4. target_groups
    op.drop_column("target_groups", "updated_at")
    op.drop_column("target_groups", "last_seen_at")
    op.drop_column("target_groups", "inventory_state")

    # 3. alb_rules
    op.drop_column("alb_rules", "updated_at")
    op.drop_column("alb_rules", "last_seen_at")
    op.drop_column("alb_rules", "inventory_state")

    # 2. alb_listeners
    op.drop_column("alb_listeners", "updated_at")
    op.drop_column("alb_listeners", "last_seen_at")
    op.drop_column("alb_listeners", "inventory_state")

    # 1. albs
    op.drop_column("albs", "updated_at")
    op.drop_column("albs", "last_seen_at")
    op.drop_column("albs", "inventory_state")
