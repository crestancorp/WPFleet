"""Amazon RDS discovery service for WPFleet.

Discovers Amazon RDS database instances across the configured workspace region,
classifies their intended role (dev vs prod vs unknown) via tags and naming heuristics,
and persists/updates RDSInstance records in the local SQLite database.

CRITICAL GUARD (PRD §9.3):
This module explicitly does NOT attempt any database connection, socket connection,
or credential retrieval against discovered RDS endpoints.
"""

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rds import RDSInstance
from app.services.aws_client import is_permission_gap, safe_aws_call
from app.services.role_heuristic import classify_intended_role, classify_rds_intended_role

logger = logging.getLogger(__name__)


def parse_rds_instance(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Parse raw boto3 describe_db_instances item into structured dictionary."""
    identifier = raw.get("DBInstanceIdentifier", "")
    endpoint_data = raw.get("Endpoint") or {}
    endpoint_address = endpoint_data.get("Address")
    port = endpoint_data.get("Port", 3306)
    if port is None:
        port = 3306

    engine = raw.get("Engine", "unknown")
    engine_version = raw.get("EngineVersion")
    db_instance_class = raw.get("DBInstanceClass")
    db_name = raw.get("DBName")
    master_username = raw.get("MasterUsername")
    status = raw.get("DBInstanceStatus", "unknown")

    subnet_group = raw.get("DBSubnetGroup") or {}
    vpc_id = subnet_group.get("VpcId")

    tag_list = raw.get("TagList", [])
    intended_role = classify_rds_intended_role(
        identifier=identifier,
        endpoint=endpoint_address,
        tags=tag_list,
    )

    return {
        "db_instance_identifier": identifier,
        "endpoint_address": endpoint_address,
        "port": port,
        "engine": engine,
        "engine_version": engine_version,
        "db_instance_class": db_instance_class,
        "db_name": db_name,
        "master_username": master_username,
        "status": status,
        "vpc_id": vpc_id,
        "intended_role": intended_role,
    }


ACRONYMS = {
    "db": "DB",
    "ec2": "EC2",
    "alb": "ALB",
    "ssm": "SSM",
    "iam": "IAM",
    "acm": "ACM",
    "ip": "IP",
    "dns": "DNS",
    "arn": "ARN",
    "vpc": "VPC",
}


def _format_rds_gap(
    method_name: str,
    raw_gap: Dict[str, Any],
    kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    """Format structured permission gap for an RDS API call."""
    parts = method_name.split("_")
    action_name = "".join(ACRONYMS.get(p.lower(), p.capitalize()) for p in parts)
    service = "rds"
    iam_action = f"{service}:{action_name}"
    resource_arn = kwargs.get("DBInstanceIdentifier") or raw_gap.get("resource_arn")
    error_code = raw_gap.get("error_code") or "AccessDenied"
    message = raw_gap.get("message") or ""
    required_iam_policy = (
        f'{{"Effect": "Allow", "Action": "{iam_action}", "Resource": "{resource_arn or "*"}"}}'
    )
    return {
        "permission_gap": True,
        "service": service,
        "action": action_name,
        "error_code": error_code,
        "resource_arn": resource_arn,
        "message": message,
        "required_iam_action": iam_action,
        "required_iam_policy": required_iam_policy,
    }


def fetch_rds_instances(
    rds_client: Any,
    return_gaps: bool = False,
) -> Union[List[Dict[str, Any]], Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
    """Fetch raw RDS DB instances list from AWS RDS describe_db_instances API.

    Handles pagination and handles permission gaps via safe_aws_call.
    """
    instances: List[Dict[str, Any]] = []
    permission_gaps: List[Dict[str, Any]] = []

    # Check if paginator is available
    if hasattr(rds_client, "get_paginator") and hasattr(rds_client, "can_paginate"):
        try:
            if rds_client.can_paginate("describe_db_instances"):
                paginator = rds_client.get_paginator("describe_db_instances")
                for page in paginator.paginate():
                    if is_permission_gap(page):
                        permission_gaps.append(_format_rds_gap("describe_db_instances", page, {}))
                        break
                    instances.extend(page.get("DBInstances", []))
                if return_gaps:
                    return instances, permission_gaps
                return instances
        except Exception as e:
            logger.debug("Paginator call failed or not supported by client/mock: %s", e)

    # Fallback to direct describe_db_instances call / marker pagination
    marker: Optional[str] = None
    while True:
        kwargs: Dict[str, Any] = {}
        if marker:
            kwargs["Marker"] = marker

        resp = safe_aws_call(rds_client.describe_db_instances, **kwargs)
        if is_permission_gap(resp):
            logger.warning("Permission gap while calling describe_db_instances: %s", resp)
            permission_gaps.append(_format_rds_gap("describe_db_instances", resp, kwargs))
            break
        if not isinstance(resp, dict):
            break

        db_instances = resp.get("DBInstances", [])
        instances.extend(db_instances)

        marker = resp.get("Marker")
        if not marker:
            break

    if return_gaps:
        return instances, permission_gaps
    return instances


async def discover_rds_instances(
    rds_client: Any,
    db_session: AsyncSession,
    return_gaps: bool = False,
) -> Union[List[RDSInstance], Tuple[List[RDSInstance], List[Dict[str, Any]]]]:
    """Discover Amazon RDS DB instances, parse metadata, and persist/update in the database.

    CRITICAL GUARD (PRD §9.3):
    No database/network/socket connection is ever initiated to the discovered RDS endpoints.

    Args:
        rds_client: Boto3 RDS client.
        db_session: AsyncSession database session.
        return_gaps: When True, returns (persisted_instances, permission_gaps).

    Returns:
        List of created or updated RDSInstance ORM model records, or tuple with gaps.
    """
    raw_instances, gaps = fetch_rds_instances(rds_client, return_gaps=True)
    if gaps:
        logger.warning(
            "Permission gap encountered while discovering RDS instances; leaving inventory untouched."
        )
        stmt = select(RDSInstance)
        res = await db_session.execute(stmt)
        if return_gaps:
            return list(res.scalars().all()), gaps
        return list(res.scalars().all())

    persisted: List[RDSInstance] = []
    now = datetime.now(timezone.utc)
    discovered_identifiers = set()

    for raw in raw_instances:
        parsed = parse_rds_instance(raw)
        identifier = parsed["db_instance_identifier"]
        if not identifier:
            continue

        discovered_identifiers.add(identifier)

        stmt = select(RDSInstance).where(RDSInstance.db_instance_identifier == identifier)
        result = await db_session.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            existing.endpoint_address = parsed["endpoint_address"]
            existing.port = parsed["port"]
            existing.engine = parsed["engine"]
            existing.engine_version = parsed["engine_version"]
            existing.db_instance_class = parsed["db_instance_class"]
            existing.db_name = parsed["db_name"]
            existing.master_username = parsed["master_username"]
            existing.status = parsed["status"]
            existing.vpc_id = parsed["vpc_id"]
            existing.inventory_state = "present"
            existing.last_seen_at = now
            existing.updated_at = now

            # If operator has not manually confirmed the role, update with fresh heuristic
            if not existing.operator_confirmed:
                existing.intended_role = parsed["intended_role"]

            persisted.append(existing)
        else:
            new_instance = RDSInstance(
                db_instance_identifier=identifier,
                endpoint_address=parsed["endpoint_address"],
                port=parsed["port"],
                engine=parsed["engine"],
                engine_version=parsed["engine_version"],
                db_instance_class=parsed["db_instance_class"],
                db_name=parsed["db_name"],
                master_username=parsed["master_username"],
                status=parsed["status"],
                vpc_id=parsed["vpc_id"],
                intended_role=parsed["intended_role"],
                operator_confirmed=False,
                inventory_state="present",
                last_seen_at=now,
                discovered_at=now,
                updated_at=now,
            )
            db_session.add(new_instance)
            persisted.append(new_instance)

    # Compute existing_keys - discovered_keys and mark records absent (never delete)
    stmt_all = select(RDSInstance)
    res_all = await db_session.execute(stmt_all)
    for existing_db in res_all.scalars().all():
        if existing_db.db_instance_identifier not in discovered_identifiers:
            existing_db.inventory_state = "absent"
            existing_db.updated_at = now

    await db_session.commit()
    for inst in persisted:
        await db_session.refresh(inst)

    logger.info("Successfully discovered and persisted %d RDS instance(s)", len(persisted))
    if return_gaps:
        return persisted, []
    return persisted
