"""WPFleet EC2 & SSM Instances API Endpoints.

Provides endpoints for querying discovered EC2 instances with filtering,
and updating/confirming operator role and placement classifications with audit logging.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from app.api.auth import get_current_user
    from app.core.audit import log_audit
    from app.database import get_db
    from app.models.audit import AuditEntry
    from app.models.instance import EC2Instance
    from app.models.user import User
except ImportError:
    from backend.app.api.auth import get_current_user
    from backend.app.core.audit import log_audit
    from backend.app.database import get_db
    from backend.app.models.audit import AuditEntry
    from backend.app.models.instance import EC2Instance
    from backend.app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter()


# ==============================================================================
# Pydantic Schemas
# ==============================================================================


class EC2InstanceResponse(BaseModel):
    """Schema representing an EC2 instance in responses."""

    id: int
    instance_id: str
    hostname: Optional[str] = None
    private_ip: Optional[str] = None
    public_ip: Optional[str] = None
    vpc_id: Optional[str] = None
    subnet_id: Optional[str] = None
    instance_type: Optional[str] = None
    state: str
    intended_role: str
    placement_type: str
    operator_confirmed: bool
    ssm_status: str
    ssm_agent_version: Optional[str] = None
    ssm_last_seen: Optional[datetime] = None
    tags_json: Optional[str] = None
    tags: Optional[Dict[str, Any]] = None
    discovered_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_orm_instance(cls, inst: EC2Instance) -> "EC2InstanceResponse":
        """Convert SQLAlchemy EC2Instance model to Pydantic response with parsed tags."""
        parsed_tags = None
        if inst.tags_json:
            try:
                parsed_tags = json.loads(inst.tags_json)
            except Exception:
                parsed_tags = None

        return cls(
            id=inst.id,
            instance_id=inst.instance_id,
            hostname=inst.hostname,
            private_ip=inst.private_ip,
            public_ip=inst.public_ip,
            vpc_id=inst.vpc_id,
            subnet_id=inst.subnet_id,
            instance_type=inst.instance_type,
            state=inst.state,
            intended_role=inst.intended_role,
            placement_type=inst.placement_type,
            operator_confirmed=inst.operator_confirmed,
            ssm_status=inst.ssm_status,
            ssm_agent_version=inst.ssm_agent_version,
            ssm_last_seen=inst.ssm_last_seen,
            tags_json=inst.tags_json,
            tags=parsed_tags,
            discovered_at=inst.discovered_at,
            updated_at=inst.updated_at,
        )


class ConfirmClassificationRequest(BaseModel):
    """Request payload for confirming or editing instance role/placement."""

    intended_role: str = Field(
        default="prod",
        description="Intended environment role: 'prod', 'dev', or 'unknown'",
    )
    placement_type: str = Field(
        default="shared",
        description="Placement architecture: 'shared' (multi-tenant) or 'dedicated' (single-tenant)",
    )
    operator_confirmed: bool = Field(
        default=True,
        description="Mark classification as operator-confirmed",
    )


class InstanceStatsResponse(BaseModel):
    """Statistical summary of discovered EC2 fleet instances."""

    total_instances: int
    online_ssm_count: int
    offline_ssm_count: int
    unknown_ssm_count: int
    confirmed_count: int
    unconfirmed_count: int
    prod_count: int
    dev_count: int
    unknown_role_count: int
    shared_count: int
    dedicated_count: int


# ==============================================================================
# Helper Functions
# ==============================================================================


async def _find_instance_by_id_or_instance_id(
    db: AsyncSession,
    identifier: str,
) -> Optional[EC2Instance]:
    """Find an EC2Instance by AWS instance_id string or integer primary key id."""
    # Try AWS instance_id string match first
    stmt = select(EC2Instance).where(EC2Instance.instance_id == identifier)
    result = await db.execute(stmt)
    inst = result.scalar_one_or_none()
    if inst:
        return inst

    # If identifier is numeric, try matching integer primary key id
    if identifier.isdigit():
        stmt_pk = select(EC2Instance).where(EC2Instance.id == int(identifier))
        result_pk = await db.execute(stmt_pk)
        inst_pk = result_pk.scalar_one_or_none()
        if inst_pk:
            return inst_pk

    return None


# ==============================================================================
# Router Endpoints
# ==============================================================================


@router.get(
    "/stats",
    response_model=InstanceStatsResponse,
    summary="Get EC2 fleet summary statistics",
)
async def get_instance_stats(
    db: AsyncSession = Depends(get_db),
) -> InstanceStatsResponse:
    """Return aggregated fleet metrics for dashboard cards and instances header."""
    stmt = select(EC2Instance)
    result = await db.execute(stmt)
    instances = list(result.scalars().all())

    total = len(instances)
    online_ssm = sum(1 for i in instances if (i.ssm_status or "").lower() == "online")
    offline_ssm = sum(1 for i in instances if (i.ssm_status or "").lower() == "offline")
    unknown_ssm = total - (online_ssm + offline_ssm)
    confirmed = sum(1 for i in instances if i.operator_confirmed)
    unconfirmed = total - confirmed
    prod = sum(1 for i in instances if (i.intended_role or "").lower() == "prod")
    dev = sum(1 for i in instances if (i.intended_role or "").lower() == "dev")
    unknown_role = total - (prod + dev)
    shared = sum(1 for i in instances if (i.placement_type or "").lower() == "shared")
    dedicated = sum(1 for i in instances if (i.placement_type or "").lower() == "dedicated")

    return InstanceStatsResponse(
        total_instances=total,
        online_ssm_count=online_ssm,
        offline_ssm_count=offline_ssm,
        unknown_ssm_count=unknown_ssm,
        confirmed_count=confirmed,
        unconfirmed_count=unconfirmed,
        prod_count=prod,
        dev_count=dev,
        unknown_role_count=unknown_role,
        shared_count=shared,
        dedicated_count=dedicated,
    )


@router.get(
    "",
    response_model=List[EC2InstanceResponse],
    summary="List EC2 instances with optional filters",
)
@router.get(
    "/",
    response_model=List[EC2InstanceResponse],
    include_in_schema=False,
)
async def list_instances(
    intended_role: Optional[str] = Query(
        default=None,
        description="Filter by intended role ('prod', 'dev', 'unknown')",
    ),
    state: Optional[str] = Query(
        default=None,
        description="Filter by EC2 state ('running', 'stopped', 'terminated', 'pending')",
    ),
    ssm_status: Optional[str] = Query(
        default=None,
        description="Filter by SSM connectivity status ('Online', 'Offline', 'unknown')",
    ),
    operator_confirmed: Optional[bool] = Query(
        default=None,
        description="Filter by operator confirmation status",
    ),
    placement_type: Optional[str] = Query(
        default=None,
        description="Filter by placement type ('shared', 'dedicated')",
    ),
    search: Optional[str] = Query(
        default=None,
        description="Search substring in instance_id, hostname, or private_ip",
    ),
    limit: int = Query(default=100, ge=1, le=1000, description="Max records to return"),
    offset: int = Query(default=0, ge=0, description="Number of records to skip"),
    db: AsyncSession = Depends(get_db),
) -> List[EC2InstanceResponse]:
    """Retrieve list of discovered EC2 host instances with flexible filtering and pagination."""
    stmt = select(EC2Instance)

    if intended_role is not None and intended_role.strip():
        stmt = stmt.where(func.lower(EC2Instance.intended_role) == intended_role.strip().lower())

    if state is not None and state.strip():
        stmt = stmt.where(func.lower(EC2Instance.state) == state.strip().lower())

    if ssm_status is not None and ssm_status.strip():
        stmt = stmt.where(func.lower(EC2Instance.ssm_status) == ssm_status.strip().lower())

    if operator_confirmed is not None:
        stmt = stmt.where(EC2Instance.operator_confirmed == operator_confirmed)

    if placement_type is not None and placement_type.strip():
        stmt = stmt.where(func.lower(EC2Instance.placement_type) == placement_type.strip().lower())

    if search is not None and search.strip():
        term = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(EC2Instance.instance_id).like(term)
            | func.lower(EC2Instance.hostname).like(term)
            | func.lower(EC2Instance.private_ip).like(term)
            | func.lower(EC2Instance.public_ip).like(term)
        )

    stmt = stmt.order_by(EC2Instance.id.asc()).offset(offset).limit(limit)

    result = await db.execute(stmt)
    instances = list(result.scalars().all())

    return [EC2InstanceResponse.from_orm_instance(i) for i in instances]


@router.get(
    "/{instance_id}",
    response_model=EC2InstanceResponse,
    summary="Get single EC2 instance details",
)
async def get_instance(
    instance_id: str,
    db: AsyncSession = Depends(get_db),
) -> EC2InstanceResponse:
    """Retrieve details of a specific EC2 instance by AWS instance_id or DB id."""
    inst = await _find_instance_by_id_or_instance_id(db, instance_id)
    if not inst:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"EC2 Instance '{instance_id}' not found",
        )
    return EC2InstanceResponse.from_orm_instance(inst)


@router.put(
    "/{instance_id}/confirm",
    response_model=EC2InstanceResponse,
    summary="Confirm or update instance classification",
)
async def confirm_instance_classification(
    instance_id: str,
    payload: ConfirmClassificationRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EC2InstanceResponse:
    """Update operator confirmation status, intended role, and placement type for an EC2 instance.

    Writes an immutable AuditEntry recording the operator change and previous values.
    """
    inst = await _find_instance_by_id_or_instance_id(db, instance_id)
    if not inst:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"EC2 Instance '{instance_id}' not found",
        )

    old_role = inst.intended_role
    old_placement = inst.placement_type
    old_confirmed = inst.operator_confirmed

    # Normalize role and placement values
    new_role = payload.intended_role.strip().lower()
    new_placement = payload.placement_type.strip().lower()
    new_confirmed = payload.operator_confirmed

    inst.intended_role = new_role
    inst.placement_type = new_placement
    inst.operator_confirmed = new_confirmed
    inst.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(inst)

    # Determine actor and client IP
    client_ip = request.client.host if request.client else None
    actor = current_user.username

    # Write immutable audit entry
    await log_audit(
        db=db,
        actor=actor,
        action="instance.confirm",
        resource_type="instance",
        resource_id=inst.instance_id,
        details={
            "instance_id": inst.instance_id,
            "database_id": inst.id,
            "intended_role": inst.intended_role,
            "placement_type": inst.placement_type,
            "operator_confirmed": inst.operator_confirmed,
            "previous": {
                "intended_role": old_role,
                "placement_type": old_placement,
                "operator_confirmed": old_confirmed,
            },
        },
        ip_address=client_ip,
    )

    return EC2InstanceResponse.from_orm_instance(inst)
