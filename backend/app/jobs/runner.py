"""Background job runner, polling worker, heartbeat updater, and restart recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import inspect
import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

try:
    from app.core.audit import log_audit
    from app.core.exceptions import JobError
    from app.database import async_session_factory
    from app.jobs.engine import (
        advance_step,
        cancel_job,
        fail_job,
        get_job,
        update_heartbeat,
    )
    from app.jobs.state_machine import JobStatus, JobType, StepStatus
    from app.models.audit import AuditEntry
    from app.models.job import Job, JobStep
except ImportError:
    from backend.app.core.audit import log_audit
    from backend.app.core.exceptions import JobError
    from backend.app.database import async_session_factory
    from backend.app.jobs.engine import (
        advance_step,
        cancel_job,
        fail_job,
        get_job,
        update_heartbeat,
    )
    from backend.app.jobs.state_machine import JobStatus, JobType, StepStatus
    from backend.app.models.audit import AuditEntry
    from backend.app.models.job import Job, JobStep

logger = logging.getLogger(__name__)


def _now_utc() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


async def _invoke_handler(
    handler_func: Callable,
    job: Job,
    session: AsyncSession,
) -> Any:
    """Dynamically invoke a job handler with flexible signature support.

    Supports signatures:
    - handler(job_id: int, db: AsyncSession)
    - handler(job_id: int)
    - handler(job: Job, db: AsyncSession)
    - handler(job: Job)
    - handler(db: AsyncSession, job: Job)
    - handler()
    - sync or async callables.
    """
    sig = inspect.signature(handler_func)
    params = list(sig.parameters.values())

    has_var_positional = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    pos_params = [
        p
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]

    if len(pos_params) == 0:
        if has_var_positional:
            result = handler_func(job.id, session)
        else:
            result = handler_func()
    elif len(pos_params) == 1:
        param_name = pos_params[0].name.lower()
        ann = pos_params[0].annotation
        if "id" in param_name or ann is int:
            result = handler_func(job.id)
        elif "db" in param_name or "session" in param_name or ann is AsyncSession:
            result = handler_func(session)
        elif "job" in param_name or ann is Job:
            result = handler_func(job)
        else:
            try:
                result = handler_func(job.id)
            except TypeError:
                result = handler_func(job)
    elif len(pos_params) == 2:
        p0_name = pos_params[0].name.lower()
        p1_name = pos_params[1].name.lower()
        if "db" in p0_name or "session" in p0_name:
            second_arg = job.id if "id" in p1_name else job
            result = handler_func(session, second_arg)
        else:
            first_arg = job.id if "id" in p0_name else job
            result = handler_func(first_arg, session)
    else:
        kwargs = {"job_id": job.id, "job": job, "db": session, "session": session}
        call_kwargs = {p.name: kwargs[p.name] for p in pos_params if p.name in kwargs}
        result = handler_func(**call_kwargs)

    if inspect.isawaitable(result):
        return await result
    return result


async def recover_stale_jobs_on_startup(db: AsyncSession) -> List[Job]:
    """Mark any jobs in 'running' state at server boot as failed with restart reason and log audit entries.

    Args:
        db: Active AsyncSession.

    Returns:
        List of recovered Job model instances that were transitioned to failed.
    """
    stmt = (
        select(Job)
        .options(selectinload(Job.steps))
        .where(Job.status == JobStatus.RUNNING.value)
        .order_by(Job.created_at.asc())
    )
    result = await db.execute(stmt)
    running_jobs = list(result.scalars().all())

    recovered: List[Job] = []
    restart_error = "Server restarted during job execution"

    for job in running_jobs:
        failed_job = await fail_job(
            db=db,
            job_id=job.id,
            error_message=restart_error,
        )
        await log_audit(
            db=db,
            actor=failed_job.initiated_by or "system",
            action="job_failed",
            resource_type="job",
            resource_id=str(failed_job.id),
            details={
                "job_type": failed_job.job_type,
                "error": restart_error,
                "recovered_on_startup": True,
            },
        )
        recovered.append(failed_job)

    return recovered


class JobRunner:
    """Background asyncio worker that polls database for pending jobs, dispatches handlers,
    updates heartbeats, handles exceptions, and records audit trails.
    """

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        poll_interval: float = 1.0,
        heartbeat_interval: float = 2.0,
        max_concurrent_jobs: int = 5,
    ) -> None:
        """Initialize the JobRunner.

        Args:
            session_factory: async_sessionmaker for creating database sessions. Defaults to global async_session_factory.
            poll_interval: Interval in seconds between polling ticks for pending jobs.
            heartbeat_interval: Interval in seconds between heartbeat updates for running jobs.
            max_concurrent_jobs: Maximum number of jobs to execute concurrently.
        """
        self._session_factory = session_factory or async_session_factory
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self.max_concurrent_jobs = max_concurrent_jobs
        self._handlers: Dict[str, Callable] = {}
        self._running: bool = False
        self._poll_task: Optional[asyncio.Task] = None
        self._active_jobs: Dict[int, asyncio.Task] = {}
        self._heartbeat_tasks: Dict[int, asyncio.Task] = {}
        self._semaphore: Optional[asyncio.Semaphore] = None

    @property
    def is_running(self) -> bool:
        """Return whether the background polling loop is active."""
        return self._running

    @property
    def active_job_ids(self) -> List[int]:
        """Return list of IDs for currently running jobs."""
        return list(self._active_jobs.keys())

    def register_handler(
        self,
        job_type: Union[str, JobType],
        handler_func: Callable,
    ) -> None:
        """Register an async handler callable for a specific job type.

        Args:
            job_type: Type of job (discovery, promotion, sync, backup, scan, etc.).
            handler_func: Async or sync callable to execute when a job of this type is picked up.
        """
        type_str = job_type.value if isinstance(job_type, JobType) else str(job_type)
        self._handlers[type_str] = handler_func

    def unregister_handler(self, job_type: Union[str, JobType]) -> None:
        """Unregister handler for a job type.

        Args:
            job_type: Type of job to remove handler for.
        """
        type_str = job_type.value if isinstance(job_type, JobType) else str(job_type)
        self._handlers.pop(type_str, None)

    def get_handler(self, job_type: Union[str, JobType]) -> Optional[Callable]:
        """Retrieve registered handler for a job type.

        Args:
            job_type: Type of job.

        Returns:
            The registered handler callable, or None.
        """
        type_str = job_type.value if isinstance(job_type, JobType) else str(job_type)
        return self._handlers.get(type_str)

    async def recover_stale_jobs(self) -> List[Job]:
        """Recover any stale running jobs using this runner's database session factory."""
        async with self._session_factory() as session:
            return await recover_stale_jobs_on_startup(session)

    async def start(self) -> None:
        """Start the background polling loop."""
        if self._running:
            return
        self._running = True
        self._semaphore = asyncio.Semaphore(self.max_concurrent_jobs)
        self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop(self, timeout: float = 10.0) -> None:
        """Gracefully stop the polling loop and all active job and heartbeat tasks.

        Args:
            timeout: Maximum seconds to wait for active jobs to finish or cancel.
        """
        self._running = False

        # Cancel poll task
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None

        # Cancel heartbeat tasks
        hb_tasks = list(self._heartbeat_tasks.values())
        for hb_task in hb_tasks:
            if not hb_task.done():
                hb_task.cancel()
        if hb_tasks:
            await asyncio.gather(*hb_tasks, return_exceptions=True)
            self._heartbeat_tasks.clear()

        # Cancel or wait for active jobs
        active_tasks = list(self._active_jobs.values())
        if active_tasks:
            for task in active_tasks:
                if not task.done():
                    task.cancel()
            try:
                await asyncio.wait_for(
                    asyncio.gather(*active_tasks, return_exceptions=True),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                logger.warning("Timed out waiting for %d active jobs to cancel", len(active_tasks))
            self._active_jobs.clear()

    async def _poll_loop(self) -> None:
        """Internal continuous loop that periodically checks for pending jobs."""
        while self._running:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Error in job runner poll loop: %s", exc)

            try:
                await asyncio.sleep(self.poll_interval)
            except asyncio.CancelledError:
                break

    async def poll_once(self) -> List[int]:
        """Perform a single poll tick: fetch pending jobs and dispatch them.

        Returns:
            List of job IDs dispatched in this tick.
        """
        async with self._session_factory() as session:
            stmt = (
                select(Job)
                .options(selectinload(Job.steps))
                .where(Job.status == JobStatus.PENDING.value)
                .order_by(Job.created_at.asc())
            )
            result = await session.execute(stmt)
            pending_jobs = list(result.scalars().all())

        dispatched_ids: List[int] = []
        for job in pending_jobs:
            if job.id not in self._active_jobs:
                dispatched_ids.append(job.id)
                task = asyncio.create_task(self.run_job(job.id))
                self._active_jobs[job.id] = task
                task.add_done_callback(
                    lambda t, jid=job.id: self._active_jobs.pop(jid, None)
                )

        return dispatched_ids

    async def _heartbeat_loop(self, job_id: int) -> None:
        """Internal periodic heartbeat updater for an actively executing job."""
        try:
            while True:
                await asyncio.sleep(self.heartbeat_interval)
                async with self._session_factory() as session:
                    await update_heartbeat(session, job_id)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.debug("Heartbeat error for job %s: %s", job_id, exc)

    async def run_job(self, job_id: int) -> Optional[Job]:
        """Execute a single job by ID: transition to running, start heartbeats, invoke handler,
        handle failures, complete job, and record audit entries.

        Args:
            job_id: Database ID of the job to run.

        Returns:
            The final Job instance after execution, or None if not found / skipped.
        """
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_concurrent_jobs)

        async with self._semaphore:
            # 1. Fetch and transition job to RUNNING
            async with self._session_factory() as session:
                job = await get_job(session, job_id)
                if job is None:
                    logger.warning("Job %s not found for execution", job_id)
                    return None

                if job.status != JobStatus.PENDING.value:
                    logger.info("Job %s is in status '%s', skipping pickup", job_id, job.status)
                    return job

                handler = self.get_handler(job.job_type)
                if handler is None:
                    error_msg = f"No handler registered for job type '{job.job_type}'"
                    failed_job = await fail_job(session, job_id, error_message=error_msg)
                    await log_audit(
                        db=session,
                        actor=failed_job.initiated_by or "system",
                        action="job_failed",
                        resource_type="job",
                        resource_id=str(job_id),
                        details={
                            "job_type": failed_job.job_type,
                            "error": error_msg,
                        },
                    )
                    return failed_job

                now = _now_utc()
                job.status = JobStatus.RUNNING.value
                job.started_at = now
                job.heartbeat_at = now
                await session.commit()

            # 2. Start heartbeat background task
            hb_task = asyncio.create_task(self._heartbeat_loop(job_id))
            self._heartbeat_tasks[job_id] = hb_task

            try:
                # 3. Invoke registered handler
                async with self._session_factory() as session:
                    loaded_job = await get_job(session, job_id)
                    if loaded_job is None:
                        raise JobError(f"Job {job_id} not found during execution")
                    await _invoke_handler(handler, loaded_job, session)

                # 4. Check status after handler returns
                async with self._session_factory() as session:
                    final_job = await get_job(session, job_id)
                    if final_job is None:
                        raise JobError(f"Job {job_id} not found after handler execution")

                    # If not already transitioned to a terminal status, mark completed
                    if final_job.status not in (
                        JobStatus.COMPLETED.value,
                        JobStatus.SUCCEEDED.value,
                        JobStatus.FAILED.value,
                        JobStatus.CANCELLED.value,
                        JobStatus.ROLLED_BACK.value,
                    ):
                        now = _now_utc()
                        final_job.status = JobStatus.COMPLETED.value
                        final_job.completed_at = now
                        final_job.heartbeat_at = now
                        for step in final_job.steps:
                            if step.status in (StepStatus.PENDING.value, StepStatus.RUNNING.value):
                                step.status = StepStatus.COMPLETED.value
                                step.completed_at = now
                        await session.commit()

                    # Write audit entry for completed or succeeded job
                    if final_job.status in (JobStatus.COMPLETED.value, JobStatus.SUCCEEDED.value):
                        await log_audit(
                            db=session,
                            actor=final_job.initiated_by or "system",
                            action="job_completed",
                            resource_type="job",
                            resource_id=str(job_id),
                            details={
                                "job_type": final_job.job_type,
                                "target_id": final_job.target_id,
                                "target_type": final_job.target_type,
                            },
                        )

                    return final_job

            except asyncio.CancelledError:
                logger.info("Job %s was cancelled", job_id)
                async with self._session_factory() as session:
                    cancelled_job = await cancel_job(
                        session,
                        job_id,
                        reason="Job cancelled by runner",
                    )
                    await log_audit(
                        db=session,
                        actor=cancelled_job.initiated_by or "system",
                        action="job_cancelled",
                        resource_type="job",
                        resource_id=str(job_id),
                        details={"reason": "Job cancelled by runner"},
                    )
                    return cancelled_job

            except Exception as exc:
                error_message = str(exc) or type(exc).__name__
                logger.exception("Job %s failed with exception: %s", job_id, exc)
                async with self._session_factory() as session:
                    failed_job = await fail_job(
                        session,
                        job_id,
                        error_message=error_message,
                    )
                    await log_audit(
                        db=session,
                        actor=failed_job.initiated_by or "system",
                        action="job_failed",
                        resource_type="job",
                        resource_id=str(job_id),
                        details={
                            "job_type": failed_job.job_type,
                            "error": error_message,
                            "exception_type": type(exc).__name__,
                        },
                    )
                    return failed_job

            finally:
                # 5. Clean up heartbeat task
                hb = self._heartbeat_tasks.pop(job_id, None)
                if hb and not hb.done():
                    hb.cancel()
                    try:
                        await hb
                    except asyncio.CancelledError:
                        pass
