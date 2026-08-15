"""RDS Instance model for discovered database instances."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base


class RDSInstance(Base):
    """Discovered Amazon RDS database instance."""

    __tablename__ = "rds_instances"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    db_instance_identifier: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    endpoint_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    port: Mapped[int] = mapped_column(Integer, default=3306, nullable=False)
    engine: Mapped[str] = mapped_column(String(50), nullable=False)
    engine_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    db_instance_class: Mapped[str | None] = mapped_column(String(50), nullable=True)
    db_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    master_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    vpc_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    intended_role: Mapped[str] = mapped_column(String(50), default="unknown", nullable=False)
    operator_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    inventory_state: Mapped[str] = mapped_column(String(20), default="present", nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(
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
