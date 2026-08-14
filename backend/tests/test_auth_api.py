"""Unit and integration tests for WPFleet Auth API.

Tests authentication endpoints:
- POST /api/auth/login (password verification, MFA challenge & direct MFA)
- POST /api/auth/mfa/verify (TOTP code verification & access token issuance)
- POST /api/auth/mfa/setup (TOTP secret and QR URI generation)
- POST /api/auth/mfa/enable (TOTP verification and enabling)
- GET /api/auth/me (authenticated user profile & 401 error conditions)
- POST /api/auth/change-password (password updating & rejection of wrong current password)
- Route aliases under /api/v1/auth/*
- Role-based dependencies (admin / active user guards)
"""

from datetime import datetime, timezone
import pytest
import pyotp
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import hash_password, create_access_token
from app.database import Base, get_db
from app.main import app
from app.models.user import User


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
async def db_session(test_engine):
    """Yield an AsyncSession attached to the test database."""
    session_factory = async_sessionmaker(
        bind=test_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(db_session):
    """Provide an AsyncClient wired with get_db dependency override."""
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
async def test_users(db_session):
    """Seed test users into the database."""
    # Standard user without TOTP
    user1 = User(
        username="admin_user",
        hashed_password=hash_password("adminSecretPass123!"),
        role="admin",
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
    )
    # User with TOTP enabled
    mfa_secret = "JBSWY3DPEHPK3PXP"
    user2 = User(
        username="mfa_user",
        hashed_password=hash_password("mfaSecretPass456!"),
        role="admin",
        totp_secret=mfa_secret,
        totp_enabled=True,
        is_active=True,
    )
    # Operator user without admin privileges
    user3 = User(
        username="operator_user",
        hashed_password=hash_password("operatorPass789!"),
        role="operator",
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
    )
    # Inactive user
    user4 = User(
        username="inactive_user",
        hashed_password=hash_password("inactivePass000!"),
        role="admin",
        totp_secret=None,
        totp_enabled=False,
        is_active=False,
    )

    db_session.add_all([user1, user2, user3, user4])
    await db_session.commit()

    return {
        "admin": user1,
        "mfa": user2,
        "mfa_secret": mfa_secret,
        "operator": user3,
        "inactive": user4,
    }


# ==============================================================================
# Login Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_login_success_without_mfa(client, test_users):
    """Correct username and password for non-MFA user returns access token."""
    response = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mfa_required"] is False
    assert "access_token" in data and data["access_token"] is not None
    assert data["token_type"] == "bearer"
    assert data["user"]["username"] == "admin_user"
    assert data["user"]["role"] == "admin"
    assert data["user"]["totp_enabled"] is False


@pytest.mark.asyncio
async def test_login_wrong_password_returns_401(client, test_users):
    """Wrong password returns 401 Unauthorized."""
    response = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "wrongpassword!"},
    )
    assert response.status_code == 401
    assert "Invalid username or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_login_nonexistent_user_returns_401(client, test_users):
    """Non-existent username returns 401 Unauthorized."""
    response = await client.post(
        "/api/auth/login",
        json={"username": "nonexistent_ghost", "password": "password123"},
    )
    assert response.status_code == 401
    assert "Invalid username or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_login_inactive_user_returns_401(client, test_users):
    """Inactive user credentials return 401 Unauthorized."""
    response = await client.post(
        "/api/auth/login",
        json={"username": "inactive_user", "password": "inactivePass000!"},
    )
    assert response.status_code == 401
    assert "Invalid username or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_login_with_totp_enabled_returns_mfa_challenge(client, test_users):
    """Login for user with TOTP enabled returns MFA challenge and temp token."""
    response = await client.post(
        "/api/auth/login",
        json={"username": "mfa_user", "password": "mfaSecretPass456!"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mfa_required"] is True
    assert data["mfa_token"] is not None
    assert data["access_token"] is None
    assert data["user"] is None


@pytest.mark.asyncio
async def test_login_direct_with_mfa_code_success(client, test_users):
    """Submitting valid mfa_code along with username/password issues full token."""
    totp = pyotp.TOTP(test_users["mfa_secret"])
    valid_code = totp.now()

    response = await client.post(
        "/api/auth/login",
        json={
            "username": "mfa_user",
            "password": "mfaSecretPass456!",
            "mfa_code": valid_code,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mfa_required"] is False
    assert data["access_token"] is not None
    assert data["user"]["username"] == "mfa_user"


@pytest.mark.asyncio
async def test_login_direct_with_wrong_mfa_code_fails(client, test_users):
    """Submitting invalid mfa_code in login request returns 401."""
    response = await client.post(
        "/api/auth/login",
        json={
            "username": "mfa_user",
            "password": "mfaSecretPass456!",
            "mfa_code": "000000",
        },
    )
    assert response.status_code == 401
    assert "Invalid MFA code" in response.json()["detail"]


# ==============================================================================
# MFA Verification Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_mfa_verify_with_valid_code_issues_full_token(client, test_users):
    """POST /api/auth/mfa/verify with valid challenge token and code issues access token."""
    # 1. Login to get MFA challenge token
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "mfa_user", "password": "mfaSecretPass456!"},
    )
    mfa_token = login_res.json()["mfa_token"]

    # 2. Generate TOTP code
    totp = pyotp.TOTP(test_users["mfa_secret"])
    valid_code = totp.now()

    # 3. Verify MFA code
    verify_res = await client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": mfa_token, "code": valid_code},
    )
    assert verify_res.status_code == 200
    data = verify_res.json()
    assert data["mfa_required"] is False
    assert data["access_token"] is not None
    assert data["token_type"] == "bearer"
    assert data["user"]["username"] == "mfa_user"
    assert data["user"]["totp_enabled"] is True


@pytest.mark.asyncio
async def test_mfa_verify_with_invalid_code_returns_401(client, test_users):
    """POST /api/auth/mfa/verify with wrong code returns 401."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "mfa_user", "password": "mfaSecretPass456!"},
    )
    mfa_token = login_res.json()["mfa_token"]

    verify_res = await client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": mfa_token, "code": "000000"},
    )
    assert verify_res.status_code == 401
    assert "Invalid MFA code" in verify_res.json()["detail"]


@pytest.mark.asyncio
async def test_mfa_verify_with_invalid_token_returns_401(client, test_users):
    """POST /api/auth/mfa/verify with invalid MFA token returns 401."""
    verify_res = await client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": "malformed.jwt.token", "code": "123456"},
    )
    assert verify_res.status_code == 401
    assert "Invalid or expired MFA token" in verify_res.json()["detail"]


@pytest.mark.asyncio
async def test_mfa_verify_with_full_access_token_as_mfa_token_fails(client, test_users):
    """Passing a regular access token where an MFA challenge token is required returns 401."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    access_token = login_res.json()["access_token"]

    verify_res = await client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": access_token, "code": "123456"},
    )
    assert verify_res.status_code == 401


# ==============================================================================
# /api/auth/me Endpoint Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_get_me_authenticated_user(client, test_users):
    """GET /api/auth/me with valid Bearer token returns current user profile."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    response = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    user_info = response.json()
    assert user_info["username"] == "admin_user"
    assert user_info["role"] == "admin"
    assert user_info["is_active"] is True
    assert user_info["totp_enabled"] is False


@pytest.mark.asyncio
async def test_get_me_unauthenticated_returns_401(client, test_users):
    """GET /api/auth/me without token returns 401."""
    response = await client.get("/api/auth/me")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_invalid_token_returns_401(client, test_users):
    """GET /api/auth/me with invalid or forged token returns 401."""
    response = await client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer fake.invalid.token"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_with_mfa_challenge_token_fails(client, test_users):
    """GET /api/auth/me with temporary MFA challenge token returns 401."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "mfa_user", "password": "mfaSecretPass456!"},
    )
    mfa_token = login_res.json()["mfa_token"]

    response = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {mfa_token}"},
    )
    assert response.status_code == 401
    assert "MFA challenge token cannot be used" in response.json()["detail"]


# ==============================================================================
# MFA Setup & Enable Flow Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_mfa_setup_and_enable_flow(client, test_users, db_session):
    """Setup MFA generates secret/QR, and enable verifies code and marks totp_enabled=True."""
    # 1. Login as admin_user (no MFA yet)
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    # 2. Call /api/auth/mfa/setup
    setup_res = await client.post(
        "/api/auth/mfa/setup",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert setup_res.status_code == 200
    setup_data = setup_res.json()
    assert "secret" in setup_data
    assert "qr_uri" in setup_data
    secret = setup_data["secret"]
    assert "otpauth://totp/WPFleet:admin_user" in setup_data["qr_uri"]

    # User totp_enabled is still False until verified
    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.json()["totp_enabled"] is False

    # 3. Call /api/auth/mfa/enable with wrong code -> fails
    fail_enable = await client.post(
        "/api/auth/mfa/enable",
        json={"code": "000000"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert fail_enable.status_code == 400

    # 4. Call /api/auth/mfa/enable with correct code -> succeeds
    totp = pyotp.TOTP(secret)
    valid_code = totp.now()
    enable_res = await client.post(
        "/api/auth/mfa/enable",
        json={"code": valid_code},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert enable_res.status_code == 200
    assert enable_res.json()["totp_enabled"] is True

    # 5. Subsequent login now returns MFA challenge!
    next_login = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    assert next_login.status_code == 200
    assert next_login.json()["mfa_required"] is True


@pytest.mark.asyncio
async def test_mfa_enable_without_setup_returns_400(client, test_users):
    """Calling /api/auth/mfa/enable before /mfa/setup returns 400."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    enable_res = await client.post(
        "/api/auth/mfa/enable",
        json={"code": "123456"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert enable_res.status_code == 400
    assert "MFA setup has not been initiated" in enable_res.json()["detail"]


# ==============================================================================
# Password Change Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_change_password_success(client, test_users):
    """POST /api/auth/change-password updates password; old password fails, new password works."""
    # 1. Login with original password
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    # 2. Change password
    change_res = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "adminSecretPass123!",
            "new_password": "BrandNewSecretPassword999!",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert change_res.status_code == 200
    assert change_res.json()["status"] == "success"

    # 3. Old password login now fails
    old_login = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    assert old_login.status_code == 401

    # 4. New password login succeeds
    new_login = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "BrandNewSecretPassword999!"},
    )
    assert new_login.status_code == 200
    assert new_login.json()["access_token"] is not None


@pytest.mark.asyncio
async def test_change_password_wrong_current_password_rejected(client, test_users):
    """POST /api/auth/change-password with wrong current password returns 400."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    change_res = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "completelyWrongPassword",
            "new_password": "BrandNewSecretPassword999!",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert change_res.status_code == 400
    assert "Incorrect current password" in change_res.json()["detail"]


@pytest.mark.asyncio
async def test_change_password_too_short_rejected(client, test_users):
    """POST /api/auth/change-password with short password (< 8 chars) returns 400."""
    login_res = await client.post(
        "/api/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    token = login_res.json()["access_token"]

    change_res = await client.post(
        "/api/auth/change-password",
        json={
            "current_password": "adminSecretPass123!",
            "new_password": "short",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert change_res.status_code == 400
    assert "at least 8 characters" in change_res.json()["detail"]


# ==============================================================================
# Route Aliases & Dependencies Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_v1_router_alias(client, test_users):
    """Verify /api/v1/auth/* endpoints are mapped identically."""
    # Login via /api/v1/auth/login
    res = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin_user", "password": "adminSecretPass123!"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]

    # Me via /api/v1/auth/me
    me_res = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "admin_user"
