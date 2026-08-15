"""Tests for API authentication enforcement across all non-auth routers (Task R5, C1, L6).

Verifies:
1. 401 Unauthorized returned on every protected endpoint when no token is provided.
2. Parametric route inspection asserting every non-exempt /api route enforces get_current_user.
3. Successful 200 response when a valid JWT Bearer token is provided.
4. Instance confirmation endpoint attributes audit log entry to the authenticated user (closing L6).
5. Discovery trigger defaults initiated_by to the authenticated user.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import MagicMock, patch
import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.api.auth import get_current_user
    from app.core.security import create_access_token, hash_password
    from app.database import Base, get_db
    from app.main import app
    from app.models.audit import AuditEntry
    from app.models.instance import EC2Instance
    from app.models.job import Job
    from app.models.user import User
    from app.models.workspace import WorkspaceConfig
except ImportError:
    from backend.app.api.auth import get_current_user
    from backend.app.core.security import create_access_token, hash_password
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry
    from backend.app.models.instance import EC2Instance
    from backend.app.models.job import Job
    from backend.app.models.user import User
    from backend.app.models.workspace import WorkspaceConfig


# ==============================================================================
# Database Fixtures
# ==============================================================================


@pytest.fixture
async def test_engine():
    """Create an isolated in-memory SQLite async engine."""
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


@pytest.fixture
async def seeded_user(db_session: AsyncSession) -> User:
    """Seed a test user and return the model instance."""
    now = datetime.now(timezone.utc)
    user = User(
        username="test_auth_operator",
        hashed_password=hash_password("OperatorPass1234!"),
        role="operator",
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.fixture
def auth_headers(seeded_user: User) -> dict:
    """Generate Authorization headers with a valid Bearer token."""
    token = create_access_token(
        data={
            "sub": seeded_user.username,
            "user_id": seeded_user.id,
            "role": seeded_user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


# ==============================================================================
# 1. Unauthenticated 401 Tests (Protected Routers)
# ==============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,endpoint,payload",
    [
        ("GET", "/api/audit", None),
        ("GET", "/api/audit/export", None),
        ("GET", "/api/audit/export?format=csv", None),
        ("GET", "/api/workspace/config", None),
        ("GET", "/api/workspace", None),
        ("PUT", "/api/workspace/config", {"aws_region": "us-west-2"}),
        ("GET", "/api/workspace/connectivity", None),
        ("GET", "/api/instances", None),
        ("GET", "/api/instances/stats", None),
        ("GET", "/api/instances/i-1234567890abcdef0", None),
        (
            "PUT",
            "/api/instances/i-1234567890abcdef0/confirm",
            {"intended_role": "prod", "placement_type": "shared", "operator_confirmed": True},
        ),
        ("POST", "/api/discovery/infrastructure", {}),
        ("POST", "/api/discovery/infrastructure/trigger", {}),
        ("GET", "/api/discovery/infrastructure/status", None),
        ("GET", "/api/discovery/infrastructure/latest", None),
        ("GET", "/api/discovery/infrastructure", None),
        ("GET", "/api/discovery/infrastructure/jobs", None),
        ("GET", "/api/discovery/infrastructure/jobs/1", None),
    ],
)
async def test_unauthenticated_request_returns_401(
    async_client: AsyncClient,
    method: str,
    endpoint: str,
    payload: dict | None,
):
    """Ensure all protected endpoints return 401 Unauthorized when unauthenticated."""
    if method == "GET":
        resp = await async_client.get(endpoint)
    elif method == "POST":
        resp = await async_client.post(endpoint, json=payload or {})
    elif method == "PUT":
        resp = await async_client.put(endpoint, json=payload or {})
    else:
        pytest.fail(f"Unsupported HTTP method in test: {method}")

    assert resp.status_code == 401, f"{method} {endpoint} returned {resp.status_code}, expected 401"
    assert "WWW-Authenticate" in resp.headers or "detail" in resp.json()


# ==============================================================================
# 2. Public / Exempt Endpoints Check
# ==============================================================================


@pytest.mark.asyncio
async def test_public_health_endpoint_accessible_unauthenticated(async_client: AsyncClient):
    """GET /api/health remains public and accessible without authentication."""
    resp = await async_client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": "0.1.0"}


@pytest.mark.asyncio
async def test_public_auth_login_endpoint_accessible_unauthenticated(async_client: AsyncClient):
    """POST /api/auth/login is accessible without an Authorization header."""
    resp = await async_client.post(
        "/api/auth/login",
        json={"username": "nonexistent_user", "password": "wrong_password"},
    )
    # Rejection should be due to bad credentials, not missing Authorization header
    assert resp.status_code == 401
    assert "Invalid username or password" in resp.json().get("detail", "")


# ==============================================================================
# 3. Parametric Route Walker: All non-exempt /api routes enforce get_current_user
# ==============================================================================


def test_every_non_exempt_api_route_has_auth_dependency():
    """Assert every route under /api/ (except /api/health and /api/auth/*) enforces get_current_user."""
    exempt_prefixes = ("/api/health", "/api/auth")
    exempt_exact = {"/api", "/api/health"}

    checked_routes = 0

    for route in app.routes:
        # Handle modern FastAPI _IncludedRouter wrappers
        if hasattr(route, "include_context"):
            prefix = route.include_context.prefix or ""
            if not prefix.startswith("/api"):
                continue
            if any(prefix.startswith(exempt) for exempt in exempt_prefixes):
                continue

            router_has_auth = any(
                dep.dependency == get_current_user for dep in route.include_context.dependencies
            )

            for sub_route in getattr(route.original_router, "routes", []):
                full_path = f"{prefix}{sub_route.path}".rstrip("/") or "/"
                has_auth = router_has_auth

                if not has_auth and hasattr(sub_route, "dependencies"):
                    has_auth = any(dep.dependency == get_current_user for dep in sub_route.dependencies)

                if not has_auth and hasattr(sub_route, "dependant"):
                    for d in getattr(sub_route.dependant, "flat_dependants", []):
                        if getattr(d, "call", None) == get_current_user:
                            has_auth = True
                            break

                assert has_auth, (
                    f"Sub-route {getattr(sub_route, 'methods', set())} {full_path} lacks get_current_user dependency!"
                )
                checked_routes += 1
            continue

        # Handle direct routes attached to app
        path = getattr(route, "path", None)
        if not path or not path.startswith("/api"):
            continue

        if path in exempt_exact or any(path.startswith(prefix) for prefix in exempt_prefixes):
            continue

        endpoint_name = getattr(getattr(route, "endpoint", None), "__name__", "")
        if endpoint_name == "unmatched_api":
            continue

        has_auth_dep = False
        if hasattr(route, "dependencies"):
            has_auth_dep = any(dep.dependency == get_current_user for dep in route.dependencies)

        if not has_auth_dep and hasattr(route, "dependant"):
            for d in getattr(route.dependant, "flat_dependants", []):
                if getattr(d, "call", None) == get_current_user:
                    has_auth_dep = True
                    break
            if not has_auth_dep:
                for d in getattr(route.dependant, "dependencies", []):
                    if getattr(d, "call", None) == get_current_user:
                        has_auth_dep = True
                        break

        assert has_auth_dep, (
            f"Route {getattr(route, 'methods', set())} {path} lacks get_current_user dependency!"
        )
        checked_routes += 1

    assert checked_routes > 0, "Expected to verify at least one protected API route"


# ==============================================================================
# 4. Positive Path: Authenticated Requests Return 200
# ==============================================================================


@pytest.mark.asyncio
async def test_authenticated_get_audit_returns_200(
    async_client: AsyncClient,
    auth_headers: dict,
):
    """GET /api/audit returns 200 when authenticated with valid Bearer token."""
    resp = await async_client.get("/api/audit", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_authenticated_get_workspace_config_returns_200(
    async_client: AsyncClient,
    auth_headers: dict,
):
    """GET /api/workspace/config returns 200 when authenticated."""
    resp = await async_client.get("/api/workspace/config", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "aws_region" in data


@pytest.mark.asyncio
async def test_authenticated_get_instances_returns_200(
    async_client: AsyncClient,
    auth_headers: dict,
):
    """GET /api/instances returns 200 when authenticated."""
    resp = await async_client.get("/api/instances", headers=auth_headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_authenticated_get_instances_stats_returns_200(
    async_client: AsyncClient,
    auth_headers: dict,
):
    """GET /api/instances/stats returns 200 when authenticated."""
    resp = await async_client.get("/api/instances/stats", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "total_instances" in data


# ==============================================================================
# 5. L6 Closure: Confirmation Endpoint Attributes Audit Entry to Authenticated User
# ==============================================================================


@pytest.mark.asyncio
async def test_confirm_instance_attributes_audit_entry_to_authenticated_username(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """PUT /api/instances/{id}/confirm writes audit log with actor == authenticated username (closing L6)."""
    now = datetime.now(timezone.utc)
    inst = EC2Instance(
        instance_id="i-testauditattr01",
        hostname="test-web-01",
        private_ip="10.0.1.50",
        state="running",
        intended_role="dev",
        placement_type="shared",
        operator_confirmed=False,
        ssm_status="Online",
        discovered_at=now,
        updated_at=now,
    )
    db_session.add(inst)
    await db_session.commit()

    payload = {
        "intended_role": "prod",
        "placement_type": "dedicated",
        "operator_confirmed": True,
    }

    resp = await async_client.put(
        f"/api/instances/{inst.instance_id}/confirm",
        json=payload,
        headers=auth_headers,
    )
    assert resp.status_code == 200

    # Query audit entry to verify real actor attribution
    stmt = select(AuditEntry).where(
        AuditEntry.resource_type == "instance",
        AuditEntry.resource_id == inst.instance_id,
        AuditEntry.action == "instance.confirm",
    )
    result = await db_session.execute(stmt)
    entry = result.scalar_one_or_none()

    assert entry is not None
    assert entry.actor == seeded_user.username
    assert entry.actor == "test_auth_operator"
    assert entry.actor != "operator"  # specifically not the old hardcoded constant


# ==============================================================================
# 6. Mutating Endpoints: Discovery Trigger Uses Authenticated User
# ==============================================================================


@pytest.mark.asyncio
async def test_discovery_trigger_initiator_defaults_to_authenticated_user(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """POST /api/discovery/infrastructure defaults initiated_by to current_user.username."""
    mock_ec2 = MagicMock()
    mock_ec2.can_paginate.return_value = False
    mock_ec2.describe_instances.return_value = {"Reservations": []}

    mock_ssm = MagicMock()
    mock_ssm.describe_instance_information.return_value = {"InstanceInformationList": []}

    mock_elbv2 = MagicMock()
    mock_elbv2.can_paginate.return_value = False
    mock_elbv2.describe_load_balancers.return_value = {"LoadBalancers": []}

    mock_rds = MagicMock()
    mock_rds.can_paginate.return_value = False
    mock_rds.describe_db_instances.return_value = {"DBInstances": []}

    def mock_factory(service_name: str, region_name: str = None, **kwargs):
        return {"ec2": mock_ec2, "ssm": mock_ssm, "elbv2": mock_elbv2, "rds": mock_rds}.get(
            service_name, MagicMock()
        )

    with patch("app.api.discovery.get_client", side_effect=mock_factory):
        resp = await async_client.post(
            "/api/discovery/infrastructure",
            json={},  # no initiated_by passed in payload
            headers=auth_headers,
        )
        assert resp.status_code == 202
        job_data = resp.json()
        assert job_data["initiated_by"] == seeded_user.username
