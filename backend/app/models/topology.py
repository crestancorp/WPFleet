"""Topology mapping and Drift detection models."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base


class TrafficPath(Base):
    """Correlated end-to-end traffic routing path from DNS to Database."""

    __tablename__ = "traffic_paths"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    domain_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    apex_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dns_status: Mapped[str] = mapped_column(String(50), nullable=False)
    dns_target: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alb_arn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alb_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    listener_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_priority: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_group_arn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    instance_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    instance_private_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)
    doc_root: Mapped[str | None] = mapped_column(String(255), nullable=True)
    db_endpoint: Mapped[str | None] = mapped_column(String(255), nullable=True)
    path_status: Mapped[str] = mapped_column(String(50), default="valid", nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class DriftFinding(Base):
    """Infrastructure and configuration drift findings across environments."""

    __tablename__ = "drift_findings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    finding_type: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[str] = mapped_column(String(50), default="medium", nullable=False)
    domain_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    intended_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    observed_resource: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
