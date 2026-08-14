from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

try:
    from app.api.audit import router as audit_router
    from app.api.auth import router as auth_router
    from app.api.discovery import router as discovery_router
    from app.api.instances import router as instances_router
    from app.api.workspace import router as workspace_router
except ImportError:
    from backend.app.api.audit import router as audit_router
    from backend.app.api.auth import router as auth_router
    from backend.app.api.discovery import router as discovery_router
    from backend.app.api.instances import router as instances_router
    from backend.app.api.workspace import router as workspace_router

app = FastAPI(
    title="WPFleet API",
    version="0.1.0",
    description="WordPress Fleet Management Application",
)

# Auth API routers (supporting both /api/auth and /api/v1/auth)
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])

# Audit API routers (supporting both /api/audit and /api/v1/audit)
app.include_router(audit_router, prefix="/api/audit", tags=["audit"])
app.include_router(audit_router, prefix="/api/v1/audit", tags=["audit"])

# Workspace API routers (supporting both /api/workspace and /api/v1/workspace)
app.include_router(workspace_router, prefix="/api/workspace", tags=["workspace"])
app.include_router(workspace_router, prefix="/api/v1/workspace", tags=["workspace"])

# Discovery API routers (supporting both /api/discovery and /api/v1/discovery)
app.include_router(discovery_router, prefix="/api/discovery", tags=["discovery"])
app.include_router(discovery_router, prefix="/api/v1/discovery", tags=["discovery"])

# Instances API routers (supporting both /api/instances and /api/v1/instances)
app.include_router(instances_router, prefix="/api/instances", tags=["instances"])
app.include_router(instances_router, prefix="/api/v1/instances", tags=["instances"])


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}


# Mount frontend static files directory
FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
