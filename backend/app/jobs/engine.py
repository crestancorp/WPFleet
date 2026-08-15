"""Database-backed job execution engine for WPFleet."""

import logging
import warnings
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Sequence, Union

logger = logging.getLogger(__name__)

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

try:
    from app.core.exceptions import JobError, StateTransitionError
    from app.jobs.state_machine import (
        ALLOWED_TRANSITIONS,
        JOB_ALLOWED_TRANSITIONS,
        JobStatus,
        JobType,
        PromotionState,
        StepStatus,
        validate_job_transition,
        validate_transition,
    )
    from app.models.job import Job, JobStep
except ImportError:
    from backend.app.core.exceptions import JobError, StateTransitionError
    from backend.app.jobs.state_machine import (
        ALLOWED_TRANSITIONS,
        JOB_ALLOWED_TRANSITIONS,
        JobStatus,
        JobType,
        PromotionState,
        StepStatus,
        validate_job_transition,
        validate_transition,
    )
    from backend.app.models.job import Job, JobStep


def _now_utc() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


async def transition(
    db: AsyncSession,
    job: Job,
    next_state: Union[str, JobStatus, PromotionState],
    *,
    reason: Optional[str] = None,
    allow_same: bool = False,
) -> Job:
    """Validate and execute a job state transition.

    Args:
        db: Async database session.
        job: Job instance to transition.
        next_state: Target next state (string or enum).
        reason: Optional reason or error message for the transition.
        allow_same: If True, allow transitioning to the current state without error.

    Returns:
        The updated Job instance.

    Raises:
        StateTransitionError: If the transition is invalid.
    """
    curr_state_str = job.status.value if hasattr(job.status, "value") else str(job.status)
    next_state_str = next_state.value if hasattr(next_state, "value") else str(next_state)

    if allow_same and curr_state_str == next_state_str:
        if reason and not job.error_message:
            job.error_message = reason
        return job

    if curr_state_str in JOB_ALLOWED_TRANSITIONS:
        validate_job_transition(curr_state_str, next_state_str)
    elif curr_state_str in ALLOWED_TRANSITIONS:
        validate_transition(curr_state_str, next_state_str)
    else:
        raise StateTransitionError(f"Unknown current state: '{curr_state_str}'")

    job.status = next_state_str
    now = _now_utc()
    job.heartbeat_at = now

    if next_state_str in (
        JobStatus.COMPLETED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
        JobStatus.ROLLED_BACK.value,
    ):
        job.completed_at = now

    if next_state_str == JobStatus.RUNNING.value and not job.started_at:
        job.started_at = now

    if reason:
        job.error_message = reason

    return job


async def start_job(
    db: AsyncSession,
    job_id: int,
) -> Job:
    """Transition a job to running status.

    Args:
        db: Async database session.
        job_id: ID of the job to start.

    Returns:
        Updated Job model instance.

    Raises:
        JobError: If job is not found.
        StateTransitionError: If transitioning to running is not allowed.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise JobError(f"Job with id {job_id} not found")

    await transition(db, job, JobStatus.RUNNING.value)
    await db.commit()

    loaded_job = await get_job(db, job_id)
    if loaded_job is None:
        raise JobError(f"Failed to reload job {job_id}")
    return loaded_job


async def get_job(db: AsyncSession, job_id: int) -> Optional[Job]:
    """Retrieve a Job by its ID with all ordered steps preloaded.

    Args:
        db: Async database session.
        job_id: ID of the job to fetch.

    Returns:
        Job model instance with steps loaded, or None if not found.
    """
    stmt = (
        select(Job)
        .options(selectinload(Job.steps))
        .where(Job.id == job_id)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_jobs(
    db: AsyncSession,
    job_type: Optional[Union[str, JobType]] = None,
    status: Optional[Union[str, JobStatus]] = None,
    target_id: Optional[str] = None,
    target_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Sequence[Job]:
    """List background jobs with optional filtering.

    Args:
        db: Async database session.
        job_type: Optional job type filter.
        status: Optional status filter.
        target_id: Optional target resource ID filter.
        target_type: Optional target resource type filter.
        limit: Maximum number of jobs to return.
        offset: Number of jobs to skip.

    Returns:
        List of matching Job instances.
    """
    stmt = select(Job).options(selectinload(Job.steps))

    conditions = []
    if job_type is not None:
        type_str = job_type.value if isinstance(job_type, JobType) else str(job_type)
        conditions.append(Job.job_type == type_str)
    if status is not None:
        status_str = status.value if isinstance(status, JobStatus) else str(status)
        if status_str == "succeeded":
            warnings.warn(
                "Job status 'succeeded' is deprecated; use 'completed' instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            logger.warning("Job status 'succeeded' is deprecated; mapping to 'completed'")
            status_str = JobStatus.COMPLETED.value
        conditions.append(Job.status == status_str)
    if target_id is not None:
        conditions.append(Job.target_id == target_id)
    if target_type is not None:
        conditions.append(Job.target_type == target_type)

    if conditions:
        stmt = stmt.where(and_(*conditions))

    stmt = stmt.order_by(Job.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(stmt)
    return result.scalars().all()


async def create_job(
    db: AsyncSession,
    job_type: Union[str, JobType],
    steps: List[str],
    target_id: Optional[str] = None,
    target_type: Optional[str] = None,
    initiated_by: str = "system",
) -> Job:
    """Create a new Job and its ordered JobStep records in the database.

    Args:
        db: Async database session.
        job_type: Type of the job (discovery, promotion, sync, etc.).
        steps: Ordered list of step names to create.
        target_id: Optional target resource identifier.
        target_type: Optional target resource type.
        initiated_by: Username or system actor initiating the job.

    Returns:
        The newly created Job with persisted JobStep records.
    """
    type_str = job_type.value if isinstance(job_type, JobType) else str(job_type)
    now = _now_utc()

    job = Job(
        job_type=type_str,
        status=JobStatus.PENDING.value,
        target_id=target_id,
        target_type=target_type,
        initiated_by=initiated_by,
        created_at=now,
    )

    for idx, step_name in enumerate(steps, start=1):
        step = JobStep(
            step_name=step_name,
            step_order=idx,
            status=StepStatus.PENDING.value,
        )
        job.steps.append(step)

    db.add(job)
    await db.commit()

    # Re-fetch with eagerly loaded steps
    loaded_job = await get_job(db, job.id)
    if loaded_job is None:
        raise JobError(f"Failed to load newly created job with id {job.id}")
    return loaded_job


async def advance_step(
    db: AsyncSession,
    job_id: int,
    current_step_order: int,
    log_output: Optional[str] = None,
) -> Job:
    """Mark the current step completed, and start the next step or complete the job.

    Args:
        db: Async database session.
        job_id: ID of the job to advance.
        current_step_order: 1-indexed order of the step being completed.
        log_output: Optional execution output / log text for the completed step.

    Returns:
        Updated Job model instance.

    Raises:
        JobError: If job or step is not found, or job is in an unadvanceable state.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise JobError(f"Job with id {job_id} not found")

    if job.status in (
        JobStatus.COMPLETED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
        JobStatus.ROLLED_BACK.value,
    ):
        raise StateTransitionError(
            f"Cannot advance step for job {job_id} in terminal status '{job.status}'"
        )

    now = _now_utc()

    # Ensure job is marked running if it was pending
    if job.status == JobStatus.PENDING.value:
        await transition(db, job, JobStatus.RUNNING.value)

    job.heartbeat_at = now

    # Sort steps by step_order
    sorted_steps = sorted(job.steps, key=lambda s: s.step_order)
    current_step = next(
        (s for s in sorted_steps if s.step_order == current_step_order),
        None,
    )

    if current_step is None:
        raise JobError(
            f"Step order {current_step_order} not found in job {job_id}"
        )

    # Complete the current step
    current_step.status = StepStatus.COMPLETED.value
    current_step.completed_at = now
    if not current_step.started_at:
        current_step.started_at = now
    if log_output is not None:
        current_step.log_output = log_output

    # Find remaining steps
    remaining_steps = [
        s for s in sorted_steps if s.step_order > current_step_order
    ]

    if remaining_steps:
        # Start the next step
        next_step = remaining_steps[0]
        next_step.status = StepStatus.RUNNING.value
        next_step.started_at = now
        await transition(db, job, JobStatus.RUNNING.value, allow_same=True)
    else:
        # No more steps: job is complete
        await transition(db, job, JobStatus.COMPLETED.value)

    await db.commit()

    loaded_job = await get_job(db, job_id)
    if loaded_job is None:
        raise JobError(f"Failed to reload job {job_id}")
    return loaded_job


async def fail_job(
    db: AsyncSession,
    job_id: int,
    error_message: str,
    current_step_order: Optional[int] = None,
) -> Job:
    """Mark current and remaining steps as failed, and update job status to failed.

    Args:
        db: Async database session.
        job_id: ID of the job to fail.
        error_message: Detailed failure explanation.
        current_step_order: Optional step order where the failure occurred.

    Returns:
        Updated Job model instance.

    Raises:
        JobError: If job is not found.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise JobError(f"Job with id {job_id} not found")

    await transition(db, job, JobStatus.FAILED.value, reason=error_message)
    now = _now_utc()

    sorted_steps = sorted(job.steps, key=lambda s: s.step_order)

    if current_step_order is not None:
        for step in sorted_steps:
            if step.step_order == current_step_order:
                if step.status != StepStatus.COMPLETED.value:
                    step.status = StepStatus.FAILED.value
                    step.completed_at = now
                    if not step.started_at:
                        step.started_at = now
                    step.log_output = (
                        (step.log_output + "\n" if step.log_output else "")
                        + f"Error: {error_message}"
                    )
            elif step.step_order > current_step_order:
                if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                    step.status = StepStatus.FAILED.value
                    step.completed_at = now
    else:
        # Fail any currently pending or running steps
        for step in sorted_steps:
            if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                step.status = StepStatus.FAILED.value
                step.completed_at = now
                if not step.started_at:
                    step.started_at = now
                if not step.log_output:
                    step.log_output = f"Error: {error_message}"

    await db.commit()

    loaded_job = await get_job(db, job_id)
    if loaded_job is None:
        raise JobError(f"Failed to reload job {job_id}")
    return loaded_job


async def cancel_job(
    db: AsyncSession,
    job_id: int,
    reason: Optional[str] = None,
) -> Job:
    """Cancel a job and all its pending or running steps.

    Args:
        db: Async database session.
        job_id: ID of the job to cancel.
        reason: Optional cancellation reason.

    Returns:
        Updated Job model instance.

    Raises:
        JobError: If job is not found or already in a completed terminal state.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise JobError(f"Job with id {job_id} not found")

    if job.status == JobStatus.COMPLETED.value:
        raise StateTransitionError(
            f"Cannot cancel job {job_id} because it has already completed"
        )

    cancel_msg = f"Cancelled: {reason}" if reason else "Cancelled"
    await transition(db, job, JobStatus.CANCELLED.value, reason=cancel_msg)
    now = _now_utc()

    for step in job.steps:
        if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
            step.status = StepStatus.CANCELLED.value
            step.completed_at = now
            if reason:
                step.log_output = (
                    (step.log_output + "\n" if step.log_output else "")
                    + f"Cancelled: {reason}"
                )

    await db.commit()

    loaded_job = await get_job(db, job_id)
    if loaded_job is None:
        raise JobError(f"Failed to reload job {job_id}")
    return loaded_job


async def get_stale_jobs(
    db: AsyncSession,
    timeout_seconds: int = 300,
) -> List[Job]:
    """Retrieve all running jobs whose heartbeat or activity is older than timeout_seconds.

    Args:
        db: Async database session.
        timeout_seconds: Heartbeat timeout threshold in seconds (default 300s / 5m).

    Returns:
        List of stale Job instances.
    """
    now = _now_utc()
    cutoff = now - timedelta(seconds=timeout_seconds)

    # Condition: status is 'running' AND
    # (heartbeat_at < cutoff OR (heartbeat_at is NULL AND started_at < cutoff) OR (heartbeat_at is NULL AND started_at is NULL AND created_at < cutoff))
    stmt = (
        select(Job)
        .options(selectinload(Job.steps))
        .where(
            Job.status == JobStatus.RUNNING.value,
            or_(
                and_(Job.heartbeat_at.is_not(None), Job.heartbeat_at < cutoff),
                and_(
                    Job.heartbeat_at.is_(None),
                    Job.started_at.is_not(None),
                    Job.started_at < cutoff,
                ),
                and_(
                    Job.heartbeat_at.is_(None),
                    Job.started_at.is_(None),
                    Job.created_at < cutoff,
                ),
            ),
        )
        .order_by(Job.created_at.asc())
    )

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def update_heartbeat(
    db: AsyncSession,
    job_id: int,
) -> Job:
    """Update heartbeat timestamp of a job to current UTC time.

    Args:
        db: Async database session.
        job_id: ID of the job.

    Returns:
        Updated Job model instance.

    Raises:
        JobError: If job is not found.
    """
    job = await get_job(db, job_id)
    if job is None:
        raise JobError(f"Job with id {job_id} not found")

    job.heartbeat_at = _now_utc()
    await db.commit()

    loaded_job = await get_job(db, job_id)
    if loaded_job is None:
        raise JobError(f"Failed to reload job {job_id}")
    return loaded_job
