"""Unit tests for EC2 and SSM discovery service."""
from datetime import datetime, timezone
import json
import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.instance import EC2Instance
from app.services.ec2_discovery import (
    _fetch_raw_ec2_instances,
    _fetch_raw_ssm_information,
    _parse_instance_record,
    classify_intended_role,
    discover_ec2_instances,
    parse_tags_dict,
)


@pytest.fixture
async def async_engine():
    """Create an in-memory SQLite async engine with foreign keys enabled."""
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
async def db_session(async_engine):
    """Provide a transactional AsyncSession for test cases."""
    session_factory = async_sessionmaker(
        bind=async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    async with session_factory() as session:
        yield session


# ---------------------------------------------------------------------------
# Canned JSON / Mock Fixtures
# ---------------------------------------------------------------------------

CANNED_PROD_INSTANCE = {
    "InstanceId": "i-01111111111111111",
    "InstanceType": "t3.large",
    "State": {"Code": 16, "Name": "running"},
    "PrivateDnsName": "ip-10-0-1-10.us-west-2.compute.internal",
    "PrivateIpAddress": "10.0.1.10",
    "PublicDnsName": "ec2-54-200-1-10.us-west-2.compute.amazonaws.com",
    "PublicIpAddress": "54.200.1.10",
    "VpcId": "vpc-0aaaaaaaaaaaaaaaa",
    "SubnetId": "subnet-0aaaaaaaaaaaaaaaa",
    "Tags": [
        {"Key": "Name", "Value": "wp-prod-host01"},
        {"Key": "Environment", "Value": "production"},
        {"Key": "Role", "Value": "web-server"},
    ],
}

CANNED_DEV_INSTANCE = {
    "InstanceId": "i-02222222222222222",
    "InstanceType": "t3.medium",
    "State": {"Code": 16, "Name": "running"},
    "PrivateDnsName": "ip-10-0-2-20.us-west-2.compute.internal",
    "PrivateIpAddress": "10.0.2.20",
    "PublicDnsName": "",
    "PublicIpAddress": None,
    "VpcId": "vpc-0aaaaaaaaaaaaaaaa",
    "SubnetId": "subnet-0bbbbbbbbbbbbbbbb",
    "Tags": [
        {"Key": "Name", "Value": "wp-dev-host01"},
        {"Key": "Environment", "Value": "dev"},
        {"Key": "Stage", "Value": "staging"},
    ],
}

CANNED_AMBIGUOUS_INSTANCE = {
    "InstanceId": "i-03333333333333333",
    "InstanceType": "t3.small",
    "State": {"Code": 80, "Name": "stopped"},
    "PrivateDnsName": "ip-10-0-3-30.us-west-2.compute.internal",
    "PrivateIpAddress": "10.0.3.30",
    "PublicDnsName": "",
    "PublicIpAddress": None,
    "VpcId": "vpc-0aaaaaaaaaaaaaaaa",
    "SubnetId": "subnet-0cccccccccccccccc",
    "Tags": [
        {"Key": "Name", "Value": "generic-worker"},
        {"Key": "Department", "Value": "Operations"},
    ],
}

CANNED_TERMINATED_INSTANCE = {
    "InstanceId": "i-04444444444444444",
    "InstanceType": "t3.micro",
    "State": {"Code": 48, "Name": "terminated"},
    "PrivateDnsName": "",
    "PrivateIpAddress": None,
    "VpcId": "vpc-0aaaaaaaaaaaaaaaa",
    "SubnetId": "subnet-0aaaaaaaaaaaaaaaa",
    "Tags": [{"Key": "Name", "Value": "old-terminated-host"}],
}

CANNED_SSM_INFO_LIST = [
    {
        "InstanceId": "i-01111111111111111",
        "PingStatus": "Online",
        "AgentVersion": "3.2.1234.0",
        "IsLatestVersion": True,
        "PlatformType": "Linux",
        "PlatformName": "Amazon Linux",
        "PlatformVersion": "2023.4.20240401",
        "ResourceType": "EC2Instance",
        "IPAddress": "10.0.1.10",
        "LastPingDateTime": "2026-08-14T10:00:00Z",
    },
    {
        "InstanceId": "i-02222222222222222",
        "PingStatus": "ConnectionLost",
        "AgentVersion": "3.1.999.0",
        "IsLatestVersion": False,
        "PlatformType": "Linux",
        "PlatformName": "Ubuntu",
        "PlatformVersion": "22.04",
        "ResourceType": "EC2Instance",
        "IPAddress": "10.0.2.20",
        "LastPingDateTime": "2026-08-13T18:00:00Z",
    },
]


class MockEC2Client:
    """Mock EC2 client providing describe_instances."""

    def __init__(self, instances=None, pages=None):
        self.instances = instances if instances is not None else [
            CANNED_PROD_INSTANCE,
            CANNED_DEV_INSTANCE,
            CANNED_AMBIGUOUS_INSTANCE,
            CANNED_TERMINATED_INSTANCE,
        ]
        self.pages = pages

    def describe_instances(self, **kwargs):
        if self.pages:
            token = kwargs.get("NextToken", 0)
            if isinstance(token, int) and token < len(self.pages):
                page_data = self.pages[token]
                next_token = token + 1 if token + 1 < len(self.pages) else None
                res = {"Reservations": [{"Instances": page_data}]}
                if next_token is not None:
                    res["NextToken"] = next_token
                return res
            return {"Reservations": []}

        return {
            "Reservations": [
                {"Instances": self.instances}
            ]
        }


class MockSSMClient:
    """Mock SSM client providing describe_instance_information."""

    def __init__(self, items=None, pages=None):
        self.items = items if items is not None else CANNED_SSM_INFO_LIST
        self.pages = pages

    def describe_instance_information(self, **kwargs):
        if self.pages:
            token = kwargs.get("NextToken", 0)
            if isinstance(token, int) and token < len(self.pages):
                page_data = self.pages[token]
                next_token = token + 1 if token + 1 < len(self.pages) else None
                res = {"InstanceInformationList": page_data}
                if next_token is not None:
                    res["NextToken"] = next_token
                return res
            return {"InstanceInformationList": []}

        return {"InstanceInformationList": self.items}


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------

def test_parse_tags_dict():
    """Verify parse_tags_dict handles dicts, AWS lists, and empty structures."""
    assert parse_tags_dict({"Environment": "prod", "Name": "wp-1"}) == {
        "Environment": "prod",
        "Name": "wp-1",
    }
    assert parse_tags_dict([
        {"Key": "Environment", "Value": "dev"},
        {"Key": "Role", "Value": "web"},
    ]) == {"Environment": "dev", "Role": "web"}
    assert parse_tags_dict([]) == {}
    assert parse_tags_dict({}) == {}
    assert parse_tags_dict(None) == {}


@pytest.mark.parametrize(
    "tags,expected_role",
    [
        # Prod signals
        ({"Environment": "production"}, "prod"),
        ({"Environment": "prod"}, "prod"),
        ({"Role": "prod-web"}, "prod"),
        ({"Stage": "live"}, "prod"),
        ({"Name": "wp-prod-01"}, "prod"),
        ({"env": "prd"}, "prod"),
        ({"Stage": "master"}, "prod"),
        ([{"Key": "Environment", "Value": "prod"}], "prod"),
        # Dev signals
        ({"Environment": "dev"}, "dev"),
        ({"Environment": "development"}, "dev"),
        ({"Role": "dev-wordpress"}, "dev"),
        ({"Stage": "staging"}, "dev"),
        ({"Name": "sonicarts-dev"}, "dev"),
        ({"env": "test"}, "dev"),
        ({"Stage": "qa"}, "dev"),
        ({"Role": "sandbox"}, "dev"),
        ({"Environment": "non-prod"}, "dev"),
        ({"Environment": "nonprod"}, "dev"),
        ([{"Key": "Name", "Value": "wpfleet-staging-app"}], "dev"),
        # Ambiguous / Conflicting signals -> unknown
        ({"Environment": "prod", "Role": "dev"}, "unknown"),
        ({"Name": "dev-to-prod-sync"}, "unknown"),
        ({"Environment": "dev", "Name": "wp-prod-box"}, "unknown"),
        ({"Name": "random-server", "Department": "IT"}, "unknown"),
        ({"Tier": "database"}, "unknown"),
        ({}, "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_intended_role_heuristics(tags, expected_role):
    """Verify tag heuristic classifies dev/prod tags and falls back to 'unknown' on ambiguous tags."""
    assert classify_intended_role(tags) == expected_role


def test_parse_instance_record_attributes():
    """Verify parse_instance_record correctly parses all instance attributes."""
    ssm_info = CANNED_SSM_INFO_LIST[0]
    parsed = _parse_instance_record(CANNED_PROD_INSTANCE, ssm_info)

    assert parsed["instance_id"] == "i-01111111111111111"
    assert parsed["hostname"] == "ip-10-0-1-10.us-west-2.compute.internal"
    assert parsed["private_ip"] == "10.0.1.10"
    assert parsed["public_ip"] == "54.200.1.10"
    assert parsed["vpc_id"] == "vpc-0aaaaaaaaaaaaaaaa"
    assert parsed["subnet_id"] == "subnet-0aaaaaaaaaaaaaaaa"
    assert parsed["instance_type"] == "t3.large"
    assert parsed["state"] == "running"
    assert parsed["intended_role"] == "prod"
    assert parsed["placement_type"] == "shared"
    assert parsed["ssm_status"] == "online"
    assert parsed["ssm_agent_version"] == "3.2.1234.0"
    assert isinstance(parsed["ssm_last_seen"], datetime)
    assert parsed["ssm_last_seen"].tzinfo == timezone.utc

    tags_dict = json.loads(parsed["tags_json"])
    assert tags_dict["Environment"] == "production"
    assert tags_dict["Name"] == "wp-prod-host01"


def test_parse_instance_record_missing_ssm():
    """Verify instance parsing when SSM info is absent."""
    parsed = _parse_instance_record(CANNED_AMBIGUOUS_INSTANCE, None)

    assert parsed["instance_id"] == "i-03333333333333333"
    assert parsed["hostname"] == "ip-10-0-3-30.us-west-2.compute.internal"
    assert parsed["private_ip"] == "10.0.3.30"
    assert parsed["public_ip"] is None
    assert parsed["state"] == "stopped"
    assert parsed["intended_role"] == "unknown"
    assert parsed["ssm_status"] == "unknown"
    assert parsed["ssm_agent_version"] is None
    assert parsed["ssm_last_seen"] is None


@pytest.mark.asyncio
async def test_first_discovery_run_creates_instances(db_session: AsyncSession):
    """Verify first discovery run inserts records with operator_confirmed=False and merged SSM status."""
    ec2_client = MockEC2Client()
    ssm_client = MockSSMClient()

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    # 3 non-terminated instances discovered (terminated instance skipped)
    assert len(instances) == 3
    inst_by_id = {i.instance_id: i for i in instances}

    # Prod instance
    prod_inst = inst_by_id["i-01111111111111111"]
    assert prod_inst.operator_confirmed is False
    assert prod_inst.intended_role == "prod"
    assert prod_inst.ssm_status == "online"
    assert prod_inst.ssm_agent_version == "3.2.1234.0"
    assert prod_inst.state == "running"
    assert prod_inst.placement_type == "shared"

    # Dev instance
    dev_inst = inst_by_id["i-02222222222222222"]
    assert dev_inst.operator_confirmed is False
    assert dev_inst.intended_role == "dev"
    assert dev_inst.ssm_status == "offline"  # ConnectionLost -> offline
    assert dev_inst.ssm_agent_version == "3.1.999.0"
    assert dev_inst.state == "running"

    # Ambiguous instance (not in SSM)
    amb_inst = inst_by_id["i-03333333333333333"]
    assert amb_inst.operator_confirmed is False
    assert amb_inst.intended_role == "unknown"
    assert amb_inst.ssm_status == "unknown"
    assert amb_inst.ssm_agent_version is None
    assert amb_inst.state == "stopped"


@pytest.mark.asyncio
async def test_second_discovery_run_preserves_confirmed_role(db_session: AsyncSession):
    """Verify second discovery run preserves operator_confirmed=True role while updating runtime attributes."""
    # Seed DB with an operator-confirmed instance whose role is confirmed as 'dev'
    now_utc = datetime.now(timezone.utc)
    seeded = EC2Instance(
        instance_id="i-01111111111111111",
        hostname="old-hostname.internal",
        private_ip="10.0.1.99",
        public_ip="54.200.1.99",
        vpc_id="vpc-old",
        subnet_id="subnet-old",
        instance_type="t3.small",
        state="stopped",
        intended_role="dev",  # Confirmed by operator as dev
        placement_type="shared",
        operator_confirmed=True,  # Confirmed!
        ssm_status="unknown",
        tags_json=json.dumps({"Name": "old-name"}),
        discovered_at=now_utc,
        updated_at=now_utc,
    )
    db_session.add(seeded)
    await db_session.commit()

    # AWS returns CANNED_PROD_INSTANCE (which has tags indicating 'production')
    ec2_client = MockEC2Client(instances=[CANNED_PROD_INSTANCE])
    ssm_client = MockSSMClient(items=CANNED_SSM_INFO_LIST)

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    inst = next(i for i in instances if i.instance_id == "i-01111111111111111")
    # Confirmed role MUST be preserved as 'dev', NOT overwritten to 'prod'
    assert inst.intended_role == "dev"
    assert inst.operator_confirmed is True

    # Runtime attributes MUST be updated from AWS results
    assert inst.hostname == "ip-10-0-1-10.us-west-2.compute.internal"
    assert inst.private_ip == "10.0.1.10"
    assert inst.public_ip == "54.200.1.10"
    assert inst.vpc_id == "vpc-0aaaaaaaaaaaaaaaa"
    assert inst.subnet_id == "subnet-0aaaaaaaaaaaaaaaa"
    assert inst.instance_type == "t3.large"
    assert inst.state == "running"
    assert inst.ssm_status == "online"
    assert inst.ssm_agent_version == "3.2.1234.0"


@pytest.mark.asyncio
async def test_unconfirmed_instance_updates_role_on_tag_change(db_session: AsyncSession):
    """Verify unconfirmed instance (operator_confirmed=False) updates its role when AWS tags change."""
    now_utc = datetime.now(timezone.utc)
    seeded = EC2Instance(
        instance_id="i-01111111111111111",
        hostname="old-hostname.internal",
        private_ip="10.0.1.10",
        state="running",
        intended_role="unknown",  # Unconfirmed
        placement_type="shared",
        operator_confirmed=False,
        ssm_status="unknown",
        discovered_at=now_utc,
        updated_at=now_utc,
    )
    db_session.add(seeded)
    await db_session.commit()

    # AWS returns CANNED_PROD_INSTANCE (tags indicate 'production')
    ec2_client = MockEC2Client(instances=[CANNED_PROD_INSTANCE])
    ssm_client = MockSSMClient(items=[])

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    inst = next(i for i in instances if i.instance_id == "i-01111111111111111")
    assert inst.operator_confirmed is False
    assert inst.intended_role == "prod"


@pytest.mark.asyncio
async def test_missing_instance_marked_terminated_not_deleted(db_session: AsyncSession):
    """Verify instances in DB but missing from AWS discovery results are marked state='terminated', NEVER deleted."""
    now_utc = datetime.now(timezone.utc)
    inst_active = EC2Instance(
        instance_id="i-01111111111111111",
        state="running",
        intended_role="prod",
        operator_confirmed=True,
        ssm_status="online",
        discovered_at=now_utc,
        updated_at=now_utc,
    )
    inst_missing = EC2Instance(
        instance_id="i-09999999999999999",  # Missing from AWS
        state="running",
        intended_role="dev",
        operator_confirmed=True,
        ssm_status="offline",
        discovered_at=now_utc,
        updated_at=now_utc,
    )
    db_session.add_all([inst_active, inst_missing])
    await db_session.commit()

    # AWS only returns inst_active
    ec2_client = MockEC2Client(instances=[CANNED_PROD_INSTANCE])
    ssm_client = MockSSMClient(items=CANNED_SSM_INFO_LIST)

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    # Check database contents directly
    result = await db_session.execute(select(EC2Instance))
    all_db_instances = {i.instance_id: i for i in result.scalars().all()}

    assert len(all_db_instances) == 2
    assert "i-09999999999999999" in all_db_instances
    missing_db_inst = all_db_instances["i-09999999999999999"]
    assert missing_db_inst.state == "terminated"  # Marked terminated!
    assert missing_db_inst.intended_role == "dev"  # Confirmed role preserved!
    assert missing_db_inst.operator_confirmed is True


@pytest.mark.asyncio
async def test_terminated_instance_in_aws_skipped_during_discovery(db_session: AsyncSession):
    """Verify instances with State.Name == 'terminated' in AWS describe_instances are skipped."""
    ec2_client = MockEC2Client(instances=[CANNED_TERMINATED_INSTANCE])
    ssm_client = MockSSMClient(items=[])

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    assert len(instances) == 0


@pytest.mark.asyncio
async def test_paginated_ec2_and_ssm_discovery(db_session: AsyncSession):
    """Verify pagination is handled across multiple pages of EC2 and SSM responses."""
    page1_ec2 = [CANNED_PROD_INSTANCE]
    page2_ec2 = [CANNED_DEV_INSTANCE]
    page3_ec2 = [CANNED_AMBIGUOUS_INSTANCE]

    page1_ssm = [CANNED_SSM_INFO_LIST[0]]
    page2_ssm = [CANNED_SSM_INFO_LIST[1]]

    ec2_client = MockEC2Client(pages=[page1_ec2, page2_ec2, page3_ec2])
    ssm_client = MockSSMClient(pages=[page1_ssm, page2_ssm])

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    assert len(instances) == 3
    inst_by_id = {i.instance_id: i for i in instances}
    assert "i-01111111111111111" in inst_by_id
    assert "i-02222222222222222" in inst_by_id
    assert "i-03333333333333333" in inst_by_id


@pytest.mark.asyncio
async def test_ssm_permission_gap_gracefully_handled(db_session: AsyncSession):
    """Verify when SSM returns a permission gap marker, discovery succeeds with ssm_status='unknown'."""
    class MockGapSSMClient:
        def describe_instance_information(self, **kwargs):
            return {
                "permission_gap": True,
                "error_code": "AccessDeniedException",
                "message": "User is not authorized to perform ssm:DescribeInstanceInformation",
            }

    ec2_client = MockEC2Client(instances=[CANNED_PROD_INSTANCE])
    ssm_client = MockGapSSMClient()

    instances = await discover_ec2_instances(
        ec2_client=ec2_client,
        ssm_client=ssm_client,
        db_session=db_session,
    )

    assert len(instances) == 1
    inst = instances[0]
    assert inst.instance_id == "i-01111111111111111"
    assert inst.ssm_status == "unknown"
    assert inst.ssm_agent_version is None
    assert inst.ssm_last_seen is None
