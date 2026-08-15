"""Application Load Balancer (ALB) and routing models."""

from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base


class ALB(Base):
    """Discovered AWS Application Load Balancer."""

    __tablename__ = "albs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    arn: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    dns_name: Mapped[str] = mapped_column(String(255), nullable=False)
    scheme: Mapped[str] = mapped_column(String(50), nullable=False)
    vpc_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    state: Mapped[str] = mapped_column(String(50), nullable=False)
    alb_type: Mapped[str] = mapped_column(String(50), default="application", nullable=False)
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

    # Relationships
    listeners: Mapped[list["ALBListener"]] = relationship(
        "ALBListener",
        back_populates="alb",
        cascade="all, delete-orphan",
    )


class ALBListener(Base):
    """Listener configured on an Application Load Balancer."""

    __tablename__ = "alb_listeners"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    alb_id: Mapped[int] = mapped_column(ForeignKey("albs.id"), nullable=False)
    arn: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    protocol: Mapped[str] = mapped_column(String(20), nullable=False)
    ssl_policy: Mapped[str | None] = mapped_column(String(100), nullable=True)
    default_action_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target_group_arn: Mapped[str | None] = mapped_column(String(255), nullable=True)
    certificate_arns_json: Mapped[str | None] = mapped_column(Text, nullable=True)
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

    # Relationships
    alb: Mapped["ALB"] = relationship("ALB", back_populates="listeners")
    rules: Mapped[list["ALBRule"]] = relationship(
        "ALBRule",
        back_populates="listener",
        cascade="all, delete-orphan",
    )


class ALBRule(Base):
    """Routing rule attached to an ALB Listener."""

    __tablename__ = "alb_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    listener_id: Mapped[int] = mapped_column(ForeignKey("alb_listeners.id"), nullable=False)
    arn: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    conditions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    actions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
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

    # Relationships
    listener: Mapped["ALBListener"] = relationship("ALBListener", back_populates="rules")


class TargetGroup(Base):
    """ALB Target Group routing traffic to EC2 instances or IP targets."""

    __tablename__ = "target_groups"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    arn: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    protocol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vpc_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    target_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    health_check_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    targets_json: Mapped[str | None] = mapped_column(Text, nullable=True)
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
