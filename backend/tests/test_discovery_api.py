"""Unit tests for WPFleet Discovery Orchestration API and Reconciliation Pipeline."""

from datetime import datetime, timezone
import json
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from botocore.exceptions import ClientError
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.jobs.engine import get_job
from app.jobs.state_machine import JobStatus, JobType, StepStatus
from app.main import app
from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
from app.models.instance import EC2Instance
from app.models.job import Job, JobStep
from app.models.rds import RDSInstance
from datetime import datetime, timezone
from app.api.auth import get_current_user
from app.models.site import Domain, WordPressSite
from app.models.topology import TrafficPath
from app.models.user import User
from app.models.workspace import WorkspaceConfig
from app.api.discovery import (
    DISCOVERY_STEPS,
    derive_apex_domain,
    reconcile_infrastructure,
    run_infrastructure_discovery,
)


# ==============================================================================
# Database Fixtures
# ==============================================================================


@pytest.fixture
async def test_engine():
    """Create an isolated in-memory SQLite async engine for test runs."""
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
async def db_session(session_factory):
    """Provide a direct AsyncSession for test assertions."""
    async with session_factory() as session:
        yield session


@pytest.fixture
async def async_client(session_factory):
    """Provide an AsyncClient with get_db and get_current_user overridden to use the test database."""
    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    async def override_get_current_user():
        now = datetime.now(timezone.utc)
        return User(
            id=1,
            username="admin",
            role="admin",
            is_active=True,
            totp_enabled=False,
            created_at=now,
            updated_at=now,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


# ==============================================================================
# Mock AWS Client Fixtures
# ==============================================================================


def _make_client_error(code: str, message: str = "AWS Error", operation: str = "Op") -> ClientError:
    return ClientError(
        error_response={"Error": {"Code": code, "Message": message}},
        operation_name=operation,
    )


def make_mock_ec2_client():
    client = MagicMock()
    client.can_paginate.return_value = False
    client.describe_instances.return_value = {
        "Reservations": [
            {
                "Instances": [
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
            }
        ]
    }
    return client


def make_mock_ssm_client():
    client = MagicMock()
    client.can_paginate.return_value = False
    client.describe_instance_information.return_value = {
        "InstanceInformationList": [
            {
                "InstanceId": "i-01111111111111111",
                "PingStatus": "Online",
                "AgentVersion": "3.2.1",
                "LastPingDateTime": "2026-08-14T10:00:00Z",
            },
            {
                "InstanceId": "i-02222222222222222",
                "PingStatus": "Online",
                "AgentVersion": "3.2.1",
                "LastPingDateTime": "2026-08-14T10:00:00Z",
            },
        ]
    }
    return client


def make_mock_elbv2_client():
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
                "DBSubnetGroup": {"VpcId": "vpc-0123456789abcdef0"},
                "TagList": [
                    {"Key": "Environment", "Value": "production"},
                    {"Key": "Role", "Value": "prod"},
                ],
            }
        ]
    }
    return client


# ==============================================================================
# Helper Unit Tests
# ==============================================================================


def test_derive_apex_domain():
    assert derive_apex_domain("dev.example.com") == "example.com"
    assert derive_apex_domain("sub.deep.example.co.uk") == "co.uk"
    assert derive_apex_domain("example.com") == "example.com"
    assert derive_apex_domain("localhost") == "localhost"
    assert derive_apex_domain(None) is None


# ==============================================================================
# Discovery Pipeline & Endpoint Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_full_discovery_pipeline_success(async_client: AsyncClient, db_session: AsyncSession):
    """Full discovery run with all services succeeding persists EC2, ALB, RDS, and traffic paths."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(f"Unknown service: {service_name}")

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["job_type"] == "discovery"
        assert data["status"] == "completed"
        assert data["error_message"] is None
        assert len(data["steps"]) == 5

        step_names = [s["step_name"] for s in data["steps"]]
        assert step_names == DISCOVERY_STEPS
        for step in data["steps"]:
            assert step["status"] == "completed"

        # Verify DB records
        res_ec2 = await db_session.execute(select(EC2Instance))
        ec2s = res_ec2.scalars().all()
        assert len(ec2s) == 2

        res_alb = await db_session.execute(select(ALB))
        albs = res_alb.scalars().all()
        assert len(albs) == 1
        assert albs[0].name == "prod-alb"

        res_rds = await db_session.execute(select(RDSInstance))
        rdss = res_rds.scalars().all()
        assert len(rdss) == 1
        assert rdss[0].db_instance_identifier == "wp-prod-mysql"

        res_tp = await db_session.execute(select(TrafficPath))
        tps = res_tp.scalars().all()
        assert len(tps) >= 1
        assert tps[0].domain_name == "mysite.example.com"
        assert tps[0].instance_id == "i-01111111111111111"


@pytest.mark.asyncio
async def test_partial_failure_alb_error_preserves_inventory(
    async_client: AsyncClient, db_session: AsyncSession
):
    """When ALB discovery raises an error, EC2 and RDS succeed, ALB step is marked failed, and prior ALB records remain intact."""
    # Pre-populate existing good ALB and TargetGroup
    now = datetime.now(timezone.utc)
    prior_alb = ALB(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/existing-alb/111",
        name="existing-alb",
        dns_name="existing-alb.amazonaws.com",
        scheme="internet-facing",
        state="active",
        alb_type="application",
        discovered_at=now,
    )
    prior_tg = TargetGroup(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/existing-tg/222",
        name="existing-tg",
        protocol="HTTP",
        port=80,
        discovered_at=now,
    )
    db_session.add(prior_alb)
    db_session.add(prior_tg)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            mock_failing_alb = MagicMock()
            mock_failing_alb.describe_load_balancers.side_effect = _make_client_error(
                "AccessDeniedException", "User not authorized for elbv2:DescribeLoadBalancers"
            )
            mock_failing_alb.can_paginate.return_value = False
            return mock_failing_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(f"Unknown service: {service_name}")

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["status"] == "failed"
        assert data["error_message"] is not None
        assert "enumerate_albs" in data["error_message"]

        # Step checks
        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_ec2"]["status"] == "completed"
        assert steps_by_name["check_ssm"]["status"] == "completed"
        assert steps_by_name["enumerate_albs"]["status"] == "failed"
        assert "AccessDeniedException" in steps_by_name["enumerate_albs"]["log_output"]
        assert steps_by_name["enumerate_rds"]["status"] == "completed"
        assert steps_by_name["reconcile"]["status"] == "completed"

        # Verify EC2 & RDS were persisted
        res_ec2 = await db_session.execute(select(EC2Instance))
        assert len(res_ec2.scalars().all()) == 2

        res_rds = await db_session.execute(select(RDSInstance))
        assert len(res_rds.scalars().all()) == 1

        # Verify prior ALB inventory was NOT erased or modified
        res_alb = await db_session.execute(select(ALB))
        albs = res_alb.scalars().all()
        assert len(albs) == 1
        assert albs[0].name == "existing-alb"


@pytest.mark.asyncio
async def test_partial_failure_ec2_error_preserves_inventory(
    async_client: AsyncClient, db_session: AsyncSession
):
    """When EC2 discovery raises an error, ALB and RDS succeed and prior EC2 records remain intact."""
    now = datetime.now(timezone.utc)
    prior_ec2 = EC2Instance(
        instance_id="i-prior999999999999",
        hostname="prior-host",
        state="running",
        intended_role="prod",
        operator_confirmed=True,
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(prior_ec2)
    await db_session.commit()

    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            mock_failing_ec2 = MagicMock()
            mock_failing_ec2.describe_instances.side_effect = Exception("EC2 describe failure")
            mock_failing_ec2.get_paginator.side_effect = Exception("EC2 paginator failure")
            return mock_failing_ec2
        elif service_name == "ssm":
            return make_mock_ssm_client()
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(f"Unknown service: {service_name}")

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["status"] == "failed"
        assert "enumerate_ec2" in data["error_message"]

        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_ec2"]["status"] == "failed"
        assert steps_by_name["enumerate_albs"]["status"] == "completed"
        assert steps_by_name["enumerate_rds"]["status"] == "completed"

        # Verify prior EC2 record is preserved
        res_ec2 = await db_session.execute(select(EC2Instance))
        ec2s = res_ec2.scalars().all()
        assert len(ec2s) == 1
        assert ec2s[0].instance_id == "i-prior999999999999"

        # Verify ALB and RDS persisted
        res_alb = await db_session.execute(select(ALB))
        assert len(res_alb.scalars().all()) == 1
        res_rds = await db_session.execute(select(RDSInstance))
        assert len(res_rds.scalars().all()) == 1


@pytest.mark.asyncio
async def test_get_discovery_status_and_job_by_id(
    async_client: AsyncClient, db_session: AsyncSession
):
    """GET /api/discovery/infrastructure/status and /jobs/{job_id} return appropriate statuses."""
    # 1. No jobs yet -> 404
    res_empty = await async_client.get("/api/discovery/infrastructure/status")
    assert res_empty.status_code == 404

    # 2. Run discovery
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        post_res = await async_client.post("/api/discovery/infrastructure")
        assert post_res.status_code == 202
        job_id = post_res.json()["id"]

    # 3. GET /api/discovery/infrastructure/status -> 200
    res_status = await async_client.get("/api/discovery/infrastructure/status")
    assert res_status.status_code == 200
    assert res_status.json()["id"] == job_id
    assert res_status.json()["status"] == "completed"

    # 4. GET /api/discovery/infrastructure/jobs/{job_id} -> 200
    res_job = await async_client.get(f"/api/discovery/infrastructure/jobs/{job_id}")
    assert res_job.status_code == 200
    assert res_job.json()["id"] == job_id

    # 5. GET /api/discovery/infrastructure/jobs/99999 -> 404
    res_notfound = await async_client.get("/api/discovery/infrastructure/jobs/99999")
    assert res_notfound.status_code == 404


@pytest.mark.asyncio
async def test_list_discovery_jobs(async_client: AsyncClient, db_session: AsyncSession):
    """GET /api/discovery/infrastructure/jobs lists all discovery jobs."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        res1 = await async_client.post("/api/discovery/infrastructure")
        assert res1.status_code == 202

        res2 = await async_client.post("/api/discovery/infrastructure")
        assert res2.status_code == 202

    list_res = await async_client.get("/api/discovery/infrastructure/jobs")
    assert list_res.status_code == 200
    jobs_list = list_res.json()
    assert len(jobs_list) == 2
    assert jobs_list[0]["id"] == res2.json()["id"]
    assert jobs_list[1]["id"] == res1.json()["id"]


@pytest.mark.asyncio
async def test_discovery_infrastructure_routing(async_client: AsyncClient, db_session: AsyncSession):
    """Endpoints under /api/discovery/infrastructure route correctly."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202
        assert response.json()["job_type"] == "discovery"

        status_res = await async_client.get("/api/discovery/infrastructure/status")
        assert status_res.status_code == 200
        assert status_res.json()["id"] == response.json()["id"]


@pytest.mark.asyncio
async def test_reconcile_infrastructure_direct(db_session: AsyncSession):
    """Direct reconciliation test linking target group targets, ALB rules, and TrafficPaths."""
    now = datetime.now(timezone.utc)

    # 1. Create EC2 Instance
    ec2 = EC2Instance(
        instance_id="i-test123456789",
        hostname="web-test.internal",
        private_ip="10.0.1.50",
        public_ip="54.1.2.3",
        state="running",
        intended_role="prod",
        operator_confirmed=True,
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(ec2)
    await db_session.flush()

    # 2. Create TargetGroup with unmapped target
    tg = TargetGroup(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-test/111",
        name="tg-test",
        protocol="HTTP",
        port=80,
        targets_json=json.dumps([{"id": "i-test123456789", "port": 80, "state": "healthy"}]),
        discovered_at=now,
    )
    db_session.add(tg)
    await db_session.flush()

    # 3. Create ALB, Listener, Rule
    alb = ALB(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/alb-test/222",
        name="alb-test",
        dns_name="alb-test.elb.amazonaws.com",
        scheme="internet-facing",
        state="active",
        alb_type="application",
        discovered_at=now,
    )
    db_session.add(alb)
    await db_session.flush()

    listener = ALBListener(
        alb_id=alb.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/alb-test/222/443",
        port=443,
        protocol="HTTPS",
        default_action_type="forward",
        target_group_arn=tg.arn,
        discovered_at=now,
    )
    db_session.add(listener)
    await db_session.flush()

    rule = ALBRule(
        listener_id=listener.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/alb-test/222/443/r1",
        priority="1",
        conditions_json=json.dumps([{"Field": "host-header", "Values": ["reconcile.example.com"]}]),
        actions_json=json.dumps([{"Type": "forward", "TargetGroupArn": tg.arn}]),
        discovered_at=now,
    )
    db_session.add(rule)

    # 4. Create RDS Instance
    rds = RDSInstance(
        db_instance_identifier="rds-test-db",
        endpoint_address="rds-test.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        status="available",
        intended_role="prod",
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(rds)

    # 5. Create WordPress Site
    site = WordPressSite(
        instance_id=ec2.id,
        site_slug="test-site",
        doc_root="/var/www/html",
        db_host="rds-test.rds.amazonaws.com",
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(site)
    await db_session.commit()

    # Run reconcile
    stats = await reconcile_infrastructure(db_session)
    assert stats["target_groups_updated"] >= 1
    assert stats["traffic_paths_updated"] >= 1

    # Verify TargetGroup updated
    res_tg = await db_session.execute(select(TargetGroup).where(TargetGroup.id == tg.id))
    loaded_tg = res_tg.scalar_one()
    parsed_targets = json.loads(loaded_tg.targets_json)
    assert parsed_targets[0]["ec2_instance_id"] == "i-test123456789"
    assert parsed_targets[0]["ec2_hostname"] == "web-test.internal"
    assert parsed_targets[0]["ec2_private_ip"] == "10.0.1.50"

    # Verify TrafficPath created
    res_tp = await db_session.execute(
        select(TrafficPath).where(TrafficPath.domain_name == "reconcile.example.com")
    )
    tp = res_tp.scalar_one_or_none()
    assert tp is not None
    assert tp.apex_domain == "example.com"
    assert tp.alb_name == "alb-test"
    assert tp.instance_id == "i-test123456789"
    assert tp.instance_private_ip == "10.0.1.50"
    assert tp.doc_root == "/var/www/html"
    assert tp.db_endpoint == "rds-test.rds.amazonaws.com"
    assert tp.path_status == "valid"


@pytest.mark.asyncio
async def test_partial_failure_rds_error_preserves_inventory(
    async_client: AsyncClient, db_session: AsyncSession
):
    """When RDS discovery fails, EC2 and ALB succeed, RDS step fails, and prior RDS records remain intact."""
    now = datetime.now(timezone.utc)
    prior_rds = RDSInstance(
        db_instance_identifier="prior-rds-instance",
        endpoint_address="prior.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        status="available",
        intended_role="prod",
        operator_confirmed=True,
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(prior_rds)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            mock_failing_rds = MagicMock()
            mock_failing_rds.can_paginate.return_value = False
            mock_failing_rds.describe_db_instances.side_effect = Exception("RDS connection timeout")
            return mock_failing_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["status"] == "failed"
        assert "enumerate_rds" in data["error_message"]

        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_ec2"]["status"] == "completed"
        assert steps_by_name["check_ssm"]["status"] == "completed"
        assert steps_by_name["enumerate_albs"]["status"] == "completed"
        assert steps_by_name["enumerate_rds"]["status"] == "failed"
        assert "RDS connection timeout" in steps_by_name["enumerate_rds"]["log_output"]
        assert steps_by_name["reconcile"]["status"] == "completed"

        # Verify prior RDS record preserved
        res_rds = await db_session.execute(select(RDSInstance))
        rdss = res_rds.scalars().all()
        assert len(rdss) == 1
        assert rdss[0].db_instance_identifier == "prior-rds-instance"

        # Verify EC2 and ALB persisted
        res_ec2 = await db_session.execute(select(EC2Instance))
        assert len(res_ec2.scalars().all()) == 2
        res_alb = await db_session.execute(select(ALB))
        assert len(res_alb.scalars().all()) == 1


@pytest.mark.asyncio
async def test_partial_failure_ssm_error_still_persists_ec2(
    async_client: AsyncClient, db_session: AsyncSession
):
    """When SSM discovery fails, EC2 enumeration is still persisted with ssm_status='unknown'."""
    mock_ec2 = make_mock_ec2_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            mock_failing_ssm = MagicMock()
            mock_failing_ssm.can_paginate.return_value = False
            mock_failing_ssm.describe_instance_information.side_effect = Exception("SSM API unreachable")
            return mock_failing_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["status"] == "failed"
        assert "check_ssm" in data["error_message"]

        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_ec2"]["status"] == "completed"
        assert steps_by_name["check_ssm"]["status"] == "failed"
        assert steps_by_name["enumerate_albs"]["status"] == "completed"
        assert steps_by_name["enumerate_rds"]["status"] == "completed"

        # Verify EC2 was still persisted into database
        res_ec2 = await db_session.execute(select(EC2Instance))
        ec2s = res_ec2.scalars().all()
        assert len(ec2s) == 2
        for inst in ec2s:
            assert inst.ssm_status == "unknown"


@pytest.mark.asyncio
async def test_discovery_trigger_with_custom_payload(
    async_client: AsyncClient, db_session: AsyncSession
):
    """POST /api/discovery/infrastructure accepts custom initiated_by and region_name."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    captured_regions = []

    def mock_get_client(service_name: str, **kwargs):
        captured_regions.append(kwargs.get("region_name"))
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        payload = {"initiated_by": "alice_admin", "region_name": "eu-central-1"}
        response = await async_client.post("/api/discovery/infrastructure", json=payload)
        assert response.status_code == 202

        data = response.json()
        assert data["initiated_by"] == "alice_admin"
        assert "eu-central-1" in captured_regions


@pytest.mark.asyncio
async def test_operator_confirmed_role_preserved_during_discovery(
    async_client: AsyncClient, db_session: AsyncSession
):
    """Confirmed roles on EC2 and RDS instances remain untouched during subsequent discovery runs."""
    now = datetime.now(timezone.utc)
    # Pre-populate EC2 and RDS with operator_confirmed=True and custom intended_role
    ec2 = EC2Instance(
        instance_id="i-01111111111111111",
        hostname="custom-confirmed-host",
        state="running",
        intended_role="staging-special",
        operator_confirmed=True,
        discovered_at=now,
        updated_at=now,
    )
    rds = RDSInstance(
        db_instance_identifier="wp-prod-mysql",
        endpoint_address="old-endpoint.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        status="available",
        intended_role="qa-custom",
        operator_confirmed=True,
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(ec2)
    db_session.add(rds)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        # Expire local session cache to read latest state committed by API request
        db_session.expire_all()

        # Verify EC2 intended_role was preserved while hostname was updated
        res_ec2 = await db_session.execute(
            select(EC2Instance).where(EC2Instance.instance_id == "i-01111111111111111")
        )
        loaded_ec2 = res_ec2.scalar_one()
        assert loaded_ec2.intended_role == "staging-special"
        assert loaded_ec2.hostname == "ip-10-0-1-10.us-west-2.compute.internal"

        # Verify RDS intended_role was preserved while endpoint was updated
        res_rds = await db_session.execute(
            select(RDSInstance).where(RDSInstance.db_instance_identifier == "wp-prod-mysql")
        )
        loaded_rds = res_rds.scalar_one()
        assert loaded_rds.intended_role == "qa-custom"
        assert loaded_rds.endpoint_address == "wp-prod-mysql.c123456789.us-west-2.rds.amazonaws.com"


@pytest.mark.asyncio
async def test_missing_instance_marked_terminated_during_discovery(
    async_client: AsyncClient, db_session: AsyncSession
):
    """An instance in DB missing from new discovery results is marked 'terminated', never deleted."""
    now = datetime.now(timezone.utc)
    old_ec2 = EC2Instance(
        instance_id="i-missingfromaws999",
        hostname="old-host.internal",
        state="running",
        intended_role="prod",
        operator_confirmed=False,
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(old_ec2)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        # Expire local session cache to read latest state committed by API request
        db_session.expire_all()

        # Verify old instance is marked 'terminated' and still exists in DB
        res_old = await db_session.execute(
            select(EC2Instance).where(EC2Instance.instance_id == "i-missingfromaws999")
        )
        loaded_old = res_old.scalar_one_or_none()
        assert loaded_old is not None
        assert loaded_old.state == "terminated"

        # Total instances = 2 new + 1 terminated = 3
        res_all = await db_session.execute(select(EC2Instance))
        assert len(res_all.scalars().all()) == 3


@pytest.mark.asyncio
async def test_workspace_region_mismatch_with_env_uses_workspace_region(
    async_client: AsyncClient, db_session: AsyncSession
):
    """WorkspaceConfig.aws_region is the single region authority overriding env AWS_REGION."""
    now = datetime.now(timezone.utc)
    ws_config = WorkspaceConfig(
        aws_account_id="123456789012",
        aws_region="us-east-1",
        is_configured=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(ws_config)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    captured_kwargs = []

    def mock_get_client(service_name: str, **kwargs):
        captured_kwargs.append({"service": service_name, **kwargs})
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "completed"

        # Verify all clients were requested with workspace_region="us-east-1" and region_name="us-east-1"
        assert len(captured_kwargs) >= 4
        for call_info in captured_kwargs:
            assert call_info.get("workspace_region") == "us-east-1"
            assert call_info.get("region_name") == "us-east-1"


@pytest.mark.asyncio
async def test_workspace_region_fallback_to_settings_aws_region(
    async_client: AsyncClient, db_session: AsyncSession
):
    """When no WorkspaceConfig exists, discovery falls back to settings.AWS_REGION."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    captured_kwargs = []

    def mock_get_client(service_name: str, **kwargs):
        captured_kwargs.append({"service": service_name, **kwargs})
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "completed"

        # Verify fallback to default settings region (us-west-2)
        assert len(captured_kwargs) >= 4
        for call_info in captured_kwargs:
            assert call_info.get("workspace_region") == "us-west-2"
            assert call_info.get("region_name") == "us-west-2"


@pytest.mark.asyncio
async def test_client_construction_exception_fails_job_without_stranding(
    async_client: AsyncClient, db_session: AsyncSession
):
    """Client construction exception marks job failed with error_message and never leaves job in running."""
    now = datetime.now(timezone.utc)
    ws_config = WorkspaceConfig(
        aws_account_id="123456789012",
        aws_region="us-east-1",
        is_configured=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(ws_config)
    await db_session.commit()

    def failing_get_client(service_name: str, **kwargs):
        raise RuntimeError("Boto3 credential provider crashed during client init")

    with patch("app.api.discovery.get_client", side_effect=failing_get_client):
        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "failed"
        assert "AWS client construction failed" in data["error_message"]
        assert "Boto3 credential provider crashed" in data["error_message"]

        # Expire local session cache to read latest state committed by API request
        db_session.expire_all()

        job_id = data["id"]
        loaded_job = await get_job(db_session, job_id)
        assert loaded_job is not None
        assert loaded_job.status == "failed"
        assert loaded_job.error_message is not None
        assert "Boto3 credential provider crashed" in loaded_job.error_message

        # Assert no steps are left in pending or running
        for step in loaded_job.steps:
            assert step.status == "failed"
            assert "Boto3 credential provider crashed" in (step.log_output or "")


@pytest.mark.asyncio
async def test_region_boundary_error_fails_job_without_stranding(
    async_client: AsyncClient, db_session: AsyncSession
):
    """Triggering discovery with unauthorized region boundary override fails cleanly without stranding job."""
    now = datetime.now(timezone.utc)
    ws_config = WorkspaceConfig(
        aws_account_id="123456789012",
        aws_region="us-east-1",
        is_configured=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(ws_config)
    await db_session.commit()

    # Pass region_name="us-west-2" which violates workspace configured region "us-east-1"
    payload = {"region_name": "us-west-2"}
    response = await async_client.post("/api/discovery/infrastructure", json=payload)
    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "failed"
    assert "violates region boundary guard" in data["error_message"]
    assert "us-west-2" in data["error_message"]
    assert "us-east-1" in data["error_message"]

    # Verify DB state: job is FAILED, not RUNNING
    db_session.expire_all()
    job_id = data["id"]
    loaded_job = await get_job(db_session, job_id)
    assert loaded_job is not None
    assert loaded_job.status == "failed"
    assert "violates region boundary guard" in loaded_job.error_message
    for step in loaded_job.steps:
        assert step.status == "failed"


@pytest.mark.asyncio
async def test_discovery_permission_gap_on_listener_certs_completes_with_gap_recorded(
    async_client: AsyncClient, db_session: AsyncSession
):
    """A discovery run where only describe_listener_certificates is denied ends completed with 1 gap recorded and ALB/listeners persisted."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()
    mock_rds = make_mock_rds_client()

    # Set describe_listener_certificates to fail with AccessDeniedException
    mock_alb.describe_listener_certificates.side_effect = _make_client_error(
        "AccessDeniedException",
        "User is not authorized to perform: elasticloadbalancing:DescribeListenerCertificates on resource: arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/prod-alb/50dc6c495c0c9188/443",
        "DescribeListenerCertificates",
    )

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["job_type"] == "discovery"
        # Idempotency / R17 contract: Job ends completed despite permission gap on sub-resource
        assert data["status"] == "completed"
        assert data["error_message"] is None

        # Verify steps
        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_albs"]["status"] == "completed"
        assert "Permission gap(s) encountered" in steps_by_name["enumerate_albs"]["log_output"]
        assert "DescribeListenerCertificates" in steps_by_name["enumerate_albs"]["log_output"]

        # Verify permission_gaps structured data
        assert len(data["permission_gaps"]) == 1
        gap = data["permission_gaps"][0]
        assert gap["service"] == "elasticloadbalancing"
        assert gap["action"] == "DescribeListenerCertificates"
        assert gap["error_code"] == "AccessDeniedException"
        assert "arn:aws:elasticloadbalancing" in gap["resource_arn"]
        assert gap["required_iam_action"] == "elasticloadbalancing:DescribeListenerCertificates"
        assert "elasticloadbalancing:DescribeListenerCertificates" in gap["required_iam_policy"]
        assert data["permission_gaps_json"] is not None

        # Verify DB records: ALB, Listener, Rules, Target Group, EC2, RDS all persisted
        db_session.expire_all()
        res_alb = await db_session.execute(select(ALB))
        albs = res_alb.scalars().all()
        assert len(albs) == 1
        assert albs[0].name == "prod-alb"

        res_listeners = await db_session.execute(select(ALBListener))
        listeners = res_listeners.scalars().all()
        assert len(listeners) == 1
        assert listeners[0].port == 443

        res_rules = await db_session.execute(select(ALBRule))
        assert len(res_rules.scalars().all()) == 1

        res_tg = await db_session.execute(select(TargetGroup))
        assert len(res_tg.scalars().all()) == 1

        res_ec2 = await db_session.execute(select(EC2Instance))
        assert len(res_ec2.scalars().all()) == 2

        res_rds = await db_session.execute(select(RDSInstance))
        assert len(res_rds.scalars().all()) == 1

        # Verify Job in DB
        loaded_job = await get_job(db_session, data["id"])
        assert loaded_job is not None
        assert loaded_job.status == "completed"
        assert len(loaded_job.permission_gaps) == 1


@pytest.mark.asyncio
async def test_discovery_describe_load_balancers_denied_fails_step_and_preserves_inventory(
    async_client: AsyncClient, db_session: AsyncSession
):
    """A discovery run where describe_load_balancers itself is denied marks step failed, preserves prior inventory, and records gap."""
    now = datetime.now(timezone.utc)
    prior_alb = ALB(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/existing-alb/777",
        name="existing-alb",
        dns_name="existing-alb.amazonaws.com",
        scheme="internet-facing",
        state="active",
        alb_type="application",
        discovered_at=now,
    )
    db_session.add(prior_alb)
    await db_session.commit()

    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_rds = make_mock_rds_client()

    mock_failing_alb = MagicMock()
    mock_failing_alb.can_paginate.return_value = False
    mock_failing_alb.describe_load_balancers.side_effect = _make_client_error(
        "AccessDenied",
        "User: arn:aws:iam::123456789012:user/wpfleet is not authorized to perform: elasticloadbalancing:DescribeLoadBalancers",
        "DescribeLoadBalancers",
    )

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_failing_alb
        elif service_name == "rds":
            return mock_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert data["status"] == "failed"
        assert "enumerate_albs" in data["error_message"]

        steps_by_name = {s["step_name"]: s for s in data["steps"]}
        assert steps_by_name["enumerate_albs"]["status"] == "failed"
        assert "AccessDenied" in steps_by_name["enumerate_albs"]["log_output"]

        # Permission gap is recorded in the job's gaps list
        assert len(data["permission_gaps"]) >= 1
        alb_gap = next((g for g in data["permission_gaps"] if g["action"] == "DescribeLoadBalancers"), None)
        assert alb_gap is not None
        assert alb_gap["service"] == "elasticloadbalancing"
        assert alb_gap["error_code"] == "AccessDenied"
        assert alb_gap["required_iam_action"] == "elasticloadbalancing:DescribeLoadBalancers"

        # Verify prior ALB inventory was preserved
        db_session.expire_all()
        res_alb = await db_session.execute(select(ALB))
        albs = res_alb.scalars().all()
        assert len(albs) == 1
        assert albs[0].name == "existing-alb"


@pytest.mark.asyncio
async def test_discovery_permission_gaps_accumulate_across_services(
    async_client: AsyncClient, db_session: AsyncSession
):
    """Permission gaps across multiple AWS services (ELBv2 and RDS) accumulate in the job's permission_gaps list."""
    mock_ec2 = make_mock_ec2_client()
    mock_ssm = make_mock_ssm_client()
    mock_alb = make_mock_elbv2_client()

    # ELBv2 gap on listener certs
    mock_alb.describe_listener_certificates.side_effect = _make_client_error(
        "AccessDeniedException",
        "User is not authorized to perform: elasticloadbalancing:DescribeListenerCertificates",
        "DescribeListenerCertificates",
    )

    # RDS gap on describe_db_instances
    mock_failing_rds = MagicMock()
    mock_failing_rds.can_paginate.return_value = False
    mock_failing_rds.describe_db_instances.side_effect = _make_client_error(
        "AccessDenied",
        "User is not authorized to perform: rds:DescribeDBInstances",
        "DescribeDBInstances",
    )

    def mock_get_client(service_name: str, **kwargs):
        if service_name == "ec2":
            return mock_ec2
        elif service_name == "ssm":
            return mock_ssm
        elif service_name in ("elbv2", "alb"):
            return mock_alb
        elif service_name == "rds":
            return mock_failing_rds
        raise ValueError(service_name)

    with patch("app.api.discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.aws_client.get_client", side_effect=mock_get_client), \
         patch("app.services.ec2_discovery.get_client", side_effect=mock_get_client), \
         patch("app.services.alb_discovery.get_client", side_effect=mock_get_client):

        response = await async_client.post("/api/discovery/infrastructure")
        assert response.status_code == 202

        data = response.json()
        assert len(data["permission_gaps"]) >= 2

        services = {g["service"] for g in data["permission_gaps"]}
        assert "elasticloadbalancing" in services
        assert "rds" in services

        actions = {g["action"] for g in data["permission_gaps"]}
        assert "DescribeListenerCertificates" in actions
        assert "DescribeDBInstances" in actions



