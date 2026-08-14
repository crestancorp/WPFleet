"""EC2 Instance model for AWS host inventory."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base

if TYPE_CHECKING:
    from app.models.site import WordPressSite


class EC2Instance(Base):
    """Discovered EC2 host machine running WordPress or other infrastructure."""

    __tablename__ = "ec2_instances"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    instance_id: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    private_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)
    public_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)
    vpc_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    subnet_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    instance_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    state: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    intended_role: Mapped[str] = mapped_column(String(50), default="unknown", nullable=False)
    placement_type: Mapped[str] = mapped_column(String(50), default="shared", nullable=False)
    operator_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ssm_status: Mapped[str] = mapped_column(String(50), default="unknown", nullable=False)
    ssm_agent_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ssm_last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tags_json: Mapped[str | None] = mapped_column(Text, nullable=True)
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
    sites: Mapped[list["WordPressSite"]] = relationship(
        "WordPressSite",
        back_populates="instance",
        cascade="all, delete-orphan",
    )
