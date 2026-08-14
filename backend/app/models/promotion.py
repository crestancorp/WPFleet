"""Promotion Plan and Step models."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base

if TYPE_CHECKING:
    from app.models.instance import EC2Instance
    from app.models.site import WordPressSite


class PromotionPlan(Base):
    """Execution plan for environment promotions (Dev to Prod cutover)."""

    __tablename__ = "promotion_plans"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_site_id: Mapped[int] = mapped_column(
        ForeignKey("wordpress_sites.id"), index=True, nullable=False
    )
    target_instance_id: Mapped[int] = mapped_column(
        ForeignKey("ec2_instances.id"), index=True, nullable=False
    )
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    source_site: Mapped["WordPressSite"] = relationship(
        "WordPressSite",
        foreign_keys=[source_site_id],
    )
    target_instance: Mapped["EC2Instance"] = relationship(
        "EC2Instance",
        foreign_keys=[target_instance_id],
    )
    steps: Mapped[list["PromotionStep"]] = relationship(
        "PromotionStep",
        back_populates="promotion_plan",
        cascade="all, delete-orphan",
        order_by="PromotionStep.step_order",
    )


class PromotionStep(Base):
    """Individual execution step in a promotion workflow."""

    __tablename__ = "promotion_steps"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    promotion_plan_id: Mapped[int] = mapped_column(
        ForeignKey("promotion_plans.id"), index=True, nullable=False
    )
    step_name: Mapped[str] = mapped_column(String(100), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    log_output: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    promotion_plan: Mapped["PromotionPlan"] = relationship("PromotionPlan", back_populates="steps")
