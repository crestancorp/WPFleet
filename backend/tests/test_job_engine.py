"""Unit tests for WPFleet background job execution engine."""

from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.exceptions import JobError, StateTransitionError
from app.database import Base
from app.jobs.engine import (
    advance_step,
    cancel_job,
    create_job,
    fail_job,
    get_job,
    get_stale_jobs,
    list_jobs,
    update_heartbeat,
)
from app.jobs.state_machine import JobStatus, JobType, StepStatus
from app.models.job import Job, JobStep


@pytest.fixture
async def async_engine():
    """Create an in-memory SQLite async engine for job engine tests."""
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
async def db_session(async_engine):
    """Provide a transactional AsyncSession for test cases."""
    session_factory = async_sessionmaker(
        bind=async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    async with session_factory() as session:
        yield session


@pytest.mark.asyncio
async def test_create_job_persists_ordered_steps(db_session: AsyncSession):
    """Verify create_job creates a Job and its ordered JobStep records."""
    steps = ["enumerate_ec2", "check_ssm", "enumerate_albs", "reconcile"]
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=steps,
        target_id="ws-1",
        target_type="workspace",
        initiated_by="admin_user",
    )

    assert job.id is not None
    assert job.job_type == "discovery"
    assert job.status == "pending"
    assert job.target_id == "ws-1"
    assert job.target_type == "workspace"
    assert job.initiated_by == "admin_user"
    assert job.created_at is not None
    assert len(job.steps) == 4

    # Verify steps are ordered and 1-indexed
    for idx, expected_name in enumerate(steps, start=1):
        step = job.steps[idx - 1]
        assert step.step_order == idx
        assert step.step_name == expected_name
        assert step.status == "pending"
        assert step.job_id == job.id


@pytest.mark.asyncio
async def test_advance_step_lifecycle_complete_flow(db_session: AsyncSession):
    """Verify advance_step transitions job from pending -> running -> completed across all steps."""
    steps = ["package_source", "stage_files", "validate_staged"]
    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=steps,
        target_id="site-101",
        target_type="site",
    )
    assert job.status == "pending"
    assert job.started_at is None

    # 1. Advance step 1
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=1,
        log_output="Packaged 1420 files into s3://bucket/site101.tar.gz",
    )

    assert job.status == "running"
    assert job.started_at is not None
    assert job.heartbeat_at is not None
    assert job.steps[0].status == "completed"
    assert job.steps[0].completed_at is not None
    assert "Packaged 1420 files" in job.steps[0].log_output

    # Step 2 should now be running
    assert job.steps[1].status == "running"
    assert job.steps[1].started_at is not None

    # Step 3 is still pending
    assert job.steps[2].status == "pending"

    # 2. Advance step 2
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=2,
        log_output="Extracted files to /var/www/releases/site-101/job-1",
    )
    assert job.status == "running"
    assert job.steps[1].status == "completed"
    assert job.steps[2].status == "running"

    # 3. Advance final step 3 -> Job should complete
    job = await advance_step(
        db=db_session,
        job_id=job.id,
        current_step_order=3,
        log_output="Validation checks passed: 11/11",
    )
    assert job.status == "completed"
    assert job.completed_at is not None
    assert job.steps[2].status == "completed"
    assert job.steps[2].completed_at is not None


@pytest.mark.asyncio
async def test_advance_step_nonexistent_job_or_step(db_session: AsyncSession):
    """Verify advance_step raises JobError for nonexistent job or invalid step order."""
    with pytest.raises(JobError) as exc_info:
        await advance_step(db=db_session, job_id=99999, current_step_order=1)
    assert "Job with id 99999 not found" in str(exc_info.value)

    job = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["backup_files"],
    )

    with pytest.raises(JobError) as exc_info:
        await advance_step(db=db_session, job_id=job.id, current_step_order=99)
    assert "Step order 99 not found" in str(exc_info.value)


@pytest.mark.asyncio
async def test_advance_step_on_completed_job_raises_error(db_session: AsyncSession):
    """Verify attempting to advance a step on a completed job raises StateTransitionError."""
    job = await create_job(
        db=db_session,
        job_type=JobType.RESTORE,
        steps=["restore_files"],
    )
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.status == "completed"

    with pytest.raises(StateTransitionError) as exc_info:
        await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert "terminal status 'completed'" in str(exc_info.value)


@pytest.mark.asyncio
async def test_fail_job_with_current_step_order(db_session: AsyncSession):
    """Verify fail_job marks specified step and remaining steps as failed."""
    steps = ["step1", "step2", "step3", "step4"]
    job = await create_job(
        db=db_session,
        job_type=JobType.SYNC,
        steps=steps,
    )
    # Complete step 1
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.steps[0].status == "completed"
    assert job.steps[1].status == "running"

    # Fail during step 2
    error_msg = "Database connection timed out after 30s"
    job = await fail_job(
        db=db_session,
        job_id=job.id,
        error_message=error_msg,
        current_step_order=2,
    )

    assert job.status == "failed"
    assert job.error_message == error_msg
    assert job.completed_at is not None

    # Step 1 remains completed
    assert job.steps[0].status == "completed"
    # Step 2 marked failed with error output
    assert job.steps[1].status == "failed"
    assert error_msg in job.steps[1].log_output
    # Remaining steps marked failed
    assert job.steps[2].status == "failed"
    assert job.steps[3].status == "failed"


@pytest.mark.asyncio
async def test_fail_job_without_current_step_order(db_session: AsyncSession):
    """Verify fail_job without step order marks all active/pending steps as failed."""
    job = await create_job(
        db=db_session,
        job_type=JobType.SCAN,
        steps=["scan_core", "scan_plugins"],
    )
    job = await fail_job(
        db=db_session,
        job_id=job.id,
        error_message="SSM agent unreachable",
    )
    assert job.status == "failed"
    assert job.error_message == "SSM agent unreachable"
    assert job.steps[0].status == "failed"
    assert job.steps[1].status == "failed"


@pytest.mark.asyncio
async def test_cancel_job_cancels_pending_and_running_steps(db_session: AsyncSession):
    """Verify cancel_job marks job and unfinished steps as cancelled."""
    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["backup_db", "export_db", "import_db"],
    )
    # Step 1 completes, step 2 starts
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.steps[0].status == "completed"
    assert job.steps[1].status == "running"

    # Operator cancels the job
    job = await cancel_job(
        db=db_session,
        job_id=job.id,
        reason="Operator aborted promotion",
    )

    assert job.status == "cancelled"
    assert "Operator aborted promotion" in job.error_message
    assert job.completed_at is not None

    # Step 1 was completed, so it remains completed
    assert job.steps[0].status == "completed"
    # Step 2 and 3 should be cancelled
    assert job.steps[1].status == "cancelled"
    assert job.steps[2].status == "cancelled"


@pytest.mark.asyncio
async def test_cancel_already_completed_job_raises_error(db_session: AsyncSession):
    """Verify cancelling an already completed job raises StateTransitionError."""
    job = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["single_step"],
    )
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.status == "completed"

    with pytest.raises(StateTransitionError) as exc_info:
        await cancel_job(db=db_session, job_id=job.id)
    assert "already completed" in str(exc_info.value)


@pytest.mark.asyncio
async def test_get_stale_jobs_detects_timed_out_heartbeats(db_session: AsyncSession):
    """Verify get_stale_jobs finds running jobs whose heartbeat is older than threshold."""
    now = datetime.now(timezone.utc)

    # 1. Stale running job (heartbeat 10 minutes ago)
    job_stale = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["step1"],
    )
    job_stale = await advance_step(db=db_session, job_id=job_stale.id, current_step_order=1)
    # Manually backdate heartbeat
    job_stale.status = "running"
    job_stale.heartbeat_at = now - timedelta(seconds=600)
    await db_session.commit()

    # 2. Fresh running job (heartbeat 30 seconds ago)
    job_fresh = await create_job(
        db=db_session,
        job_type=JobType.SYNC,
        steps=["step1", "step2"],
    )
    job_fresh = await advance_step(db=db_session, job_id=job_fresh.id, current_step_order=1)
    job_fresh.heartbeat_at = now - timedelta(seconds=30)
    await db_session.commit()

    # 3. Stale pending job (never started, created 10 minutes ago)
    job_pending = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step1"],
    )

    # Query stale jobs with 300s timeout
    stale_jobs = await get_stale_jobs(db=db_session, timeout_seconds=300)
    stale_job_ids = [j.id for j in stale_jobs]

    assert job_stale.id in stale_job_ids
    assert job_fresh.id not in stale_job_ids
    assert job_pending.id not in stale_job_ids  # Not running status


@pytest.mark.asyncio
async def test_update_heartbeat(db_session: AsyncSession):
    """Verify update_heartbeat updates heartbeat_at to current UTC timestamp."""
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step1"],
    )
    assert job.heartbeat_at is None

    updated_job = await update_heartbeat(db=db_session, job_id=job.id)
    assert updated_job.heartbeat_at is not None

    first_heartbeat = updated_job.heartbeat_at

    # Update again
    updated_job2 = await update_heartbeat(db=db_session, job_id=job.id)
    assert updated_job2.heartbeat_at >= first_heartbeat


@pytest.mark.asyncio
async def test_list_jobs_and_get_job(db_session: AsyncSession):
    """Verify list_jobs with filtering and get_job by id."""
    job1 = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["s1"],
        target_id="target-a",
    )
    job2 = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["s1", "s2"],
        target_id="target-b",
    )

    # Filter by job_type
    discovery_jobs = await list_jobs(db=db_session, job_type=JobType.DISCOVERY)
    assert len(discovery_jobs) == 1
    assert discovery_jobs[0].id == job1.id

    # Filter by target_id
    target_b_jobs = await list_jobs(db=db_session, target_id="target-b")
    assert len(target_b_jobs) == 1
    assert target_b_jobs[0].id == job2.id

    # get_job
    fetched = await get_job(db=db_session, job_id=job1.id)
    assert fetched is not None
    assert fetched.id == job1.id
    assert len(fetched.steps) == 1

    # Nonexistent get_job
    missing = await get_job(db=db_session, job_id=99999)
    assert missing is None


@pytest.mark.asyncio
async def test_list_jobs_succeeded_alias_maps_to_completed(db_session: AsyncSession):
    """Verify list_jobs(status='succeeded') emits DeprecationWarning and returns completed jobs."""
    # Create a job and advance it to completion
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step1"],
        target_id="target-completed",
    )
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.status == JobStatus.COMPLETED.value

    # Query with status='completed'
    completed_jobs = await list_jobs(db=db_session, status="completed")
    assert any(j.id == job.id for j in completed_jobs)

    # Query with JobStatus.COMPLETED enum
    enum_completed_jobs = await list_jobs(db=db_session, status=JobStatus.COMPLETED)
    assert any(j.id == job.id for j in enum_completed_jobs)

    # Query with deprecated alias status='succeeded'
    with pytest.deprecated_call():
        succeeded_alias_jobs = await list_jobs(db=db_session, status="succeeded")
    assert any(j.id == job.id for j in succeeded_alias_jobs)

