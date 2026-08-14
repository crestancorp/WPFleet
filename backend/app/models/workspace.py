"""Workspace configuration model."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base


class WorkspaceConfig(Base):
    """Workspace configuration entity storing AWS credentials/targets and setup status."""

    __tablename__ = "workspace_configs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    aws_account_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    aws_region: Mapped[str] = mapped_column(String(32), default="us-west-2", nullable=False)
    dev_alb_arn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prod_alb_arn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    backup_s3_bucket: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
