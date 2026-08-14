"""WPFleet Audit Log API Endpoints.

Provides query and export endpoints for the append-only immutable audit trail.
Strictly disallows PUT, PATCH, and DELETE operations.
"""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from app.core.audit import export_audit_logs, query_audit_logs
    from app.database import get_db
    from app.models.audit import AuditEntry
except ImportError:
    from backend.app.core.audit import export_audit_logs, query_audit_logs
    from backend.app.database import get_db
    from backend.app.models.audit import AuditEntry

router = APIRouter()


class AuditEntryResponse(BaseModel):
    """Pydantic response schema for an individual audit entry."""

    id: int
    timestamp: datetime
    actor: str
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    details_json: Optional[str] = None
    details: Optional[Any] = None
    ip_address: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_orm_entry(cls, entry: AuditEntry) -> "AuditEntryResponse":
        """Convert SQLAlchemy AuditEntry ORM instance to Pydantic response."""
        parsed_details = None
        if entry.details_json:
            try:
                parsed_details = json.loads(entry.details_json)
            except Exception:
                parsed_details = entry.details_json

        return cls(
            id=entry.id,
            timestamp=entry.timestamp,
            actor=entry.actor,
            action=entry.action,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id,
            details_json=entry.details_json,
            details=parsed_details,
            ip_address=entry.ip_address,
        )


@router.get(
    "",
    response_model=List[AuditEntryResponse],
    summary="Query audit log entries",
    description="Retrieve append-only audit log records with filtering and pagination.",
)
@router.get(
    "/",
    response_model=List[AuditEntryResponse],
    include_in_schema=False,
)
async def get_audit_logs(
    actor: Optional[str] = Query(default=None, description="Filter by actor username/identifier"),
    action: Optional[str] = Query(default=None, description="Filter by action name"),
    resource_type: Optional[str] = Query(default=None, description="Filter by resource category"),
    start_time: Optional[datetime] = Query(default=None, description="Filter records on or after start time (ISO 8601)"),
    end_time: Optional[datetime] = Query(default=None, description="Filter records on or before end time (ISO 8601)"),
    limit: int = Query(default=100, ge=1, le=1000, description="Max entries to return (default 100)"),
    offset: int = Query(default=0, ge=0, description="Number of entries to skip"),
    db: AsyncSession = Depends(get_db),
) -> List[AuditEntryResponse]:
    """Query audit entries with filters and pagination."""
    entries = await query_audit_logs(
        db=db,
        actor=actor,
        action=action,
        resource_type=resource_type,
        start_time=start_time,
        end_time=end_time,
        limit=limit,
        offset=offset,
    )
    return [AuditEntryResponse.from_orm_entry(e) for e in entries]


@router.get(
    "/export",
    summary="Export audit log entries",
    description="Export audit entries in JSON array format or RFC 4180 CSV file download.",
)
async def export_audit(
    start_time: Optional[datetime] = Query(default=None, description="Filter records on or after start time (ISO 8601)"),
    end_time: Optional[datetime] = Query(default=None, description="Filter records on or before end time (ISO 8601)"),
    format: str = Query(default="json", description="Export format: 'json' or 'csv'"),
    db: AsyncSession = Depends(get_db),
):
    """Export audit entries as JSON array or RFC 4180 CSV file download."""
    normalized_format = format.strip().lower()
    if normalized_format not in ("json", "csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid format '{format}'. Supported formats: 'json', 'csv'",
        )

    try:
        export_data = await export_audit_logs(
            db=db,
            start_time=start_time,
            end_time=end_time,
            format=normalized_format,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if normalized_format == "csv":
        return Response(
            content=export_data,
            media_type="text/csv",
            headers={
                "Content-Disposition": "attachment; filename=audit_logs.csv",
                "Content-Type": "text/csv; charset=utf-8",
            },
        )

    return JSONResponse(
        content=export_data,
        headers={
            "Content-Disposition": "attachment; filename=audit_logs.json",
        },
    )
