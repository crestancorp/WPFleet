"""Unit tests for Amazon RDS discovery service (Task 16).

Tests parsing of RDS metadata, role classification heuristics, database persistence,
and verifies that PRD §9.3 read-only connection guard is strictly respected.
"""

import ast
import asyncio
from datetime import datetime, timezone
import inspect
from pathlib import Path
import socket
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.rds import RDSInstance
from app.services.rds_discovery import (
    classify_rds_intended_role,
    discover_rds_instances,
    fetch_rds_instances,
    parse_rds_instance,
)

# ---------------------------------------------------------------------------
# Canned RDS JSON Fixtures (Realistic boto3 describe_db_instances responses)
# ---------------------------------------------------------------------------

SAMPLE_RDS_PROD = {
    "DBInstanceIdentifier": "wp-prod-mysql-01",
    "DBInstanceClass": "db.m6g.xlarge",
    "Engine": "mysql",
    "DBInstanceStatus": "available",
    "MasterUsername": "wp_fleet_admin",
    "DBName": "wordpress_prod",
    "Endpoint": {
        "Address": "wp-prod-mysql-01.c12345678901.us-west-2.rds.amazonaws.com",
        "Port": 3306,
        "HostedZoneId": "Z2GEXAMPLENNNN",
    },
    "AllocatedStorage": 100,
    "AvailabilityZone": "us-west-2a",
    "DBSubnetGroup": {
        "DBSubnetGroupName": "wp-prod-subnetgroup",
        "DBSubnetGroupDescription": "Subnet group for prod RDS",
        "VpcId": "vpc-0a1b2c3d4e5f60001",
        "SubnetGroupStatus": "Complete",
    },
    "EngineVersion": "8.0.35",
    "MultiAZ": True,
    "PubliclyAccessible": False,
    "StorageType": "gp3",
    "TagList": [
        {"Key": "Environment", "Value": "Production"},
        {"Key": "Project", "Value": "WPFleet"},
        {"Key": "Owner", "Value": "FleetOps"},
    ],
}

SAMPLE_RDS_DEV = {
    "DBInstanceIdentifier": "wp-staging-aurora",
    "DBInstanceClass": "db.r6g.large",
    "Engine": "aurora-mysql",
    "DBInstanceStatus": "available",
    "MasterUsername": "master_dev",
    "DBName": "wp_staging",
    "Endpoint": {
        "Address": "wp-staging-aurora.cluster-c12345678901.us-west-2.rds.amazonaws.com",
        "Port": 3306,
    },
    "DBSubnetGroup": {
        "DBSubnetGroupName": "wp-dev-subnetgroup",
        "VpcId": "vpc-0a1b2c3d4e5f60002",
    },
    "EngineVersion": "8.0.mysql_aurora.3.04.0",
    "MultiAZ": False,
    "TagList": [
        {"Key": "env", "Value": "staging"},
        {"Key": "Role", "Value": "development"},
    ],
}

SAMPLE_RDS_UNCLASSIFIED = {
    "DBInstanceIdentifier": "analytics-data-store",
    "DBInstanceClass": "db.t4g.medium",
    "Engine": "postgres",
    "DBInstanceStatus": "stopped",
    "MasterUsername": "analytics_user",
    "DBName": "warehouse",
    "Endpoint": {
        "Address": "analytics-data-store.c12345678901.us-west-2.rds.amazonaws.com",
        "Port": 5432,
    },
    "DBSubnetGroup": {
        "VpcId": "vpc-09998887776655443",
    },
    "EngineVersion": "15.4",
    "TagList": [
        {"Key": "Department", "Value": "BI"},
    ],
}

SAMPLE_RDS_CREATING_NO_ENDPOINT = {
    "DBInstanceIdentifier": "wp-new-instance",
    "DBInstanceClass": "db.t3.micro",
    "Engine": "mysql",
    "DBInstanceStatus": "creating",
    "MasterUsername": "admin",
    "DBName": None,
    "Endpoint": None,
    "DBSubnetGroup": None,
    "EngineVersion": "8.0.32",
    "TagList": [],
}


# ---------------------------------------------------------------------------
# Database Fixtures
# ---------------------------------------------------------------------------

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
# Tests: Metadata Parsing
# ---------------------------------------------------------------------------

def test_parse_rds_instance_full_metadata():
    """Verify parse_rds_instance extracts all expected fields correctly."""
    parsed = parse_rds_instance(SAMPLE_RDS_PROD)
    assert parsed["db_instance_identifier"] == "wp-prod-mysql-01"
    assert parsed["endpoint_address"] == "wp-prod-mysql-01.c12345678901.us-west-2.rds.amazonaws.com"
    assert parsed["port"] == 3306
    assert parsed["engine"] == "mysql"
    assert parsed["engine_version"] == "8.0.35"
    assert parsed["db_instance_class"] == "db.m6g.xlarge"
    assert parsed["db_name"] == "wordpress_prod"
    assert parsed["master_username"] == "wp_fleet_admin"
    assert parsed["status"] == "available"
    assert parsed["vpc_id"] == "vpc-0a1b2c3d4e5f60001"
    assert parsed["intended_role"] == "prod"


def test_parse_rds_instance_dev_metadata():
    """Verify parse_rds_instance parses aurora staging metadata."""
    parsed = parse_rds_instance(SAMPLE_RDS_DEV)
    assert parsed["db_instance_identifier"] == "wp-staging-aurora"
    assert parsed["endpoint_address"] == "wp-staging-aurora.cluster-c12345678901.us-west-2.rds.amazonaws.com"
    assert parsed["port"] == 3306
    assert parsed["engine"] == "aurora-mysql"
    assert parsed["engine_version"] == "8.0.mysql_aurora.3.04.0"
    assert parsed["db_instance_class"] == "db.r6g.large"
    assert parsed["db_name"] == "wp_staging"
    assert parsed["master_username"] == "master_dev"
    assert parsed["status"] == "available"
    assert parsed["vpc_id"] == "vpc-0a1b2c3d4e5f60002"
    assert parsed["intended_role"] == "dev"


def test_parse_rds_instance_creating_missing_endpoint_and_subnet():
    """Verify parse_rds_instance handles instances in creating status with None endpoint/subnet."""
    parsed = parse_rds_instance(SAMPLE_RDS_CREATING_NO_ENDPOINT)
    assert parsed["db_instance_identifier"] == "wp-new-instance"
    assert parsed["endpoint_address"] is None
    assert parsed["port"] == 3306  # Default fallback
    assert parsed["engine"] == "mysql"
    assert parsed["engine_version"] == "8.0.32"
    assert parsed["db_instance_class"] == "db.t3.micro"
    assert parsed["db_name"] is None
    assert parsed["master_username"] == "admin"
    assert parsed["status"] == "creating"
    assert parsed["vpc_id"] is None
    assert parsed["intended_role"] == "unknown"


# ---------------------------------------------------------------------------
# Tests: Role Classification Heuristics
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "tags,expected_role",
    [
        ({"Environment": "production"}, "prod"),
        ({"env": "prod"}, "prod"),
        ({"role": "production"}, "prod"),
        ({"Stage": "live"}, "prod"),
        ({"app-env": "prd"}, "prod"),
        ({"tier": "primary"}, "prod"),
        ([{"Key": "Environment", "Value": "Production"}], "prod"),
        ([{"Key": "env", "Value": "prod"}], "prod"),
        ({"Environment": "development"}, "dev"),
        ({"env": "dev"}, "dev"),
        ({"Stage": "staging"}, "dev"),
        ({"role": "test"}, "dev"),
        ({"tier": "uat"}, "dev"),
        ({"env": "sandbox"}, "dev"),
        ({"Environment": "qa"}, "dev"),
        ({"Environment": "non-prod"}, "dev"),
        ([{"Key": "env", "Value": "staging"}], "dev"),
        ([{"Key": "Role", "Value": "development"}], "dev"),
    ],
)
def test_classify_role_from_tags(tags, expected_role):
    """Verify tag-based heuristic detects prod and dev roles accurately."""
    role = classify_rds_intended_role(identifier="custom-db", tags=tags)
    assert role == expected_role


@pytest.mark.parametrize(
    "identifier,endpoint,expected_role",
    [
        ("wp-prod-db", "wp-prod-db.xyz.rds.amazonaws.com", "prod"),
        ("wordpress-production-mysql", "wordpress-production-mysql.xyz.rds.amazonaws.com", "prod"),
        ("wpfleet-live-database", None, "prod"),
        ("prd-wp-cluster", "prd-wp-cluster.xyz.rds.amazonaws.com", "prod"),
        ("wp-dev-db", "wp-dev-db.xyz.rds.amazonaws.com", "dev"),
        ("wordpress-staging-aurora", "wordpress-staging-aurora.xyz.rds.amazonaws.com", "dev"),
        ("wp-test-instance", None, "dev"),
        ("wp-sandbox-mysql", "wp-sandbox-mysql.xyz.rds.amazonaws.com", "dev"),
        ("wp-uat-db", None, "dev"),
        ("qa-wordpress", "qa-wordpress.xyz.rds.amazonaws.com", "dev"),
    ],
)
def test_classify_role_from_naming(identifier, endpoint, expected_role):
    """Verify identifier and endpoint naming heuristic classifies prod/dev without tags."""
    role = classify_rds_intended_role(identifier=identifier, endpoint=endpoint, tags=None)
    assert role == expected_role


@pytest.mark.parametrize(
    "identifier,endpoint,tags",
    [
        ("shared-generic-db", "shared-generic-db.xyz.rds.amazonaws.com", {}),
        ("analytics-warehouse-01", "analytics.xyz.rds.amazonaws.com", {"Owner": "Data"}),
        ("prod-dev-mixed-cluster", "prod-dev.xyz.rds.amazonaws.com", None),
        ("", None, None),
    ],
)
def test_classify_role_unknown_fallback(identifier, endpoint, tags):
    """Verify ambiguous or unlabelled instances return 'unknown'."""
    role = classify_rds_intended_role(identifier=identifier, endpoint=endpoint, tags=tags)
    assert role == "unknown"


# ---------------------------------------------------------------------------
# Tests: Fetching & Pagination
# ---------------------------------------------------------------------------

def test_fetch_rds_instances_direct():
    """Verify fetch_rds_instances calls describe_db_instances and returns instances."""
    mock_client = MagicMock()
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD, SAMPLE_RDS_DEV]
    }
    mock_client.can_paginate.return_value = False

    instances = fetch_rds_instances(mock_client)
    assert len(instances) == 2
    assert instances[0]["DBInstanceIdentifier"] == "wp-prod-mysql-01"
    assert instances[1]["DBInstanceIdentifier"] == "wp-staging-aurora"
    mock_client.describe_db_instances.assert_called_once()


def test_fetch_rds_instances_paginated():
    """Verify fetch_rds_instances iterates through multiple pages with Marker."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False

    page1 = {"DBInstances": [SAMPLE_RDS_PROD], "Marker": "page2-marker"}
    page2 = {"DBInstances": [SAMPLE_RDS_DEV]}
    mock_client.describe_db_instances.side_effect = [page1, page2]

    instances = fetch_rds_instances(mock_client)
    assert len(instances) == 2
    assert instances[0]["DBInstanceIdentifier"] == "wp-prod-mysql-01"
    assert instances[1]["DBInstanceIdentifier"] == "wp-staging-aurora"
    assert mock_client.describe_db_instances.call_count == 2


def test_fetch_rds_instances_permission_gap_graceful():
    """Verify fetch_rds_instances returns empty list when permission gap occurs."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False
    error_response = {
        "Error": {
            "Code": "AccessDenied",
            "Message": "User is not authorized to perform: rds:DescribeDBInstances",
        }
    }
    mock_client.describe_db_instances.side_effect = ClientError(
        error_response, "DescribeDBInstances"
    )

    instances = fetch_rds_instances(mock_client)
    assert instances == []


# ---------------------------------------------------------------------------
# Tests: Database Persistence & Idempotency
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_discover_rds_instances_persists_new_records(db_session: AsyncSession):
    """Verify initial discovery run creates new RDSInstance records in SQLite."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD, SAMPLE_RDS_DEV, SAMPLE_RDS_UNCLASSIFIED]
    }

    discovered = await discover_rds_instances(mock_client, db_session)
    assert len(discovered) == 3

    # Query directly from database
    result = await db_session.execute(select(RDSInstance).order_by(RDSInstance.id))
    all_db_instances = result.scalars().all()
    assert len(all_db_instances) == 3

    prod_db = next(i for i in all_db_instances if i.db_instance_identifier == "wp-prod-mysql-01")
    assert prod_db.endpoint_address == "wp-prod-mysql-01.c12345678901.us-west-2.rds.amazonaws.com"
    assert prod_db.port == 3306
    assert prod_db.engine == "mysql"
    assert prod_db.engine_version == "8.0.35"
    assert prod_db.db_instance_class == "db.m6g.xlarge"
    assert prod_db.db_name == "wordpress_prod"
    assert prod_db.master_username == "wp_fleet_admin"
    assert prod_db.status == "available"
    assert prod_db.vpc_id == "vpc-0a1b2c3d4e5f60001"
    assert prod_db.intended_role == "prod"
    assert prod_db.operator_confirmed is False
    assert prod_db.discovered_at is not None
    assert prod_db.updated_at is not None

    dev_db = next(i for i in all_db_instances if i.db_instance_identifier == "wp-staging-aurora")
    assert dev_db.intended_role == "dev"
    assert dev_db.operator_confirmed is False

    unknown_db = next(i for i in all_db_instances if i.db_instance_identifier == "analytics-data-store")
    assert unknown_db.intended_role == "unknown"


@pytest.mark.asyncio
async def test_discover_rds_instances_updates_existing_records(db_session: AsyncSession):
    """Verify second discovery run updates mutable fields without creating duplicate rows."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_CREATING_NO_ENDPOINT]
    }

    # First run: creating state with no endpoint
    await discover_rds_instances(mock_client, db_session)

    result = await db_session.execute(select(RDSInstance))
    records = result.scalars().all()
    assert len(records) == 1
    assert records[0].status == "creating"
    assert records[0].endpoint_address is None

    # Second run: state becomes available with newly assigned endpoint
    updated_fixture = dict(SAMPLE_RDS_CREATING_NO_ENDPOINT)
    updated_fixture["DBInstanceStatus"] = "available"
    updated_fixture["Endpoint"] = {
        "Address": "wp-new-instance.c12345678901.us-west-2.rds.amazonaws.com",
        "Port": 3306,
    }
    updated_fixture["EngineVersion"] = "8.0.36"
    mock_client.describe_db_instances.return_value = {"DBInstances": [updated_fixture]}

    await discover_rds_instances(mock_client, db_session)

    result2 = await db_session.execute(select(RDSInstance))
    records2 = result2.scalars().all()
    assert len(records2) == 1  # No duplicates
    assert records2[0].status == "available"
    assert records2[0].endpoint_address == "wp-new-instance.c12345678901.us-west-2.rds.amazonaws.com"
    assert records2[0].engine_version == "8.0.36"


@pytest.mark.asyncio
async def test_discover_rds_instances_preserves_operator_confirmed_role(db_session: AsyncSession):
    """Verify operator_confirmed=True classification is NEVER overwritten on subsequent discovery."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False

    # Seed instance in DB and mark as operator_confirmed = True
    seeded = RDSInstance(
        db_instance_identifier="wp-custom-db",
        endpoint_address="wp-custom-db.xyz.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        engine_version="8.0.35",
        status="available",
        intended_role="prod",  # Operator manually classified as prod
        operator_confirmed=True,
        discovered_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db_session.add(seeded)
    await db_session.commit()

    # Boto3 returns new tags that heuristic would classify as dev
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "wp-custom-db",
                "DBInstanceClass": "db.t3.small",
                "Engine": "mysql",
                "DBInstanceStatus": "available",
                "Endpoint": {
                    "Address": "wp-custom-db.xyz.rds.amazonaws.com",
                    "Port": 3306,
                },
                "EngineVersion": "8.0.36",
                "TagList": [{"Key": "env", "Value": "dev"}],  # Suggests dev
            }
        ]
    }

    await discover_rds_instances(mock_client, db_session)

    result = await db_session.execute(
        select(RDSInstance).where(RDSInstance.db_instance_identifier == "wp-custom-db")
    )
    db_record = result.scalar_one()

    # Must preserve operator's confirmed role "prod"
    assert db_record.intended_role == "prod"
    assert db_record.operator_confirmed is True
    # Other metadata updated
    assert db_record.engine_version == "8.0.36"


@pytest.mark.asyncio
async def test_discover_rds_instances_updates_role_when_not_confirmed(db_session: AsyncSession):
    """Verify unconfirmed records update their intended_role when heuristics change."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False

    seeded = RDSInstance(
        db_instance_identifier="wp-dynamic-db",
        endpoint_address="wp-dynamic-db.xyz.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        engine_version="8.0.35",
        status="available",
        intended_role="unknown",
        operator_confirmed=False,
        discovered_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db_session.add(seeded)
    await db_session.commit()

    # Boto3 now returns explicit prod tag
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "wp-dynamic-db",
                "Engine": "mysql",
                "DBInstanceStatus": "available",
                "Endpoint": {
                    "Address": "wp-dynamic-db.xyz.rds.amazonaws.com",
                    "Port": 3306,
                },
                "EngineVersion": "8.0.35",
                "TagList": [{"Key": "Environment", "Value": "Production"}],
            }
        ]
    }

    await discover_rds_instances(mock_client, db_session)

    result = await db_session.execute(
        select(RDSInstance).where(RDSInstance.db_instance_identifier == "wp-dynamic-db")
    )
    db_record = result.scalar_one()

    # Unconfirmed instance gets updated to "prod"
    assert db_record.intended_role == "prod"
    assert db_record.operator_confirmed is False


# ---------------------------------------------------------------------------
# CRITICAL GUARD TESTS (PRD §9.3 Guard: No Database Connections)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_critical_guard_no_socket_or_network_connection(db_session: AsyncSession):
    """Assert discovery NEVER makes any network socket connection to the RDS endpoint.

    PRD §9.3 Guard: RDS discovery is strictly read-only AWS API metadata inspection.
    """
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD, SAMPLE_RDS_DEV]
    }

    with patch("socket.socket.connect") as mock_sock_connect, \
         patch("socket.create_connection") as mock_create_conn, \
         patch("asyncio.open_connection", new_callable=AsyncMock) as mock_async_conn:

        discovered = await discover_rds_instances(mock_client, db_session)
        assert len(discovered) == 2

        # Assert no socket connection attempts
        assert mock_sock_connect.call_count == 0
        assert mock_create_conn.call_count == 0
        assert mock_async_conn.call_count == 0


def test_critical_guard_ast_no_db_driver_imports():
    """Inspect AST of rds_discovery.py to verify no DB client drivers or connection libraries are imported."""
    service_file = Path(__file__).resolve().parent.parent / "app" / "services" / "rds_discovery.py"
    assert service_file.exists(), f"Service file not found: {service_file}"

    tree = ast.parse(service_file.read_text(encoding="utf-8"))

    forbidden_modules = {
        "pymysql",
        "mysql",
        "mysql.connector",
        "asyncpg",
        "psycopg2",
        "psycopg",
        "aiomysql",
        "mariadb",
        "urllib.request",
        "requests",
        "httpx",
    }

    imported_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_modules.add(node.module)

    for forbidden in forbidden_modules:
        assert forbidden not in imported_modules, (
            f"PRD §9.3 Guard Violation: Forbidden DB driver or network module '{forbidden}' "
            f"imported in rds_discovery.py"
        )


def test_critical_guard_only_calls_describe_db_instances():
    """Verify that RDS discovery only interacts with the boto3 RDS client via describe APIs."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False
    mock_client.describe_db_instances.return_value = {"DBInstances": [SAMPLE_RDS_PROD]}

    fetch_rds_instances(mock_client)

    # Ensure only describe_db_instances was invoked on the boto3 client
    assert mock_client.describe_db_instances.call_count == 1
    # Ensure no credentials or modify methods were called
    assert not hasattr(mock_client, "modify_db_instance") or mock_client.modify_db_instance.call_count == 0


@pytest.mark.asyncio
async def test_rds_inventory_staleness_lifecycle(db_session: AsyncSession):
    """Verify absent RDS instances are marked 'absent', flip back to 'present' on reappearance, and permission gaps leave state untouched."""
    mock_client = MagicMock()
    mock_client.can_paginate.return_value = False

    # --- Run 1: 2 instances discovered ---
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD, SAMPLE_RDS_DEV]
    }

    discovered1 = await discover_rds_instances(mock_client, db_session)
    assert len(discovered1) == 2

    stmt = select(RDSInstance)
    all_dbs_1 = (await db_session.execute(stmt)).scalars().all()
    assert len(all_dbs_1) == 2
    map_1 = {d.db_instance_identifier: d for d in all_dbs_1}
    dev_db_1 = map_1["wp-staging-aurora"]
    prod_db_1 = map_1["wp-prod-mysql-01"]

    dev_db_id = dev_db_1.id
    prod_db_id = prod_db_1.id
    assert dev_db_1.inventory_state == "present"
    assert dev_db_1.last_seen_at is not None
    assert prod_db_1.inventory_state == "present"
    assert prod_db_1.last_seen_at is not None
    dev_last_seen_1 = dev_db_1.last_seen_at

    # --- Run 2: dev DB is absent from AWS response (only prod returned) ---
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD]
    }

    discovered2 = await discover_rds_instances(mock_client, db_session)
    assert len(discovered2) == 1
    assert discovered2[0].db_instance_identifier == "wp-prod-mysql-01"

    all_dbs_2 = (await db_session.execute(stmt)).scalars().all()
    assert len(all_dbs_2) == 2  # Still exists in DB, never deleted
    map_2 = {d.db_instance_identifier: d for d in all_dbs_2}
    dev_db_2 = map_2["wp-staging-aurora"]
    prod_db_2 = map_2["wp-prod-mysql-01"]

    assert dev_db_2.id == dev_db_id
    assert dev_db_2.inventory_state == "absent"
    assert dev_db_2.last_seen_at == dev_last_seen_1  # Preserves last seen timestamp

    assert prod_db_2.id == prod_db_id
    assert prod_db_2.inventory_state == "present"

    # --- Run 3: Permission gap run (AccessDenied error on describe_db_instances) ---
    error_response = {
        "Error": {
            "Code": "AccessDenied",
            "Message": "User is not authorized to perform: rds:DescribeDBInstances",
        }
    }
    mock_client.describe_db_instances.side_effect = ClientError(
        error_response, "DescribeDBInstances"
    )

    discovered3 = await discover_rds_instances(mock_client, db_session)

    all_dbs_3 = (await db_session.execute(stmt)).scalars().all()
    assert len(all_dbs_3) == 2
    map_3 = {d.db_instance_identifier: d for d in all_dbs_3}
    # Inventory state must be completely untouched
    assert map_3["wp-staging-aurora"].inventory_state == "absent"
    assert map_3["wp-prod-mysql-01"].inventory_state == "present"

    # --- Run 4: Resource reappears in AWS ---
    mock_client.describe_db_instances.side_effect = None
    mock_client.describe_db_instances.return_value = {
        "DBInstances": [SAMPLE_RDS_PROD, SAMPLE_RDS_DEV]
    }

    discovered4 = await discover_rds_instances(mock_client, db_session)
    assert len(discovered4) == 2

    all_dbs_4 = (await db_session.execute(stmt)).scalars().all()
    map_4 = {d.db_instance_identifier: d for d in all_dbs_4}
    dev_db_4 = map_4["wp-staging-aurora"]
    assert dev_db_4.id == dev_db_id
    assert dev_db_4.inventory_state == "present"
    assert dev_db_4.last_seen_at >= dev_last_seen_1

