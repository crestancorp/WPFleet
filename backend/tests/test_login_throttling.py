"""Tests for login throttling and account lockout (Task R10, finding M10).

Sprint 1 shipped a login endpoint with no rate limit, no failed-attempt counter,
no lockout, and no audit trail of failures — brute force against a single-user
deployment was both unimpeded and invisible.

Verifies:
1. Five consecutive failures lock the account.
2. The correct password is still rejected while the account is locked.
3. The lock expires and login works again afterwards.
4. A successful login resets the counter.
5. Every failure produces an audit row.
6. The response never distinguishes "locked" from "wrong password".
7. A wrong second factor also counts toward lockout.
8. The per-IP backoff layer counts, decays, and clears correctly.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.api.auth import GENERIC_AUTH_FAILURE_DETAIL, is_locked
    from app.core import throttle
    from app.core.security import hash_password
    from app.database import Base, get_db
    from app.main import app
    from app.models.audit import AuditEntry
    from app.models.user import User
except ImportError:
    from backend.app.api.auth import GENERIC_AUTH_FAILURE_DETAIL, is_locked
    from backend.app.core import throttle
    from backend.app.core.security import hash_password
    from backend.app.database import Base, get_db
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry
    from backend.app.models.user import User


PLAINTEXT_PASSWORD = "OperatorPass1234!"
WRONG_PASSWORD = "DefinitelyNotIt999!"


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture(autouse=True)
def _reset_ip_throttle():
    """The per-IP counter is module-level state; isolate every test from it."""
    throttle.reset_ip_throttle()
    yield
    throttle.reset_ip_throttle()


@pytest.fixture
async def test_engine():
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
    return async_sessionmaker(bind=test_engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def async_client(session_factory) -> AsyncGenerator[AsyncClient, None]:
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
    now = datetime.now(timezone.utc)
    user = User(
        username="throttle_operator",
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


async def _login(client: AsyncClient, username: str, password: str, **kwargs):
    return await client.post(
        "/api/auth/login", json={"username": username, "password": password}, **kwargs
    )


# ==============================================================================
# 1. Account lockout
# ==============================================================================


@pytest.mark.asyncio
async def test_five_failures_locks_the_account(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Five consecutive wrong passwords set locked_until."""
    for _ in range(throttle.MAX_FAILED_ATTEMPTS):
        resp = await _login(async_client, seeded_user.username, WRONG_PASSWORD)
        assert resp.status_code == 401

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == throttle.MAX_FAILED_ATTEMPTS
    assert seeded_user.locked_until is not None
    assert is_locked(seeded_user)


@pytest.mark.asyncio
async def test_correct_password_rejected_while_locked(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A locked account rejects even the correct password."""
    seeded_user.failed_login_attempts = throttle.MAX_FAILED_ATTEMPTS
    seeded_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=15)
    await db_session.commit()

    resp = await _login(async_client, seeded_user.username, PLAINTEXT_PASSWORD)
    assert resp.status_code == 401
    assert resp.json()["detail"] == GENERIC_AUTH_FAILURE_DETAIL


@pytest.mark.asyncio
async def test_lock_expires_and_login_succeeds(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Once the lockout window has passed, the correct password works again."""
    seeded_user.failed_login_attempts = throttle.MAX_FAILED_ATTEMPTS
    seeded_user.locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()

    resp = await _login(async_client, seeded_user.username, PLAINTEXT_PASSWORD)
    assert resp.status_code == 200

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == 0
    assert seeded_user.locked_until is None


@pytest.mark.asyncio
async def test_successful_login_resets_the_counter(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A success below the threshold clears accumulated failures."""
    for _ in range(3):
        await _login(async_client, seeded_user.username, WRONG_PASSWORD)

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == 3

    resp = await _login(async_client, seeded_user.username, PLAINTEXT_PASSWORD)
    assert resp.status_code == 200

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == 0


@pytest.mark.asyncio
async def test_lockout_response_is_indistinguishable_from_wrong_password(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """The endpoint must not confirm that an account exists or that it is locked."""
    wrong_resp = await _login(async_client, seeded_user.username, WRONG_PASSWORD)
    unknown_resp = await _login(async_client, "no_such_user", WRONG_PASSWORD)

    seeded_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=15)
    await db_session.commit()
    locked_resp = await _login(async_client, seeded_user.username, PLAINTEXT_PASSWORD)

    assert wrong_resp.status_code == unknown_resp.status_code == locked_resp.status_code == 401
    assert (
        wrong_resp.json()["detail"]
        == unknown_resp.json()["detail"]
        == locked_resp.json()["detail"]
        == GENERIC_AUTH_FAILURE_DETAIL
    )


@pytest.mark.asyncio
async def test_unknown_username_does_not_raise(
    async_client: AsyncClient, seeded_user: User
):
    """Throttling logic must tolerate a nonexistent user without erroring."""
    for _ in range(throttle.MAX_FAILED_ATTEMPTS + 1):
        resp = await _login(async_client, "ghost_user", WRONG_PASSWORD)
        assert resp.status_code == 401


# ==============================================================================
# 2. Audit coverage of throttling events
# ==============================================================================


@pytest.mark.asyncio
async def test_every_failure_and_the_lock_event_are_audited(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Each failure writes a row, and crossing the threshold writes auth.login_locked."""
    for _ in range(throttle.MAX_FAILED_ATTEMPTS):
        await _login(async_client, seeded_user.username, WRONG_PASSWORD)

    failed = (
        await db_session.execute(
            select(AuditEntry).where(AuditEntry.action == "auth.login_failed")
        )
    ).scalars().all()
    assert len(failed) == throttle.MAX_FAILED_ATTEMPTS

    locked = (
        await db_session.execute(
            select(AuditEntry).where(AuditEntry.action == "auth.login_locked")
        )
    ).scalars().all()
    assert len(locked) == 1
    assert locked[0].actor == seeded_user.username
    assert "locked_until" in (locked[0].details_json or "")


@pytest.mark.asyncio
async def test_attempt_against_locked_account_is_audited(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """An attempt during lockout is recorded with the account_locked reason."""
    seeded_user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=15)
    await db_session.commit()

    await _login(async_client, seeded_user.username, PLAINTEXT_PASSWORD)

    entries = (
        await db_session.execute(
            select(AuditEntry).where(AuditEntry.action == "auth.login_failed")
        )
    ).scalars().all()
    assert len(entries) == 1
    assert "account_locked" in (entries[0].details_json or "")


# ==============================================================================
# 3. MFA failures count toward lockout
# ==============================================================================


@pytest.mark.asyncio
async def test_wrong_totp_code_counts_toward_lockout(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """A correct password with a wrong second factor is still a failed attempt.

    This guards the subtle bug where clearing the counter on a correct password
    alone would let an attacker who knows the password retry codes forever.
    """
    seeded_user.totp_secret = pyotp.random_base32()
    seeded_user.totp_enabled = True
    await db_session.commit()

    for _ in range(throttle.MAX_FAILED_ATTEMPTS):
        resp = await async_client.post(
            "/api/auth/login",
            json={
                "username": seeded_user.username,
                "password": PLAINTEXT_PASSWORD,
                "mfa_code": "000000",
            },
        )
        assert resp.status_code == 401

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == throttle.MAX_FAILED_ATTEMPTS
    assert is_locked(seeded_user)


@pytest.mark.asyncio
async def test_successful_mfa_login_clears_counter(
    async_client: AsyncClient, db_session: AsyncSession, seeded_user: User
):
    """Completing both factors clears accumulated failures."""
    secret = pyotp.random_base32()
    seeded_user.totp_secret = secret
    seeded_user.totp_enabled = True
    seeded_user.failed_login_attempts = 2
    await db_session.commit()

    resp = await async_client.post(
        "/api/auth/login",
        json={
            "username": seeded_user.username,
            "password": PLAINTEXT_PASSWORD,
            "mfa_code": pyotp.TOTP(secret).now(),
        },
    )
    assert resp.status_code == 200

    await db_session.refresh(seeded_user)
    assert seeded_user.failed_login_attempts == 0


# ==============================================================================
# 4. Per-IP backoff layer
# ==============================================================================


def test_ip_failures_accumulate_and_clear():
    """Recording increments the count; clearing resets it."""
    assert throttle.get_ip_failure_count("198.51.100.7") == 0
    for expected in range(1, 4):
        assert throttle.record_ip_failure("198.51.100.7") == expected
    assert throttle.get_ip_failure_count("198.51.100.7") == 3

    throttle.clear_ip_failures("198.51.100.7")
    assert throttle.get_ip_failure_count("198.51.100.7") == 0


def test_ip_window_expiry_resets_the_count(monkeypatch):
    """A count older than the window is discarded rather than accumulating forever."""
    clock = {"t": 1000.0}
    monkeypatch.setattr(throttle.time, "monotonic", lambda: clock["t"])

    throttle.record_ip_failure("198.51.100.8")
    assert throttle.get_ip_failure_count("198.51.100.8") == 1

    clock["t"] += throttle.IP_WINDOW_SECONDS + 1
    assert throttle.get_ip_failure_count("198.51.100.8") == 0


def test_ip_backoff_is_zero_below_threshold_and_capped_above():
    """No delay below the threshold; growth above it, bounded."""
    assert throttle.ip_backoff_seconds(0) == 0.0
    assert throttle.ip_backoff_seconds(throttle.IP_FAILURE_THRESHOLD) == 0.0
    assert throttle.ip_backoff_seconds(throttle.IP_FAILURE_THRESHOLD + 1) > 0.0
    assert throttle.ip_backoff_seconds(10_000) == throttle.IP_MAX_BACKOFF_SECONDS


def test_ip_helpers_tolerate_missing_ip():
    """A request with no resolvable IP must not blow up the login path."""
    assert throttle.record_ip_failure(None) == 0
    assert throttle.get_ip_failure_count(None) == 0
    throttle.clear_ip_failures(None)


@pytest.mark.asyncio
async def test_apply_ip_backoff_returns_zero_below_threshold():
    """Below the threshold the login path is not delayed at all."""
    throttle.record_ip_failure("198.51.100.9")
    assert await throttle.apply_ip_backoff("198.51.100.9") == 0.0
