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
from typing import Any, Dict, List, Optional, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rds import RDSInstance
from app.services.aws_client import is_permission_gap, safe_aws_call

logger = logging.getLogger(__name__)

# Heuristic keywords for intended role classification
PROD_KEYWORDS = {"prod", "production", "live", "prd", "primary", "master"}
DEV_KEYWORDS = {
    "dev",
    "development",
    "stage",
    "staging",
    "stg",
    "test",
    "testing",
    "uat",
    "sandbox",
    "qa",
    "demo",
    "nonprod",
    "non-prod",
}
TAG_ENVIRONMENT_KEYS = {
    "environment",
    "env",
    "role",
    "stage",
    "tier",
    "target",
    "app-env",
    "app_env",
}


def _normalize_tags(tags: Union[Dict[str, str], List[Dict[str, str]], None]) -> Dict[str, str]:
    """Convert AWS TagList format or dictionary into a normalized lowercase-key dict."""
    if not tags:
        return {}
    if isinstance(tags, dict):
        return {str(k).lower().strip(): str(v).strip() for k, v in tags.items()}
    if isinstance(tags, list):
        result: Dict[str, str] = {}
        for item in tags:
            if isinstance(item, dict):
                k = item.get("Key") or item.get("key")
                v = item.get("Value") or item.get("value")
                if k is not None and v is not None:
                    result[str(k).lower().strip()] = str(v).strip()
        return result
    return {}


def classify_rds_intended_role(
    identifier: str = "",
    endpoint: Optional[str] = None,
    tags: Union[Dict[str, str], List[Dict[str, str]], None] = None,
) -> str:
    """Classify intended role ('prod', 'dev', 'unknown') based on tags, identifier, and endpoint.

    Evaluation hierarchy:
    1. Resource Tags (highest confidence):
       Looks for environment/stage/role/env tags matching known prod/dev keywords.
    2. Identifier & Endpoint naming heuristic:
       Tokenizes and searches the instance identifier and hostname for environment markers.
    3. Fallback:
       Returns 'unknown' if indicators are missing or conflicting.
    """
    normalized_tags = _normalize_tags(tags)

    # 1. Check tag-based clues
    for tag_key, tag_val in normalized_tags.items():
        val_lower = tag_val.lower().strip()
        if (
            tag_key in TAG_ENVIRONMENT_KEYS
            or "env" in tag_key
            or "stage" in tag_key
            or "role" in tag_key
            or "tier" in tag_key
        ):
            # Check dev indicators in value
            val_tokens = set(re.split(r"[-_.\s/]+", val_lower))
            if val_lower in DEV_KEYWORDS or any(k in val_tokens for k in DEV_KEYWORDS):
                return "dev"
            # Check prod indicators in value
            if val_lower in PROD_KEYWORDS or any(k in val_tokens for k in PROD_KEYWORDS):
                return "prod"

    # Also check generic tag values if explicit env key was not present
    for val in normalized_tags.values():
        val_lower = val.lower().strip()
        val_tokens = set(re.split(r"[-_.\s/]+", val_lower))
        if val_lower in DEV_KEYWORDS or any(k in val_tokens for k in DEV_KEYWORDS):
            return "dev"
        if val_lower in PROD_KEYWORDS or any(k in val_tokens for k in PROD_KEYWORDS):
            return "prod"

    # 2. Check identifier and endpoint name heuristics
    endpoint_prefix = ""
    if endpoint:
        endpoint_prefix = endpoint.split(".")[0]

    name_tokens = set(re.split(r"[-_.\s]+", f"{identifier} {endpoint_prefix}".lower()))

    has_dev = any(k in name_tokens for k in DEV_KEYWORDS)
    has_prod = any(k in name_tokens for k in PROD_KEYWORDS)

    # Substring check if exact token match was not found
    combined_name = f"{identifier}-{endpoint_prefix}".lower()
    if not has_dev and not has_prod:
        has_dev = any(
            k in combined_name
            for k in ("development", "staging", "sandbox", "testing", "-dev", "_dev", "dev-", "dev_")
        )
        has_prod = any(
            k in combined_name
            for k in ("production", "-prod", "_prod", "prod-", "prod_")
        )

    if has_dev and not has_prod:
        return "dev"
    if has_prod and not has_dev:
        return "prod"

    return "unknown"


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


def fetch_rds_instances(rds_client: Any) -> List[Dict[str, Any]]:
    """Fetch raw RDS DB instances list from AWS RDS describe_db_instances API.

    Handles pagination and handles permission gaps via safe_aws_call.
    """
    instances: List[Dict[str, Any]] = []

    # Check if paginator is available
    if hasattr(rds_client, "get_paginator") and hasattr(rds_client, "can_paginate"):
        try:
            if rds_client.can_paginate("describe_db_instances"):
                paginator = rds_client.get_paginator("describe_db_instances")
                for page in paginator.paginate():
                    instances.extend(page.get("DBInstances", []))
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
            break
        if not isinstance(resp, dict):
            break

        db_instances = resp.get("DBInstances", [])
        instances.extend(db_instances)

        marker = resp.get("Marker")
        if not marker:
            break

    return instances


async def discover_rds_instances(
    rds_client: Any,
    db_session: AsyncSession,
) -> List[RDSInstance]:
    """Discover Amazon RDS DB instances, parse metadata, and persist/update in the database.

    CRITICAL GUARD (PRD §9.3):
    No database/network/socket connection is ever initiated to the discovered RDS endpoints.

    Args:
        rds_client: Boto3 RDS client.
        db_session: AsyncSession database session.

    Returns:
        List of created or updated RDSInstance ORM model records.
    """
    raw_instances = fetch_rds_instances(rds_client)
    if not raw_instances:
        logger.info("No RDS instances discovered or permission gap encountered.")
        return []

    persisted: List[RDSInstance] = []
    now = datetime.now(timezone.utc)

    for raw in raw_instances:
        parsed = parse_rds_instance(raw)
        identifier = parsed["db_instance_identifier"]
        if not identifier:
            continue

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
                discovered_at=now,
                updated_at=now,
            )
            db_session.add(new_instance)
            persisted.append(new_instance)

    await db_session.commit()
    for inst in persisted:
        await db_session.refresh(inst)

    logger.info("Successfully discovered and persisted %d RDS instance(s)", len(persisted))
    return persisted
