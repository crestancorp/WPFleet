"""EC2 and SSM discovery service for WPFleet."""
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.exceptions import AWSClientError, AWSPermissionError
from app.models.instance import EC2Instance
from app.services.aws_client import get_client, is_permission_gap, safe_aws_call

logger = logging.getLogger(__name__)

# Keywords for role heuristics
PROD_KEYWORDS: set[str] = {"prod", "production", "prd", "live", "master"}
DEV_KEYWORDS: set[str] = {
    "dev",
    "development",
    "developer",
    "staging",
    "stg",
    "stage",
    "test",
    "testing",
    "uat",
    "qa",
    "sandbox",
    "demo",
}
NON_PROD_COMPOUNDS: set[str] = {"non-prod", "nonprod", "not-prod", "pre-prod", "preprod"}


STANDARD_TAG_KEYS: set[str] = {
    "environment",
    "env",
    "stage",
    "role",
    "tier",
    "type",
    "name",
    "app",
    "application",
    "service",
    "stack",
    "cluster",
}


def parse_tags_dict(tags: Any) -> dict[str, str]:
    """Convert AWS tag list or existing dictionary to a standard string dictionary."""
    if not tags:
        return {}
    if isinstance(tags, dict):
        return {str(k): str(v) for k, v in tags.items() if v is not None}
    if isinstance(tags, (list, tuple, set)):
        result = {}
        for item in tags:
            if isinstance(item, dict) and "Key" in item and "Value" in item:
                result[str(item["Key"])] = str(item["Value"])
        return result
    return {}


def classify_intended_role(tags: Any) -> str:
    """Heuristic to detect intended role ('prod', 'dev', or 'unknown') from tags.

    Parses tag keys and values (e.g. Environment, Role, Name, Stage, Tier, etc.).
    Returns 'prod' if production signals are exclusively detected,
    'dev' if development signals are exclusively detected,
    or 'unknown' if tags are ambiguous, missing, or contradictory.
    """
    tag_dict = parse_tags_dict(tags)
    if not tag_dict:
        return "unknown"

    has_prod = False
    has_dev = False

    for k, v in tag_dict.items():
        k_lower = k.lower().strip()
        v_lower = v.lower().strip()

        # Check for explicit compound non-prod indicators in value or key
        if any(non_prod in v_lower or non_prod in k_lower for non_prod in NON_PROD_COMPOUNDS):
            has_dev = True
            continue

        # Extract tokens from value and key
        v_tokens = set(re.findall(r"[a-z0-9]+", v_lower))
        k_tokens = set(re.findall(r"[a-z0-9]+", k_lower)) - STANDARD_TAG_KEYS

        # Check for prod keywords in value or non-standard key
        if (v_tokens & PROD_KEYWORDS) or (k_tokens & PROD_KEYWORDS):
            has_prod = True

        # Check for dev keywords in value or non-standard key
        if (v_tokens & DEV_KEYWORDS) or (k_tokens & DEV_KEYWORDS):
            has_dev = True

    if has_prod and not has_dev:
        return "prod"
    if has_dev and not has_prod:
        return "dev"
    return "unknown"


def _parse_datetime(dt_val: Any) -> Optional[datetime]:
    """Parse string or datetime to timezone-aware UTC datetime."""
    if dt_val is None:
        return None
    if isinstance(dt_val, datetime):
        if dt_val.tzinfo is None:
            return dt_val.replace(tzinfo=timezone.utc)
        return dt_val.astimezone(timezone.utc)
    if isinstance(dt_val, str):
        try:
            cleaned = dt_val.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(cleaned)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (ValueError, TypeError):
            return None
    return None


def _fetch_raw_ssm_information(ssm_client: Any) -> dict[str, dict[str, Any]]:
    """Fetch SSM instance information with pagination and safe error handling."""
    if ssm_client is None:
        return {}

    ssm_map: dict[str, dict[str, Any]] = {}

    try:
        # Try paginator first if available
        can_paginate = hasattr(ssm_client, "can_paginate") and ssm_client.can_paginate("describe_instance_information")
        if can_paginate and hasattr(ssm_client, "get_paginator"):
            try:
                paginator = ssm_client.get_paginator("describe_instance_information")
                for page in paginator.paginate():
                    if is_permission_gap(page):
                        logger.warning("SSM describe_instance_information permission gap encountered.")
                        return {}
                    for item in page.get("InstanceInformationList", []):
                        inst_id = item.get("InstanceId")
                        if inst_id:
                            ssm_map[inst_id] = item
                return ssm_map
            except Exception as e:
                logger.debug("SSM get_paginator fallback due to: %s", e)

        # Fallback to direct describe_instance_information loop
        next_token = None
        while True:
            kwargs: dict[str, Any] = {}
            if next_token:
                kwargs["NextToken"] = next_token

            resp = safe_aws_call(ssm_client.describe_instance_information, **kwargs)
            if is_permission_gap(resp):
                logger.warning("SSM describe_instance_information permission gap encountered.")
                break
            if not isinstance(resp, dict):
                break

            for item in resp.get("InstanceInformationList", []):
                inst_id = item.get("InstanceId")
                if inst_id:
                    ssm_map[inst_id] = item

            next_token = resp.get("NextToken")
            if not next_token:
                break

    except Exception as e:
        logger.warning("Error fetching SSM instance information: %s", e)
        raise

    return ssm_map


def _fetch_raw_ec2_instances(ec2_client: Any) -> list[dict[str, Any]]:
    """Fetch non-terminated EC2 instances with pagination and safe error handling."""
    if ec2_client is None:
        return []

    instances: list[dict[str, Any]] = []
    filters = [
        {
            "Name": "instance-state-name",
            "Values": ["pending", "running", "shutting-down", "stopping", "stopped"],
        }
    ]

    try:
        can_paginate = hasattr(ec2_client, "can_paginate") and ec2_client.can_paginate("describe_instances")
        if can_paginate and hasattr(ec2_client, "get_paginator"):
            try:
                paginator = ec2_client.get_paginator("describe_instances")
                for page in paginator.paginate(Filters=filters):
                    if is_permission_gap(page):
                        logger.warning("EC2 describe_instances permission gap encountered.")
                        return []
                    for reservation in page.get("Reservations", []):
                        for inst in reservation.get("Instances", []):
                            state = inst.get("State", {})
                            state_name = state.get("Name") if isinstance(state, dict) else str(state)
                            if state_name != "terminated":
                                instances.append(inst)
                return instances
            except TypeError:
                try:
                    paginator = ec2_client.get_paginator("describe_instances")
                    for page in paginator.paginate():
                        if is_permission_gap(page):
                            return []
                        for reservation in page.get("Reservations", []):
                            for inst in reservation.get("Instances", []):
                                state = inst.get("State", {})
                                state_name = state.get("Name") if isinstance(state, dict) else str(state)
                                if state_name != "terminated":
                                    instances.append(inst)
                    return instances
                except Exception as e:
                    logger.debug("EC2 paginator fallback due to: %s", e)
            except Exception as e:
                logger.debug("EC2 paginator fallback due to: %s", e)

        # Fallback to direct describe_instances call
        next_token = None
        while True:
            kwargs: dict[str, Any] = {}
            if next_token:
                kwargs["NextToken"] = next_token

            try:
                resp = safe_aws_call(ec2_client.describe_instances, Filters=filters, **kwargs)
            except TypeError:
                resp = safe_aws_call(ec2_client.describe_instances, **kwargs)

            if is_permission_gap(resp):
                logger.warning("EC2 describe_instances permission gap encountered.")
                break
            if not isinstance(resp, dict):
                break

            for reservation in resp.get("Reservations", []):
                for inst in reservation.get("Instances", []):
                    state = inst.get("State", {})
                    state_name = state.get("Name") if isinstance(state, dict) else str(state)
                    if state_name != "terminated":
                        instances.append(inst)

            next_token = resp.get("NextToken")
            if not next_token:
                break

    except Exception as e:
        logger.error("Error describing EC2 instances: %s", e)
        raise

    return instances


def _parse_instance_record(
    raw_inst: dict[str, Any],
    ssm_info: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Parse raw EC2 instance and SSM info into structured attributes."""
    instance_id = raw_inst.get("InstanceId", "")

    # State handling
    state_obj = raw_inst.get("State")
    if isinstance(state_obj, dict):
        state_name = state_obj.get("Name", "unknown")
    elif isinstance(state_obj, str):
        state_name = state_obj
    else:
        state_name = "unknown"

    # Tags handling
    tags_raw = raw_inst.get("Tags", [])
    tags_dict = parse_tags_dict(tags_raw)
    tags_json = json.dumps(tags_dict, sort_keys=True) if tags_dict else None

    # Hostname resolution
    hostname = (
        raw_inst.get("PrivateDnsName")
        or raw_inst.get("PublicDnsName")
        or tags_dict.get("Name")
        or None
    )

    # Intended role heuristic
    intended_role = classify_intended_role(tags_dict)

    # SSM attributes
    ssm_status = "unknown"
    ssm_agent_version = None
    ssm_last_seen = None

    if ssm_info:
        ping_status = ssm_info.get("PingStatus")
        if ping_status == "Online":
            ssm_status = "online"
        elif ping_status in ("ConnectionLost", "Inactive"):
            ssm_status = "offline"
        elif isinstance(ping_status, str):
            ssm_status = ping_status.lower()
        else:
            ssm_status = "unknown"

        ssm_agent_version = ssm_info.get("AgentVersion")
        ssm_last_seen = _parse_datetime(ssm_info.get("LastPingDateTime"))

    return {
        "instance_id": instance_id,
        "hostname": hostname,
        "private_ip": raw_inst.get("PrivateIpAddress"),
        "public_ip": raw_inst.get("PublicIpAddress"),
        "vpc_id": raw_inst.get("VpcId"),
        "subnet_id": raw_inst.get("SubnetId"),
        "instance_type": raw_inst.get("InstanceType"),
        "state": state_name,
        "intended_role": intended_role,
        "placement_type": "shared",
        "ssm_status": ssm_status,
        "ssm_agent_version": ssm_agent_version,
        "ssm_last_seen": ssm_last_seen,
        "tags_json": tags_json,
    }


async def discover_ec2_instances(
    ec2_client: Any = None,
    ssm_client: Any = None,
    db_session: Optional[AsyncSession] = None,
    region_name: Optional[str] = None,
) -> list[EC2Instance]:
    """Perform EC2 and SSM discovery and merge results into the database.

    1. Paginated describe_instances (skip terminated instances, scoped to region).
    2. Tag heuristic classify_intended_role.
    3. describe_instance_information for SSM status.
    4. Proposed -> Confirmed merge logic:
       - Newly discovered instances get operator_confirmed = False.
       - Confirmed instances (operator_confirmed = True) keep their intended_role,
         while updating runtime attributes (SSM status, state, IPs, tags, etc.).
       - DB instances missing from discovery are marked state = 'terminated' (never deleted).
    """
    if ec2_client is None:
        ec2_client = get_client("ec2", region_name=region_name)
    if ssm_client is None:
        ssm_client = get_client("ssm", region_name=region_name)

    raw_instances = _fetch_raw_ec2_instances(ec2_client)
    ssm_map = _fetch_raw_ssm_information(ssm_client)

    parsed_instances: list[dict[str, Any]] = [
        _parse_instance_record(raw_inst, ssm_map.get(raw_inst.get("InstanceId", "")))
        for raw_inst in raw_instances
        if raw_inst.get("InstanceId")
    ]

    discovered_ids = {p["instance_id"] for p in parsed_instances}
    now_utc = datetime.now(timezone.utc)

    if db_session is None:
        transient_instances = []
        for p in parsed_instances:
            inst = EC2Instance(
                instance_id=p["instance_id"],
                hostname=p["hostname"],
                private_ip=p["private_ip"],
                public_ip=p["public_ip"],
                vpc_id=p["vpc_id"],
                subnet_id=p["subnet_id"],
                instance_type=p["instance_type"],
                state=p["state"],
                intended_role=p["intended_role"],
                placement_type=p["placement_type"],
                operator_confirmed=False,
                ssm_status=p["ssm_status"],
                ssm_agent_version=p["ssm_agent_version"],
                ssm_last_seen=p["ssm_last_seen"],
                tags_json=p["tags_json"],
                discovered_at=now_utc,
                updated_at=now_utc,
            )
            transient_instances.append(inst)
        return transient_instances

    # Fetch existing instances from database
    result = await db_session.execute(select(EC2Instance))
    existing_map: dict[str, EC2Instance] = {
        inst.instance_id: inst for inst in result.scalars().all()
    }

    # 1. Update existing or insert new discovered instances
    for p in parsed_instances:
        inst_id = p["instance_id"]
        if inst_id in existing_map:
            db_inst = existing_map[inst_id]
            db_inst.hostname = p["hostname"]
            db_inst.private_ip = p["private_ip"]
            db_inst.public_ip = p["public_ip"]
            db_inst.vpc_id = p["vpc_id"]
            db_inst.subnet_id = p["subnet_id"]
            db_inst.instance_type = p["instance_type"]
            db_inst.state = p["state"]
            db_inst.tags_json = p["tags_json"]
            db_inst.ssm_status = p["ssm_status"]
            db_inst.ssm_agent_version = p["ssm_agent_version"]
            db_inst.ssm_last_seen = p["ssm_last_seen"]
            db_inst.updated_at = now_utc

            # Proposed -> Confirmed rule:
            # If operator_confirmed is False, update intended_role from heuristic
            # If operator_confirmed is True, PRESERVE existing intended_role
            if not db_inst.operator_confirmed:
                db_inst.intended_role = p["intended_role"]
        else:
            new_inst = EC2Instance(
                instance_id=inst_id,
                hostname=p["hostname"],
                private_ip=p["private_ip"],
                public_ip=p["public_ip"],
                vpc_id=p["vpc_id"],
                subnet_id=p["subnet_id"],
                instance_type=p["instance_type"],
                state=p["state"],
                intended_role=p["intended_role"],
                placement_type=p["placement_type"],
                operator_confirmed=False,
                ssm_status=p["ssm_status"],
                ssm_agent_version=p["ssm_agent_version"],
                ssm_last_seen=p["ssm_last_seen"],
                tags_json=p["tags_json"],
                discovered_at=now_utc,
                updated_at=now_utc,
            )
            db_session.add(new_inst)
            existing_map[inst_id] = new_inst

    # 2. Mark instances in DB but missing from AWS results as state = 'terminated'
    missing_ids = set(existing_map.keys()) - discovered_ids
    for m_id in missing_ids:
        missing_inst = existing_map[m_id]
        missing_inst.state = "terminated"
        missing_inst.updated_at = now_utc

    await db_session.commit()

    # Re-query all instances to return latest state
    result = await db_session.execute(select(EC2Instance))
    return list(result.scalars().all())
