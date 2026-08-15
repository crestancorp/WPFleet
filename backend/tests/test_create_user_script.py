"""Tests for the bootstrap user creation script (scripts/create_user.py).

Verifies:
- User creation persists a database row with verifiable password hash.
- Idempotency: re-running with same username is a no-op and exits 0.
- Password updates with --update-password update the password hash.
- Enforcing password length >= 12 characters unless --force is passed.
- Audit entries are recorded in audit_entries table with correct actor and action.
- Account unlock with --unlock resets active status and logs audit entry.
- Subprocess CLI execution and --help exit code 0.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure scripts and backend are importable
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
SCRIPTS_DIR = ROOT_DIR / "scripts"

for p in (str(SCRIPTS_DIR), str(BACKEND_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from create_user import async_main, build_parser, run_create_user

try:
    from app.core.security import verify_password
    from app.database import Base
    from app.models.audit import AuditEntry
    from app.models.user import User
except ImportError:
    from backend.app.core.security import verify_password
    from backend.app.database import Base
    from backend.app.models.audit import AuditEntry
    from backend.app.models.user import User


@pytest.fixture
def temp_db_url():
    """Provide a temporary SQLite database URL for isolated testing using tempfile."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "test_wpfleet.db"
        yield f"sqlite+aiosqlite:///{db_file.as_posix()}"


@pytest.mark.asyncio
async def test_create_user_persists_user_with_valid_hash(temp_db_url):
    """Creating a user persists a row in DB with valid bcrypt hash verification."""
    username = "admin_user"
    password = "SuperSecretPassword123!"
    role = "admin"

    exit_code = await async_main([
        "--username", username,
        "--password", password,
        "--role", role,
        "--database-url", temp_db_url,
    ])
    assert exit_code == 0

    # Verify directly in the DB
    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        assert user is not None
        assert user.username == username
        assert user.role == role
        assert user.is_active is True
        assert verify_password(password, user.hashed_password) is True

        # Verify audit log entry
        audit_res = await session.execute(
            select(AuditEntry).where(AuditEntry.resource_id == str(user.id))
        )
        audit_entries = audit_res.scalars().all()
        assert len(audit_entries) == 1
        entry = audit_entries[0]
        assert entry.actor == "bootstrap-script"
        assert entry.action == "user.create"
        assert entry.resource_type == "user"
        assert username in entry.details_json
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_user_idempotent_rerun_is_noop(temp_db_url, capsys):
    """Running again with same username is a no-op and exits 0 without duplicate rows."""
    username = "idempotent_admin"
    password = "InitialPassword123!"

    # First run
    code1 = await async_main([
        "--username", username,
        "--password", password,
        "--database-url", temp_db_url,
    ])
    assert code1 == 0

    # Second run with different password but no --update-password
    code2 = await async_main([
        "--username", username,
        "--password", "DifferentPassword456!",
        "--database-url", temp_db_url,
    ])
    assert code2 == 0

    captured = capsys.readouterr()
    assert f"user '{username}' already exists" in captured.out

    # Verify only 1 user exists and original password is unchanged
    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        users = result.scalars().all()
        assert len(users) == 1
        user = users[0]
        assert verify_password(password, user.hashed_password) is True
        assert verify_password("DifferentPassword456!", user.hashed_password) is False

        # Only one create audit entry exists
        audit_res = await session.execute(
            select(AuditEntry).where(AuditEntry.resource_id == str(user.id))
        )
        audit_entries = audit_res.scalars().all()
        assert len(audit_entries) == 1
        assert audit_entries[0].action == "user.create"
    await engine.dispose()


@pytest.mark.asyncio
async def test_create_user_update_password(temp_db_url):
    """Using --update-password updates the password hash and records audit log."""
    username = "updating_user"
    initial_pw = "OriginalPass1234!"
    new_pw = "NewSecurePass5678!"

    # Create user
    code1 = await async_main([
        "--username", username,
        "--password", initial_pw,
        "--database-url", temp_db_url,
    ])
    assert code1 == 0

    # Update password
    code2 = await async_main([
        "--username", username,
        "--password", new_pw,
        "--update-password",
        "--database-url", temp_db_url,
    ])
    assert code2 == 0

    # Verify DB state
    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        assert user is not None
        assert verify_password(initial_pw, user.hashed_password) is False
        assert verify_password(new_pw, user.hashed_password) is True

        # Check audit trail: 1 create + 1 password_changed
        audit_res = await session.execute(
            select(AuditEntry)
            .where(AuditEntry.resource_id == str(user.id))
            .order_by(AuditEntry.id.asc())
        )
        entries = audit_res.scalars().all()
        assert len(entries) == 2
        assert entries[0].action == "user.create"
        assert entries[1].action == "user.password_changed"
        assert entries[1].actor == "bootstrap-script"
    await engine.dispose()


@pytest.mark.asyncio
async def test_update_password_nonexistent_user_fails(temp_db_url, capsys):
    """Updating password on a non-existent user exits with non-zero code."""
    code = await async_main([
        "--username", "nonexistent_user",
        "--password", "SomeValidPass123!",
        "--update-password",
        "--database-url", temp_db_url,
    ])
    assert code != 0
    captured = capsys.readouterr()
    assert "does not exist" in captured.err


@pytest.mark.asyncio
async def test_short_password_without_force_fails(temp_db_url, capsys):
    """Passwords < 12 characters without --force fail and exit non-zero."""
    short_pw = "short_pw"
    assert len(short_pw) < 12

    code = await async_main([
        "--username", "short_user",
        "--password", short_pw,
        "--database-url", temp_db_url,
    ])
    assert code != 0

    captured = capsys.readouterr()
    assert "at least 12 characters long" in captured.err


@pytest.mark.asyncio
async def test_short_password_with_force_succeeds(temp_db_url):
    """Passwords < 12 characters with --force succeed."""
    short_pw = "short_pw"

    code = await async_main([
        "--username", "forced_user",
        "--password", short_pw,
        "--force",
        "--database-url", temp_db_url,
    ])
    assert code == 0

    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == "forced_user"))
        user = result.scalar_one_or_none()
        assert user is not None
        assert verify_password(short_pw, user.hashed_password) is True
    await engine.dispose()


@pytest.mark.asyncio
async def test_password_prompt_via_getpass(temp_db_url):
    """If --password is omitted, getpass is prompted to securely collect password."""
    username = "prompt_user"
    password = "PromptedSecurePassword123!"

    with patch("getpass.getpass", return_value=password) as mock_getpass:
        code = await async_main([
            "--username", username,
            "--database-url", temp_db_url,
        ])
        assert code == 0
        mock_getpass.assert_called_once()

    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        assert user is not None
        assert verify_password(password, user.hashed_password) is True
    await engine.dispose()


@pytest.mark.asyncio
async def test_unlock_existing_user(temp_db_url):
    """Unlocking an existing user sets is_active=True and logs audit event."""
    username = "locked_user"
    password = "InitialPassword123!"

    # Create user initially
    await async_main([
        "--username", username,
        "--password", password,
        "--database-url", temp_db_url,
    ])

    # Deactivate user manually
    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one()
        user.is_active = False
        await session.commit()
    await engine.dispose()

    # Run unlock
    code = await async_main([
        "--unlock", username,
        "--database-url", temp_db_url,
    ])
    assert code == 0

    # Verify user is active and unlock audit entry is logged
    engine = create_async_engine(temp_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one()
        assert user.is_active is True

        audit_res = await session.execute(
            select(AuditEntry).where(
                AuditEntry.resource_id == str(user.id),
                AuditEntry.action == "user.unlock",
            )
        )
        entry = audit_res.scalar_one_or_none()
        assert entry is not None
        assert entry.actor == "bootstrap-script"
    await engine.dispose()


@pytest.mark.asyncio
async def test_unlock_nonexistent_user_fails(temp_db_url, capsys):
    """Unlocking a non-existent user returns exit code 1."""
    code = await async_main([
        "--unlock", "does_not_exist",
        "--database-url", temp_db_url,
    ])
    assert code != 0
    captured = capsys.readouterr()
    assert "does not exist" in captured.err


def test_cli_help_exits_zero():
    """python scripts/create_user.py --help must exit 0."""
    script_path = str(SCRIPTS_DIR / "create_user.py")
    res = subprocess.run([sys.executable, script_path, "--help"], capture_output=True, text=True)
    assert res.returncode == 0
    assert "Bootstrap or manage WPFleet user accounts." in res.stdout


def test_cli_subprocess_idempotency():
    """Direct CLI execution: running twice against temp DB yields one user and exit 0 both times."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "cli_test.db"
        db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
        script_path = str(SCRIPTS_DIR / "create_user.py")

        cmd = [
            sys.executable,
            script_path,
            "--username", "cli_admin",
            "--password", "ValidCLIPassword123!",
            "--role", "admin",
            "--database-url", db_url,
        ]

        # First run: creates user
        res1 = subprocess.run(cmd, capture_output=True, text=True)
        assert res1.returncode == 0
        assert "created successfully" in res1.stdout

        # Second run: no-op, user already exists
        res2 = subprocess.run(cmd, capture_output=True, text=True)
        assert res2.returncode == 0
        assert "already exists" in res2.stdout
