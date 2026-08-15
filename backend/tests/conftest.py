"""Shared pytest fixtures and test configuration for WPFleet backend tests."""

from datetime import datetime, timezone
from typing import AsyncGenerator
import pytest
from httpx import ASGITransport, AsyncClient
from fastapi.testclient import TestClient

try:
    from app.api.auth import get_current_user
    from app.core import throttle
    from app.core.security import create_access_token, hash_password
    from app.database import get_db
    from app.main import app
    from app.models.user import User
except ImportError:
    from backend.app.api.auth import get_current_user
    from backend.app.core import throttle
    from backend.app.core.security import create_access_token, hash_password
    from backend.app.database import get_db
    from backend.app.main import app
    from backend.app.models.user import User


@pytest.fixture(autouse=True)
def reset_login_throttle():
    """Clear the per-IP login failure counter before and after every test.

    The counter in ``app.core.throttle`` is module-level process state (see R10).
    Every test client shares one apparent client IP, so failed-login assertions
    across the suite would otherwise accumulate into a single counter and trip
    the backoff, adding seconds of real sleep to unrelated tests.
    """
    throttle.reset_ip_throttle()
    yield
    throttle.reset_ip_throttle()


@pytest.fixture
def mock_admin_user() -> User:
    """Provide a standard mock Admin User instance."""
    now = datetime.now(timezone.utc)
    return User(
        id=1,
        username="admin",
        role="admin",
        hashed_password=hash_password("adminSecretPassword123!"),
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def mock_operator_user() -> User:
    """Provide a standard mock Operator User instance."""
    now = datetime.now(timezone.utc)
    return User(
        id=2,
        username="operator",
        role="operator",
        hashed_password=hash_password("operatorSecretPass123!"),
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def auth_token(mock_admin_user: User) -> str:
    """Generate a valid JWT Bearer token for mock admin user."""
    return create_access_token(
        data={
            "sub": mock_admin_user.username,
            "user_id": mock_admin_user.id,
            "role": mock_admin_user.role,
        }
    )


@pytest.fixture
def auth_headers(auth_token: str) -> dict:
    """Provide HTTP Authorization headers with a valid Bearer token."""
    return {"Authorization": f"Bearer {auth_token}"}


@pytest.fixture
def authenticated_client(mock_admin_user: User):
    """Provide a FastAPI TestClient with get_current_user overridden."""
    async def override_get_current_user():
        return mock_admin_user

    app.dependency_overrides[get_current_user] = override_get_current_user
    client = TestClient(app)
    yield client
    app.dependency_overrides.pop(get_current_user, None)
