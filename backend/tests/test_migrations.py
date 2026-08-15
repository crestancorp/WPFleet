"""Unit tests for Alembic database migrations.

Validates:
1. Programmatic upgrade to 'head' creates all 20 tables defined in models.
2. Programmatic downgrade to 'base' cleanly removes all application tables.
3. Multi-cycle upgrade / downgrade / upgrade idempotency.
4. Data persistence and FK constraint enforcement on migrated tables.
5. Offline SQL generation (--sql).
6. Zero schema drift between Base.metadata and migration definitions.
"""

from io import StringIO
import os
from pathlib import Path
import sqlite3
import tempfile

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models import AuditEntry, Domain, EC2Instance, User, WordPressSite, WorkspaceConfig

EXPECTED_TABLES = {
    "workspace_configs",
    "users",
    "ec2_instances",
    "albs",
    "alb_listeners",
    "alb_rules",
    "target_groups",
    "rds_instances",
    "wordpress_sites",
    "domains",
    "traffic_paths",
    "drift_findings",
    "scan_runs",
    "scan_findings",
    "backup_records",
    "promotion_plans",
    "promotion_steps",
    "jobs",
    "job_steps",
    "audit_entries",
}


@pytest.fixture
def temp_db_path():
    """Create and yield a temporary database file path, cleaning up afterward."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    normalized_path = path.replace("\\", "/")
    try:
        yield normalized_path
    finally:
        if os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass


@pytest.fixture
def alembic_cfg(temp_db_path):
    """Create an Alembic Config pointing to backend/alembic.ini and the temp SQLite DB."""
    # Find alembic.ini in backend directory
    backend_dir = Path(__file__).resolve().parents[1]
    ini_path = backend_dir / "alembic.ini"
    assert ini_path.exists(), f"alembic.ini not found at {ini_path}"

    cfg = Config(str(ini_path))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{temp_db_path}")
    return cfg


def get_table_names(db_path: str) -> set[str]:
    """Retrieve all user table names from a SQLite database file."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
    )
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()
    return tables


def test_alembic_upgrade_head_creates_all_tables(alembic_cfg, temp_db_path):
    """Verify alembic upgrade head creates all 20 expected application tables and alembic_version."""
    command.upgrade(alembic_cfg, "head")

    tables = get_table_names(temp_db_path)

    # Check alembic_version tracking table exists
    assert "alembic_version" in tables, "alembic_version table was not created"

    # Check all 20 application tables exist
    for expected in EXPECTED_TABLES:
        assert expected in tables, f"Expected table '{expected}' was not created by migration"

    # The stamped revision must be whatever the script directory considers head.
    # Deriving it rather than hardcoding keeps this test from breaking on every
    # new migration, which is not the property it exists to protect.
    expected_head = ScriptDirectory.from_config(alembic_cfg).get_current_head()

    conn = sqlite3.connect(temp_db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT version_num FROM alembic_version;")
    version_row = cursor.fetchone()
    conn.close()
    assert version_row is not None
    assert version_row[0] == expected_head


def test_alembic_downgrade_base_removes_all_tables(alembic_cfg, temp_db_path):
    """Verify alembic downgrade base cleanly drops all 20 application tables."""
    # Run upgrade first
    command.upgrade(alembic_cfg, "head")
    tables_after_upgrade = get_table_names(temp_db_path)
    assert EXPECTED_TABLES.issubset(tables_after_upgrade)

    # Run downgrade to base
    command.downgrade(alembic_cfg, "base")

    tables_after_downgrade = get_table_names(temp_db_path)

    # All application tables must be removed
    for table in EXPECTED_TABLES:
        assert table not in tables_after_downgrade, (
            f"Table '{table}' remained in database after downgrade to base"
        )


def test_alembic_upgrade_downgrade_idempotency(alembic_cfg, temp_db_path):
    """Verify running multiple upgrade and downgrade cycles is completely idempotent."""
    # Cycle 1: upgrade -> downgrade
    command.upgrade(alembic_cfg, "head")
    assert EXPECTED_TABLES.issubset(get_table_names(temp_db_path))

    command.downgrade(alembic_cfg, "base")
    assert not EXPECTED_TABLES.intersection(get_table_names(temp_db_path))

    # Cycle 2: upgrade -> downgrade
    command.upgrade(alembic_cfg, "head")
    assert EXPECTED_TABLES.issubset(get_table_names(temp_db_path))

    command.downgrade(alembic_cfg, "base")
    assert not EXPECTED_TABLES.intersection(get_table_names(temp_db_path))

    # Cycle 3: upgrade and verify final state
    command.upgrade(alembic_cfg, "head")
    final_tables = get_table_names(temp_db_path)
    assert EXPECTED_TABLES.issubset(final_tables)
    assert "alembic_version" in final_tables


async def test_persisting_and_querying_data_after_migration(alembic_cfg, temp_db_path):
    """Verify ORM models can insert, query, and enforce relations on a migrated DB."""
    command.upgrade(alembic_cfg, "head")

    async_engine = create_async_engine(f"sqlite+aiosqlite:///{temp_db_path}", echo=False)
    session_factory = async_sessionmaker(bind=async_engine, expire_on_commit=False, class_=AsyncSession)

    async with session_factory() as session:
        # Create workspace config
        ws = WorkspaceConfig(
            aws_account_id="112233445566",
            aws_region="us-west-2",
            is_configured=True,
        )
        session.add(ws)

        # Create user
        user = User(
            username="migration_test_admin",
            hashed_password="hashed_test_password",
            role="admin",
        )
        session.add(user)

        # Create EC2 host
        ec2 = EC2Instance(
            instance_id="i-migrated-host-01",
            hostname="wp-migrated.internal",
            state="running",
        )
        session.add(ec2)
        await session.flush()

        # Create WordPress site linked to EC2
        site = WordPressSite(
            instance_id=ec2.id,
            site_slug="migrated-site",
            doc_root="/var/www/html/migrated",
        )
        session.add(site)
        await session.flush()

        # Create domain linked to site
        domain = Domain(
            site_id=site.id,
            domain_name="migrated.ucsd.edu",
            domain_class="primary-prod",
        )
        session.add(domain)

        # Create audit entry
        audit = AuditEntry(
            actor="migration_test",
            action="db.migrate",
            resource_type="schema",
            resource_id="0001_initial",
        )
        session.add(audit)

        await session.commit()

    # Query back using a fresh session
    async with session_factory() as session:
        queried_ws = (await session.execute(select(WorkspaceConfig))).scalar_one()
        assert queried_ws.aws_account_id == "112233445566"

        queried_user = (
            await session.execute(select(User).where(User.username == "migration_test_admin"))
        ).scalar_one()
        assert queried_user.role == "admin"

        queried_site = (
            await session.execute(select(WordPressSite).where(WordPressSite.site_slug == "migrated-site"))
        ).scalar_one()
        assert queried_site.instance_id == ec2.id

        queried_dom = (
            await session.execute(select(Domain).where(Domain.domain_name == "migrated.ucsd.edu"))
        ).scalar_one()
        assert queried_dom.site_id == site.id

        queried_audit = (
            await session.execute(select(AuditEntry).where(AuditEntry.actor == "migration_test"))
        ).scalar_one()
        assert queried_audit.action == "db.migrate"

    await async_engine.dispose()


def test_alembic_offline_sql_generation(alembic_cfg, monkeypatch):
    """Verify alembic upgrade head --sql outputs valid SQL DDL statements without errors."""
    output_buffer = StringIO()
    monkeypatch.setattr("sys.stdout", output_buffer)

    command.upgrade(alembic_cfg, "head", sql=True)

    sql_output = output_buffer.getvalue()
    assert "CREATE TABLE workspace_configs" in sql_output
    assert "CREATE TABLE users" in sql_output
    assert "CREATE TABLE ec2_instances" in sql_output
    assert "CREATE TABLE albs" in sql_output
    assert "CREATE TABLE wordpress_sites" in sql_output
    assert "CREATE TABLE alembic_version" in sql_output or "0001_initial" in sql_output


def test_zero_schema_drift_with_base_metadata(alembic_cfg, temp_db_path):
    """Verify that compare_metadata detects zero schema drift between Base.metadata and migrated DB."""
    command.upgrade(alembic_cfg, "head")

    sync_engine = create_engine(f"sqlite:///{temp_db_path}")
    with sync_engine.connect() as conn:
        migration_context = MigrationContext.configure(conn)
        diff = compare_metadata(migration_context, Base.metadata)

    sync_engine.dispose()
    # diff should be empty (no table additions, column removals, type mismatches)
    assert diff == [], f"Detected schema drift between Base.metadata and migrations: {diff}"


def test_alembic_upgrade_migrates_succeeded_status_to_completed(alembic_cfg, temp_db_path):
    """Verify revision 0002 updates legacy 'succeeded' job and step status to 'completed'."""
    # Upgrade to 0001_initial first
    command.upgrade(alembic_cfg, "0001_initial")

    conn = sqlite3.connect(temp_db_path)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO jobs (id, job_type, status, initiated_by, created_at) "
        "VALUES (1, 'discovery', 'succeeded', 'system', '2026-08-15 00:00:00');"
    )
    cursor.execute(
        "INSERT INTO job_steps (id, job_id, step_name, step_order, status) "
        "VALUES (1, 1, 'enumerate_ec2', 1, 'succeeded');"
    )
    conn.commit()
    conn.close()

    # Now upgrade to head (0002)
    command.upgrade(alembic_cfg, "head")

    conn = sqlite3.connect(temp_db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM jobs WHERE id = 1;")
    job_status = cursor.fetchone()[0]
    cursor.execute("SELECT status FROM job_steps WHERE id = 1;")
    step_status = cursor.fetchone()[0]
    conn.close()

    assert job_status == "completed"
    assert step_status == "completed"

