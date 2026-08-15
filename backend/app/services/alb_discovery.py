"""AWS Application Load Balancer (ALB) and routing discovery service."""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from botocore.exceptions import ClientError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
from app.models.instance import EC2Instance
from app.services.aws_client import (
    get_client,
    is_permission_gap,
    safe_aws_call,
)

logger = logging.getLogger(__name__)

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


def _format_elbv2_gap(
    method_name: str,
    raw_gap: Dict[str, Any],
    kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    """Format structured permission gap for an ELBv2 API call."""
    parts = method_name.split("_")
    action_name = "".join(ACRONYMS.get(p.lower(), p.capitalize()) for p in parts)
    service = "elasticloadbalancing"
    iam_action = f"{service}:{action_name}"
    resource_arn = (
        kwargs.get("ListenerArn")
        or kwargs.get("LoadBalancerArn")
        or kwargs.get("TargetGroupArn")
        or kwargs.get("ResourceArn")
        or raw_gap.get("resource_arn")
    )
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


def _call_elbv2_paginated(
    elbv2_client: Any,
    method_name: str,
    result_key: str,
    **kwargs: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Call an ELBv2 method with pagination support and safe AWS error wrapping.

    Returns:
        tuple: (list of result items, list of permission gap markers)
    """
    items: List[Dict[str, Any]] = []
    permission_gaps: List[Dict[str, Any]] = []

    # Check if client supports get_paginator and has a paginator for this method
    can_paginate = hasattr(elbv2_client, "can_paginate") and elbv2_client.can_paginate(method_name)
    if can_paginate and hasattr(elbv2_client, "get_paginator"):
        try:
            paginator = elbv2_client.get_paginator(method_name)
            page_iterator = paginator.paginate(**kwargs)
            for page in page_iterator:
                if is_permission_gap(page):
                    permission_gaps.append(_format_elbv2_gap(method_name, page, kwargs))
                    break
                items.extend(page.get(result_key, []))
            return items, permission_gaps
        except (ClientError, Exception) as exc:
            logger.debug("Paginator failed for %s, falling back to direct call: %s", method_name, exc)

    # Direct call with Marker loop fallback
    marker: Optional[str] = None
    while True:
        call_kwargs = dict(kwargs)
        if marker:
            call_kwargs["Marker"] = marker

        func = getattr(elbv2_client, method_name)
        response = safe_aws_call(func, **call_kwargs)

        if is_permission_gap(response):
            permission_gaps.append(_format_elbv2_gap(method_name, response, kwargs))
            break

        if not isinstance(response, dict):
            break

        items.extend(response.get(result_key, []))
        marker = response.get("NextMarker")
        if not marker:
            break

    return items, permission_gaps


def extract_certificate_arns(
    elbv2_client: Any,
    listener_arn: str,
    inline_certs: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Extract and deduplicate ACM / IAM certificate ARNs for an ALB listener.

    Merges inline certificates with those returned from describe_listener_certificates.
    """
    cert_arns: List[str] = []
    permission_gaps: List[Dict[str, Any]] = []

    if inline_certs:
        for cert in inline_certs:
            arn = cert.get("CertificateArn")
            if arn and arn not in cert_arns:
                cert_arns.append(arn)

    if hasattr(elbv2_client, "describe_listener_certificates"):
        certs, gaps = _call_elbv2_paginated(
            elbv2_client,
            "describe_listener_certificates",
            "Certificates",
            ListenerArn=listener_arn,
        )
        permission_gaps.extend(gaps)
        for cert in certs:
            arn = cert.get("CertificateArn")
            if arn and arn not in cert_arns:
                cert_arns.append(arn)

    return cert_arns, permission_gaps


def parse_default_action(
    default_actions: Optional[List[Dict[str, Any]]],
) -> Tuple[str, Optional[str]]:
    """Parse default action type and target group ARN from a listener's DefaultActions list."""
    if not default_actions:
        return "forward", None

    first_action = default_actions[0]
    action_type = first_action.get("Type", "forward")
    tg_arn = first_action.get("TargetGroupArn")

    if not tg_arn:
        forward_config = first_action.get("ForwardConfig", {})
        tgs = forward_config.get("TargetGroups", [])
        if tgs and isinstance(tgs, list):
            tg_arn = tgs[0].get("TargetGroupArn")

    return action_type, tg_arn


async def resolve_target_ec2_instance(
    target_id: Optional[str],
    db_session: AsyncSession,
) -> Optional[EC2Instance]:
    """Resolve a target identifier (instance ID or IP) to a registered EC2Instance row."""
    if not target_id:
        return None

    # First lookup by instance_id (e.g. 'i-0123456789abcdef0')
    stmt = select(EC2Instance).where(EC2Instance.instance_id == target_id)
    result = await db_session.execute(stmt)
    instance = result.scalar_one_or_none()
    if instance:
        return instance

    # Secondary lookup by private_ip or public_ip if target_id is an IP address
    stmt_ip = select(EC2Instance).where(
        (EC2Instance.private_ip == target_id) | (EC2Instance.public_ip == target_id)
    )
    result_ip = await db_session.execute(stmt_ip)
    return result_ip.scalar_one_or_none()


async def discover_albs(
    elbv2_client: Any = None,
    db_session: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    """Discover Application Load Balancers, listeners, rules, target groups, and target health.

    Workflow:
      1. Calls describe_load_balancers and persists ALB records.
      2. For each ALB, calls describe_listeners -> persists ALBListener records.
      3. For each listener, calls describe_rules and describe_listener_certificates
         -> persists ALBRule records with host/path conditions and forward actions.
      4. Calls describe_target_groups -> persists TargetGroup records.
      5. For each target group, calls describe_target_health -> records target health
         status and maps target instance IDs to EC2Instance records in DB.

    Args:
        elbv2_client: Boto3 ELBv2 client or mock. Defaults to get_client("elbv2").
        db_session: Active SQLAlchemy AsyncSession.

    Returns:
        dict: Discovered entities, stats, and any permission gaps encountered.
    """
    if db_session is None:
        raise ValueError("db_session is required for discover_albs")

    client = elbv2_client if elbv2_client is not None else get_client("elbv2")
    now = datetime.now(timezone.utc)
    all_permission_gaps: List[Dict[str, Any]] = []

    persisted_albs: List[ALB] = []
    persisted_listeners: List[ALBListener] = []
    persisted_rules: List[ALBRule] = []
    persisted_target_groups: List[TargetGroup] = []
    total_unhealthy_targets = 0

    # -------------------------------------------------------------------------
    # 1. Describe and persist ALBs
    # -------------------------------------------------------------------------
    raw_albs, gaps = _call_elbv2_paginated(client, "describe_load_balancers", "LoadBalancers")
    all_permission_gaps.extend(gaps)
    alb_had_permission_gap = len(gaps) > 0

    discovered_alb_arns = set()

    for lb_data in raw_albs:
        arn = lb_data.get("LoadBalancerArn")
        if not arn:
            continue

        discovered_alb_arns.add(arn)
        name = lb_data.get("LoadBalancerName", "")
        dns_name = lb_data.get("DNSName", "")
        scheme = lb_data.get("Scheme", "internet-facing")
        vpc_id = lb_data.get("VpcId")

        raw_state = lb_data.get("State", {})
        if isinstance(raw_state, dict):
            state = raw_state.get("Code", "active")
        else:
            state = str(raw_state)

        alb_type = lb_data.get("Type", "application")

        stmt = select(ALB).where(ALB.arn == arn)
        res = await db_session.execute(stmt)
        alb_row = res.scalar_one_or_none()

        if alb_row:
            alb_row.name = name
            alb_row.dns_name = dns_name
            alb_row.scheme = scheme
            alb_row.vpc_id = vpc_id
            alb_row.state = state
            alb_row.alb_type = alb_type
            alb_row.inventory_state = "present"
            alb_row.last_seen_at = now
            alb_row.updated_at = now
        else:
            alb_row = ALB(
                arn=arn,
                name=name,
                dns_name=dns_name,
                scheme=scheme,
                vpc_id=vpc_id,
                state=state,
                alb_type=alb_type,
                inventory_state="present",
                last_seen_at=now,
                discovered_at=now,
                updated_at=now,
            )
            db_session.add(alb_row)

        await db_session.flush()
        persisted_albs.append(alb_row)

        # ---------------------------------------------------------------------
        # 2. Describe and persist Listeners for this ALB
        # ---------------------------------------------------------------------
        raw_listeners, listener_gaps = _call_elbv2_paginated(
            client,
            "describe_listeners",
            "Listeners",
            LoadBalancerArn=arn,
        )
        all_permission_gaps.extend(listener_gaps)
        listener_had_permission_gap = len(listener_gaps) > 0

        discovered_listener_arns = set()

        for listener_data in raw_listeners:
            listener_arn = listener_data.get("ListenerArn")
            if not listener_arn:
                continue

            discovered_listener_arns.add(listener_arn)
            port = listener_data.get("Port", 80)
            protocol = listener_data.get("Protocol", "HTTP")
            ssl_policy = listener_data.get("SslPolicy")

            default_action_type, target_group_arn = parse_default_action(
                listener_data.get("DefaultActions")
            )

            # Certificates
            cert_arns, cert_gaps = extract_certificate_arns(
                client,
                listener_arn,
                listener_data.get("Certificates"),
            )
            all_permission_gaps.extend(cert_gaps)
            certs_json = json.dumps(cert_arns) if cert_arns else None

            stmt_l = select(ALBListener).where(ALBListener.arn == listener_arn)
            res_l = await db_session.execute(stmt_l)
            listener_row = res_l.scalar_one_or_none()

            if listener_row:
                listener_row.alb_id = alb_row.id
                listener_row.port = port
                listener_row.protocol = protocol
                listener_row.ssl_policy = ssl_policy
                listener_row.default_action_type = default_action_type
                listener_row.target_group_arn = target_group_arn
                listener_row.certificate_arns_json = certs_json
                listener_row.inventory_state = "present"
                listener_row.last_seen_at = now
                listener_row.updated_at = now
            else:
                listener_row = ALBListener(
                    alb_id=alb_row.id,
                    arn=listener_arn,
                    port=port,
                    protocol=protocol,
                    ssl_policy=ssl_policy,
                    default_action_type=default_action_type,
                    target_group_arn=target_group_arn,
                    certificate_arns_json=certs_json,
                    inventory_state="present",
                    last_seen_at=now,
                    discovered_at=now,
                    updated_at=now,
                )
                db_session.add(listener_row)

            await db_session.flush()
            persisted_listeners.append(listener_row)

            # -----------------------------------------------------------------
            # 3. Describe and persist Rules for this Listener
            # -----------------------------------------------------------------
            raw_rules, rule_gaps = _call_elbv2_paginated(
                client,
                "describe_rules",
                "Rules",
                ListenerArn=listener_arn,
            )
            all_permission_gaps.extend(rule_gaps)
            rule_had_permission_gap = len(rule_gaps) > 0

            discovered_rule_arns = set()

            for rule_data in raw_rules:
                rule_arn = rule_data.get("RuleArn")
                if not rule_arn:
                    continue

                discovered_rule_arns.add(rule_arn)
                priority = str(rule_data.get("Priority", "default"))
                conditions = rule_data.get("Conditions")
                actions = rule_data.get("Actions")

                conditions_json = json.dumps(conditions) if conditions else None
                actions_json = json.dumps(actions) if actions else None

                stmt_r = select(ALBRule).where(ALBRule.arn == rule_arn)
                res_r = await db_session.execute(stmt_r)
                rule_row = res_r.scalar_one_or_none()

                if rule_row:
                    rule_row.listener_id = listener_row.id
                    rule_row.priority = priority
                    rule_row.conditions_json = conditions_json
                    rule_row.actions_json = actions_json
                    rule_row.inventory_state = "present"
                    rule_row.last_seen_at = now
                    rule_row.updated_at = now
                else:
                    rule_row = ALBRule(
                        listener_id=listener_row.id,
                        arn=rule_arn,
                        priority=priority,
                        conditions_json=conditions_json,
                        actions_json=actions_json,
                        inventory_state="present",
                        last_seen_at=now,
                        discovered_at=now,
                        updated_at=now,
                    )
                    db_session.add(rule_row)

                await db_session.flush()
                persisted_rules.append(rule_row)

            # Mark absent rules for this listener if rules call succeeded
            if not rule_had_permission_gap:
                stmt_existing_rules = select(ALBRule).where(ALBRule.listener_id == listener_row.id)
                res_rules = await db_session.execute(stmt_existing_rules)
                for existing_rule in res_rules.scalars().all():
                    if existing_rule.arn not in discovered_rule_arns:
                        existing_rule.inventory_state = "absent"
                        existing_rule.updated_at = now

        # Mark absent listeners for this ALB if listeners call succeeded
        if not listener_had_permission_gap:
            stmt_existing_listeners = select(ALBListener).where(ALBListener.alb_id == alb_row.id)
            res_listeners = await db_session.execute(stmt_existing_listeners)
            for existing_listener in res_listeners.scalars().all():
                if existing_listener.arn not in discovered_listener_arns:
                    existing_listener.inventory_state = "absent"
                    existing_listener.updated_at = now
                    # Also mark child rules absent
                    stmt_lr = select(ALBRule).where(ALBRule.listener_id == existing_listener.id)
                    res_lr = await db_session.execute(stmt_lr)
                    for r in res_lr.scalars().all():
                        r.inventory_state = "absent"
                        r.updated_at = now

    # If describe_load_balancers succeeded without permission gaps, mark missing ALBs as absent
    if not alb_had_permission_gap:
        stmt_all_albs = select(ALB)
        res_all_albs = await db_session.execute(stmt_all_albs)
        for existing_alb in res_all_albs.scalars().all():
            if existing_alb.arn not in discovered_alb_arns:
                existing_alb.inventory_state = "absent"
                existing_alb.updated_at = now
                # Mark its listeners and rules as absent
                stmt_l = select(ALBListener).where(ALBListener.alb_id == existing_alb.id)
                res_l = await db_session.execute(stmt_l)
                for l in res_l.scalars().all():
                    l.inventory_state = "absent"
                    l.updated_at = now
                    stmt_r = select(ALBRule).where(ALBRule.listener_id == l.id)
                    res_r = await db_session.execute(stmt_r)
                    for r in res_r.scalars().all():
                        r.inventory_state = "absent"
                        r.updated_at = now

    # -------------------------------------------------------------------------
    # 4. Describe and persist Target Groups
    # -------------------------------------------------------------------------
    raw_tgs, tg_gaps = _call_elbv2_paginated(client, "describe_target_groups", "TargetGroups")
    all_permission_gaps.extend(tg_gaps)
    tg_had_permission_gap = len(tg_gaps) > 0

    discovered_tg_arns = set()

    for tg_data in raw_tgs:
        tg_arn = tg_data.get("TargetGroupArn")
        if not tg_arn:
            continue

        discovered_tg_arns.add(tg_arn)
        tg_name = tg_data.get("TargetGroupName", "")
        protocol = tg_data.get("Protocol")
        port = tg_data.get("Port")
        vpc_id = tg_data.get("VpcId")
        target_type = tg_data.get("TargetType", "instance")
        health_check_path = tg_data.get("HealthCheckPath")

        # ---------------------------------------------------------------------
        # 5. Describe target health and resolve registered EC2 instances
        # ---------------------------------------------------------------------
        target_records: List[Dict[str, Any]] = []
        if hasattr(client, "describe_target_health"):
            health_response = safe_aws_call(
                client.describe_target_health,
                TargetGroupArn=tg_arn,
            )
            if is_permission_gap(health_response):
                all_permission_gaps.append(
                    _format_elbv2_gap("describe_target_health", health_response, {"TargetGroupArn": tg_arn})
                )
            elif isinstance(health_response, dict):
                health_descs = health_response.get("TargetHealthDescriptions", [])
                for desc in health_descs:
                    target_dict = desc.get("Target", {})
                    target_id = target_dict.get("Id")
                    target_port = target_dict.get("Port")
                    az = target_dict.get("AvailabilityZone")

                    target_health = desc.get("TargetHealth", {})
                    health_state = target_health.get("State", "unknown")
                    health_reason = target_health.get("Reason")
                    health_desc_msg = target_health.get("Description")

                    if health_state and health_state.lower() == "unhealthy":
                        total_unhealthy_targets += 1

                    ec2_instance = None
                    if target_id:
                        ec2_instance = await resolve_target_ec2_instance(target_id, db_session)

                    target_entry: Dict[str, Any] = {
                        "id": target_id,
                        "port": target_port,
                        "availability_zone": az,
                        "state": health_state,
                        "reason": health_reason,
                        "description": health_desc_msg,
                        "ec2_instance_id": ec2_instance.instance_id if ec2_instance else None,
                        "ec2_db_id": ec2_instance.id if ec2_instance else None,
                        "ec2_hostname": ec2_instance.hostname if ec2_instance else None,
                        "ec2_private_ip": ec2_instance.private_ip if ec2_instance else None,
                    }
                    target_records.append(target_entry)

        targets_json = json.dumps(target_records) if target_records else None

        stmt_tg = select(TargetGroup).where(TargetGroup.arn == tg_arn)
        res_tg = await db_session.execute(stmt_tg)
        tg_row = res_tg.scalar_one_or_none()

        if tg_row:
            tg_row.name = tg_name
            tg_row.protocol = protocol
            tg_row.port = port
            tg_row.vpc_id = vpc_id
            tg_row.target_type = target_type
            tg_row.health_check_path = health_check_path
            tg_row.targets_json = targets_json
            tg_row.inventory_state = "present"
            tg_row.last_seen_at = now
            tg_row.updated_at = now
        else:
            tg_row = TargetGroup(
                arn=tg_arn,
                name=tg_name,
                protocol=protocol,
                port=port,
                vpc_id=vpc_id,
                target_type=target_type,
                health_check_path=health_check_path,
                targets_json=targets_json,
                inventory_state="present",
                last_seen_at=now,
                discovered_at=now,
                updated_at=now,
            )
            db_session.add(tg_row)

        await db_session.flush()
        persisted_target_groups.append(tg_row)

    # If describe_target_groups succeeded without permission gaps, mark missing TGs as absent
    if not tg_had_permission_gap:
        stmt_all_tgs = select(TargetGroup)
        res_all_tgs = await db_session.execute(stmt_all_tgs)
        for existing_tg in res_all_tgs.scalars().all():
            if existing_tg.arn not in discovered_tg_arns:
                existing_tg.inventory_state = "absent"
                existing_tg.updated_at = now

    await db_session.commit()

    return {
        "albs": persisted_albs,
        "listeners": persisted_listeners,
        "rules": persisted_rules,
        "target_groups": persisted_target_groups,
        "permission_gaps": all_permission_gaps,
        "stats": {
            "albs_count": len(persisted_albs),
            "listeners_count": len(persisted_listeners),
            "rules_count": len(persisted_rules),
            "target_groups_count": len(persisted_target_groups),
            "unhealthy_targets_count": total_unhealthy_targets,
        },
    }
