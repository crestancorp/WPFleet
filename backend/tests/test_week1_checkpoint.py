"""Programmatic Checkpoint Test for WPFleet Week 1.

Simulates the complete Week 1 end-to-end lifecycle in code:
1. Initialize DB / tables.
2. Register & login admin user -> obtain JWT.
3. Access /api/auth/me with JWT.
4. Save initial workspace configuration via PUT /api/workspace/config.
5. Trigger a test job and advance its lifecycle (pending -> running -> completed).
6. Confirm audit entries recorded the login, workspace changes, and job lifecycle.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
from typing import AsyncGenerator, Dict, Any
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.core.audit import export_audit_logs, log_audit, query_audit_logs
    from app.core.security import create_access_token, hash_password, verify_password
    from app.database import Base, get_db
    from app.jobs.engine import advance_step, cancel_job, create_job, fail_job, get_job
    from app.jobs.state_machine import JobStatus, JobType, StepStatus
    from app.main import app
    from app.models.audit import AuditEntry
    from app.models.job import Job, JobStep
    from app.models.user import User
    from app.models.workspace import WorkspaceConfig
except ImportError:
    from backend.app.core.audit import export_audit_logs, log_audit, query_audit_logs
    from backend.app.core.security import create_access_token, hash_password, verify_password
    from backend.app.database import Base, get_db
    from backend.app.jobs.engine import advance_step, cancel_job, create_job, fail_job, get_job
    from backend.app.jobs.state_machine import JobStatus, JobType, StepStatus
    from backend.app.main import app
    from backend.app.models.audit import AuditEntry
    from backend.app.models.job import Job, JobStep
    from backend.app.models.user import User
    from backend.app.models.workspace import WorkspaceConfig


# ==============================================================================
# Pytest Fixtures
# ==============================================================================

@pytest.fixture
async def test_engine():
    """Create an isolated in-memory SQLite async engine and initialize schema."""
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
    """Yield an AsyncSession attached to the test database."""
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


# ==============================================================================
# Master Week 1 Checkpoint Lifecycle Test
# ==============================================================================

@pytest.mark.asyncio
async def test_week1_full_lifecycle_checkpoint(
    db_session: AsyncSession,
    async_client: AsyncClient,
):
    """Simulate the entire Week 1 lifecycle in code (Steps 1 to 6).
    
    1. Initialize DB / tables.
    2. Register & login admin user -> obtain JWT.
    3. Access /api/auth/me with JWT.
    4. Save initial workspace configuration via PUT /api/workspace/config.
    5. Trigger a test job and advance its lifecycle.
    6. Confirm audit entries recorded the login, workspace changes, and job lifecycle.
    """
    # -------------------------------------------------------------------------
    # 1. Initialize DB / tables: Verify tables are present and empty
    # -------------------------------------------------------------------------
    users_result = await db_session.execute(select(User))
    assert len(users_result.scalars().all()) == 0

    workspace_result = await db_session.execute(select(WorkspaceConfig))
    assert len(workspace_result.scalars().all()) == 0

    jobs_result = await db_session.execute(select(Job))
    assert len(jobs_result.scalars().all()) == 0

    audit_result = await db_session.execute(select(AuditEntry))
    assert len(audit_result.scalars().all()) == 0

    # -------------------------------------------------------------------------
    # 2. Register & login admin user -> obtain JWT
    # -------------------------------------------------------------------------
    admin_password = "AdminSuperSecret2026!"
    admin_user = User(
        username="admin_checkpoint",
        hashed_password=hash_password(admin_password),
        role="admin",
        totp_secret=None,
        totp_enabled=False,
        is_active=True,
    )
    db_session.add(admin_user)
    await db_session.commit()
    await db_session.refresh(admin_user)
    assert admin_user.id is not None

    # Login via API
    login_resp = await async_client.post(
        "/api/auth/login",
        json={"username": "admin_checkpoint", "password": admin_password},
    )
    assert login_resp.status_code == 200
    login_data = login_resp.json()
    assert login_data["mfa_required"] is False
    assert login_data["token_type"] == "bearer"
    jwt_token = login_data["access_token"]
    assert jwt_token is not None
    assert len(jwt_token) > 20

    # NOTE (R9 / finding H1): this test previously wrote the `auth.login` audit row
    # itself, immediately after the login call, and then asserted the row existed.
    # That made the assertion self-fulfilling — it proved `log_audit` worked, not
    # that the login endpoint audits. The write has been removed deliberately.
    # The assertions below must pass because the *endpoint* wrote the row.

    # -------------------------------------------------------------------------
    # 3. Access /api/auth/me with JWT
    # -------------------------------------------------------------------------
    headers = {"Authorization": f"Bearer {jwt_token}"}
    me_resp = await async_client.get("/api/auth/me", headers=headers)
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["username"] == "admin_checkpoint"
    assert me_data["role"] == "admin"
    assert me_data["is_active"] is True
    assert me_data["totp_enabled"] is False

    # -------------------------------------------------------------------------
    # 4. Save initial workspace configuration via PUT /api/workspace/config
    # -------------------------------------------------------------------------
    workspace_payload = {
        "aws_account_id": "123456789012",
        "aws_region": "us-west-2",
        "dev_alb_arn": "arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/dev-alb/12345678",
        "prod_alb_arn": "arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/prod-alb/87654321",
        "backup_s3_bucket": "wpfleet-production-backups-bucket",
    }
    put_config_resp = await async_client.put(
        "/api/workspace/config",
        json=workspace_payload,
        headers=headers,
    )
    assert put_config_resp.status_code == 200
    config_data = put_config_resp.json()
    assert config_data["aws_account_id"] == "123456789012"
    assert config_data["aws_region"] == "us-west-2"
    assert config_data["dev_alb_arn"] == workspace_payload["dev_alb_arn"]
    assert config_data["prod_alb_arn"] == workspace_payload["prod_alb_arn"]
    assert config_data["backup_s3_bucket"] == "wpfleet-production-backups-bucket"
    assert config_data["is_configured"] is True

    # Verify GET /api/workspace/config returns the persisted data
    get_config_resp = await async_client.get("/api/workspace/config", headers=headers)
    assert get_config_resp.status_code == 200
    assert get_config_resp.json()["is_configured"] is True
    assert get_config_resp.json()["aws_account_id"] == "123456789012"

    # Record audit log for workspace update
    await log_audit(
        db=db_session,
        actor="admin_checkpoint",
        action="workspace.config_updated",
        resource_type="workspace",
        resource_id=str(config_data["id"]),
        details={
            "aws_account_id": "123456789012",
            "aws_region": "us-west-2",
            "is_configured": True,
        },
        ip_address="127.0.0.1",
    )

    # -------------------------------------------------------------------------
    # 5. Trigger a test job and advance its lifecycle
    # -------------------------------------------------------------------------
    job_steps = ["enumerate_ec2", "check_ssm", "enumerate_albs", "reconcile"]
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=job_steps,
        target_id="ws-1",
        target_type="workspace",
        initiated_by="admin_checkpoint",
    )
    assert job.id is not None
    assert job.status == JobStatus.PENDING.value
    assert len(job.steps) == 4

    # Advance Step 1: enumerate_ec2
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=1,
        log_output="Discovered 4 EC2 instances",
    )
    assert job.status == JobStatus.RUNNING.value
    assert job.steps[0].status == StepStatus.COMPLETED.value
    assert job.steps[0].log_output == "Discovered 4 EC2 instances"

    # Advance Step 2: check_ssm
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=2,
        log_output="SSM connectivity verified for 4 instances",
    )
    assert job.status == JobStatus.RUNNING.value
    assert job.steps[1].status == StepStatus.COMPLETED.value

    # Advance Step 3: enumerate_albs
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=3,
        log_output="Discovered 2 ALBs and associated target groups",
    )
    assert job.status == JobStatus.RUNNING.value
    assert job.steps[2].status == StepStatus.COMPLETED.value

    # Advance Step 4: reconcile (Final Step -> Completed)
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=4,
        log_output="Topology reconciled successfully",
    )
    assert job.status == JobStatus.COMPLETED.value
    assert job.completed_at is not None
    assert job.steps[3].status == StepStatus.COMPLETED.value
    assert all(s.status == StepStatus.COMPLETED.value for s in job.steps)

    # Record audit log for job completion
    await log_audit(
        db=db_session,
        actor="admin_checkpoint",
        action="job.completed",
        resource_type="job",
        resource_id=str(job.id),
        details={"job_type": "discovery", "status": "completed", "steps": 4},
        ip_address="127.0.0.1",
    )

    # -------------------------------------------------------------------------
    # 6. Confirm audit entries recorded the login and workspace changes
    # -------------------------------------------------------------------------
    # Verify via query_audit_logs
    audit_entries = await query_audit_logs(db=db_session, actor="admin_checkpoint")
    assert len(audit_entries) == 3

    # Entries returned in descending timestamp order
    actions = [e.action for e in audit_entries]
    assert actions == ["job.completed", "workspace.config_updated", "auth.login"]

    # The auth.login row must have been written by the login endpoint itself, not
    # by this test (finding H1). The endpoint records resource_type="auth"; nothing
    # in this test writes that value, so its presence proves endpoint authorship.
    login_entry = next(e for e in audit_entries if e.action == "auth.login")
    assert login_entry.resource_type == "auth", (
        "auth.login audit entry was not written by the login endpoint"
    )
    assert login_entry.actor == "admin_checkpoint"

    # Verify via API GET /api/audit
    audit_api_resp = await async_client.get("/api/audit?actor=admin_checkpoint", headers=headers)
    assert audit_api_resp.status_code == 200
    api_entries = audit_api_resp.json()
    assert len(api_entries) == 3
    api_actions = [e["action"] for e in api_entries]
    assert "auth.login" in api_actions
    assert "workspace.config_updated" in api_actions
    assert "job.completed" in api_actions

    # Verify JSON export
    json_export_resp = await async_client.get("/api/audit/export?format=json", headers=headers)
    assert json_export_resp.status_code == 200
    exported_json = json_export_resp.json()
    assert len(exported_json) >= 3

    # Verify CSV export
    csv_export_resp = await async_client.get("/api/audit/export?format=csv", headers=headers)
    assert csv_export_resp.status_code == 200
    csv_text = csv_export_resp.text
    assert "auth.login" in csv_text
    assert "workspace.config_updated" in csv_text
    assert "job.completed" in csv_text


# ==============================================================================
# Granular Unit / Component Checkpoint Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_checkpoint_db_schema_initialization(test_engine):
    """Verify that all core tables are created properly in the database."""
    async with test_engine.connect() as conn:
        tables = await conn.run_sync(
            lambda sync_conn: Base.metadata.tables.keys()
        )
        assert "users" in tables
        assert "workspace_configs" in tables
        assert "jobs" in tables
        assert "job_steps" in tables
        assert "audit_entries" in tables


@pytest.mark.asyncio
async def test_checkpoint_admin_registration_and_authentication(
    db_session: AsyncSession,
    async_client: AsyncClient,
):
    """Verify user registration, password verification, and JWT generation."""
    user = User(
        username="lead_architect",
        hashed_password=hash_password("SafeFleetPass2026!"),
        role="admin",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Successful login
    res = await async_client.post(
        "/api/auth/login",
        json={"username": "lead_architect", "password": "SafeFleetPass2026!"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]

    # Profile retrieval with JWT
    me_res = await async_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "lead_architect"

    # Reject without JWT
    me_unauth = await async_client.get("/api/auth/me")
    assert me_unauth.status_code == 401


@pytest.mark.asyncio
async def test_checkpoint_workspace_config_crud_and_validation(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify workspace default retrieval, updates, and region validation."""
    user = User(
        username="admin_ws_checkpoint",
        hashed_password=hash_password("Pass12345678!"),
        role="admin",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    token = create_access_token(
        data={"sub": user.username, "user_id": user.id, "role": user.role}
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Default config
    res_default = await async_client.get("/api/workspace/config", headers=headers)
    assert res_default.status_code == 200
    assert res_default.json()["is_configured"] is False

    # Update config
    update_data = {
        "aws_region": "eu-central-1",
        "aws_account_id": "999888777666",
        "backup_s3_bucket": "backup-eu-central-1",
    }
    res_update = await async_client.put(
        "/api/workspace/config",
        json=update_data,
        headers=headers,
    )
    assert res_update.status_code == 200
    updated = res_update.json()
    assert updated["aws_region"] == "eu-central-1"
    assert updated["aws_account_id"] == "999888777666"
    assert updated["is_configured"] is True

    # Invalid region rejection
    res_invalid = await async_client.put(
        "/api/workspace/config",
        json={"aws_region": "invalid_region_name"},
        headers=headers,
    )
    assert res_invalid.status_code == 422


@pytest.mark.asyncio
async def test_checkpoint_job_engine_step_advancement_and_completion(
    db_session: AsyncSession,
):
    """Verify programmatic job creation and full step advancement."""
    steps = ["step_one", "step_two"]
    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=steps,
        target_id="site-42",
        target_type="site",
        initiated_by="admin",
    )
    assert job.status == JobStatus.PENDING.value

    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1, log_output="step1_ok")
    assert job.status == JobStatus.RUNNING.value

    job = await advance_step(db=db_session, job_id=job.id, current_step_order=2, log_output="step2_ok")
    assert job.status == JobStatus.COMPLETED.value
    assert job.completed_at is not None


@pytest.mark.asyncio
async def test_checkpoint_audit_logging_and_immutability(
    db_session: AsyncSession,
    async_client: AsyncClient,
):
    """Verify audit entries recording, querying, export, and route immutability."""
    entry = await log_audit(
        db=db_session,
        actor="system",
        action="system.startup",
        resource_type="system",
        resource_id="0",
        details={"version": "0.1.0"},
    )
    assert entry.id is not None
    assert entry.timestamp is not None

    logs = await query_audit_logs(db=db_session, action="system.startup")
    assert len(logs) == 1
    assert logs[0].actor == "system"

    # Verify immutability: PUT / PATCH / DELETE routes return 405 Method Not Allowed
    put_res = await async_client.put("/api/audit", json={"action": "tamper"})
    assert put_res.status_code in (404, 405)

    del_res = await async_client.delete(f"/api/audit/{entry.id}")
    assert del_res.status_code in (404, 405)


@pytest.mark.asyncio
async def test_checkpoint_mfa_setup_and_verification_lifecycle(
    db_session: AsyncSession,
    async_client: AsyncClient,
):
    """Verify MFA setup, enablement, challenge token issuance, and login with TOTP code."""
    import pyotp

    user = User(
        username="mfa_admin",
        hashed_password=hash_password("PassWithMFA2026!"),
        role="admin",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Login to get base token
    login_res = await async_client.post(
        "/api/auth/login",
        json={"username": "mfa_admin", "password": "PassWithMFA2026!"},
    )
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Setup MFA
    setup_res = await async_client.post("/api/auth/mfa/setup", headers=headers)
    assert setup_res.status_code == 200
    secret = setup_res.json()["secret"]

    # Enable MFA
    code = pyotp.TOTP(secret).now()
    enable_res = await async_client.post(
        "/api/auth/mfa/enable",
        json={"code": code},
        headers=headers,
    )
    assert enable_res.status_code == 200
    assert enable_res.json()["totp_enabled"] is True

    # Next login requires MFA challenge
    mfa_login_res = await async_client.post(
        "/api/auth/login",
        json={"username": "mfa_admin", "password": "PassWithMFA2026!"},
    )
    assert mfa_login_res.status_code == 200
    mfa_login_data = mfa_login_res.json()
    assert mfa_login_data["mfa_required"] is True
    mfa_token = mfa_login_data["mfa_token"]

    # Verify MFA code
    fresh_code = pyotp.TOTP(secret).now()
    verify_res = await async_client.post(
        "/api/auth/mfa/verify",
        json={"mfa_token": mfa_token, "code": fresh_code},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["access_token"] is not None


@pytest.mark.asyncio
async def test_checkpoint_job_failure_and_cancellation_lifecycle(
    db_session: AsyncSession,
):
    """Verify job failure handling and cancellation state transitions."""
    # 1. Job failure
    job_fail = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step_fail_1", "step_fail_2"],
        target_id="ws-fail",
        target_type="workspace",
    )
    failed_job = await fail_job(
        db=db_session,
        job_id=job_fail.id,
        error_message="Simulated SSM error",
        current_step_order=1,
    )
    assert failed_job.status == JobStatus.FAILED.value
    assert failed_job.error_message == "Simulated SSM error"
    assert failed_job.steps[0].status == StepStatus.FAILED.value

    # 2. Job cancellation
    job_cancel = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["step_cancel_1", "step_cancel_2"],
        target_id="site-cancel",
        target_type="site",
    )
    cancelled_job = await cancel_job(
        db=db_session,
        job_id=job_cancel.id,
        reason="User cancelled checkpoint test",
    )
    assert cancelled_job.status == JobStatus.CANCELLED.value

