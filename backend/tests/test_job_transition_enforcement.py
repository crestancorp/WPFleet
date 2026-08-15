"""Tests for state machine transition enforcement across WPFleet job execution."""

from datetime import datetime, timezone
import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.exceptions import StateTransitionError
from app.database import Base
from app.jobs.engine import (
    advance_step,
    cancel_job,
    create_job,
    fail_job,
    get_job,
    start_job,
    transition,
)
from app.jobs.state_machine import (
    JobStatus,
    JobType,
    PromotionState,
    StepStatus,
    validate_step_transition,
    validate_transition,
)
from app.models.job import Job, JobStep


@pytest.fixture
async def async_engine():
    """Create an in-memory SQLite async engine for test isolation."""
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


# ==============================================================================
# 1. Invalid transitions raise StateTransitionError and do not persist in DB
# ==============================================================================


@pytest.mark.asyncio
async def test_invalid_transition_raises_and_does_not_persist(db_session: AsyncSession):
    """Verify an invalid transition raises StateTransitionError and does NOT modify the DB record."""
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step1", "step2"],
    )
    assert job.status == JobStatus.PENDING.value

    # Pending cannot jump directly to completed
    with pytest.raises(StateTransitionError) as exc_info:
        await transition(db_session, job, JobStatus.COMPLETED.value)
    assert "Invalid state transition" in str(exc_info.value)

    # Verify in-memory and re-fetched DB state remain pending
    loaded_job = await get_job(db_session, job.id)
    assert loaded_job is not None
    assert loaded_job.status == JobStatus.PENDING.value
    assert loaded_job.completed_at is None


@pytest.mark.asyncio
async def test_unknown_state_transition_raises_and_does_not_persist(db_session: AsyncSession):
    """Verify transitioning to an unknown state raises StateTransitionError without altering DB."""
    job = await create_job(
        db=db_session,
        job_type=JobType.SCAN,
        steps=["scan_files"],
    )
    assert job.status == JobStatus.PENDING.value

    with pytest.raises(StateTransitionError) as exc_info:
        await transition(db_session, job, "non_existent_state_abc")
    assert "Invalid state transition" in str(exc_info.value) or "Unknown" in str(exc_info.value)

    loaded_job = await get_job(db_session, job.id)
    assert loaded_job is not None
    assert loaded_job.status == JobStatus.PENDING.value


@pytest.mark.asyncio
async def test_invalid_transitions_from_completed_terminal_state(db_session: AsyncSession):
    """Verify transitions out of completed state are rejected and not persisted."""
    job = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["backup_step"],
    )
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.status == JobStatus.COMPLETED.value
    orig_completed_at = job.completed_at

    for forbidden_state in [
        JobStatus.RUNNING.value,
        JobStatus.PENDING.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
    ]:
        with pytest.raises(StateTransitionError):
            await transition(db_session, job, forbidden_state)

        # Verify DB state is still completed
        loaded = await get_job(db_session, job.id)
        assert loaded.status == JobStatus.COMPLETED.value
        assert loaded.completed_at == orig_completed_at


@pytest.mark.asyncio
async def test_invalid_transitions_from_cancelled_terminal_state(db_session: AsyncSession):
    """Verify transitions out of cancelled state are rejected and not persisted."""
    job = await create_job(
        db=db_session,
        job_type=JobType.SYNC,
        steps=["sync_step"],
    )
    job = await cancel_job(db=db_session, job_id=job.id, reason="User cancelled")
    assert job.status == JobStatus.CANCELLED.value

    for forbidden_state in [
        JobStatus.RUNNING.value,
        JobStatus.PENDING.value,
        JobStatus.COMPLETED.value,
        JobStatus.FAILED.value,
    ]:
        with pytest.raises(StateTransitionError):
            await transition(db_session, job, forbidden_state)

        loaded = await get_job(db_session, job.id)
        assert loaded.status == JobStatus.CANCELLED.value


# ==============================================================================
# 2. fail_job from a terminal state raises rather than silently overwriting
# ==============================================================================


@pytest.mark.asyncio
async def test_fail_job_from_completed_terminal_state_raises(db_session: AsyncSession):
    """Verify calling fail_job on a completed job raises StateTransitionError and does not overwrite."""
    job = await create_job(
        db=db_session,
        job_type=JobType.BACKUP,
        steps=["backup_step"],
    )
    job = await advance_step(db=db_session, job_id=job.id, current_step_order=1)
    assert job.status == JobStatus.COMPLETED.value
    completed_at = job.completed_at

    with pytest.raises(StateTransitionError) as exc_info:
        await fail_job(db=db_session, job_id=job.id, error_message="Post-completion failure")
    assert "Invalid state transition" in str(exc_info.value) or "terminal" in str(exc_info.value)

    # Check DB state
    loaded_job = await get_job(db_session, job.id)
    assert loaded_job is not None
    assert loaded_job.status == JobStatus.COMPLETED.value
    assert loaded_job.completed_at == completed_at
    assert loaded_job.error_message is None


@pytest.mark.asyncio
async def test_fail_job_from_failed_state_raises(db_session: AsyncSession):
    """Verify calling fail_job on an already failed job raises rather than silently overwriting."""
    job = await create_job(
        db=db_session,
        job_type=JobType.SCAN,
        steps=["step1"],
    )
    job = await fail_job(db=db_session, job_id=job.id, error_message="Initial error")
    assert job.status == JobStatus.FAILED.value
    assert job.error_message == "Initial error"

    with pytest.raises(StateTransitionError):
        await fail_job(db=db_session, job_id=job.id, error_message="Second error overwrite")

    loaded_job = await get_job(db_session, job.id)
    assert loaded_job is not None
    assert loaded_job.status == JobStatus.FAILED.value
    assert loaded_job.error_message == "Initial error"


@pytest.mark.asyncio
async def test_fail_job_from_cancelled_state_raises(db_session: AsyncSession):
    """Verify calling fail_job on a cancelled job raises StateTransitionError."""
    job = await create_job(
        db=db_session,
        job_type=JobType.PROMOTION,
        steps=["promo_step"],
    )
    job = await cancel_job(db=db_session, job_id=job.id, reason="Operator stop")
    assert job.status == JobStatus.CANCELLED.value

    with pytest.raises(StateTransitionError):
        await fail_job(db=db_session, job_id=job.id, error_message="Late failure")

    loaded_job = await get_job(db_session, job.id)
    assert loaded_job is not None
    assert loaded_job.status == JobStatus.CANCELLED.value


@pytest.mark.asyncio
async def test_cancel_job_from_terminal_states_raises(db_session: AsyncSession):
    """Verify calling cancel_job on terminal jobs raises StateTransitionError."""
    # Completed job
    job1 = await create_job(db=db_session, job_type=JobType.SYNC, steps=["step1"])
    job1 = await advance_step(db=db_session, job_id=job1.id, current_step_order=1)
    with pytest.raises(StateTransitionError):
        await cancel_job(db=db_session, job_id=job1.id)

    # Failed job
    job2 = await create_job(db=db_session, job_type=JobType.SYNC, steps=["step1"])
    job2 = await fail_job(db=db_session, job_id=job2.id, error_message="Failed")
    with pytest.raises(StateTransitionError):
        await cancel_job(db=db_session, job_id=job2.id)

    # Cancelled job
    job3 = await create_job(db=db_session, job_type=JobType.SYNC, steps=["step1"])
    job3 = await cancel_job(db=db_session, job_id=job3.id, reason="Aborted")
    with pytest.raises(StateTransitionError):
        await cancel_job(db=db_session, job_id=job3.id)


# ==============================================================================
# 3. Valid transitions succeed
# ==============================================================================


@pytest.mark.asyncio
async def test_valid_job_lifecycle_flow(db_session: AsyncSession):
    """Verify happy-path transition flow: pending -> running -> completed."""
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=["step1", "step2"],
    )
    assert job.status == JobStatus.PENDING.value
    assert job.started_at is None
    assert job.completed_at is None

    # Transition to running
    job = await transition(db_session, job, JobStatus.RUNNING.value)
    await db_session.commit()
    assert job.status == JobStatus.RUNNING.value
    assert job.started_at is not None
    assert job.completed_at is None

    # Transition to completed
    job = await transition(db_session, job, JobStatus.COMPLETED.value)
    await db_session.commit()
    assert job.status == JobStatus.COMPLETED.value
    assert job.completed_at is not None

    # Reload from DB and verify
    loaded = await get_job(db_session, job.id)
    assert loaded.status == JobStatus.COMPLETED.value
    assert loaded.started_at is not None
    assert loaded.completed_at is not None


@pytest.mark.asyncio
async def test_transition_with_enums_and_strings(db_session: AsyncSession):
    """Verify transition accepts both Enum instances and string literals."""
    job = await create_job(
        db=db_session,
        job_type=JobType.VALIDATION,
        steps=["val_step"],
    )
    # Using JobStatus enum
    job = await transition(db_session, job, JobStatus.RUNNING)
    await db_session.commit()
    assert job.status == "running"

    # Using string
    job = await transition(db_session, job, "completed")
    await db_session.commit()
    assert job.status == "completed"


@pytest.mark.asyncio
async def test_allow_same_flag_in_transition(db_session: AsyncSession):
    """Verify allow_same=True permits idempotent state updates while allow_same=False raises."""
    job = await create_job(
        db=db_session,
        job_type=JobType.SCAN,
        steps=["scan1"],
    )
    job = await transition(db_session, job, JobStatus.RUNNING.value)
    assert job.status == JobStatus.RUNNING.value

    # allow_same=True succeeds
    job = await transition(db_session, job, JobStatus.RUNNING.value, allow_same=True)
    assert job.status == JobStatus.RUNNING.value

    # allow_same=False raises StateTransitionError
    with pytest.raises(StateTransitionError):
        await transition(db_session, job, JobStatus.RUNNING.value, allow_same=False)


@pytest.mark.asyncio
async def test_start_job_helper_function(db_session: AsyncSession):
    """Verify start_job helper transitions pending job to running and prevents duplicate starts."""
    job = await create_job(
        db=db_session,
        job_type=JobType.RESTORE,
        steps=["restore1"],
    )
    started = await start_job(db=db_session, job_id=job.id)
    assert started.status == JobStatus.RUNNING.value
    assert started.started_at is not None

    # Starting an already running job should raise StateTransitionError
    with pytest.raises(StateTransitionError):
        await start_job(db=db_session, job_id=job.id)


@pytest.mark.asyncio
async def test_step_transitions_enforcement():
    """Verify step transition validation logic."""
    # Valid step transitions
    assert validate_step_transition(StepStatus.PENDING, StepStatus.RUNNING) is True
    assert validate_step_transition(StepStatus.RUNNING, StepStatus.COMPLETED) is True
    assert validate_step_transition(StepStatus.RUNNING, StepStatus.FAILED) is True
    assert validate_step_transition(StepStatus.PENDING, StepStatus.CANCELLED) is True
    assert validate_step_transition(StepStatus.PENDING, StepStatus.SKIPPED) is True

    # Invalid step transitions out of terminal states
    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.COMPLETED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.FAILED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.SKIPPED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.CANCELLED, StepStatus.RUNNING)
