"""WPFleet API endpoints package."""

try:
    from app.api.audit import (
        AuditEntryResponse,
        router as audit_router,
    )
except ImportError:
    try:
        from backend.app.api.audit import (
            AuditEntryResponse,
            router as audit_router,
        )
    except ImportError:
        audit_router = None
        AuditEntryResponse = None

try:
    from app.api.auth import (
        ChangePasswordRequest,
        LoginRequest,
        MFALoginRequest,
        MFASetupResponse,
        MFAVerifyRequest,
        MessageResponse,
        TokenResponse,
        UserResponse,
        get_current_active_user,
        get_current_admin_user,
        get_current_user,
        router as auth_router,
    )
except ImportError:
    try:
        from backend.app.api.auth import (
            ChangePasswordRequest,
            LoginRequest,
            MFALoginRequest,
            MFASetupResponse,
            MFAVerifyRequest,
            MessageResponse,
            TokenResponse,
            UserResponse,
            get_current_active_user,
            get_current_admin_user,
            get_current_user,
            router as auth_router,
        )
    except ImportError:
        auth_router = None

try:
    from app.api.workspace import (
        ConnectivityStatusResponse,
        WorkspaceConfigRead,
        WorkspaceConfigUpdate,
        router as workspace_router,
    )
except ImportError:
    try:
        from backend.app.api.workspace import (
            ConnectivityStatusResponse,
            WorkspaceConfigRead,
            WorkspaceConfigUpdate,
            router as workspace_router,
        )
    except ImportError:
        workspace_router = None

try:
    from app.api.discovery import (
        DiscoveryJobResponse,
        DiscoveryTriggerRequest,
        JobStepResponse,
        reconcile_infrastructure,
        router as discovery_router,
        run_infrastructure_discovery,
    )
except ImportError:
    try:
        from backend.app.api.discovery import (
            DiscoveryJobResponse,
            DiscoveryTriggerRequest,
            JobStepResponse,
            reconcile_infrastructure,
            router as discovery_router,
            run_infrastructure_discovery,
        )
    except ImportError:
        discovery_router = None

try:
    from app.api.instances import (
        ConfirmClassificationRequest,
        EC2InstanceResponse,
        InstanceStatsResponse,
        router as instances_router,
    )
except ImportError:
    try:
        from backend.app.api.instances import (
            ConfirmClassificationRequest,
            EC2InstanceResponse,
            InstanceStatsResponse,
            router as instances_router,
        )
    except ImportError:
        instances_router = None

__all__ = [
    "audit_router",
    "AuditEntryResponse",
    "auth_router",
    "get_current_user",
    "get_current_active_user",
    "get_current_admin_user",
    "LoginRequest",
    "TokenResponse",
    "MFALoginRequest",
    "MFASetupResponse",
    "MFAVerifyRequest",
    "ChangePasswordRequest",
    "UserResponse",
    "MessageResponse",
    "workspace_router",
    "WorkspaceConfigRead",
    "WorkspaceConfigUpdate",
    "ConnectivityStatusResponse",
    "discovery_router",
    "DiscoveryJobResponse",
    "JobStepResponse",
    "DiscoveryTriggerRequest",
    "run_infrastructure_discovery",
    "reconcile_infrastructure",
    "instances_router",
    "EC2InstanceResponse",
    "ConfirmClassificationRequest",
    "InstanceStatsResponse",
]
