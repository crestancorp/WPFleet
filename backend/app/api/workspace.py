"""Workspace configuration and AWS connectivity API endpoints for WPFleet.

Provides endpoints to read and update workspace settings (AWS account ID, region,
ALB ARNs, and backup S3 bucket) and to check connectivity against AWS APIs.
"""

from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from app.config import get_settings
    from app.database import get_db
    from app.models.workspace import WorkspaceConfig
except ImportError:
    from backend.app.config import get_settings
    from backend.app.database import get_db
    from backend.app.models.workspace import WorkspaceConfig


# Standard AWS region format regex pattern (e.g. us-west-2, us-east-1, eu-central-1, ap-southeast-1)
AWS_REGION_REGEX = r"^[a-z]{2,4}(?:-[a-z0-9]+)+-\d+$"
_REGION_COMPILED = re.compile(AWS_REGION_REGEX)


# ==============================================================================
# Pydantic Schemas
# ==============================================================================


class WorkspaceConfigRead(BaseModel):
    """Workspace configuration read schema."""

    id: int
    aws_account_id: Optional[str] = None
    aws_region: str = "us-west-2"
    dev_alb_arn: Optional[str] = None
    prod_alb_arn: Optional[str] = None
    backup_s3_bucket: Optional[str] = None
    is_configured: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class WorkspaceConfigUpdate(BaseModel):
    """Workspace configuration update schema."""

    aws_account_id: Optional[str] = None
    aws_region: Optional[str] = None
    dev_alb_arn: Optional[str] = None
    prod_alb_arn: Optional[str] = None
    backup_s3_bucket: Optional[str] = None

    @field_validator("aws_region")
    @classmethod
    def validate_aws_region(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            v_clean = v.strip()
            if not v_clean or not _REGION_COMPILED.match(v_clean):
                raise ValueError(
                    f"Invalid AWS region format: '{v}'. Expected format like 'us-west-2', 'us-east-1', etc."
                )
            return v_clean
        return v


class ConnectivityStatusResponse(BaseModel):
    """AWS connectivity status response schema."""

    aws_credentials_valid: bool
    region: str
    ec2_access: bool
    ssm_access: bool
    elb_access: bool
    rds_access: bool
    s3_access: bool
    errors: List[str] = Field(default_factory=list)
    connected: Optional[bool] = None
    account_id: Optional[str] = None
    message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# Connectivity Check Helper
# ==============================================================================


def check_aws_connectivity(region: str) -> ConnectivityStatusResponse:
    """Perform real or stubbed AWS connectivity checks across STS, EC2, SSM, ELBv2, RDS, and S3."""
    errors: List[str] = []
    aws_credentials_valid = False
    ec2_access = False
    ssm_access = False
    elb_access = False
    rds_access = False
    s3_access = False
    account_id: Optional[str] = None

    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
    except ImportError:
        return ConnectivityStatusResponse(
            aws_credentials_valid=False,
            region=region,
            ec2_access=False,
            ssm_access=False,
            elb_access=False,
            rds_access=False,
            s3_access=False,
            errors=["boto3 library is not installed"],
            connected=False,
            message="boto3 library is not installed",
        )

    try:
        session = boto3.Session(region_name=region)

        # Check STS / credentials validity
        try:
            sts = session.client("sts", region_name=region)
            caller_identity = sts.get_caller_identity()
            aws_credentials_valid = True
            account_id = caller_identity.get("Account")
        except (NoCredentialsError, ClientError, BotoCoreError, Exception) as e:
            aws_credentials_valid = False
            errors.append(f"STS: {e}")

        # Check EC2
        try:
            ec2 = session.client("ec2", region_name=region)
            ec2.describe_instances(MaxResults=5)
            ec2_access = True
        except (ClientError, BotoCoreError, Exception) as e:
            ec2_access = False
            errors.append(f"EC2: {e}")

        # Check SSM
        try:
            ssm = session.client("ssm", region_name=region)
            ssm.describe_instance_information(MaxResults=5)
            ssm_access = True
        except (ClientError, BotoCoreError, Exception) as e:
            ssm_access = False
            errors.append(f"SSM: {e}")

        # Check ELBv2
        try:
            elbv2 = session.client("elbv2", region_name=region)
            elbv2.describe_load_balancers(PageSize=5)
            elb_access = True
        except (ClientError, BotoCoreError, Exception) as e:
            elb_access = False
            errors.append(f"ELB: {e}")

        # Check RDS
        try:
            rds = session.client("rds", region_name=region)
            rds.describe_db_instances(MaxRecords=20)
            rds_access = True
        except (ClientError, BotoCoreError, Exception) as e:
            rds_access = False
            errors.append(f"RDS: {e}")

        # Check S3
        try:
            s3 = session.client("s3", region_name=region)
            s3.list_buckets()
            s3_access = True
        except (ClientError, BotoCoreError, Exception) as e:
            s3_access = False
            errors.append(f"S3: {e}")

    except Exception as e:
        errors.append(f"Session initialization error: {e}")

    connected = aws_credentials_valid and (
        ec2_access or ssm_access or elb_access or rds_access or s3_access
    )

    return ConnectivityStatusResponse(
        aws_credentials_valid=aws_credentials_valid,
        region=region,
        ec2_access=ec2_access,
        ssm_access=ssm_access,
        elb_access=elb_access,
        rds_access=rds_access,
        s3_access=s3_access,
        errors=errors,
        connected=connected,
        account_id=account_id,
        message="AWS connectivity check complete" if connected else "AWS connectivity check failed or incomplete",
    )


# ==============================================================================
# Router & Endpoints
# ==============================================================================

router = APIRouter()


@router.get("/config", response_model=WorkspaceConfigRead)
@router.get("", response_model=WorkspaceConfigRead)
async def get_workspace_config(
    db: AsyncSession = Depends(get_db),
) -> WorkspaceConfigRead:
    """Retrieve current workspace configuration, creating a default record if none exists."""
    stmt = select(WorkspaceConfig).limit(1)
    result = await db.execute(stmt)
    config = result.scalar_one_or_none()

    if not config:
        settings = get_settings()
        config = WorkspaceConfig(
            aws_region=settings.AWS_REGION or "us-west-2",
            backup_s3_bucket=settings.BACKUP_S3_BUCKET,
            is_configured=False,
        )
        db.add(config)
        await db.commit()
        await db.refresh(config)

    return WorkspaceConfigRead.model_validate(config)


@router.put("/config", response_model=WorkspaceConfigRead)
@router.put("", response_model=WorkspaceConfigRead)
async def update_workspace_config(
    update_data: WorkspaceConfigUpdate,
    db: AsyncSession = Depends(get_db),
) -> WorkspaceConfigRead:
    """Update workspace configuration settings, validating region and marking is_configured=True."""
    stmt = select(WorkspaceConfig).limit(1)
    result = await db.execute(stmt)
    config = result.scalar_one_or_none()

    if not config:
        settings = get_settings()
        config = WorkspaceConfig(
            aws_region=settings.AWS_REGION or "us-west-2",
            backup_s3_bucket=settings.BACKUP_S3_BUCKET,
            is_configured=False,
        )
        db.add(config)

    if update_data.aws_account_id is not None:
        config.aws_account_id = update_data.aws_account_id
    if update_data.aws_region is not None:
        config.aws_region = update_data.aws_region
    if update_data.dev_alb_arn is not None:
        config.dev_alb_arn = update_data.dev_alb_arn
    if update_data.prod_alb_arn is not None:
        config.prod_alb_arn = update_data.prod_alb_arn
    if update_data.backup_s3_bucket is not None:
        config.backup_s3_bucket = update_data.backup_s3_bucket

    config.is_configured = True
    config.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(config)

    return WorkspaceConfigRead.model_validate(config)


@router.get("/connectivity", response_model=ConnectivityStatusResponse)
async def get_workspace_connectivity(
    db: AsyncSession = Depends(get_db),
) -> ConnectivityStatusResponse:
    """Test AWS credentials and service reachability for the workspace region."""
    stmt = select(WorkspaceConfig).limit(1)
    result = await db.execute(stmt)
    config = result.scalar_one_or_none()

    settings = get_settings()
    region = (
        (config.aws_region if config and config.aws_region else None)
        or settings.AWS_REGION
        or "us-west-2"
    )

    return check_aws_connectivity(region=region)
