"""Discovery orchestration API and infrastructure reconciliation service for WPFleet."""

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

try:
    from app.api.auth import get_current_user
    from app.config import get_settings
    from app.database import get_db
    from app.jobs.engine import create_job, fail_job, get_job, list_jobs, transition
    from app.jobs.state_machine import JobStatus, JobType, StepStatus
    from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from app.models.instance import EC2Instance
    from app.models.job import Job, JobStep
    from app.models.rds import RDSInstance
    from app.models.site import Domain, WordPressSite
    from app.models.topology import TrafficPath
    from app.models.user import User
    from app.models.workspace import WorkspaceConfig
    from app.services.alb_discovery import discover_albs
    from app.services.aws_client import get_client, get_effective_region
    from app.services.ec2_discovery import (
        _fetch_raw_ec2_instances,
        _fetch_raw_ssm_information,
        _parse_instance_record,
    )
    from app.services.rds_discovery import discover_rds_instances
except ImportError:
    from backend.app.api.auth import get_current_user
    from backend.app.config import get_settings
    from backend.app.database import get_db
    from backend.app.jobs.engine import create_job, fail_job, get_job, list_jobs, transition
    from backend.app.jobs.state_machine import JobStatus, JobType, StepStatus
    from backend.app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from backend.app.models.instance import EC2Instance
    from backend.app.models.job import Job, JobStep
    from backend.app.models.rds import RDSInstance
    from backend.app.models.site import Domain, WordPressSite
    from backend.app.models.topology import TrafficPath
    from backend.app.models.user import User
    from backend.app.models.workspace import WorkspaceConfig
    from backend.app.services.alb_discovery import discover_albs
    from backend.app.services.aws_client import get_client, get_effective_region
    from backend.app.services.ec2_discovery import (
        _fetch_raw_ec2_instances,
        _fetch_raw_ssm_information,
        _parse_instance_record,
    )
    from backend.app.services.rds_discovery import discover_rds_instances

logger = logging.getLogger(__name__)

# Standard ordered step names for the infrastructure discovery workflow
DISCOVERY_STEPS: List[str] = [
    "enumerate_ec2",
    "check_ssm",
    "enumerate_albs",
    "enumerate_rds",
    "reconcile",
]


# ==============================================================================
# Pydantic Schemas
# ==============================================================================


class JobStepResponse(BaseModel):
    """Schema representing an individual step in a discovery job."""

    id: int
    job_id: int
    step_name: str
    step_order: int
    status: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    log_output: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class DiscoveryJobResponse(BaseModel):
    """Schema representing a full discovery job response with steps."""

    id: int
    job_type: str
    status: str
    target_id: Optional[str] = None
    target_type: Optional[str] = None
    initiated_by: str = "system"
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    heartbeat_at: Optional[datetime] = None
    error_message: Optional[str] = None
    permission_gaps_json: Optional[str] = None
    permission_gaps: List[Dict[str, Any]] = Field(default_factory=list)
    steps: List[JobStepResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)

    @field_validator("permission_gaps", mode="before")
    @classmethod
    def parse_permission_gaps(cls, v: Any) -> List[Dict[str, Any]]:
        if isinstance(v, list):
            return v
        if isinstance(v, str) and v.strip():
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else []
            except Exception:
                return []
        return []

    @model_validator(mode="before")
    @classmethod
    def populate_permission_gaps(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("permission_gaps") and data.get("permission_gaps_json"):
                try:
                    data["permission_gaps"] = json.loads(data["permission_gaps_json"])
                except Exception:
                    data["permission_gaps"] = []
        return data


def _append_permission_gaps(job: Job, new_gaps: List[Dict[str, Any]]) -> None:
    """Append structured permission gaps to job.permission_gaps_json without duplicates."""
    if not new_gaps:
        return
    existing_gaps: List[Dict[str, Any]] = []
    if job.permission_gaps_json:
        try:
            parsed = json.loads(job.permission_gaps_json)
            if isinstance(parsed, list):
                existing_gaps = parsed
        except Exception:
            existing_gaps = []

    for gap in new_gaps:
        if not isinstance(gap, dict):
            continue
        service = gap.get("service") or "elasticloadbalancing"
        action = gap.get("action") or "Unknown"
        error_code = gap.get("error_code") or "AccessDenied"
        message = gap.get("message") or ""
        resource_arn = gap.get("resource_arn")
        required_iam_action = gap.get("required_iam_action") or f"{service}:{action}"
        required_iam_policy = (
            gap.get("required_iam_policy")
            or f'{{"Effect": "Allow", "Action": "{required_iam_action}", "Resource": "{resource_arn or "*"}"}}'
        )

        entry = {
            "service": service,
            "action": action,
            "error_code": error_code,
            "resource_arn": resource_arn,
            "message": message,
            "required_iam_action": required_iam_action,
            "required_iam_policy": required_iam_policy,
        }

        # Deduplicate based on service, action, resource_arn
        if not any(
            g.get("service") == entry["service"]
            and g.get("action") == entry["action"]
            and g.get("resource_arn") == entry["resource_arn"]
            for g in existing_gaps
        ):
            existing_gaps.append(entry)

    job.permission_gaps_json = json.dumps(existing_gaps)


class DiscoveryTriggerRequest(BaseModel):
    """Schema for triggering infrastructure discovery."""

    region_name: Optional[str] = None
    initiated_by: Optional[str] = None


# ==============================================================================
# Reconciliation Service
# ==============================================================================


def derive_apex_domain(domain: Optional[str]) -> Optional[str]:
    """Extract apex domain (e.g. 'example.com' from 'dev.example.com')."""
    if not domain:
        return None
    cleaned = domain.strip().lower()
    parts = cleaned.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return cleaned


async def reconcile_infrastructure(db: AsyncSession) -> Dict[str, int]:
    """Reconcile discovered infrastructure entities.

    1. Cross-references target group registered targets with EC2Instance records.
    2. Matches target group forward actions to ALB listeners and rules.
    3. Correlates WordPress site databases to discovered RDS instances.
    4. Updates or creates TrafficPath records for end-to-end topology visibility.
    """
    now = datetime.now(timezone.utc)

    # 1. Fetch all relevant models
    stmt_ec2 = select(EC2Instance)
    res_ec2 = await db.execute(stmt_ec2)
    ec2_instances = list(res_ec2.scalars().all())
    ec2_by_id = {inst.instance_id: inst for inst in ec2_instances if inst.instance_id}
    ec2_by_ip: Dict[str, EC2Instance] = {}
    for inst in ec2_instances:
        if inst.private_ip:
            ec2_by_ip[inst.private_ip] = inst
        if inst.public_ip:
            ec2_by_ip[inst.public_ip] = inst

    stmt_tgs = select(TargetGroup)
    res_tgs = await db.execute(stmt_tgs)
    target_groups = list(res_tgs.scalars().all())
    tgs_by_arn = {tg.arn: tg for tg in target_groups if tg.arn}

    stmt_rds = select(RDSInstance)
    res_rds = await db.execute(stmt_rds)
    rds_instances = list(res_rds.scalars().all())

    stmt_albs = select(ALB).options(
        selectinload(ALB.listeners).selectinload(ALBListener.rules)
    )
    res_albs = await db.execute(stmt_albs)
    albs = list(res_albs.scalars().all())

    stmt_sites = select(WordPressSite).options(
        selectinload(WordPressSite.domains),
        selectinload(WordPressSite.instance),
    )
    res_sites = await db.execute(stmt_sites)
    sites = list(res_sites.scalars().all())

    # 2. Update TargetGroup targets_json resolution to EC2 instances
    tgs_updated_count = 0
    for tg in target_groups:
        if not tg.targets_json:
            continue
        try:
            targets_list = json.loads(tg.targets_json)
            if not isinstance(targets_list, list):
                continue
            updated_any = False
            for t in targets_list:
                tid = t.get("id")
                ec2_inst = ec2_by_id.get(tid) or ec2_by_ip.get(tid)
                if ec2_inst:
                    if (
                        t.get("ec2_instance_id") != ec2_inst.instance_id
                        or t.get("ec2_db_id") != ec2_inst.id
                    ):
                        t["ec2_instance_id"] = ec2_inst.instance_id
                        t["ec2_db_id"] = ec2_inst.id
                        t["ec2_hostname"] = ec2_inst.hostname
                        t["ec2_private_ip"] = ec2_inst.private_ip
                        updated_any = True
            if updated_any:
                tg.targets_json = json.dumps(targets_list)
                tg.discovered_at = now
                tgs_updated_count += 1
        except Exception as e:
            logger.debug("Failed parsing targets_json for target group %s: %s", tg.arn, e)

    # 3. Correlate and build / update TrafficPaths
    traffic_paths_updated_count = 0

    stmt_tp = select(TrafficPath)
    res_tp = await db.execute(stmt_tp)
    existing_paths = {
        tp.domain_name: tp for tp in res_tp.scalars().all() if tp.domain_name
    }

    for alb in albs:
        for listener in alb.listeners:
            for rule in listener.rules:
                host_names: List[str] = []
                if rule.conditions_json:
                    try:
                        conds = json.loads(rule.conditions_json)
                        if isinstance(conds, list):
                            for cond in conds:
                                field = cond.get("Field")
                                if field == "host-header":
                                    values = cond.get("Values", [])
                                    if not values and "HostHeaderConfig" in cond:
                                        values = cond["HostHeaderConfig"].get("Values", [])
                                    for v in values:
                                        if v and v not in host_names:
                                            host_names.append(v)
                    except Exception as e:
                        logger.debug(
                            "Failed parsing conditions_json for rule %s: %s",
                            rule.arn,
                            e,
                        )

                # If no explicit host conditions in rule, fallback to ALB DNS name for default rule
                if (
                    not host_names
                    and rule.priority == "default"
                    and listener.default_action_type == "forward"
                ):
                    if alb.dns_name:
                        host_names.append(alb.dns_name)

                # Determine target group for this rule
                tg_arn = None
                if rule.actions_json:
                    try:
                        actions = json.loads(rule.actions_json)
                        if isinstance(actions, list):
                            for act in actions:
                                if act.get("Type") == "forward":
                                    tg_arn = act.get("TargetGroupArn")
                                    if not tg_arn and "ForwardConfig" in act:
                                        tgs = act["ForwardConfig"].get(
                                            "TargetGroups", []
                                        )
                                        if tgs:
                                            tg_arn = tgs[0].get("TargetGroupArn")
                                    if tg_arn:
                                        break
                    except Exception as e:
                        logger.debug(
                            "Failed parsing actions_json for rule %s: %s",
                            rule.arn,
                            e,
                        )

                if not tg_arn:
                    tg_arn = listener.target_group_arn

                # Resolve target EC2 and RDS
                matched_tg = tgs_by_arn.get(tg_arn) if tg_arn else None
                inst_id = None
                inst_ip = None
                doc_root = None
                db_endpoint = None

                if matched_tg and matched_tg.targets_json:
                    try:
                        tlist = json.loads(matched_tg.targets_json)
                        if isinstance(tlist, list) and tlist:
                            first_target = tlist[0]
                            inst_id = (
                                first_target.get("ec2_instance_id")
                                or first_target.get("id")
                            )
                            inst_ip = first_target.get("ec2_private_ip")
                            if not inst_ip and inst_id in ec2_by_id:
                                inst_ip = ec2_by_id[inst_id].private_ip
                    except Exception:
                        pass

                # Resolve Site & RDS endpoint
                for site in sites:
                    if site.instance and site.instance.instance_id == inst_id:
                        doc_root = site.doc_root
                        db_endpoint = site.db_host
                        break

                if not db_endpoint and rds_instances:
                    db_endpoint = rds_instances[0].endpoint_address

                for domain_name in host_names:
                    apex = derive_apex_domain(domain_name)
                    if domain_name in existing_paths:
                        tp = existing_paths[domain_name]
                        tp.apex_domain = apex
                        tp.dns_target = alb.dns_name
                        tp.alb_arn = alb.arn
                        tp.alb_name = alb.name
                        tp.listener_port = listener.port
                        tp.rule_priority = rule.priority
                        tp.target_group_arn = tg_arn
                        tp.instance_id = inst_id
                        tp.instance_private_ip = inst_ip
                        tp.doc_root = doc_root
                        tp.db_endpoint = db_endpoint
                        tp.path_status = "valid"
                        tp.last_checked_at = now
                    else:
                        tp = TrafficPath(
                            domain_name=domain_name,
                            apex_domain=apex,
                            dns_status="active",
                            dns_target=alb.dns_name,
                            alb_arn=alb.arn,
                            alb_name=alb.name,
                            listener_port=listener.port,
                            rule_priority=rule.priority,
                            target_group_arn=tg_arn,
                            instance_id=inst_id,
                            instance_private_ip=inst_ip,
                            doc_root=doc_root,
                            db_endpoint=db_endpoint,
                            path_status="valid",
                            last_checked_at=now,
                        )
                        db.add(tp)
                        existing_paths[domain_name] = tp
                    traffic_paths_updated_count += 1

    await db.commit()

    return {
        "target_groups_updated": tgs_updated_count,
        "traffic_paths_updated": traffic_paths_updated_count,
    }


# ==============================================================================
# Pipeline Orchestrator
# ==============================================================================


async def run_infrastructure_discovery(
    db: AsyncSession,
    job_id: int,
    ec2_client: Any = None,
    ssm_client: Any = None,
    elbv2_client: Any = None,
    rds_client: Any = None,
    region_name: Optional[str] = None,
) -> Job:
    """Execute the multi-step infrastructure discovery pipeline with partial-failure resilience.

    Steps:
      1. enumerate_ec2: Queries EC2 describe_instances.
      2. check_ssm: Queries SSM describe_instance_information and merges EC2+SSM into DB.
      3. enumerate_albs: Discovers ALBs, listeners, rules, target groups and health.
      4. enumerate_rds: Discovers RDS DB instances without establishing any socket connection.
      5. reconcile: Cross-references target groups to EC2 instances, matches traffic routing,
         and updates TrafficPath entities.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise ValueError(f"Job with id {job_id} not found")

    await transition(db, job, JobStatus.RUNNING.value)
    await db.commit()

    # Determine region from workspace config if not explicitly provided
    try:
        stmt_w = select(WorkspaceConfig).limit(1)
        res_w = await db.execute(stmt_w)
        w_config = res_w.scalar_one_or_none()
        workspace_region = get_effective_region(w_config)
        resolved_region = region_name or workspace_region

        if ec2_client is None:
            ec2_client = get_client(
                "ec2",
                region_name=resolved_region,
                workspace_region=workspace_region,
            )
        if ssm_client is None:
            ssm_client = get_client(
                "ssm",
                region_name=resolved_region,
                workspace_region=workspace_region,
            )
        if elbv2_client is None:
            elbv2_client = get_client(
                "elbv2",
                region_name=resolved_region,
                workspace_region=workspace_region,
            )
        if rds_client is None:
            rds_client = get_client(
                "rds",
                region_name=resolved_region,
                workspace_region=workspace_region,
            )
    except Exception as exc:
        logger.error(
            "Failed to initialize AWS clients for discovery job %s: %s",
            job_id,
            exc,
        )
        await db.rollback()
        failed_job = await fail_job(
            db,
            job_id,
            error_message=f"AWS client construction failed: {exc}",
        )
        return failed_job

    step_map = {step.step_name: step for step in job.steps}
    step_errors: List[str] = []

    # -------------------------------------------------------------------------
    # Step 1: enumerate_ec2
    # -------------------------------------------------------------------------
    step_ec2 = step_map.get("enumerate_ec2")
    raw_ec2_instances: List[Dict[str, Any]] = []
    ec2_success = False
    if step_ec2:
        step_ec2.status = StepStatus.RUNNING.value
        step_ec2.started_at = datetime.now(timezone.utc)
        job.heartbeat_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            raw_ec2_instances = _fetch_raw_ec2_instances(ec2_client)
            step_ec2.status = StepStatus.COMPLETED.value
            step_ec2.completed_at = datetime.now(timezone.utc)
            step_ec2.log_output = (
                f"Successfully enumerated {len(raw_ec2_instances)} EC2 instance(s)."
            )
            ec2_success = True
            await db.commit()
        except Exception as exc:
            logger.error("Step enumerate_ec2 failed: %s", exc)
            step_ec2.status = StepStatus.FAILED.value
            step_ec2.completed_at = datetime.now(timezone.utc)
            step_ec2.log_output = f"Error enumerating EC2 instances: {exc}"
            step_errors.append(f"enumerate_ec2: {exc}")
            await db.commit()

    # -------------------------------------------------------------------------
    # Step 2: check_ssm
    # -------------------------------------------------------------------------
    step_ssm = step_map.get("check_ssm")
    ssm_map: Dict[str, Dict[str, Any]] = {}
    if step_ssm:
        step_ssm.status = StepStatus.RUNNING.value
        step_ssm.started_at = datetime.now(timezone.utc)
        job.heartbeat_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            ssm_map = _fetch_raw_ssm_information(ssm_client)
            step_ssm.status = StepStatus.COMPLETED.value
            step_ssm.completed_at = datetime.now(timezone.utc)
            step_ssm.log_output = (
                f"Successfully checked SSM information for {len(ssm_map)} instance(s)."
            )
            await db.commit()
        except Exception as exc:
            logger.error("Step check_ssm failed: %s", exc)
            step_ssm.status = StepStatus.FAILED.value
            step_ssm.completed_at = datetime.now(timezone.utc)
            step_ssm.log_output = f"Error checking SSM information: {exc}"
            step_errors.append(f"check_ssm: {exc}")
            await db.commit()

    # Merge EC2 and SSM into database if EC2 enumeration succeeded
    if ec2_success:
        try:
            parsed_instances = [
                _parse_instance_record(
                    raw_inst, ssm_map.get(raw_inst.get("InstanceId", ""))
                )
                for raw_inst in raw_ec2_instances
                if raw_inst.get("InstanceId")
            ]
            discovered_ids = {p["instance_id"] for p in parsed_instances}
            now_utc = datetime.now(timezone.utc)

            stmt_existing = select(EC2Instance)
            res_existing = await db.execute(stmt_existing)
            existing_map = {
                inst.instance_id: inst for inst in res_existing.scalars().all()
            }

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
                    db.add(new_inst)
                    existing_map[inst_id] = new_inst

            # Mark instances missing from AWS results as terminated (never delete)
            missing_ids = set(existing_map.keys()) - discovered_ids
            for m_id in missing_ids:
                missing_inst = existing_map[m_id]
                missing_inst.state = "terminated"
                missing_inst.updated_at = now_utc

            await db.commit()
        except Exception as exc:
            logger.error("Failed merging EC2 instances into database: %s", exc)
            await db.rollback()
            step_errors.append(f"ec2_merge: {exc}")

    # -------------------------------------------------------------------------
    # Step 3: enumerate_albs
    # -------------------------------------------------------------------------
    step_alb = step_map.get("enumerate_albs")
    if step_alb:
        step_alb.status = StepStatus.RUNNING.value
        step_alb.started_at = datetime.now(timezone.utc)
        job.heartbeat_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            alb_results = await discover_albs(elbv2_client=elbv2_client, db_session=db)
            gaps = alb_results.get("permission_gaps", [])
            stats = alb_results.get("stats", {})
            albs_count = stats.get("albs_count", 0)
            listeners_count = stats.get("listeners_count", 0)
            rules_count = stats.get("rules_count", 0)
            target_groups_count = stats.get("target_groups_count", 0)

            if gaps:
                _append_permission_gaps(job, gaps)
                gap_msgs = [
                    f"{g.get('action', 'ELBv2')}: {g.get('error_code', 'Gap')} - {g.get('message', 'Permission denied')}"
                    for g in gaps
                ]

                # A step fails only when it produced NO usable results (e.g. describe_load_balancers was denied)
                root_alb_gap = any(g.get("action") == "DescribeLoadBalancers" for g in gaps)
                has_usable_results = (albs_count > 0 or target_groups_count > 0) and not root_alb_gap

                if not has_usable_results and root_alb_gap:
                    step_alb.status = StepStatus.FAILED.value
                    step_alb.completed_at = datetime.now(timezone.utc)
                    step_alb.log_output = (
                        f"Permission gap / error discovering ALBs: {'; '.join(gap_msgs)}"
                    )
                    step_errors.append(f"enumerate_albs: {'; '.join(gap_msgs)}")
                else:
                    # Partial discovery succeeded: do NOT mark step as FAILED
                    step_alb.status = StepStatus.COMPLETED.value
                    step_alb.completed_at = datetime.now(timezone.utc)
                    step_alb.log_output = (
                        f"Discovered {albs_count} ALB(s), "
                        f"{listeners_count} listener(s), "
                        f"{rules_count} rule(s), "
                        f"{target_groups_count} target group(s). "
                        f"Permission gap(s) encountered: {'; '.join(gap_msgs)}"
                    )
                await db.commit()
            else:
                step_alb.status = StepStatus.COMPLETED.value
                step_alb.completed_at = datetime.now(timezone.utc)
                step_alb.log_output = (
                    f"Discovered {albs_count} ALB(s), "
                    f"{listeners_count} listener(s), "
                    f"{rules_count} rule(s), "
                    f"{target_groups_count} target group(s)."
                )
                await db.commit()
        except Exception as exc:
            logger.error("Step enumerate_albs failed: %s", exc)
            await db.rollback()
            job = await get_job(db, job_id)
            step_map = {step.step_name: step for step in job.steps}
            step_alb = step_map.get("enumerate_albs")
            if step_alb:
                step_alb.status = StepStatus.FAILED.value
                step_alb.completed_at = datetime.now(timezone.utc)
                step_alb.log_output = f"Error discovering ALBs: {exc}"
            step_errors.append(f"enumerate_albs: {exc}")
            await db.commit()

    # -------------------------------------------------------------------------
    # Step 4: enumerate_rds
    # -------------------------------------------------------------------------
    step_rds = step_map.get("enumerate_rds")
    if step_rds:
        step_rds.status = StepStatus.RUNNING.value
        step_rds.started_at = datetime.now(timezone.utc)
        job.heartbeat_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            rds_instances, rds_gaps = await discover_rds_instances(
                rds_client=rds_client, db_session=db, return_gaps=True
            )
            if rds_gaps:
                _append_permission_gaps(job, rds_gaps)
                gap_msgs = [
                    f"{g.get('action', 'RDS')}: {g.get('error_code', 'Gap')} - {g.get('message', 'Permission denied')}"
                    for g in rds_gaps
                ]
                step_rds.status = StepStatus.FAILED.value
                step_rds.completed_at = datetime.now(timezone.utc)
                step_rds.log_output = f"Permission gap discovering RDS instances: {'; '.join(gap_msgs)}"
                step_errors.append(f"enumerate_rds: {'; '.join(gap_msgs)}")
                await db.commit()
            else:
                step_rds.status = StepStatus.COMPLETED.value
                step_rds.completed_at = datetime.now(timezone.utc)
                step_rds.log_output = f"Discovered {len(rds_instances)} RDS instance(s)."
                await db.commit()
        except Exception as exc:
            logger.error("Step enumerate_rds failed: %s", exc)
            await db.rollback()
            job = await get_job(db, job_id)
            step_map = {step.step_name: step for step in job.steps}
            step_rds = step_map.get("enumerate_rds")
            if step_rds:
                step_rds.status = StepStatus.FAILED.value
                step_rds.completed_at = datetime.now(timezone.utc)
                step_rds.log_output = f"Error discovering RDS instances: {exc}"
            step_errors.append(f"enumerate_rds: {exc}")
            await db.commit()

    # -------------------------------------------------------------------------
    # Step 5: reconcile
    # -------------------------------------------------------------------------
    step_rec = step_map.get("reconcile")
    if step_rec:
        step_rec.status = StepStatus.RUNNING.value
        step_rec.started_at = datetime.now(timezone.utc)
        job.heartbeat_at = datetime.now(timezone.utc)
        await db.commit()

        try:
            rec_stats = await reconcile_infrastructure(db)
            step_rec.status = StepStatus.COMPLETED.value
            step_rec.completed_at = datetime.now(timezone.utc)
            step_rec.log_output = (
                f"Reconciliation complete. Updated {rec_stats.get('target_groups_updated', 0)} "
                f"target group(s) and {rec_stats.get('traffic_paths_updated', 0)} traffic path(s)."
            )
            await db.commit()
        except Exception as exc:
            logger.error("Step reconcile failed: %s", exc)
            await db.rollback()
            job = await get_job(db, job_id)
            step_map = {step.step_name: step for step in job.steps}
            step_rec = step_map.get("reconcile")
            if step_rec:
                step_rec.status = StepStatus.FAILED.value
                step_rec.completed_at = datetime.now(timezone.utc)
                step_rec.log_output = f"Error during reconciliation: {exc}"
            step_errors.append(f"reconcile: {exc}")
            await db.commit()

    # -------------------------------------------------------------------------
    # Finalize Job Status
    # -------------------------------------------------------------------------
    job = await get_job(db, job_id)
    if job:
        if step_errors:
            error_msg = "; ".join(step_errors)
            await transition(db, job, JobStatus.FAILED.value, reason=error_msg)
        else:
            await transition(db, job, JobStatus.COMPLETED.value)
            job.error_message = None
        await db.commit()

    loaded_job = await get_job(db, job_id)
    return loaded_job


# ==============================================================================
# Router & Endpoints
# ==============================================================================

router = APIRouter()


@router.post(
    "/infrastructure",
    response_model=DiscoveryJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@router.post(
    "/infrastructure/trigger",
    response_model=DiscoveryJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_infrastructure_discovery(
    fastapi_request: Request,
    request_data: Optional[DiscoveryTriggerRequest] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DiscoveryJobResponse:
    """Queue an infrastructure discovery job across EC2, SSM, ALB, RDS, and traffic paths.

    Returns 202 with the created job immediately (finding H2). The job runner
    picks the job up on its next poll; callers track progress with
    ``GET /discovery/infrastructure/status``.

    When the runner is disabled (``JOB_RUNNER_ENABLED=false``) the pipeline is
    executed inline so the endpoint still completes work in single-process
    deployments and in tests that assert end-to-end behaviour.
    """
    initiated_by = (
        request_data.initiated_by
        if request_data and request_data.initiated_by
        else (current_user.username if current_user else "system")
    )
    region_name = request_data.region_name if request_data else None

    # Create the job with ordered steps. Status is `pending`, which is what the
    # runner polls for.
    job = await create_job(
        db=db,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by=initiated_by,
    )

    runner = getattr(getattr(fastapi_request.app, "state", None), "job_runner", None)
    if runner is not None and getattr(runner, "is_running", False):
        # The runner owns execution from here. Do not block the request.
        loaded = await get_job(db, job.id)
        return DiscoveryJobResponse.model_validate(loaded or job)

    # No runner available — execute inline, preserving the previous behaviour.
    try:
        executed_job = await run_infrastructure_discovery(
            db=db,
            job_id=job.id,
            region_name=region_name,
        )
    except Exception as exc:
        logger.error("Error executing discovery workflow: %s", exc)
        executed_job = await get_job(db, job.id)
        if executed_job:
            return DiscoveryJobResponse.model_validate(executed_job)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Discovery job failed: {exc}",
        )

    return DiscoveryJobResponse.model_validate(executed_job)


@router.get("/infrastructure/status", response_model=DiscoveryJobResponse)
@router.get("/infrastructure/latest", response_model=DiscoveryJobResponse)
@router.get("/infrastructure", response_model=DiscoveryJobResponse)
async def get_latest_infrastructure_discovery_status(
    db: AsyncSession = Depends(get_db),
) -> DiscoveryJobResponse:
    """Retrieve the latest infrastructure discovery job status and step execution details."""
    jobs = await list_jobs(db=db, job_type=JobType.DISCOVERY, limit=1)
    if not jobs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No infrastructure discovery job found",
        )
    return DiscoveryJobResponse.model_validate(jobs[0])


@router.get("/infrastructure/jobs/{job_id}", response_model=DiscoveryJobResponse)
async def get_infrastructure_discovery_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
) -> DiscoveryJobResponse:
    """Retrieve a specific infrastructure discovery job by its unique ID."""
    job = await get_job(db=db, job_id=job_id)
    if not job or job.job_type != JobType.DISCOVERY.value:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovery job with ID {job_id} not found",
        )
    return DiscoveryJobResponse.model_validate(job)


@router.get("/infrastructure/jobs", response_model=List[DiscoveryJobResponse])
async def list_infrastructure_discovery_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> List[DiscoveryJobResponse]:
    """List recent infrastructure discovery jobs ordered by creation timestamp."""
    jobs = await list_jobs(
        db=db,
        job_type=JobType.DISCOVERY,
        limit=limit,
        offset=offset,
    )
    return [DiscoveryJobResponse.model_validate(j) for j in jobs]
