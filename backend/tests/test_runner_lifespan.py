"""Tests for the job runner lifespan wiring (Task R15, finding H2).

Sprint 1 built a complete job runner — polling, heartbeats, concurrency limits,
exception handling, restart recovery — with ten passing tests, and never started
it. `main.py` had no lifespan hook, and discovery ran inline in the POST handler.

Verifies:
1. Startup registers the discovery handler and starts the runner.
2. Startup recovers jobs left `running` by a previous crash.
3. Shutdown stops the runner cleanly.
4. JOB_RUNNER_ENABLED=false leaves the app usable with no background loop.
5. The trigger endpoint returns 202 without waiting for the pipeline.
6. A queued job is picked up, executed, and completed by the runner.
7. Heartbeats advance during execution so get_stale_jobs has something to find.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
import tempfile
from typing import AsyncGenerator

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

try:
    from app import main as app_main
    from app.config import Settings
    from app.database import Base
    from app.jobs.engine import create_job, get_job
    from app.jobs.runner import JobRunner, recover_stale_jobs_on_startup
    from app.jobs.state_machine import JobStatus, JobType
    from app.models.job import Job
except ImportError:
    from backend.app import main as app_main
    from backend.app.config import Settings
    from backend.app.database import Base
    from backend.app.jobs.engine import create_job, get_job
    from backend.app.jobs.runner import JobRunner, recover_stale_jobs_on_startup
    from backend.app.jobs.state_machine import JobStatus, JobType
    from backend.app.models.job import Job


DISCOVERY_STEPS = ["enumerate_ec2", "check_ssm", "enumerate_albs", "enumerate_rds", "reconcile"]


# ==============================================================================
# Fixtures
# ==============================================================================


@pytest.fixture
def temp_db_path():
    """Yield a temporary SQLite file path, cleaned up afterwards."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        yield path.replace("\\", "/")
    finally:
        if os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass


@pytest.fixture
async def test_engine(temp_db_path):
    # A file-backed database, unlike the other suites' in-memory one. The job
    # runner opens its own sessions on its own connections, and every connection
    # to `:memory:` gets a separate, empty database. A temp file also matches
    # production, where the app database is a SQLite file.
    engine = create_async_engine(f"sqlite+aiosqlite:///{temp_db_path}", echo=False)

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
    return async_sessionmaker(bind=test_engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


@pytest.fixture
def patched_lifespan_env(monkeypatch, session_factory):
    """Point the lifespan hook at the in-memory test database.

    Without this the lifespan would open the real ./wpfleet.db and a background
    poll loop would keep touching it between test cases.
    """
    monkeypatch.setattr(app_main, "async_session_factory", session_factory)
    return session_factory


def _settings(**overrides) -> Settings:
    base = dict(
        SECRET_KEY="x" * 40,
        APP_ENV="development",
        JOB_RUNNER_ENABLED=True,
        JOB_RUNNER_POLL_INTERVAL=0.05,
        JOB_RUNNER_HEARTBEAT_INTERVAL=0.05,
        JOB_RUNNER_MAX_CONCURRENT_JOBS=2,
    )
    base.update(overrides)
    return Settings(**base)


# ==============================================================================
# 1. Lifespan starts and stops the runner
# ==============================================================================


@pytest.mark.asyncio
async def test_lifespan_starts_runner_and_registers_discovery_handler(
    monkeypatch, patched_lifespan_env
):
    """Startup must leave a running runner with a discovery handler registered."""
    monkeypatch.setattr(app_main, "get_settings", lambda: _settings())

    async with app_main.lifespan(app_main.app):
        runner = app_main.app.state.job_runner
        assert runner is not None
        assert runner.is_running is True
        assert runner.get_handler(JobType.DISCOVERY) is not None

    # After shutdown the runner is stopped and detached.
    assert app_main.app.state.job_runner is None
    assert runner.is_running is False


@pytest.mark.asyncio
async def test_lifespan_respects_disabled_runner(monkeypatch, patched_lifespan_env):
    """JOB_RUNNER_ENABLED=false starts the app with no background loop at all."""
    monkeypatch.setattr(app_main, "get_settings", lambda: _settings(JOB_RUNNER_ENABLED=False))

    async with app_main.lifespan(app_main.app):
        assert app_main.app.state.job_runner is None


@pytest.mark.asyncio
async def test_lifespan_recovers_jobs_stranded_by_a_restart(
    monkeypatch, patched_lifespan_env, db_session: AsyncSession
):
    """A job left `running` by a crash is failed on startup, not left forever.

    This is the mechanism that un-strands the job described in finding C4.
    """
    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by="crashed_run",
    )
    job.status = JobStatus.RUNNING.value
    job.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
    job.heartbeat_at = datetime.now(timezone.utc) - timedelta(hours=2)
    await db_session.commit()

    monkeypatch.setattr(app_main, "get_settings", lambda: _settings())

    async with app_main.lifespan(app_main.app):
        pass

    await db_session.refresh(job)
    assert job.status == JobStatus.FAILED.value
    assert job.error_message is not None
    assert "restart" in job.error_message.lower()


@pytest.mark.asyncio
async def test_recover_stale_jobs_is_a_noop_when_nothing_is_running(
    db_session: AsyncSession,
):
    """Startup recovery must not disturb pending or completed jobs."""
    pending = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by="tester",
    )

    recovered = await recover_stale_jobs_on_startup(db_session)
    assert recovered == []

    await db_session.refresh(pending)
    assert pending.status == JobStatus.PENDING.value


# ==============================================================================
# 2. The runner actually executes queued work
# ==============================================================================


@pytest.mark.asyncio
async def test_runner_picks_up_and_completes_a_queued_job(
    session_factory, db_session: AsyncSession
):
    """A pending job is dispatched and driven to completion by the runner."""
    executed: list[int] = []

    async def handler(job_id: int, db: AsyncSession) -> None:
        executed.append(job_id)

    runner = JobRunner(
        session_factory=session_factory,
        poll_interval=0.05,
        heartbeat_interval=0.05,
    )
    runner.register_handler(JobType.DISCOVERY, handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by="tester",
    )

    async def current_status() -> str:
        # A fresh session each poll: db_session still holds the pre-run copy from
        # create_job, and the runner commits on its own connection.
        async with session_factory() as verify_session:
            refreshed = await get_job(verify_session, job.id)
            return refreshed.status

    await runner.start()
    try:
        # Wait for a terminal status, not merely for the handler to be entered —
        # stopping the runner mid-flight would cancel the job and it would land
        # in `cancelled` rather than `completed`.
        final_status = None
        for _ in range(200):
            final_status = await current_status()
            if final_status == JobStatus.COMPLETED.value:
                break
            await asyncio.sleep(0.05)
    finally:
        await runner.stop(timeout=5.0)

    assert executed == [job.id], "runner never dispatched the pending job"
    assert final_status == JobStatus.COMPLETED.value


@pytest.mark.asyncio
async def test_runner_updates_heartbeat_during_execution(
    session_factory, db_session: AsyncSession
):
    """Heartbeats advance while a job runs, so get_stale_jobs has real data."""
    release = asyncio.Event()

    async def slow_handler(job_id: int, db: AsyncSession) -> None:
        await release.wait()

    runner = JobRunner(
        session_factory=session_factory,
        poll_interval=0.05,
        heartbeat_interval=0.05,
    )
    runner.register_handler(JobType.DISCOVERY, slow_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by="tester",
    )

    await runner.start()
    try:
        # Wait for the job to be picked up.
        for _ in range(100):
            refreshed = await get_job(db_session, job.id)
            await db_session.refresh(refreshed)
            if refreshed.status == JobStatus.RUNNING.value and refreshed.heartbeat_at:
                break
            await asyncio.sleep(0.05)

        first_beat = refreshed.heartbeat_at
        assert first_beat is not None, "job never started running"

        for _ in range(100):
            await asyncio.sleep(0.05)
            await db_session.refresh(refreshed)
            if refreshed.heartbeat_at != first_beat:
                break

        assert refreshed.heartbeat_at != first_beat, "heartbeat never advanced"
    finally:
        release.set()
        await runner.stop(timeout=5.0)


@pytest.mark.asyncio
async def test_real_discovery_handler_runs_under_the_runner(
    session_factory, db_session: AsyncSession
):
    """The real discovery pipeline must survive being dispatched by the runner.

    Regression test. The runner moves a job `pending` -> `running` before calling
    the handler, but the pipeline also transitioned to `running` itself. With the
    transition guard from R12 in place that raised
    "Invalid state transition from 'running' to 'running'", so every
    runner-dispatched discovery job failed instantly without doing any work.
    Every existing test used the inline path, where the job is still `pending`,
    so none of them caught it — only the live close-out probe did.
    """
    from unittest.mock import MagicMock, patch

    try:
        from app.main import discovery_job_handler
    except ImportError:
        from backend.app.main import discovery_job_handler

    def fake_get_client(service_name, *args, **kwargs):
        client = MagicMock()
        client.can_paginate.return_value = False
        client.describe_instances.return_value = {"Reservations": []}
        client.describe_instance_information.return_value = {"InstanceInformationList": []}
        client.describe_load_balancers.return_value = {"LoadBalancers": []}
        client.describe_db_instances.return_value = {"DBInstances": []}
        return client

    runner = JobRunner(session_factory=session_factory, poll_interval=0.05,
                       heartbeat_interval=0.05)
    runner.register_handler(JobType.DISCOVERY, discovery_job_handler)

    job = await create_job(
        db=db_session,
        job_type=JobType.DISCOVERY,
        steps=DISCOVERY_STEPS,
        target_type="infrastructure",
        initiated_by="runner_regression",
    )

    async def current():
        async with session_factory() as s:
            j = await get_job(s, job.id)
            return j.status, j.error_message

    with patch("app.api.discovery.get_client", side_effect=fake_get_client):
        await runner.start()
        try:
            status, error = None, None
            for _ in range(200):
                status, error = await current()
                if status in (JobStatus.COMPLETED.value, JobStatus.FAILED.value):
                    break
                await asyncio.sleep(0.05)
        finally:
            await runner.stop(timeout=5.0)

    assert status == JobStatus.COMPLETED.value, f"job ended {status}: {error}"
    assert not (error and "Invalid state transition" in error), (
        f"pipeline hit a state-machine error under the runner: {error}"
    )


@pytest.mark.asyncio
async def test_runner_stop_is_idempotent(session_factory):
    """Stopping a runner twice — or one never started — must not raise."""
    runner = JobRunner(session_factory=session_factory, poll_interval=0.05)
    await runner.stop(timeout=1.0)

    await runner.start()
    await runner.stop(timeout=1.0)
    await runner.stop(timeout=1.0)
    assert runner.is_running is False


# ==============================================================================
# 3. The endpoint no longer blocks on the pipeline
# ==============================================================================


@pytest.mark.asyncio
async def test_trigger_returns_202_without_running_the_pipeline(
    monkeypatch, session_factory, db_session: AsyncSession
):
    """With a runner attached, POST returns 202 and leaves the job pending.

    The old inline call meant the request blocked for the whole discovery run and
    `GET /status` was decorative because the POST only returned once finished.
    """
    from httpx import ASGITransport, AsyncClient

    try:
        from app.api.auth import get_current_user
        from app.database import get_db
        from app.models.user import User
    except ImportError:
        from backend.app.api.auth import get_current_user
        from backend.app.database import get_db
        from backend.app.models.user import User

    pipeline_calls: list[int] = []

    async def _should_not_run(*args, **kwargs):
        pipeline_calls.append(1)
        raise AssertionError("pipeline must not run inline when a runner is attached")

    monkeypatch.setattr("app.api.discovery.run_infrastructure_discovery", _should_not_run)

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    now = datetime.now(timezone.utc)
    user = User(
        id=99,
        username="runner_tester",
        hashed_password="x",
        role="admin",
        is_active=True,
        created_at=now,
        updated_at=now,
    )

    app_main.app.dependency_overrides[get_db] = override_get_db
    app_main.app.dependency_overrides[get_current_user] = lambda: user

    # Attach a started runner without a discovery handler, so nothing executes.
    runner = JobRunner(session_factory=session_factory, poll_interval=10.0)
    await runner.start()
    app_main.app.state.job_runner = runner

    try:
        transport = ASGITransport(app=app_main.app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/discovery/infrastructure", json={})

        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == JobStatus.PENDING.value
        assert pipeline_calls == []

        # The status endpoint is now meaningful: the job exists and is queued.
        stored = await get_job(db_session, body["id"])
        assert stored is not None
        assert stored.status == JobStatus.PENDING.value
    finally:
        await runner.stop(timeout=5.0)
        app_main.app.state.job_runner = None
        app_main.app.dependency_overrides.clear()
