"""Unit and API integration tests for WPFleet EC2 Instances UI and Backend Endpoints.

Tests cover:
- GET /api/instances listing with filtering (role, state, ssm_status, placement, confirmation)
- GET /api/instances/{instance_id} detail retrieval
- GET /api/instances/stats fleet aggregation metrics
- PUT /api/instances/{instance_id}/confirm role/placement update, operator confirmation, and audit trail persistence
- Static file serving for /pages/instances.html, /js/instances.js, /js/dashboard.js, and /
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import AsyncGenerator
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.api.auth import get_current_user
    from app.database import Base, get_db
    from app.main import app
    from app.models.audit import AuditEntry
    from app.models.instance import EC2Instance
    from app.models.user import User
except ImportError:
    from backend.app.api.auth import get_current_user
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry
    from backend.app.models.instance import EC2Instance
    from backend.app.models.user import User


# ==============================================================================
# Pytest Fixtures
# ==============================================================================


@pytest.fixture
async def async_engine():
    """Create an isolated in-memory SQLite async engine for test execution."""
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
async def db_session(async_engine) -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated AsyncSession for database test cases."""
    session_factory = async_sessionmaker(
        bind=async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    async with session_factory() as session:
        yield session


@pytest.fixture
def client(db_session: AsyncSession):
    """Provide a FastAPI TestClient with get_db and get_current_user dependencies overridden."""
    async def override_get_db():
        yield db_session

    async def override_get_current_user():
        now = datetime.now(timezone.utc)
        return User(
            id=1,
            username="operator",
            role="operator",
            is_active=True,
            totp_enabled=False,
            created_at=now,
            updated_at=now,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_current_user
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
async def sample_instances(db_session: AsyncSession) -> list[EC2Instance]:
    """Populate database with representative sample EC2 instances for testing."""
    now = datetime.now(timezone.utc)
    instances = [
        EC2Instance(
            instance_id="i-0011223344556677a",
            hostname="prod-wp-shared-01",
            private_ip="10.0.1.10",
            public_ip="54.214.10.10",
            vpc_id="vpc-12345678",
            subnet_id="subnet-11111111",
            instance_type="t3.large",
            state="running",
            intended_role="prod",
            placement_type="shared",
            operator_confirmed=True,
            ssm_status="Online",
            ssm_agent_version="3.2.1.0",
            ssm_last_seen=now,
            tags_json=json.dumps({"Environment": "production", "Role": "web"}),
            discovered_at=now,
            updated_at=now,
        ),
        EC2Instance(
            instance_id="i-0011223344556677b",
            hostname="dev-wp-shared-01",
            private_ip="10.0.1.20",
            public_ip="54.214.10.20",
            vpc_id="vpc-12345678",
            subnet_id="subnet-22222222",
            instance_type="t3.medium",
            state="running",
            intended_role="dev",
            placement_type="shared",
            operator_confirmed=False,
            ssm_status="Online",
            ssm_agent_version="3.2.1.0",
            ssm_last_seen=now,
            tags_json=json.dumps({"Environment": "development"}),
            discovered_at=now,
            updated_at=now,
        ),
        EC2Instance(
            instance_id="i-0011223344556677c",
            hostname="legacy-host-unknown",
            private_ip="10.0.1.30",
            public_ip=None,
            vpc_id="vpc-12345678",
            subnet_id="subnet-33333333",
            instance_type="t3.small",
            state="stopped",
            intended_role="unknown",
            placement_type="dedicated",
            operator_confirmed=False,
            ssm_status="Offline",
            ssm_agent_version=None,
            ssm_last_seen=None,
            tags_json=json.dumps({}),
            discovered_at=now,
            updated_at=now,
        ),
    ]

    for inst in instances:
        db_session.add(inst)
    await db_session.commit()
    for inst in instances:
        await db_session.refresh(inst)

    return instances


# ==============================================================================
# Instance Listing API Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_get_instances_empty(client: TestClient):
    """Verify GET /api/instances returns 200 and an empty list when no instances exist."""
    response = client.get("/api/instances")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 0


@pytest.mark.asyncio
async def test_get_instances_populated(client: TestClient, sample_instances: list[EC2Instance]):
    """Verify GET /api/instances returns populated list of EC2Instance objects."""
    response = client.get("/api/instances")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 3

    inst_ids = [item["instance_id"] for item in data]
    assert "i-0011223344556677a" in inst_ids
    assert "i-0011223344556677b" in inst_ids
    assert "i-0011223344556677c" in inst_ids


@pytest.mark.asyncio
async def test_get_instances_filter_role(client: TestClient, sample_instances: list[EC2Instance]):
    """Verify filtering by intended_role (prod, dev, unknown)."""
    # Prod filter
    res_prod = client.get("/api/instances?intended_role=prod")
    assert res_prod.status_code == 200
    prod_data = res_prod.json()
    assert len(prod_data) == 1
    assert prod_data[0]["instance_id"] == "i-0011223344556677a"

    # Dev filter
    res_dev = client.get("/api/instances?intended_role=dev")
    assert res_dev.status_code == 200
    dev_data = res_dev.json()
    assert len(dev_data) == 1
    assert dev_data[0]["instance_id"] == "i-0011223344556677b"

    # Unknown filter
    res_unknown = client.get("/api/instances?intended_role=unknown")
    assert res_unknown.status_code == 200
    unknown_data = res_unknown.json()
    assert len(unknown_data) == 1
    assert unknown_data[0]["instance_id"] == "i-0011223344556677c"


@pytest.mark.asyncio
async def test_get_instances_filter_state(client: TestClient, sample_instances: list[EC2Instance]):
    """Verify filtering by EC2 state (running, stopped)."""
    res_running = client.get("/api/instances?state=running")
    assert res_running.status_code == 200
    assert len(res_running.json()) == 2

    res_stopped = client.get("/api/instances?state=stopped")
    assert res_stopped.status_code == 200
    assert len(res_stopped.json()) == 1
    assert res_stopped.json()[0]["instance_id"] == "i-0011223344556677c"


@pytest.mark.asyncio
async def test_get_instances_filter_ssm_status(
    client: TestClient, sample_instances: list[EC2Instance]
):
    """Verify filtering by SSM status (Online, Offline)."""
    res_online = client.get("/api/instances?ssm_status=Online")
    assert res_online.status_code == 200
    assert len(res_online.json()) == 2

    res_offline = client.get("/api/instances?ssm_status=Offline")
    assert res_offline.status_code == 200
    assert len(res_offline.json()) == 1
    assert res_offline.json()[0]["instance_id"] == "i-0011223344556677c"


@pytest.mark.asyncio
async def test_get_instances_filter_confirmation(
    client: TestClient, sample_instances: list[EC2Instance]
):
    """Verify filtering by operator confirmation boolean."""
    res_confirmed = client.get("/api/instances?operator_confirmed=true")
    assert res_confirmed.status_code == 200
    assert len(res_confirmed.json()) == 1
    assert res_confirmed.json()[0]["instance_id"] == "i-0011223344556677a"

    res_unconfirmed = client.get("/api/instances?operator_confirmed=false")
    assert res_unconfirmed.status_code == 200
    assert len(res_unconfirmed.json()) == 2


@pytest.mark.asyncio
async def test_get_instances_search_filter(
    client: TestClient, sample_instances: list[EC2Instance]
):
    """Verify keyword search across hostname, IP, and instance ID."""
    res_search_ip = client.get("/api/instances?search=10.0.1.20")
    assert res_search_ip.status_code == 200
    assert len(res_search_ip.json()) == 1
    assert res_search_ip.json()[0]["hostname"] == "dev-wp-shared-01"

    res_search_host = client.get("/api/instances?search=legacy")
    assert res_search_host.status_code == 200
    assert len(res_search_host.json()) == 1
    assert res_search_host.json()[0]["instance_id"] == "i-0011223344556677c"


@pytest.mark.asyncio
async def test_get_instance_by_id(client: TestClient, sample_instances: list[EC2Instance]):
    """Verify retrieval of a single instance by string instance_id and integer id."""
    inst = sample_instances[0]

    # By AWS string instance_id
    res1 = client.get(f"/api/instances/{inst.instance_id}")
    assert res1.status_code == 200
    assert res1.json()["instance_id"] == inst.instance_id
    assert res1.json()["hostname"] == "prod-wp-shared-01"

    # By primary key id
    res2 = client.get(f"/api/instances/{inst.id}")
    assert res2.status_code == 200
    assert res2.json()["instance_id"] == inst.instance_id

    # Nonexistent instance
    res3 = client.get("/api/instances/i-nonexistent99999")
    assert res3.status_code == 404


@pytest.mark.asyncio
async def test_get_instance_stats(client: TestClient, sample_instances: list[EC2Instance]):
    """Verify GET /api/instances/stats returns accurate aggregated metrics."""
    response = client.get("/api/instances/stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["total_instances"] == 3
    assert stats["online_ssm_count"] == 2
    assert stats["offline_ssm_count"] == 1
    assert stats["confirmed_count"] == 1
    assert stats["unconfirmed_count"] == 2
    assert stats["prod_count"] == 1
    assert stats["dev_count"] == 1
    assert stats["unknown_role_count"] == 1
    assert stats["shared_count"] == 2
    assert stats["dedicated_count"] == 1


# ==============================================================================
# Instance Confirmation & Audit Persistence Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_confirm_instance_classification_by_aws_id(
    client: TestClient, db_session: AsyncSession, sample_instances: list[EC2Instance]
):
    """Verify PUT /api/instances/{instance_id}/confirm updates role/placement and logs audit entry."""
    target = sample_instances[1]  # dev-wp-shared-01, operator_confirmed=False
    assert not target.operator_confirmed
    assert target.intended_role == "dev"

    payload = {
        "intended_role": "prod",
        "placement_type": "dedicated",
        "operator_confirmed": True,
    }

    response = client.put(f"/api/instances/{target.instance_id}/confirm", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert data["instance_id"] == target.instance_id
    assert data["intended_role"] == "prod"
    assert data["placement_type"] == "dedicated"
    assert data["operator_confirmed"] is True

    # Verify database persistence
    stmt = select(EC2Instance).where(EC2Instance.instance_id == target.instance_id)
    res = await db_session.execute(stmt)
    persisted = res.scalar_one()
    assert persisted.intended_role == "prod"
    assert persisted.placement_type == "dedicated"
    assert persisted.operator_confirmed is True

    # Verify AuditEntry was recorded
    stmt_audit = select(AuditEntry).where(
        AuditEntry.resource_type == "instance",
        AuditEntry.resource_id == target.instance_id,
    )
    res_audit = await db_session.execute(stmt_audit)
    audit_entries = list(res_audit.scalars().all())
    assert len(audit_entries) >= 1

    entry = audit_entries[-1]
    assert entry.action == "instance.confirm"
    assert entry.actor == "operator"
    assert entry.details_json is not None

    details = json.loads(entry.details_json)
    assert details["intended_role"] == "prod"
    assert details["placement_type"] == "dedicated"
    assert details["operator_confirmed"] is True
    assert details["previous"]["intended_role"] == "dev"
    assert details["previous"]["placement_type"] == "shared"
    assert details["previous"]["operator_confirmed"] is False


@pytest.mark.asyncio
async def test_confirm_instance_classification_by_db_id(
    client: TestClient, db_session: AsyncSession, sample_instances: list[EC2Instance]
):
    """Verify PUT /api/instances/{id}/confirm works with numeric DB primary key."""
    target = sample_instances[2]  # legacy-host-unknown, role=unknown

    payload = {
        "intended_role": "dev",
        "placement_type": "shared",
        "operator_confirmed": True,
    }

    response = client.put(f"/api/instances/{target.id}/confirm", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert data["intended_role"] == "dev"
    assert data["placement_type"] == "shared"
    assert data["operator_confirmed"] is True


@pytest.mark.asyncio
async def test_confirm_instance_not_found(client: TestClient):
    """Verify PUT /api/instances/{id}/confirm returns 404 for non-existent instance."""
    payload = {
        "intended_role": "prod",
        "placement_type": "shared",
        "operator_confirmed": True,
    }
    response = client.put("/api/instances/i-doesnotexist12345/confirm", json=payload)
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


# ==============================================================================
# Static Asset Serving Tests
# ==============================================================================


def test_instances_html_template_served(client: TestClient):
    """Verify GET /pages/instances.html is served with table, modal, and buttons."""
    response = client.get("/pages/instances.html")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "btn-run-discovery" in response.text
    assert "instances-table-container" in response.text
    assert "filter-role" in response.text
    assert "filter-ssm" in response.text
    assert "filter-search" in response.text
    assert "Run Infrastructure Discovery" in response.text


def test_instances_js_served(client: TestClient):
    """Verify GET /js/instances.js is served with discovery and modal logic."""
    response = client.get("/js/instances.js")
    assert response.status_code == 200
    assert "loadInstancesData" in response.text
    assert "renderSSMBadge" in response.text
    assert "openConfirmModal" in response.text
    assert "triggerDiscovery" in response.text
    assert "/api/instances" in response.text


def test_dashboard_js_served(client: TestClient):
    """Verify GET /js/dashboard.js is served with overview metric cards."""
    response = client.get("/js/dashboard.js")
    assert response.status_code == 200
    assert "renderDashboardPage" in response.text
    assert "initDashboardPage" in response.text
    assert "Total EC2 Instances" in response.text
    assert "Online SSM Agents" in response.text
    assert "Total ALBs" in response.text
    assert "Total RDS Databases" in response.text


def test_index_html_includes_new_scripts(client: TestClient):
    """Verify GET / serves index.html referencing dashboard.js and instances.js."""
    response = client.get("/")
    assert response.status_code == 200
    assert 'src="/js/dashboard.js"' in response.text
    assert 'src="/js/instances.js"' in response.text
    assert "#/instances" in response.text
