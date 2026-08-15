"""WPFleet Audit Log Core Module.

Provides append-only, immutable audit trail creation, querying, and JSON/CSV export.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
from typing import Any, List, Optional, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from app.models.audit import AuditEntry
except ImportError:
    from backend.app.models.audit import AuditEntry


def client_ip_from_request(request: Any) -> Optional[str]:
    """Resolve the originating client IP for an audit entry.

    WPFleet runs behind the production ALB (technical_decisions.md §2), so
    ``request.client.host`` is the load balancer rather than the operator. When
    ``X-Forwarded-For`` is present its first entry is the original client.

    Args:
        request: A Starlette/FastAPI Request (typed loosely to keep this module
            free of a web-framework import).

    Returns:
        The client IP string, or None if it cannot be determined.
    """
    if request is None:
        return None

    headers = getattr(request, "headers", None)
    if headers is not None:
        forwarded = headers.get("x-forwarded-for")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first

    client = getattr(request, "client", None)
    return getattr(client, "host", None) if client is not None else None


def _normalize_datetime(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize datetime to UTC for consistent database comparisons."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        # Convert to UTC
        return dt.astimezone(timezone.utc)
    return dt


def _as_utc_iso(dt: Optional[datetime]) -> Optional[str]:
    """Format datetime as UTC ISO-8601 string with explicit timezone offset."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()



async def log_audit(
    db: AsyncSession,
    actor: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditEntry:
    """Write an immutable audit entry with UTC timestamp to the database.

    Args:
        db: Active AsyncSession.
        actor: Username or system component identifier.
        action: Event action (e.g., 'site.create', 'promotion.approved').
        resource_type: Resource category (e.g., 'site', 'instance', 'job').
        resource_id: Identifier of the affected resource if applicable.
        details: Metadata dictionary describing event specifics.
        ip_address: Client IP address if applicable.

    Returns:
        The persisted AuditEntry model instance.
    """
    details_str = json.dumps(details) if details is not None else None
    now_utc = datetime.now(timezone.utc)

    entry = AuditEntry(
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details_json=details_str,
        ip_address=ip_address,
        timestamp=now_utc,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def query_audit_logs(
    db: AsyncSession,
    actor: Optional[str] = None,
    action: Optional[str] = None,
    resource_type: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = 100,
    offset: int = 0,
) -> List[AuditEntry]:
    """Query audit entries with multi-attribute filtering and pagination.

    Args:
        db: Active AsyncSession.
        actor: Filter by actor name.
        action: Filter by action string.
        resource_type: Filter by resource type.
        start_time: Filter by entries occurring on or after start_time.
        end_time: Filter by entries occurring on or before end_time.
        limit: Maximum number of entries to return (default 100).
        offset: Number of entries to skip (default 0).

    Returns:
        List of matching AuditEntry instances ordered by timestamp descending.
    """
    stmt = select(AuditEntry)

    if actor is not None:
        stmt = stmt.where(AuditEntry.actor == actor)
    if action is not None:
        stmt = stmt.where(AuditEntry.action == action)
    if resource_type is not None:
        stmt = stmt.where(AuditEntry.resource_type == resource_type)
    if start_time is not None:
        norm_start = _normalize_datetime(start_time)
        stmt = stmt.where(AuditEntry.timestamp >= norm_start)
    if end_time is not None:
        norm_end = _normalize_datetime(end_time)
        stmt = stmt.where(AuditEntry.timestamp <= norm_end)

    stmt = stmt.order_by(AuditEntry.timestamp.desc(), AuditEntry.id.desc())
    stmt = stmt.offset(offset).limit(limit)

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def export_audit_logs(
    db: AsyncSession,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    format: str = "json",
) -> Union[List[dict[str, Any]], str]:
    """Export audit entries as JSON structured list or RFC 4180 CSV string.

    Args:
        db: Active AsyncSession.
        start_time: Filter by entries occurring on or after start_time.
        end_time: Filter by entries occurring on or before end_time.
        format: Export format ('json' or 'csv').

    Returns:
        List of serialized audit entry dicts (if format='json') or CSV string (if format='csv').

    Raises:
        ValueError: If unsupported format is specified.
    """
    normalized_format = format.strip().lower()
    if normalized_format not in ("json", "csv"):
        raise ValueError(
            f"Unsupported export format: '{format}'. Supported formats are 'json' and 'csv'."
        )

    stmt = select(AuditEntry)
    if start_time is not None:
        norm_start = _normalize_datetime(start_time)
        stmt = stmt.where(AuditEntry.timestamp >= norm_start)
    if end_time is not None:
        norm_end = _normalize_datetime(end_time)
        stmt = stmt.where(AuditEntry.timestamp <= norm_end)

    stmt = stmt.order_by(AuditEntry.timestamp.asc(), AuditEntry.id.asc())

    result = await db.execute(stmt)
    entries = list(result.scalars().all())

    if normalized_format == "json":
        records: List[dict[str, Any]] = []
        for entry in entries:
            parsed_details = None
            if entry.details_json:
                try:
                    parsed_details = json.loads(entry.details_json)
                except Exception:
                    parsed_details = entry.details_json

            ts_str = _as_utc_iso(entry.timestamp)
            records.append({
                "id": entry.id,
                "timestamp": ts_str,
                "actor": entry.actor,
                "action": entry.action,
                "resource_type": entry.resource_type,
                "resource_id": entry.resource_id,
                "details": parsed_details,
                "details_json": entry.details_json,
                "ip_address": entry.ip_address,
            })
        return records

    # RFC 4180 compliant CSV export
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    headers = [
        "id",
        "timestamp",
        "actor",
        "action",
        "resource_type",
        "resource_id",
        "details",
        "ip_address",
    ]
    writer.writerow(headers)

    for entry in entries:
        ts_str = _as_utc_iso(entry.timestamp) or ""
        writer.writerow([
            entry.id,
            ts_str,
            entry.actor,
            entry.action,
            entry.resource_type,
            entry.resource_id or "",
            entry.details_json or "",
            entry.ip_address or "",
        ])

    return output.getvalue()


# Alias for backward compatibility
export_audit = export_audit_logs
