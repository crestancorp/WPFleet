import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

try:
    from app.config import get_settings, validate_runtime_secrets
    from app.api.auth import get_current_user
    from app.api.audit import router as audit_router
    from app.api.auth import router as auth_router
    from app.api.discovery import (
        router as discovery_router,
        run_infrastructure_discovery,
    )
    from app.api.instances import router as instances_router
    from app.api.workspace import router as workspace_router
    from app.database import async_session_factory
    from app.jobs.runner import JobRunner, recover_stale_jobs_on_startup
    from app.jobs.state_machine import JobType
except ImportError:
    from backend.app.config import get_settings, validate_runtime_secrets
    from backend.app.api.auth import get_current_user
    from backend.app.api.audit import router as audit_router
    from backend.app.api.auth import router as auth_router
    from backend.app.api.discovery import (
        router as discovery_router,
        run_infrastructure_discovery,
    )
    from backend.app.api.instances import router as instances_router
    from backend.app.api.workspace import router as workspace_router
    from backend.app.database import async_session_factory
    from backend.app.jobs.runner import JobRunner, recover_stale_jobs_on_startup
    from backend.app.jobs.state_machine import JobType

logger = logging.getLogger(__name__)

# Validate runtime secrets at module import as well as in lifespan. Import-time
# validation catches misconfiguration even for entrypoints that never run the
# ASGI lifespan (scripts, ad-hoc imports).
validate_runtime_secrets()


async def discovery_job_handler(job_id: int, db) -> None:
    """Job-runner entrypoint for infrastructure discovery.

    The runner supplies its own session; the handler must not borrow a
    request-scoped one, since the HTTP request that created the job has
    already returned by the time this executes.
    """
    await run_infrastructure_discovery(db=db, job_id=job_id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown (finding H2).

    Sprint 1 built a complete job runner and never started it, so discovery ran
    inline in the POST handler: the request blocked for the whole run, the status
    endpoint was decorative, no heartbeat existed, and jobs left `running` by a
    crash were stranded forever because restart recovery never fired.
    """
    settings = get_settings()
    validate_runtime_secrets(settings)

    runner = None
    if settings.JOB_RUNNER_ENABLED:
        # Un-strand any job left `running` by a crash or restart, before the
        # runner starts picking up new work.
        async with async_session_factory() as session:
            recovered = await recover_stale_jobs_on_startup(session)
        if recovered:
            logger.warning(
                "Recovered %d job(s) left running by a previous shutdown", len(recovered)
            )

        runner = JobRunner(
            session_factory=async_session_factory,
            poll_interval=settings.JOB_RUNNER_POLL_INTERVAL,
            heartbeat_interval=settings.JOB_RUNNER_HEARTBEAT_INTERVAL,
            max_concurrent_jobs=settings.JOB_RUNNER_MAX_CONCURRENT_JOBS,
        )
        runner.register_handler(JobType.DISCOVERY, discovery_job_handler)
        await runner.start()
        logger.info("Job runner started")

    app.state.job_runner = runner

    try:
        yield
    finally:
        if runner is not None:
            await runner.stop(timeout=10.0)
            logger.info("Job runner stopped")
        app.state.job_runner = None


app = FastAPI(
    title="WPFleet API",
    version="0.1.0",
    description="WordPress Fleet Management Application",
    lifespan=lifespan,
)

# Auth API router (public)
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])

# Audit API router (protected)
app.include_router(
    audit_router,
    prefix="/api/audit",
    tags=["audit"],
    dependencies=[Depends(get_current_user)],
)

# Workspace API router (protected)
app.include_router(
    workspace_router,
    prefix="/api/workspace",
    tags=["workspace"],
    dependencies=[Depends(get_current_user)],
)

# Discovery API router (protected)
app.include_router(
    discovery_router,
    prefix="/api/discovery",
    tags=["discovery"],
    dependencies=[Depends(get_current_user)],
)

# Instances API router (protected)
app.include_router(
    instances_router,
    prefix="/api/instances",
    tags=["instances"],
    dependencies=[Depends(get_current_user)],
)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}


@app.api_route(
    "/api",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
@app.api_route(
    "/api/{unmatched_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
async def unmatched_api(unmatched_path: str = ""):
    return JSONResponse(status_code=404, content={"detail": "Not Found"})


# Mount frontend static files directory
FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

