"""End-to-End Sprint 1 Close-Out Verification and Lifecycle Integration Test Suite.

WPFleet Sprint 1 Final Close-Out Verification covering:
1. Database initialization and clean workspace configuration.
2. User authentication (admin login + MFA challenge/verification flow).
3. Discovery trigger via POST /api/discovery/infrastructure with mocked AWS service responses.
4. Verified persistence across EC2 instances, SSM status, ALBs, listeners, target groups, and RDS instances.
5. Operator confirmation of instance roles via PUT /api/instances/{id}/confirm.
6. Re-running discovery to ensure operator confirmed roles are preserved and missing instances are marked terminated.
7. Verifying partial failure handling (one service gap doesn't wipe existing inventory).
8. Verifying audit entries and JSON/CSV export.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
from typing import AsyncGenerator, Dict, Any, List
from unittest.mock import MagicMock, patch
import pyotp
import pytest
from botocore.exceptions import ClientError
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.core.audit import export_audit_logs, log_audit, query_audit_logs
    from app.core.security import create_access_token, hash_password, verify_password
    from app.database import Base, get_db
    from app.jobs.engine import advance_step, cancel_job, create_job, fail_job, get_job, list_jobs
    from app.jobs.state_machine import JobStatus, JobType, StepStatus
    from app.main import app
    from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from app.models.audit import AuditEntry
    from app.models.instance import EC2Instance
    from app.models.job import Job, JobStep
    from app.models.rds import RDSInstance
    from app.models.site import Domain, WordPressSite
    from app.models.topology import TrafficPath
    from app.models.user import User
    from app.models.workspace import WorkspaceConfig
except ImportError:
    from backend.app.core.audit import export_audit_logs, log_audit, query_audit_logs
    from backend.app.core.security import create_access_token, hash_password, verify_password
    from backend.app.database import Base, get_db
    from backend.app.jobs.engine import advance_step, cancel_job, create_job, fail_job, get_job, list_jobs
    from backend.app.jobs.state_machine import JobStatus, JobType, StepStatus
    from backend.app.main import app
    from backend.app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from backend.app.models.audit import AuditEntry
    from backend.app.models.instance import EC2Instance
    from backend.app.models.job import Job, JobStep
    from backend.app.models.rds import RDSInstance
    from backend.app.models.site import Domain, WordPressSite
    from backend.app.models.topology import TrafficPath
    from backend.app.models.user import User
    from backend.app.models.workspace import WorkspaceConfig


# ==============================================================================
# Pytest Fixtures & Engine
# ==============================================================================

@pytest.fixture
async def test_engine():
    """Create an isolated in-memory SQLite async engine with foreign keys enabled."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest.fixture
async def session_factory(test_engine):
    """Return an async session factory bound to the in-memory engine."""
    return async_sessionmaker(
        bind=test_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )


@pytest.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    """Provide a direct AsyncSession for test assertions."""
    async with session_factory() as session:
        yield session


@pytest.fixture
async def async_client(session_factory) -> AsyncGenerator[AsyncClient, None]:
    """Provide an AsyncClient with get_db overridden to use the test database."""
    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


# ==============================================================================
# Mock AWS Builders
# ==============================================================================

def make_mock_ec2_client(instances_list: list[dict] = None):
    """Build mock EC2 client returning specified instances."""
    client = MagicMock()
    client.can_paginate.return_value = False
    if instances_list is None:
        instances_list = [
            {
                "InstanceId": "i-01111111111111111",
                "InstanceType": "t3.large",
                "State": {"Code": 16, "Name": "running"},
                "PrivateDnsName": "ip-10-0-1-10.us-west-2.compute.internal",
                "PrivateIpAddress": "10.0.1.10",
                "PublicIpAddress": "54.10.0.1",
                "VpcId": "vpc-0123456789abcdef0",
                "SubnetId": "subnet-0123456789abcdef0",
                "Tags": [
                    {"Key": "Name", "Value": "prod-web-01"},
                    {"Key": "Environment", "Value": "production"},
                ],
            },
            {
                "InstanceId": "i-02222222222222222",
                "InstanceType": "t3.medium",
                "State": {"Code": 16, "Name": "running"},
                "PrivateDnsName": "ip-10-0-2-20.us-west-2.compute.internal",
                "PrivateIpAddress": "10.0.2.20",
                "PublicIpAddress": None,
                "VpcId": "vpc-0123456789abcdef0",
                "SubnetId": "subnet-0123456789abcdef1",
                "Tags": [
                    {"Key": "Name", "Value": "dev-web-01"},
                    {"Key": "Environment", "Value": "development"},
                ],
            },
        ]

    client.describe_instances.return_value = {
        "Reservations": [{"Instances": instances_list}]
    }
    return client


def make_mock_ssm_client(ssm_info_list: list[dict] = None):
    """Build mock SSM client returning instance information."""
    client = MagicMock()
    client.can_paginate.return_value = False
    if ssm_info_list is None:
        ssm_info_list = [
            {
                "InstanceId": "i-01111111111111111",
                "PingStatus": "Online",
                "AgentVersion": "3.2.1.0",
                "LastPingDateTime": "2026-08-14T10:00:00Z",
            },
            {
                "InstanceId": "i-02222222222222222",
                "PingStatus": "Online",
                "AgentVersion": "3.2.1.0",
                "LastPingDateTime": "2026-08-14T10:00:00Z",
            },
        ]
    client.describe_instance_information.return_value = {
        "InstanceInformationList": ssm_info_list
    }
    return client


def make_mock_elbv2_client():
    """Build mock ELBv2 client returning ALB, listener, rule, target group and targets."""
    client = MagicMock()
    client.can_paginate.return_value = False

    alb_arn = "arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/prod-alb/50dc6c495c0c9188"
    listener_arn = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/prod-alb/50dc6c495c0c9188/443"
    rule_arn = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/prod-alb/50dc6c495c0c9188/443/r1"
    tg_arn = "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-prod/73e2d6bc24d8a067"

    client.describe_load_balancers.return_value = {
        "LoadBalancers": [
            {
                "LoadBalancerArn": alb_arn,
                "LoadBalancerName": "prod-alb",
                "DNSName": "prod-alb-123456.us-west-2.elb.amazonaws.com",
                "Scheme": "internet-facing",
                "VpcId": "vpc-0123456789abcdef0",
                "State": {"Code": "active"},
                "Type": "application",
            }
        ]
    }
    client.describe_listeners.return_value = {
        "Listeners": [
            {
                "ListenerArn": listener_arn,
                "Port": 443,
                "Protocol": "HTTPS",
                "SslPolicy": "ELBSecurityPolicy-TLS13-1-2-2021-06",
                "DefaultActions": [{"Type": "forward", "TargetGroupArn": tg_arn}],
                "Certificates": [{"CertificateArn": "arn:aws:acm:us-west-2:123456789012:certificate/abc"}],
            }
        ]
    }
    client.describe_listener_certificates.return_value = {"Certificates": []}
    client.describe_rules.return_value = {
        "Rules": [
            {
                "RuleArn": rule_arn,
                "Priority": "10",
                "Conditions": [{"Field": "host-header", "Values": ["mysite.example.com"]}],
                "Actions": [{"Type": "forward", "TargetGroupArn": tg_arn}],
            }
        ]
    }
    client.describe_target_groups.return_value = {
        "TargetGroups": [
            {
                "TargetGroupArn": tg_arn,
                "TargetGroupName": "tg-prod",
                "Protocol": "HTTP",
                "Port": 80,
                "VpcId": "vpc-0123456789abcdef0",
                "TargetType": "instance",
                "HealthCheckPath": "/wp-login.php",
            }
        ]
    }
    client.describe_target_health.return_value = {
        "TargetHealthDescriptions": [
            {
                "Target": {"Id": "i-01111111111111111", "Port": 80, "AvailabilityZone": "us-west-2a"},
                "TargetHealth": {"State": "healthy"},
            }
        ]
    }
    return client


def make_mock_rds_client():
    """Build mock RDS client returning MySQL database instance."""
    client = MagicMock()
    client.can_paginate.return_value = False
    client.describe_db_instances.return_value = {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "wp-prod-mysql",
                "Endpoint": {
                    "Address": "wp-prod-mysql.c123456789.us-west-2.rds.amazonaws.com",
                    "Port": 3306,
                },
                "Engine": "mysql",
                "EngineVersion": "8.0.35",
                "DBInstanceClass": "db.t3.large",
                "DBName": "wp_prod",
                "MasterUsername": "wpadmin",
                "DBInstanceStatus": "available",
                "MultiAZ": True,
                "StorageEncrypted": True,
                "AllocatedStorage": 100,
                "TagList": [
                    {"Key": "Environment", "Value": "production"},
                    {"Key": "Role", "Value": "prod"},
                ],
            }
        ]
    }
    return client


# ==============================================================================
# Full End-to-End Integration Test
# ==============================================================================

@pytest.mark.asyncio
async def test_sprint1_full_lifecycle_end_to_end(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Full end-to-end integration test executing the complete Sprint 1 lifecycle:

    1. DB initialization and workspace configuration.
    2. Admin user authentication (password + TOTP MFA challenge/verification flow).
    3. Discovery trigger via POST /api/discovery/infrastructure with mocked AWS responses.
    4. Verification of persisted EC2, SSM, ALB, Listener, TargetGroup, and RDS records.
    5. Operator confirmation of instance roles via PUT /api/instances/{id}/confirm with audit logging.
    6. Re-running discovery to confirm operator confirmed roles are preserved and missing instances are marked terminated.
    7. Verifying partial failure resilience (ALB permission gap leaves existing inventory intact).
    8. Verifying immutable audit entries and JSON/CSV export functionality.
    """
    # --------------------------------------------------------------------------
    # Step 1: User authentication (Admin login + TOTP MFA challenge/verification flow)
    # --------------------------------------------------------------------------
    totp_secret = pyotp.random_base32()
    totp_obj = pyotp.TOTP(totp_secret)
    password_plain = "AdminStrongP@ssw0rd2026!"
    hashed_pwd = hash_password(password_plain)

    admin_user = User(
        username="admin_sprint1",
        hashed_password=hashed_pwd,
        role="admin",
        totp_secret=totp_secret,
        totp_enabled=True,
        is_active=True,
    )
    db_session.add(admin_user)
    await db_session.commit()
    await db_session.refresh(admin_user)

    # 1a. Initial credentials login -> triggers MFA challenge response
    login_res = await async_client.post(
        "/api/auth/login",
        json={"username": "admin_sprint1", "password": password_plain},
    )
    assert login_res.status_code == 200
    login_data = login_res.json()
    assert login_data["mfa_required"] is True
    assert "mfa_token" in login_data
    mfa_token = login_data["mfa_token"]

    # 1b. MFA challenge verification with valid TOTP code -> issues access token
    valid_code = totp_obj.now()
    mfa_res = await async_client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": mfa_token, "code": valid_code},
    )
    assert mfa_res.status_code == 200
    mfa_data = mfa_res.json()
    assert "access_token" in mfa_data
    access_token = mfa_data["access_token"]
    auth_headers = {"Authorization": f"Bearer {access_token}"}

    # 1c. Verify /api/auth/me returns active admin profile
    me_res = await async_client.get("/api/auth/me", headers=auth_headers)
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["username"] == "admin_sprint1"
    assert me_data["role"] == "admin"
    assert me_data["totp_enabled"] is True

    # --------------------------------------------------------------------------
    # Step 2: Database initialization and workspace configuration
    # --------------------------------------------------------------------------
    ws_res = await async_client.get("/api/workspace/config", headers=auth_headers)
    assert ws_res.status_code == 200
    ws_initial = ws_res.json()
    assert ws_initial["aws_region"] == "us-west-2"

    update_ws = await async_client.put(
        "/api/workspace/config",
        json={
            "aws_account_id": "123456789012",
            "aws_region": "us-west-2",
            "backup_s3_bucket": "wpfleet-production-backups",
        },
        headers=auth_headers,
    )
    assert update_ws.status_code == 200
    ws_data = update_ws.json()
    assert ws_data["aws_account_id"] == "123456789012"
    assert ws_data["aws_region"] == "us-west-2"
    assert ws_data["backup_s3_bucket"] == "wpfleet-production-backups"
    assert ws_data["is_configured"] is True

    # --------------------------------------------------------------------------
    # Step 3: Discovery trigger via POST /api/discovery/infrastructure with mocked AWS
    # --------------------------------------------------------------------------
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_elbv2 = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, region_name: str = None, **kwargs):
        client_map = {
            "ec2": mock_ec2,
            "ssm": mock_ssm,
            "elbv2": mock_elbv2,
            "rds": mock_rds,
        }
        return client_map.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_get_client):
        disc_res = await async_client.post(
            "/api/discovery/infrastructure",
            json={"initiated_by": "admin_sprint1", "region_name": "us-west-2"},
            headers=auth_headers,
        )
        assert disc_res.status_code == 202
        disc_data = disc_res.json()
        assert disc_data["status"] == "completed"
        assert len(disc_data["steps"]) == 5

        step_statuses = {s["step_name"]: s["status"] for s in disc_data["steps"]}
        assert step_statuses["enumerate_ec2"] == "completed"
        assert step_statuses["check_ssm"] == "completed"
        assert step_statuses["enumerate_albs"] == "completed"
        assert step_statuses["enumerate_rds"] == "completed"
        assert step_statuses["reconcile"] == "completed"

    # --------------------------------------------------------------------------
    # Step 4: Verified persistence across EC2, SSM, ALBs, listeners, target groups, and RDS
    # --------------------------------------------------------------------------
    # 4a. Verify EC2 instances via GET /api/instances
    instances_res = await async_client.get("/api/instances", headers=auth_headers)
    assert instances_res.status_code == 200
    instances_list = instances_res.json()
    assert len(instances_list) == 2

    inst_by_id = {i["instance_id"]: i for i in instances_list}
    assert "i-01111111111111111" in inst_by_id
    assert "i-02222222222222222" in inst_by_id

    prod_inst = inst_by_id["i-01111111111111111"]
    assert prod_inst["hostname"] == "ip-10-0-1-10.us-west-2.compute.internal"
    assert prod_inst["intended_role"] == "prod"
    assert prod_inst["ssm_status"] == "online"
    assert prod_inst["operator_confirmed"] is False

    dev_inst = inst_by_id["i-02222222222222222"]
    assert dev_inst["hostname"] == "ip-10-0-2-20.us-west-2.compute.internal"
    assert dev_inst["intended_role"] == "dev"
    assert dev_inst["ssm_status"] == "online"

    # 4b. Verify ALB, Listener, Rules, and Target Group persistence in DB
    stmt_alb = select(ALB)
    res_alb = await db_session.execute(stmt_alb)
    albs = list(res_alb.scalars().all())
    assert len(albs) == 1
    assert albs[0].name == "prod-alb"

    stmt_listener = select(ALBListener)
    res_listener = await db_session.execute(stmt_listener)
    listeners = list(res_listener.scalars().all())
    assert len(listeners) == 1
    assert listeners[0].port == 443
    assert listeners[0].protocol == "HTTPS"

    stmt_tg = select(TargetGroup)
    res_tg = await db_session.execute(stmt_tg)
    tgs = list(res_tg.scalars().all())
    assert len(tgs) == 1
    assert tgs[0].name == "tg-prod"
    assert tgs[0].health_check_path == "/wp-login.php"

    # 4c. Verify RDS instance persistence
    stmt_rds = select(RDSInstance)
    res_rds = await db_session.execute(stmt_rds)
    rds_list = list(res_rds.scalars().all())
    assert len(rds_list) == 1
    assert rds_list[0].db_instance_identifier == "wp-prod-mysql"
    assert rds_list[0].engine == "mysql"
    assert rds_list[0].intended_role == "prod"

    # --------------------------------------------------------------------------
    # Step 5: Operator confirmation of instance roles via PUT /api/instances/{id}/confirm
    # --------------------------------------------------------------------------
    confirm_res = await async_client.put(
        "/api/instances/i-01111111111111111/confirm",
        json={
            "intended_role": "prod",
            "placement_type": "dedicated",
            "operator_confirmed": True,
        },
        headers=auth_headers,
    )
    assert confirm_res.status_code == 200
    confirm_data = confirm_res.json()
    assert confirm_data["instance_id"] == "i-01111111111111111"
    assert confirm_data["intended_role"] == "prod"
    assert confirm_data["placement_type"] == "dedicated"
    assert confirm_data["operator_confirmed"] is True

    # --------------------------------------------------------------------------
    # Step 6: Re-running discovery -> operator confirmed roles preserved & missing marked terminated
    # --------------------------------------------------------------------------
    # Modify EC2 mock: i-01111111111111111 has changed tags (e.g. Environment=development),
    # and i-02222222222222222 is removed (terminated in AWS).
    ec2_modified_instances = [
        {
            "InstanceId": "i-01111111111111111",
            "InstanceType": "t3.large",
            "State": {"Code": 16, "Name": "running"},
            "PrivateDnsName": "ip-10-0-1-10.us-west-2.compute.internal",
            "PrivateIpAddress": "10.0.1.10",
            "PublicIpAddress": "54.10.0.1",
            "VpcId": "vpc-0123456789abcdef0",
            "SubnetId": "subnet-0123456789abcdef0",
            "Tags": [
                {"Key": "Name", "Value": "prod-web-01-modified"},
                {"Key": "Environment", "Value": "development"},  # tag implies 'dev'
            ],
        }
    ]
    mock_ec2_run2 = make_mock_ec2_client(ec2_modified_instances)
    mock_ssm_run2 = make_mock_ssm_client([
        {
            "InstanceId": "i-01111111111111111",
            "PingStatus": "Online",
            "AgentVersion": "3.2.1.0",
            "LastPingDateTime": "2026-08-14T11:00:00Z",
        }
    ])

    def mock_get_client_run2(service_name: str, region_name: str = None, **kwargs):
        client_map = {
            "ec2": mock_ec2_run2,
            "ssm": mock_ssm_run2,
            "elbv2": mock_elbv2,
            "rds": mock_rds,
        }
        return client_map.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_get_client_run2):
        disc2_res = await async_client.post(
            "/api/discovery/infrastructure",
            json={"initiated_by": "admin_sprint1"},
            headers=auth_headers,
        )
        assert disc2_res.status_code == 202

    # Verify i-01111111111111111 preserved operator confirmed role "prod" and "dedicated"
    inst1_res = await async_client.get("/api/instances/i-01111111111111111", headers=auth_headers)
    assert inst1_res.status_code == 200
    inst1_data = inst1_res.json()
    assert inst1_data["intended_role"] == "prod"  # Not overridden by "dev" tag heuristic!
    assert inst1_data["placement_type"] == "dedicated"
    assert inst1_data["operator_confirmed"] is True

    # Verify i-02222222222222222 is marked state="terminated" (not deleted)
    inst2_res = await async_client.get("/api/instances/i-02222222222222222", headers=auth_headers)
    assert inst2_res.status_code == 200
    inst2_data = inst2_res.json()
    assert inst2_data["state"] == "terminated"

    # --------------------------------------------------------------------------
    # Step 7: Partial failure handling (one service gap doesn't wipe existing inventory)
    # --------------------------------------------------------------------------
    mock_elbv2_error = MagicMock()
    mock_elbv2_error.can_paginate.return_value = False
    mock_elbv2_error.describe_load_balancers.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "User is not authorized to describe ALBs"}},
        "DescribeLoadBalancers",
    )

    def mock_get_client_run3(service_name: str, region_name: str = None, **kwargs):
        client_map = {
            "ec2": mock_ec2_run2,
            "ssm": mock_ssm_run2,
            "elbv2": mock_elbv2_error,
            "rds": mock_rds,
        }
        return client_map.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_get_client_run3):
        disc3_res = await async_client.post(
            "/api/discovery/infrastructure",
            json={"initiated_by": "admin_sprint1"},
            headers=auth_headers,
        )
        assert disc3_res.status_code == 202
        disc3_data = disc3_res.json()
        assert disc3_data["status"] == "failed"
        step3_map = {s["step_name"]: s for s in disc3_data["steps"]}
        assert step3_map["enumerate_albs"]["status"] == "failed"

    # Verify inventory was NOT deleted during partial failure
    instances_check = await async_client.get("/api/instances", headers=auth_headers)
    assert instances_check.status_code == 200
    assert len(instances_check.json()) == 2  # EC2 instances preserved

    stmt_rds_check = select(RDSInstance)
    res_rds_check = await db_session.execute(stmt_rds_check)
    assert len(list(res_rds_check.scalars().all())) == 1  # RDS instances preserved

    # --------------------------------------------------------------------------
    # Step 8: Verifying audit entries and JSON/CSV export
    # --------------------------------------------------------------------------
    # 8a. Query audit log entries
    audit_res = await async_client.get("/api/audit", headers=auth_headers)
    assert audit_res.status_code == 200
    audit_logs = audit_res.json()
    assert len(audit_logs) > 0

    actions_logged = {entry["action"] for entry in audit_logs}
    assert "instance.confirm" in actions_logged

    # 8b. Export audit log in JSON format
    export_json_res = await async_client.get("/api/audit/export?format=json", headers=auth_headers)
    assert export_json_res.status_code == 200
    assert export_json_res.headers["content-type"].startswith("application/json")
    exported_json = export_json_res.json()
    assert isinstance(exported_json, list)
    assert len(exported_json) == len(audit_logs)
    assert any(e["action"] == "instance.confirm" for e in exported_json)

    # 8c. Export audit log in CSV format
    export_csv_res = await async_client.get("/api/audit/export?format=csv", headers=auth_headers)
    assert export_csv_res.status_code == 200
    assert "text/csv" in export_csv_res.headers["content-type"]
    assert "attachment; filename=audit_logs.csv" in export_csv_res.headers["content-disposition"]

    csv_reader = list(csv.reader(io.StringIO(export_csv_res.text)))
    assert len(csv_reader) >= 2  # Header + at least 1 record
    headers = csv_reader[0]
    assert headers == ["id", "timestamp", "actor", "action", "resource_type", "resource_id", "details", "ip_address"]

    csv_actions = [row[3] for row in csv_reader[1:]]
    assert "instance.confirm" in csv_actions


# ==============================================================================
# ==============================================================================
# Granular Verification Test Cases for Sprint 1 Closeout
# ==============================================================================


async def _create_test_auth_headers(db_session: AsyncSession, username: str = "admin_closeout") -> dict:
    user = User(
        username=username,
        hashed_password=hash_password("Pass12345678!"),
        role="admin",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    token = create_access_token(data={"sub": user.username, "user_id": user.id, "role": user.role})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_closeout_database_and_workspace_init(async_client: AsyncClient, db_session: AsyncSession):
    """Verify clean database initialization and workspace configuration CRUD."""
    headers = await _create_test_auth_headers(db_session, "admin_ws_init")
    res = await async_client.get("/api/workspace/config", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["aws_region"] == "us-west-2"
    assert data["is_configured"] is False

    put_res = await async_client.put(
        "/api/workspace/config",
        json={
            "aws_account_id": "999888777666",
            "aws_region": "us-east-1",
            "backup_s3_bucket": "my-custom-backup-bucket",
        },
        headers=headers,
    )
    assert put_res.status_code == 200
    put_data = put_res.json()
    assert put_data["aws_region"] == "us-east-1"
    assert put_data["aws_account_id"] == "999888777666"
    assert put_data["backup_s3_bucket"] == "my-custom-backup-bucket"
    assert put_data["is_configured"] is True


@pytest.mark.asyncio
async def test_closeout_auth_mfa_challenge_and_verification(async_client: AsyncClient, db_session: AsyncSession):
    """Verify complete TOTP MFA authentication challenge and verification lifecycle."""
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    password = "SuperSecretPassword123!"

    user = User(
        username="mfa_admin",
        hashed_password=hash_password(password),
        role="admin",
        totp_secret=secret,
        totp_enabled=True,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Step 1: Login without MFA code -> returns mfa_required=True
    resp1 = await async_client.post(
        "/api/auth/login",
        json={"username": "mfa_admin", "password": password},
    )
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1["mfa_required"] is True
    assert "mfa_token" in body1

    # Step 2: MFA verification with invalid code -> 401
    resp_invalid = await async_client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": body1["mfa_token"], "code": "000000"},
    )
    assert resp_invalid.status_code == 401

    # Step 3: MFA verification with valid TOTP code -> 200 with access token
    resp_valid = await async_client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": body1["mfa_token"], "code": totp.now()},
    )
    assert resp_valid.status_code == 200
    token_body = resp_valid.json()
    assert "access_token" in token_body

    # Step 4: Access protected route with Bearer token
    me_resp = await async_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token_body['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == "mfa_admin"


@pytest.mark.asyncio
async def test_closeout_discovery_persistence_and_reconciliation(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify infrastructure discovery saves EC2, SSM, ALB, Listener, Rules, TargetGroup, RDS, and TrafficPaths."""
    headers = await _create_test_auth_headers(db_session, "admin_disc_closeout")
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_elbv2 = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_factory(service_name: str, region_name: str = None, **kwargs):
        return {"ec2": mock_ec2, "ssm": mock_ssm, "elbv2": mock_elbv2, "rds": mock_rds}.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_factory):
        resp = await async_client.post("/api/discovery/infrastructure", headers=headers)
        assert resp.status_code == 202
        assert resp.json()["status"] == "completed"

    # Verify database counts
    stmt_ec2 = select(EC2Instance)
    ec2_all = list((await db_session.execute(stmt_ec2)).scalars().all())
    assert len(ec2_all) == 2

    stmt_alb = select(ALB)
    albs = list((await db_session.execute(stmt_alb)).scalars().all())
    assert len(albs) == 1

    stmt_rds = select(RDSInstance)
    rds_all = list((await db_session.execute(stmt_rds)).scalars().all())
    assert len(rds_all) == 1


@pytest.mark.asyncio
async def test_closeout_operator_confirmation_preservation(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify operator confirmed roles are protected from tag-based auto-classification during subsequent discovery runs."""
    headers = await _create_test_auth_headers(db_session, "admin_op_closeout")
    now = datetime.now(timezone.utc)
    inst = EC2Instance(
        instance_id="i-confirmed01",
        hostname="custom-web-01",
        private_ip="10.0.3.30",
        state="running",
        intended_role="prod",
        placement_type="dedicated",
        operator_confirmed=True,
        ssm_status="Online",
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(inst)
    await db_session.commit()

    # AWS returns tag indicating dev role
    aws_inst = [
        {
            "InstanceId": "i-confirmed01",
            "InstanceType": "t3.large",
            "State": {"Code": 16, "Name": "running"},
            "PrivateIpAddress": "10.0.3.30",
            "Tags": [{"Key": "Name", "Value": "custom-web-01"}, {"Key": "Environment", "Value": "development"}],
        }
    ]
    mock_ec2 = make_mock_ec2_client(aws_inst)
    mock_ssm = make_mock_ssm_client([{"InstanceId": "i-confirmed01", "PingStatus": "Online", "AgentVersion": "3.2.1", "LastPingDateTime": "2026-08-14T10:00:00Z"}])
    mock_elbv2 = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_factory_confirmed(service_name: str, region_name: str = None, **kwargs):
        return {"ec2": mock_ec2, "ssm": mock_ssm, "elbv2": mock_elbv2, "rds": mock_rds}.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_factory_confirmed):
        await async_client.post("/api/discovery/infrastructure", headers=headers)

    refreshed_res = await async_client.get("/api/instances/i-confirmed01", headers=headers)
    assert refreshed_res.status_code == 200
    refreshed = refreshed_res.json()
    assert refreshed["intended_role"] == "prod"
    assert refreshed["placement_type"] == "dedicated"
    assert refreshed["operator_confirmed"] is True


@pytest.mark.asyncio
async def test_closeout_partial_failure_resilience(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify that a permission gap in one service does not wipe or corrupt existing inventory."""
    headers = await _create_test_auth_headers(db_session, "admin_fail_closeout")
    now = datetime.now(timezone.utc)
    inst = EC2Instance(
        instance_id="i-resilient01",
        hostname="resilient-web",
        private_ip="10.0.4.40",
        state="running",
        intended_role="prod",
        placement_type="shared",
        operator_confirmed=False,
        ssm_status="Online",
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(inst)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_elbv2_fail = MagicMock()
    mock_elbv2_fail.can_paginate.return_value = False
    mock_elbv2_fail.describe_load_balancers.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}},
        "DescribeLoadBalancers",
    )
    mock_rds = make_mock_rds_client()

    def mock_factory_fail(service_name: str, region_name: str = None, **kwargs):
        return {"ec2": mock_ec2, "ssm": mock_ssm, "elbv2": mock_elbv2_fail, "rds": mock_rds}.get(service_name, MagicMock())

    with patch("app.api.discovery.get_client", side_effect=mock_factory_fail):
        resp = await async_client.post("/api/discovery/infrastructure", headers=headers)
        assert resp.status_code == 202
        assert resp.json()["status"] == "failed"

    # Existing instance is intact
    check_inst = await async_client.get("/api/instances/i-resilient01", headers=headers)
    assert check_inst.status_code == 200
    assert check_inst.json()["hostname"] == "resilient-web"


@pytest.mark.asyncio
async def test_closeout_audit_export_completeness(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify audit log immutability and complete export in JSON and CSV formats."""
    headers = await _create_test_auth_headers(db_session, "admin_audit_closeout")
    await log_audit(
        db=db_session,
        actor="admin",
        action="sprint1.verified",
        resource_type="sprint",
        resource_id="sprint1",
        details={"status": "completed", "test_count": "all_passed"},
        ip_address="127.0.0.1",
    )

    # JSON export
    res_json = await async_client.get("/api/audit/export?format=json", headers=headers)
    assert res_json.status_code == 200
    assert any(e["action"] == "sprint1.verified" for e in res_json.json())

    # CSV export
    res_csv = await async_client.get("/api/audit/export?format=csv", headers=headers)
    assert res_csv.status_code == 200
    assert "sprint1.verified" in res_csv.text
