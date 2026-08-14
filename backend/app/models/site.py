"""WordPress Site and Domain models."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

try:
    from app.database import Base
except ImportError:
    from backend.app.database import Base

if TYPE_CHECKING:
    from app.models.backup import BackupRecord
    from app.models.instance import EC2Instance
    from app.models.scan import ScanRun


class WordPressSite(Base):
    """Discovered WordPress installation on an EC2 host."""

    __tablename__ = "wordpress_sites"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    instance_id: Mapped[int] = mapped_column(ForeignKey("ec2_instances.id"), index=True, nullable=False)
    site_slug: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    doc_root: Mapped[str] = mapped_column(String(255), nullable=False)
    runtime_model: Mapped[str] = mapped_column(String(50), default="hardened", nullable=False)
    php_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fpm_socket: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fpm_user: Mapped[str | None] = mapped_column(String(50), nullable=True)
    apache_vhost_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wp_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    multisite: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    table_prefix: Mapped[str] = mapped_column(String(50), default="wp_", nullable=False)
    db_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    db_user: Mapped[str | None] = mapped_column(String(100), nullable=True)
    db_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="active", nullable=False)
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
    instance: Mapped["EC2Instance"] = relationship("EC2Instance", back_populates="sites")
    domains: Mapped[list["Domain"]] = relationship(
        "Domain",
        back_populates="site",
        cascade="all, delete-orphan",
    )
    backups: Mapped[list["BackupRecord"]] = relationship(
        "BackupRecord",
        back_populates="site",
        cascade="all, delete-orphan",
    )
    scan_runs: Mapped[list["ScanRun"]] = relationship(
        "ScanRun",
        back_populates="site",
        cascade="all, delete-orphan",
    )


class Domain(Base):
    """Domain name associated with a WordPress site."""

    __tablename__ = "domains"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("wordpress_sites.id"), index=True, nullable=False)
    domain_name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    domain_class: Mapped[str] = mapped_column(String(50), default="primary-prod", nullable=False)
    is_apex: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ssl_status: Mapped[str] = mapped_column(String(50), default="unknown", nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    site: Mapped["WordPressSite"] = relationship("WordPressSite", back_populates="domains")
