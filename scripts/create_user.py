#!/usr/bin/env python3
"""Bootstrap user creation and management script for WPFleet.

Creates administrative or operator users, updates user passwords, and unlocks accounts.
Ensures idempotent execution and writes immutable audit log entries.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

# Ensure project root and backend directory are in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_ROOT / "backend"

for p in (str(BACKEND_DIR), str(PROJECT_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

try:
    from app.config import get_settings
    from app.core.audit import log_audit
    from app.core.security import hash_password, verify_password
    from app.database import Base
    import app.models  # Ensure all models are registered on Base.metadata
    from app.models.user import User
    from app.models.audit import AuditEntry
except ImportError:
    from backend.app.config import get_settings
    from backend.app.core.audit import log_audit
    from backend.app.core.security import hash_password, verify_password
    from backend.app.database import Base
    import backend.app.models  # Ensure all models are registered on Base.metadata
    from backend.app.models.user import User
    from backend.app.models.audit import AuditEntry


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser for create_user script."""
    settings = get_settings()
    default_db_url = settings.DATABASE_URL

    parser = argparse.ArgumentParser(
        description="Bootstrap or manage WPFleet user accounts."
    )
    parser.add_argument(
        "--username",
        type=str,
        default=None,
        help="Username for the account to create, update, or unlock.",
    )
    parser.add_argument(
        "--password",
        type=str,
        default=None,
        help="Account password. If omitted, you will be prompted securely.",
    )
    parser.add_argument(
        "--role",
        type=str,
        default="admin",
        help="User role (default: 'admin').",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=default_db_url,
        help=f"Database connection URL (default from settings: '{default_db_url}').",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Bypass the 12-character minimum password length guard.",
    )
    parser.add_argument(
        "--update-password",
        action="store_true",
        default=False,
        help="Update the password of an existing user.",
    )
    parser.add_argument(
        "--unlock",
        type=str,
        nargs="?",
        const="",
        default=None,
        help="Unlock a locked user account (pass username or use with --username).",
    )
    return parser


async def run_create_user(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Execute user creation, password update, or account unlock."""
    # Determine mode: unlock vs create/update
    if args.unlock is not None:
        target_username = args.unlock if args.unlock != "" else args.username
        if not target_username:
            parser.error("Must specify a username to unlock (via --unlock <username> or --username <username>)")
    else:
        if not args.username:
            parser.error("the following arguments are required: --username")
        target_username = args.username

    # Set up database engine & session
    db_url = args.database_url or get_settings().DATABASE_URL
    engine = create_async_engine(db_url, echo=False)

    if db_url.startswith("sqlite"):
        @event.listens_for(engine.sync_engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            try:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA foreign_keys=ON;")
                cursor.close()
            except Exception:
                pass

    session_factory = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    try:
        # Ensure database tables exist
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with session_factory() as session:
            # Handle account unlock mode
            if args.unlock is not None:
                stmt = select(User).where(User.username == target_username)
                result = await session.execute(stmt)
                user = result.scalar_one_or_none()

                if user is None:
                    print(f"Error: User '{target_username}' does not exist.", file=sys.stderr)
                    return 1

                user.is_active = True
                if hasattr(user, "failed_login_attempts"):
                    setattr(user, "failed_login_attempts", 0)
                if hasattr(user, "locked_until"):
                    setattr(user, "locked_until", None)
                if hasattr(user, "last_failed_login_at"):
                    setattr(user, "last_failed_login_at", None)

                await session.commit()
                await session.refresh(user)

                await log_audit(
                    db=session,
                    actor="bootstrap-script",
                    action="user.unlock",
                    resource_type="user",
                    resource_id=str(user.id),
                    details={"username": target_username},
                )
                print(f"user '{target_username}' unlocked successfully (id={user.id})")
                return 0

            # Handle password prompt if not provided
            password = args.password
            if password is None:
                password = getpass.getpass("Enter password: ")

            # Enforce 12-character minimum password length guard unless --force
            if len(password) < 12 and not args.force:
                print(
                    "Error: Password must be at least 12 characters long. Use --force to override.",
                    file=sys.stderr,
                )
                return 1

            hashed_pwd = hash_password(password)

            # Check if user already exists
            stmt = select(User).where(User.username == target_username)
            result = await session.execute(stmt)
            existing_user = result.scalar_one_or_none()

            if existing_user is not None:
                if not args.update_password:
                    # Idempotent no-op
                    print(f"user '{target_username}' already exists (id={existing_user.id})")
                    return 0
                else:
                    # Update password
                    existing_user.hashed_password = hashed_pwd
                    if args.role:
                        existing_user.role = args.role
                    await session.commit()
                    await session.refresh(existing_user)

                    await log_audit(
                        db=session,
                        actor="bootstrap-script",
                        action="user.password_changed",
                        resource_type="user",
                        resource_id=str(existing_user.id),
                        details={"username": target_username},
                    )
                    print(f"user '{target_username}' password updated successfully (id={existing_user.id})")
                    return 0
            else:
                if args.update_password:
                    print(f"Error: User '{target_username}' does not exist.", file=sys.stderr)
                    return 1

                new_user = User(
                    username=target_username,
                    hashed_password=hashed_pwd,
                    role=args.role,
                    is_active=True,
                )
                session.add(new_user)
                await session.commit()
                await session.refresh(new_user)

                await log_audit(
                    db=session,
                    actor="bootstrap-script",
                    action="user.create",
                    resource_type="user",
                    resource_id=str(new_user.id),
                    details={"username": target_username, "role": args.role},
                )
                print(f"user '{target_username}' created successfully (id={new_user.id}, role={args.role})")
                return 0
    finally:
        await engine.dispose()


async def async_main(argv: Optional[Sequence[str]] = None) -> int:
    """Async main entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return await run_create_user(args, parser)


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Synchronous CLI entry point."""
    exit_code = asyncio.run(async_main(argv))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
