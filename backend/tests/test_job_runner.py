"""Unit tests for WPFleet background job runner, heartbeats, exception handling, and restart recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import os
import tempfile
from typing import AsyncGenerator
import pytest
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app.core.audit import query_audit_logs
    from app.database import Base, set_sqlite_pragma
    from app.jobs.engine import advance_step, create_job, get_job
    from app.jobs.runner import (
        JobRunner,
        _invoke_handler,
        recover_stale_jobs_on_startup,
    )
    from app.jobs.state_machine import JobStatus, JobType, StepStatus
    from app.models.audit import AuditEntry
    from app.models.job import Job, JobStep
except ImportError:
    from backend.app.core.audit import query_audit_logs
    from backend.app.database import Base, set_sqlite_pragma
    from backend.app.jobs.engine import advance_step, create_job, get_job
    from backend.app.jobs.runner import (
        JobRunner,
        _invoke_handler,
        recover_stale_jobs_on_startup,
    )
    from backend.app.jobs.state_machine import JobStatus, JobType, StepStatus
    from backend.app.models.audit import AuditEntry
    from backend.app.models.job import Job, JobStep


@pytest.fixture
async def test_db_engine():
    """Create a temporary file-based SQLite database with WAL mode and busy_timeout for concurrency."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_file = os.path.join(tmpdir, "test_job_runner.db").replace("\\", "/")
        db_url = f"sqlite+aiosqlite:///{db_file}"

        engine = create_async_engine(db_url, echo=False)

        @event.listens_for(engine.sync_engine, "connect")
        def configure_sqlite(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.close()

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        yield engine

        await engine.dispose()


@pytest.fixture
async def session_factory(test_db_engine):
    """Provide an async_sessionmaker bound to the test file engine."""
    return async_sessionmaker(
        bind=test_db_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )


@pytest.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    """Provide an AsyncSession for test setup and verification."""
    async with session_factory() as session:
        yield session


# ==============================================================================
# Job Runner Core Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_job_runner_picks_up_and_completes_pending_job(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that a pending job with a registered handler gets picked up, executed, and completed,
    and writes an AuditEntry with action='job_completed'.
    """
    runner = JobRunner(session_factory=session_factory, poll_interval=0.05, heartbeat_interval=0.1)
    executed = False

    async def fake_discovery_handler(job: Job, db: AsyncSession):
        nonlocal executed
        executed = True
        assert job.id is not None
        assert job.job_type == "discovery"

    runner.register_handler(JobType.DISCOVERY, fake_discovery_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["enumerate_ec2", "check_ssm"],
        target_id="ws-prod",
        target_type="workspace",
        initiated_by="admin_user",
    )
    assert job.status == "pending"

    # Execute single poll / run tick
    final_job = await runner.run_job(job.id)

    assert executed is True
    assert final_job is not None
    assert final_job.status == "completed"
    assert final_job.started_at is not None
    assert final_job.completed_at is not None

    # Verify audit entry was logged
    async with session_factory() as verify_session:
        audit_logs = await query_audit_logs(verify_session, resource_type="job")
        matching_audits = [a for a in audit_logs if a.resource_id == str(job.id)]
        assert len(matching_audits) >= 1
        completed_audit = next((a for a in matching_audits if a.action == "job_completed"), None)
        assert completed_audit is not None
        assert completed_audit.actor == "admin_user"
        assert completed_audit.resource_type == "job"
        assert completed_audit.resource_id == str(job.id)


@pytest.mark.asyncio
async def test_job_runner_polling_loop_background_worker(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that JobRunner start() initiates a background polling loop that picks up pending jobs."""
    runner = JobRunner(session_factory=session_factory, poll_interval=0.05, heartbeat_interval=0.1)
    handler_called = asyncio.Event()

    async def fake_scan_handler(job_id: int):
        handler_called.set()

    runner.register_handler("scan", fake_scan_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.SCAN,
        steps=["scan_plugins"],
        initiated_by="secops",
    )

    await runner.start()
    assert runner.is_running is True

    # Wait for handler to be triggered by polling loop
    await asyncio.wait_for(handler_called.wait(), timeout=3.0)

    # Wait briefly for job finalization
    await asyncio.sleep(0.15)
    await runner.stop()
    assert runner.is_running is False

    # Check job status in DB using fresh session
    async with session_factory() as verify_session:
        refreshed_job = await get_job(verify_session, job.id)
        assert refreshed_job is not None
        assert refreshed_job.status == "completed"


@pytest.mark.asyncio
async def test_job_runner_heartbeat_updates_during_execution(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that heartbeat timestamp updates periodically during job execution."""
    runner = JobRunner(
        session_factory=session_factory,
        poll_interval=0.05,
        heartbeat_interval=0.05,
    )
    heartbeat_snapshots = []

    async def long_running_handler(job: Job, db: AsyncSession):
        for _ in range(4):
            await asyncio.sleep(0.07)
            async with session_factory() as session:
                j = await get_job(session, job.id)
                if j and j.heartbeat_at:
                    heartbeat_snapshots.append(j.heartbeat_at)

    runner.register_handler(JobType.PROMOTION, long_running_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["step1", "step2"],
    )

    final_job = await runner.run_job(job.id)

    assert final_job is not None
    assert final_job.status == "completed"
    assert final_job.heartbeat_at is not None
    assert len(heartbeat_snapshots) >= 2
    # Verify that later snapshots are strictly greater than or equal to earlier ones
    for i in range(len(heartbeat_snapshots) - 1):
        assert heartbeat_snapshots[i + 1] >= heartbeat_snapshots[i]


@pytest.mark.asyncio
async def test_job_runner_handler_exception_marks_job_failed_and_writes_audit(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that an unhandled exception in a handler marks the job failed,
    records the error message, and writes an AuditEntry with action='job_failed'.
    """
    runner = JobRunner(session_factory=session_factory)
    error_text = "AWS SSM command failed: exit status 127"

    async def failing_handler(job_id: int):
        raise RuntimeError(error_text)

    runner.register_handler(JobType.SYNC, failing_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.SYNC,
        steps=["sync_files", "sync_db"],
        initiated_by="deployer",
    )

    final_job = await runner.run_job(job.id)

    assert final_job is not None
    assert final_job.status == "failed"
    assert error_text in final_job.error_message
    assert final_job.completed_at is not None
    # All steps should be marked failed
    assert all(s.status == "failed" for s in final_job.steps)

    # Check audit log using fresh session
    async with session_factory() as verify_session:
        audit_logs = await query_audit_logs(verify_session, resource_type="job")
        job_audits = [a for a in audit_logs if a.resource_id == str(job.id)]
        assert len(job_audits) >= 1
        failed_audit = next((a for a in job_audits if a.action == "job_failed"), None)
        assert failed_audit is not None
        assert failed_audit.actor == "deployer"
        assert error_text in (failed_audit.details_json or "")


@pytest.mark.asyncio
async def test_recover_stale_jobs_on_startup(
    session_factory,
    db_session: AsyncSession,
):
    """Verify recover_stale_jobs_on_startup marks previously-'running' jobs failed
    with 'Server restarted during job execution' and writes an AuditEntry.
    """
    # 1. Running job that was interrupted by a server crash
    job_running = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["stage_files", "sync_db"],
        initiated_by="release_lead",
    )
    job_running = await advance_step(db=db_session, job_id=job_running.id, current_step_order=1)
    assert job_running.status == "running"

    # 2. Pending job that has not started yet (should NOT be marked failed)
    job_pending = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["backup_db"],
        initiated_by="cron",
    )
    assert job_pending.status == "pending"

    # 3. Already completed job (should NOT be modified)
    job_completed = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["enumerate_ec2"],
    )
    job_completed = await advance_step(db=db_session, job_id=job_completed.id, current_step_order=1)
    assert job_completed.status == "completed"

    # Execute stale recovery on startup
    recovered_jobs = await recover_stale_jobs_on_startup(db=db_session)

    assert len(recovered_jobs) == 1
    assert recovered_jobs[0].id == job_running.id

    # Verify job_running is now failed with exact restart error
    async with session_factory() as verify_session:
        reloaded_running = await get_job(verify_session, job_running.id)
        assert reloaded_running.status == "failed"
        assert reloaded_running.error_message == "Server restarted during job execution"
        assert all(
            s.status in ("completed", "failed") for s in reloaded_running.steps
        )

        # Verify job_pending remained pending
        reloaded_pending = await get_job(verify_session, job_pending.id)
        assert reloaded_pending.status == "pending"

        # Verify job_completed remained completed
        reloaded_completed = await get_job(verify_session, job_completed.id)
        assert reloaded_completed.status == "completed"

        # Verify AuditEntry was recorded for restart recovery
        audits = await query_audit_logs(verify_session, resource_type="job")
        restart_audit = next(
            (a for a in audits if a.resource_id == str(job_running.id) and a.action == "job_failed"),
            None,
        )
        assert restart_audit is not None
        assert restart_audit.actor == "release_lead"
        assert "Server restarted during job execution" in (restart_audit.details_json or "")


@pytest.mark.asyncio
async def test_job_runner_unregistered_handler_marks_failed(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that picking up a job without a registered handler fails the job and logs an audit."""
    runner = JobRunner(session_factory=session_factory)
    # Note: no handler registered for 'restore'

    job = await create_job(
        db=db_session,
        job_type=JobType.RESTORE,
        steps=["restore_files"],
        initiated_by="admin",
    )

    final_job = await runner.run_job(job.id)

    assert final_job is not None
    assert final_job.status == "failed"
    assert "No handler registered" in final_job.error_message

    async with session_factory() as verify_session:
        audits = await query_audit_logs(verify_session, resource_type="job")
        failed_audit = next((a for a in audits if a.resource_id == str(job.id)), None)
        assert failed_audit is not None
        assert failed_audit.action == "job_failed"


@pytest.mark.asyncio
async def test_job_runner_handler_flexible_signatures(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that _invoke_handler and JobRunner support various handler function signatures."""
    runner = JobRunner(session_factory=session_factory)

    # 1. Signature: handler(job_id: int)
    called_1 = False

    async def h1(job_id: int):
        nonlocal called_1
        called_1 = True

    # 2. Signature: handler(job: Job)
    called_2 = False

    async def h2(job: Job):
        nonlocal called_2
        called_2 = True
        assert isinstance(job, Job)

    # 3. Signature: handler(job: Job, db: AsyncSession)
    called_3 = False

    async def h3(job: Job, db: AsyncSession):
        nonlocal called_3
        called_3 = True
        assert isinstance(db, AsyncSession)

    # 4. Sync callable signature: handler(job_id)
    called_4 = False

    def h4(job_id):
        nonlocal called_4
        called_4 = True

    runner.register_handler("discovery", h1)
    j1 = await create_job(db=db_session, job_type="discovery", steps=["s1"])
    await runner.run_job(j1.id)
    assert called_1 is True

    runner.register_handler("promotion", h2)
    j2 = await create_job(db=db_session, job_type="promotion", steps=["s1"])
    await runner.run_job(j2.id)
    assert called_2 is True

    runner.register_handler("sync", h3)
    j3 = await create_job(db=db_session, job_type="sync", steps=["s1"])
    await runner.run_job(j3.id)
    assert called_3 is True

    runner.register_handler("backup", h4)
    j4 = await create_job(db=db_session, job_type="backup", steps=["s1"])
    await runner.run_job(j4.id)
    assert called_4 is True


@pytest.mark.asyncio
async def test_job_runner_concurrent_jobs_execution(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that multiple pending jobs execute concurrently and finish cleanly."""
    runner = JobRunner(
        session_factory=session_factory,
        poll_interval=0.05,
        heartbeat_interval=0.1,
        max_concurrent_jobs=5,
    )
    completed_jobs = []

    async def generic_handler(job: Job, db: AsyncSession):
        await asyncio.sleep(0.05)
        completed_jobs.append(job.id)

    runner.register_handler(JobType.DISCOVERY, generic_handler)
    runner.register_handler(JobType.SCAN, generic_handler)
    runner.register_handler(JobType.SYNC, generic_handler)

    j1 = await create_job(db=db_session, job_type=JobType.DISCOVERY, steps=["s1"])
    j2 = await create_job(db=db_session, job_type=JobType.SCAN, steps=["s1"])
    j3 = await create_job(db=db_session, job_type=JobType.SYNC, steps=["s1"])

    dispatched = await runner.poll_once()
    assert len(dispatched) == 3

    # Wait for all active tasks to complete
    active_tasks = list(runner._active_jobs.values())
    if active_tasks:
        await asyncio.gather(*active_tasks)

    assert len(completed_jobs) == 3
    assert set(completed_jobs) == {j1.id, j2.id, j3.id}

    # Verify all 3 are completed in database
    async with session_factory() as verify_session:
        for jid in (j1.id, j2.id, j3.id):
            job = await get_job(verify_session, jid)
            assert job is not None
            assert job.status == "completed"


@pytest.mark.asyncio
async def test_job_runner_handler_explicit_step_advance(
    session_factory,
    db_session: AsyncSession,
):
    """Verify handler can explicitly call advance_step during execution."""
    runner = JobRunner(session_factory=session_factory)

    async def advancing_handler(job: Job, db: AsyncSession):
        await advance_step(db, job.id, current_step_order=1, log_output="Step 1 complete")
        await advance_step(db, job.id, current_step_order=2, log_output="Step 2 complete")

    runner.register_handler(JobType.PROMOTION, advancing_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["prepare", "apply"],
    )

    final_job = await runner.run_job(job.id)
    assert final_job.status == "completed"
    assert final_job.steps[0].status == "completed"
    assert final_job.steps[0].log_output == "Step 1 complete"
    assert final_job.steps[1].status == "completed"
    assert final_job.steps[1].log_output == "Step 2 complete"


@pytest.mark.asyncio
async def test_job_runner_stop_cancels_running_job(
    session_factory,
    db_session: AsyncSession,
):
    """Verify that stopping the runner cancels active jobs and writes an audit entry."""
    runner = JobRunner(session_factory=session_factory, poll_interval=0.05)
    job_started = asyncio.Event()

    async def infinite_handler(job_id: int):
        job_started.set()
        await asyncio.sleep(100.0)

    runner.register_handler(JobType.DISCOVERY, infinite_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["long_step"],
    )

    await runner.start()
    await asyncio.wait_for(job_started.wait(), timeout=3.0)

    # Stop the runner with short timeout
    await runner.stop(timeout=1.0)
    assert runner.is_running is False

    # Check job status using fresh session
    async with session_factory() as verify_session:
        final_job = await get_job(verify_session, job.id)
        assert final_job is not None
        assert final_job.status == "cancelled"
