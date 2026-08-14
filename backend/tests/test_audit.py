"""Unit tests for WPFleet Audit Log module.

Tests cover:
- log_audit persistence with UTC timestamp and JSON details
- query_audit_logs multi-attribute filtering (actor, action, resource_type, date range) and pagination
- export_audit_logs valid JSON array and RFC 4180 compliant CSV string
- API endpoints (GET /api/audit, GET /api/audit/export)
- Immutability guards (append-only enforcement, no PUT/PATCH/DELETE endpoints)
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import io
import json
from typing import AsyncGenerator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.api.audit import router as audit_router
    from app.core.audit import (
        export_audit,
        export_audit_logs,
        log_audit,
        query_audit_logs,
    )
    from app.database import Base, get_db
    from app.main import app
    from app.models.audit import AuditEntry
except ImportError:
    from backend.app.api.audit import router as audit_router
    from backend.app.core.audit import (
        export_audit,
        export_audit_logs,
        log_audit,
        query_audit_logs,
    )
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry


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
    """Provide a FastAPI TestClient with get_db dependency overridden."""
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


# ==============================================================================
# Core log_audit Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_log_audit_persists_entry_with_utc_timestamp_and_details(db_session: AsyncSession):
    """Verify log_audit creates and persists an immutable record with UTC timestamp and JSON details."""
    before_utc = datetime.now(timezone.utc)

    details_payload = {
        "site_slug": "wp-prod-site",
        "runtime_model": "hardened",
        "changed_keys": ["php_version", "fpm_user"],
    }

    entry = await log_audit(
        db=db_session,
        actor="admin_user",
        action="site.create",
        resource_type="site",
        resource_id="site-1234",
        details=details_payload,
        ip_address="192.168.1.100",
    )

    after_utc = datetime.now(timezone.utc)

    assert entry.id is not None
    assert entry.actor == "admin_user"
    assert entry.action == "site.create"
    assert entry.resource_type == "site"
    assert entry.resource_id == "site-1234"
    assert entry.ip_address == "192.168.1.100"
    assert entry.timestamp is not None

    # Verify timestamp is in UTC
    ts = entry.timestamp
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    assert before_utc <= ts <= after_utc

    # Verify direct database retrieval
    db_session.expunge_all()
    stmt = select(AuditEntry).where(AuditEntry.id == entry.id)
    persisted = (await db_session.execute(stmt)).scalar_one()

    assert persisted.actor == "admin_user"
    assert persisted.action == "site.create"
    assert persisted.resource_type == "site"
    assert persisted.resource_id == "site-1234"
    assert persisted.ip_address == "192.168.1.100"
    assert persisted.details_json is not None

    parsed = json.loads(persisted.details_json)
    assert parsed == details_payload


@pytest.mark.asyncio
async def test_log_audit_with_none_optionals(db_session: AsyncSession):
    """Verify log_audit persists entries cleanly when optional fields are None."""
    entry = await log_audit(
        db=db_session,
        actor="system",
        action="discovery.run",
        resource_type="workspace",
    )

    assert entry.id is not None
    assert entry.actor == "system"
    assert entry.action == "discovery.run"
    assert entry.resource_type == "workspace"
    assert entry.resource_id is None
    assert entry.details_json is None
    assert entry.ip_address is None
    assert entry.timestamp is not None


# ==============================================================================
# Core query_audit_logs Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_query_audit_logs_filters_by_actor(db_session: AsyncSession):
    """Verify query_audit_logs filters entries accurately by actor."""
    await log_audit(db_session, actor="alice", action="login", resource_type="auth")
    await log_audit(db_session, actor="bob", action="login", resource_type="auth")
    await log_audit(db_session, actor="alice", action="site.create", resource_type="site")

    alice_logs = await query_audit_logs(db_session, actor="alice")
    assert len(alice_logs) == 2
    assert all(log.actor == "alice" for log in alice_logs)

    bob_logs = await query_audit_logs(db_session, actor="bob")
    assert len(bob_logs) == 1
    assert bob_logs[0].actor == "bob"

    charlie_logs = await query_audit_logs(db_session, actor="charlie")
    assert len(charlie_logs) == 0


@pytest.mark.asyncio
async def test_query_audit_logs_filters_by_action(db_session: AsyncSession):
    """Verify query_audit_logs filters entries accurately by action."""
    await log_audit(db_session, actor="system", action="backup.create", resource_type="backup")
    await log_audit(db_session, actor="operator1", action="backup.create", resource_type="backup")
    await log_audit(db_session, actor="operator1", action="backup.restore", resource_type="backup")

    backup_creates = await query_audit_logs(db_session, action="backup.create")
    assert len(backup_creates) == 2
    assert all(log.action == "backup.create" for log in backup_creates)

    backup_restores = await query_audit_logs(db_session, action="backup.restore")
    assert len(backup_restores) == 1
    assert backup_restores[0].action == "backup.restore"


@pytest.mark.asyncio
async def test_query_audit_logs_filters_by_resource_type(db_session: AsyncSession):
    """Verify query_audit_logs filters entries accurately by resource_type."""
    await log_audit(db_session, actor="admin", action="instance.scan", resource_type="instance")
    await log_audit(db_session, actor="admin", action="site.create", resource_type="site")
    await log_audit(db_session, actor="admin", action="promotion.approve", resource_type="promotion")

    site_logs = await query_audit_logs(db_session, resource_type="site")
    assert len(site_logs) == 1
    assert site_logs[0].resource_type == "site"

    promotion_logs = await query_audit_logs(db_session, resource_type="promotion")
    assert len(promotion_logs) == 1
    assert promotion_logs[0].resource_type == "promotion"


@pytest.mark.asyncio
async def test_query_audit_logs_filters_by_date_range(db_session: AsyncSession):
    """Verify query_audit_logs filters entries accurately across date ranges."""
    base_time = datetime(2026, 8, 1, 12, 0, 0, tzinfo=timezone.utc)

    # Insert entries with custom explicit timestamps
    for day_offset in [1, 5, 10, 15]:
        entry = AuditEntry(
            actor="operator",
            action=f"action_day_{day_offset}",
            resource_type="system",
            timestamp=base_time + timedelta(days=day_offset),
        )
        db_session.add(entry)
    await db_session.commit()

    # Query window: day 3 to day 12 (should match day 5 and day 10)
    start_t = base_time + timedelta(days=3)
    end_t = base_time + timedelta(days=12)

    logs = await query_audit_logs(db_session, start_time=start_t, end_time=end_t)
    assert len(logs) == 2
    actions = [l.action for l in logs]
    assert "action_day_10" in actions
    assert "action_day_5" in actions

    # Query only start_time: day 10 onwards (should match day 10 and day 15)
    logs_after = await query_audit_logs(db_session, start_time=base_time + timedelta(days=10))
    assert len(logs_after) == 2
    actions_after = [l.action for l in logs_after]
    assert "action_day_15" in actions_after
    assert "action_day_10" in actions_after


@pytest.mark.asyncio
async def test_query_audit_logs_pagination(db_session: AsyncSession):
    """Verify query_audit_logs limit and offset pagination."""
    for i in range(12):
        await log_audit(db_session, actor=f"user_{i}", action="ping", resource_type="health")

    # Page 1: limit 5, offset 0
    page1 = await query_audit_logs(db_session, limit=5, offset=0)
    assert len(page1) == 5

    # Page 2: limit 5, offset 5
    page2 = await query_audit_logs(db_session, limit=5, offset=5)
    assert len(page2) == 5

    # Page 3: limit 5, offset 10
    page3 = await query_audit_logs(db_session, limit=5, offset=10)
    assert len(page3) == 2

    # Page 4: limit 5, offset 15 -> empty
    page4 = await query_audit_logs(db_session, limit=5, offset=15)
    assert len(page4) == 0

    # Ensure no duplicate IDs across pages
    all_ids = [e.id for e in page1] + [e.id for e in page2] + [e.id for e in page3]
    assert len(all_ids) == 12
    assert len(set(all_ids)) == 12


# ==============================================================================
# Core export_audit_logs Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_export_audit_logs_json_format(db_session: AsyncSession):
    """Verify export_audit_logs exports a valid JSON structure."""
    await log_audit(
        db_session,
        actor="admin",
        action="site.create",
        resource_type="site",
        resource_id="site-1",
        details={"name": "Alpha"},
        ip_address="127.0.0.1",
    )
    await log_audit(
        db_session,
        actor="system",
        action="backup.complete",
        resource_type="backup",
        resource_id="bak-1",
        details={"status": "verified"},
    )

    data = await export_audit_logs(db_session, format="json")
    assert isinstance(data, list)
    assert len(data) == 2

    # Verify first entry
    first = data[0]
    assert first["actor"] == "admin"
    assert first["action"] == "site.create"
    assert first["resource_type"] == "site"
    assert first["resource_id"] == "site-1"
    assert first["details"] == {"name": "Alpha"}
    assert first["ip_address"] == "127.0.0.1"
    assert "timestamp" in first

    # Also test backward compatibility alias export_audit
    alias_data = await export_audit(db_session, format="json")
    assert len(alias_data) == 2


@pytest.mark.asyncio
async def test_export_audit_logs_csv_rfc4180_format(db_session: AsyncSession):
    """Verify export_audit_logs produces valid RFC 4180 CSV with header row and special char handling."""
    # Entry with commas, quotes, and newlines in details
    await log_audit(
        db_session,
        actor="operator, senior",
        action="promotion.execute",
        resource_type="promotion",
        resource_id="promo-999",
        details={"note": 'Contains "quotes", commas, and\nnewlines'},
        ip_address="10.0.0.5",
    )
    await log_audit(
        db_session,
        actor="system",
        action="health.check",
        resource_type="instance",
        resource_id="i-123456",
        details={"status": "ok"},
        ip_address=None,
    )

    csv_output = await export_audit_logs(db_session, format="csv")
    assert isinstance(csv_output, str)

    reader = list(csv.reader(io.StringIO(csv_output)))
    assert len(reader) == 3  # Header + 2 rows

    header = reader[0]
    expected_header = ["id", "timestamp", "actor", "action", "resource_type", "resource_id", "details", "ip_address"]
    assert header == expected_header

    # Verify first data row
    row1 = reader[1]
    assert row1[2] == "operator, senior"
    assert row1[3] == "promotion.execute"
    assert row1[4] == "promotion"
    assert row1[5] == "promo-999"
    # Ensure JSON details round-trip through CSV parsing accurately
    parsed_details = json.loads(row1[6])
    assert parsed_details["note"] == 'Contains "quotes", commas, and\nnewlines'
    assert row1[7] == "10.0.0.5"

    # Verify second data row
    row2 = reader[2]
    assert row2[2] == "system"
    assert row2[3] == "health.check"
    assert row2[4] == "instance"
    assert row2[5] == "i-123456"
    assert row2[7] == ""


@pytest.mark.asyncio
async def test_export_audit_logs_unsupported_format_raises(db_session: AsyncSession):
    """Verify export_audit_logs raises ValueError for invalid formats."""
    with pytest.raises(ValueError) as exc_info:
        await export_audit_logs(db_session, format="xml")
    assert "Unsupported export format" in str(exc_info.value)


# ==============================================================================
# API Endpoint Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_api_get_audit_logs_endpoint(client: TestClient, db_session: AsyncSession):
    """Verify GET /api/audit endpoint returns 200 with filtered and paginated records."""
    await log_audit(db_session, actor="alice", action="site.create", resource_type="site")
    await log_audit(db_session, actor="bob", action="instance.scan", resource_type="instance")
    await log_audit(db_session, actor="alice", action="site.delete", resource_type="site")

    # 1. Unfiltered query
    res = client.get("/api/audit")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 3

    # 2. Filter by actor
    res_alice = client.get("/api/audit?actor=alice")
    assert res_alice.status_code == 200
    assert len(res_alice.json()) == 2

    # 3. Filter by resource_type
    res_site = client.get("/api/audit?resource_type=site")
    assert res_site.status_code == 200
    assert len(res_site.json()) == 2

    # 4. Pagination
    res_page = client.get("/api/audit?limit=1&offset=0")
    assert res_page.status_code == 200
    assert len(res_page.json()) == 1

    # 5. Route under /api/v1/audit as well
    res_v1 = client.get("/api/v1/audit")
    assert res_v1.status_code == 200
    assert len(res_v1.json()) == 3


@pytest.mark.asyncio
async def test_api_export_audit_json_and_csv_endpoints(client: TestClient, db_session: AsyncSession):
    """Verify GET /api/audit/export endpoint exports JSON and RFC 4180 CSV downloads."""
    await log_audit(
        db_session,
        actor="secops",
        action="user.mfa_enable",
        resource_type="user",
        resource_id="usr-42",
        details={"status": "enabled"},
    )

    # 1. JSON export
    res_json = client.get("/api/audit/export?format=json")
    assert res_json.status_code == 200
    assert "attachment; filename=audit_logs.json" in res_json.headers.get("content-disposition", "")
    json_data = res_json.json()
    assert isinstance(json_data, list)
    assert len(json_data) == 1
    assert json_data[0]["actor"] == "secops"

    # 2. CSV export
    res_csv = client.get("/api/audit/export?format=csv")
    assert res_csv.status_code == 200
    assert "text/csv" in res_csv.headers.get("content-type", "")
    assert "attachment; filename=audit_logs.csv" in res_csv.headers.get("content-disposition", "")
    reader = list(csv.reader(io.StringIO(res_csv.text)))
    assert len(reader) == 2  # Header + 1 row
    assert reader[0][0] == "id"
    assert reader[1][2] == "secops"

    # 3. Invalid format -> 400 Bad Request
    res_invalid = client.get("/api/audit/export?format=xlsx")
    assert res_invalid.status_code == 400
    assert "Invalid format" in res_invalid.json()["detail"]


# ==============================================================================
# Immutability and Append-Only Guard Tests
# ==============================================================================

def test_audit_api_disallows_put_patch_delete(client: TestClient):
    """Verify no PUT, PATCH, or DELETE endpoints exist for /api/audit (append-only enforcement)."""
    # Root /api/audit
    res_put = client.put("/api/audit", json={"actor": "hacker"})
    assert res_put.status_code in (404, 405)

    res_patch = client.patch("/api/audit", json={"actor": "hacker"})
    assert res_patch.status_code in (404, 405)

    res_del = client.delete("/api/audit")
    assert res_del.status_code in (404, 405)

    # Specific entry /api/audit/1
    res_item_put = client.put("/api/audit/1", json={"actor": "hacker"})
    assert res_item_put.status_code in (404, 405)

    res_item_patch = client.patch("/api/audit/1", json={"actor": "hacker"})
    assert res_item_patch.status_code in (404, 405)

    res_item_del = client.delete("/api/audit/1")
    assert res_item_del.status_code in (404, 405)


def test_audit_router_inspect_registered_methods():
    """Programmatically inspect all registered routes under /api/audit to confirm only GET/HEAD/OPTIONS exist."""
    openapi_schema = app.openapi()
    paths = openapi_schema.get("paths", {})

    audit_paths = {
        path: methods for path, methods in paths.items()
        if path.startswith("/api/audit") or path.startswith("/api/v1/audit")
    }

    assert len(audit_paths) > 0, "Expected at least one registered audit path in OpenAPI schema"

    allowed_http_methods = {"get", "head", "options"}
    for path, methods_dict in audit_paths.items():
        # Ensure no mutating HTTP methods (POST, PUT, PATCH, DELETE) exist
        disallowed = set(methods_dict.keys()) - allowed_http_methods
        assert not disallowed, f"Disallowed HTTP methods {disallowed} found on audit route {path}"

    # Also inspect audit_router routes directly
    for route in audit_router.routes:
        if hasattr(route, "methods"):
            disallowed_methods = set(route.methods) - {"GET", "HEAD", "OPTIONS"}
            assert not disallowed_methods, f"Disallowed methods {disallowed_methods} on router route {route}"
