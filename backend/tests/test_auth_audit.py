"""Tests for authentication event auditing (Task R9, finding H1).

PRD §10 requires audit records for every privileged operation; authentication is
the canonical one. Sprint 1 shipped `log_audit` but never called it from any auth
handler, and the Week 1 checkpoint test hid the gap by writing the audit row
itself before asserting on it.

Verifies:
1. Successful login writes exactly one `auth.login` entry, authored by the endpoint.
2. Failed login (bad password, unknown user, inactive user) writes `auth.login_failed`.
3. MFA setup / enable / verify and password change all write audit entries.
4. No audit entry ever contains a password, TOTP secret, or issued token.
5. Client IP is resolved from X-Forwarded-For when present (the app runs behind an ALB).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import AsyncGenerator

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.core.audit import client_ip_from_request
    from app.core.security import create_access_token, hash_password
    from app.database import Base, get_db
    from app.main import app
    from app.models.audit import AuditEntry
    from app.models.user import User
except ImportError:
    from backend.app.core.audit import client_ip_from_request
    from backend.app.core.security import create_access_token, hash_password
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry
    from backend.app.models.user import User


PLAINTEXT_PASSWORD = "OperatorPass1234!"


# ==============================================================================
# Fixtures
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
    return async_sessionmaker(bind=test_engine, expire_on_commit=False, class_=AsyncSession)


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
    """Seed an active user with a known password."""
    now = datetime.now(timezone.utc)
    user = User(
        username="audit_operator",
        hashed_password=hash_password(PLAINTEXT_PASSWORD),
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
    """Authorization headers for the seeded user."""
    token = create_access_token(
        data={
            "sub": seeded_user.username,
            "user_id": seeded_user.id,
            "role": seeded_user.role,
        }
    )
    return {"Authorization": f"Bearer {token}"}


async def _entries(db: AsyncSession, action: str | None = None) -> list[AuditEntry]:
    """Return audit entries, optionally filtered by action."""
    stmt = select(AuditEntry)
    if action is not None:
        stmt = stmt.where(AuditEntry.action == action)
    result = await db.execute(stmt)
    return list(result.scalars().all())


# ==============================================================================
# 1. Successful authentication
# ==============================================================================


@pytest.mark.asyncio
async def test_successful_login_writes_single_audit_entry(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A successful login writes exactly one auth.login entry, written by the endpoint."""
    resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": PLAINTEXT_PASSWORD},
    )
    assert resp.status_code == 200

    entries = await _entries(db_session, "auth.login")
    assert len(entries) == 1

    entry = entries[0]
    assert entry.actor == seeded_user.username
    assert entry.resource_type == "auth"
    assert entry.resource_id == str(seeded_user.id)
    assert entry.timestamp is not None


@pytest.mark.asyncio
async def test_login_audit_records_client_ip(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """The originating client IP is taken from X-Forwarded-For, not the ALB hop."""
    resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": PLAINTEXT_PASSWORD},
        headers={"X-Forwarded-For": "203.0.113.42, 10.0.1.7"},
    )
    assert resp.status_code == 200

    entries = await _entries(db_session, "auth.login")
    assert entries[0].ip_address == "203.0.113.42"


# ==============================================================================
# 2. Failed authentication
# ==============================================================================


@pytest.mark.asyncio
async def test_wrong_password_writes_login_failed_entry(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A wrong password is audited as auth.login_failed with the reason."""
    resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": "WrongPassword999!"},
    )
    assert resp.status_code == 401

    entries = await _entries(db_session, "auth.login_failed")
    assert len(entries) == 1
    assert entries[0].actor == seeded_user.username
    assert "bad_password" in (entries[0].details_json or "")

    # No successful login row was written.
    assert await _entries(db_session, "auth.login") == []


@pytest.mark.asyncio
async def test_unknown_username_is_still_audited(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A login attempt for a nonexistent user is recorded — this is the brute-force signal."""
    resp = await async_client.post(
        "/api/auth/login",
        json={"username": "no_such_operator", "password": "whatever123"},
    )
    assert resp.status_code == 401

    entries = await _entries(db_session, "auth.login_failed")
    assert len(entries) == 1
    assert entries[0].actor == "no_such_operator"
    assert "unknown_user" in (entries[0].details_json or "")


@pytest.mark.asyncio
async def test_inactive_user_login_is_audited(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A deactivated account's login attempt is audited with the inactive reason."""
    seeded_user.is_active = False
    await db_session.commit()

    resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": PLAINTEXT_PASSWORD},
    )
    assert resp.status_code == 401

    entries = await _entries(db_session, "auth.login_failed")
    assert len(entries) == 1
    assert "inactive_user" in (entries[0].details_json or "")


@pytest.mark.asyncio
async def test_repeated_failures_accumulate_audit_entries(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Every failed attempt produces its own row, so a brute force is countable."""
    for _ in range(3):
        await async_client.post(
            "/api/auth/login",
            json={"username": seeded_user.username, "password": "WrongPassword999!"},
        )

    entries = await _entries(db_session, "auth.login_failed")
    assert len(entries) == 3


# ==============================================================================
# 3. MFA and password change
# ==============================================================================


@pytest.mark.asyncio
async def test_mfa_setup_and_enable_are_audited(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """MFA setup and enable both write audit entries; the secret is never recorded."""
    setup_resp = await async_client.post("/api/auth/mfa/setup", headers=auth_headers)
    assert setup_resp.status_code == 200
    secret = setup_resp.json()["secret"]

    setup_entries = await _entries(db_session, "auth.mfa_setup")
    assert len(setup_entries) == 1
    assert setup_entries[0].actor == seeded_user.username

    code = pyotp.TOTP(secret).now()
    enable_resp = await async_client.post(
        "/api/auth/mfa/enable", json={"code": code}, headers=auth_headers
    )
    assert enable_resp.status_code == 200

    enable_entries = await _entries(db_session, "auth.mfa_enable")
    assert len(enable_entries) == 1

    # The TOTP secret must not appear anywhere in the audit trail.
    for entry in await _entries(db_session):
        assert secret not in (entry.details_json or "")


@pytest.mark.asyncio
async def test_bad_mfa_enable_code_is_audited(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """An invalid enable code writes auth.mfa_enable_failed."""
    await async_client.post("/api/auth/mfa/setup", headers=auth_headers)

    resp = await async_client.post(
        "/api/auth/mfa/enable", json={"code": "000000"}, headers=auth_headers
    )
    assert resp.status_code == 400

    entries = await _entries(db_session, "auth.mfa_enable_failed")
    assert len(entries) == 1
    assert "invalid_totp_code" in (entries[0].details_json or "")


@pytest.mark.asyncio
async def test_mfa_challenge_and_verify_are_audited(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Login with MFA enabled audits the challenge, then the verification."""
    secret = pyotp.random_base32()
    seeded_user.totp_secret = secret
    seeded_user.totp_enabled = True
    await db_session.commit()

    login_resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": PLAINTEXT_PASSWORD},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["mfa_required"] is True
    mfa_token = login_resp.json()["mfa_token"]

    assert len(await _entries(db_session, "auth.mfa_challenge_issued")) == 1

    verify_resp = await async_client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": mfa_token, "code": pyotp.TOTP(secret).now()},
    )
    assert verify_resp.status_code == 200
    assert len(await _entries(db_session, "auth.mfa_verify")) == 1


@pytest.mark.asyncio
async def test_password_change_success_and_failure_are_audited(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """Password change writes an audit entry on both the success and failure paths."""
    bad_resp = await async_client.post(
        "/api/auth/change-password",
        json={"current_password": "TotallyWrong123!", "new_password": "NewPassword456!"},
        headers=auth_headers,
    )
    assert bad_resp.status_code == 400
    assert len(await _entries(db_session, "auth.password_change_failed")) == 1

    good_resp = await async_client.post(
        "/api/auth/change-password",
        json={"current_password": PLAINTEXT_PASSWORD, "new_password": "NewPassword456!"},
        headers=auth_headers,
    )
    assert good_resp.status_code == 200
    assert len(await _entries(db_session, "auth.password_changed")) == 1


# ==============================================================================
# 4. Secrets never reach the audit trail
# ==============================================================================


@pytest.mark.asyncio
async def test_no_audit_entry_contains_a_password_or_token(
    async_client: AsyncClient,
    db_session: AsyncSession,
    seeded_user: User,
    auth_headers: dict,
):
    """No credential material survives into any audit column (PRD §10)."""
    attempted_password = "SuperSecretAttempt987!"

    login_resp = await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": PLAINTEXT_PASSWORD},
    )
    issued_token = login_resp.json()["access_token"]

    await async_client.post(
        "/api/auth/login",
        json={"username": seeded_user.username, "password": attempted_password},
    )
    await async_client.post(
        "/api/auth/change-password",
        json={"current_password": PLAINTEXT_PASSWORD, "new_password": "AnotherPassword123!"},
        headers=auth_headers,
    )

    forbidden = [PLAINTEXT_PASSWORD, attempted_password, "AnotherPassword123!", issued_token]

    entries = await _entries(db_session)
    assert entries, "expected audit entries to exist"

    for entry in entries:
        haystack = " ".join(
            str(v)
            for v in (entry.actor, entry.action, entry.resource_type, entry.resource_id,
                      entry.details_json, entry.ip_address)
            if v is not None
        )
        for secret in forbidden:
            assert secret not in haystack, (
                f"credential material leaked into audit entry {entry.id} ({entry.action})"
            )


# ==============================================================================
# 5. Client IP resolution helper
# ==============================================================================


class _FakeClient:
    def __init__(self, host):
        self.host = host


class _FakeRequest:
    def __init__(self, headers=None, host=None):
        self.headers = headers or {}
        self.client = _FakeClient(host) if host else None


def test_client_ip_prefers_forwarded_for():
    """X-Forwarded-For's first entry wins over the direct peer (the ALB)."""
    req = _FakeRequest(headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1"}, host="10.0.0.1")
    assert client_ip_from_request(req) == "203.0.113.9"


def test_client_ip_falls_back_to_peer():
    """Without the header, the direct peer address is used."""
    assert client_ip_from_request(_FakeRequest(host="192.0.2.5")) == "192.0.2.5"


def test_client_ip_handles_missing_information():
    """A request with neither header nor client yields None rather than raising."""
    assert client_ip_from_request(_FakeRequest()) is None
    assert client_ip_from_request(None) is None
