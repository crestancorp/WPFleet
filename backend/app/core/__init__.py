"""WPFleet core functionality package."""

try:
    from app.core.audit import export_audit, export_audit_logs, log_audit, query_audit_logs
    from app.core.exceptions import (
        AWSClientError,
        AWSPermissionError,
        AWSResourceNotFoundError,
        ConfigurationError,
        JobError,
        RegionBoundaryError,
        StateTransitionError,
        WPFleetError,
    )
except ImportError:
    from backend.app.core.audit import export_audit, export_audit_logs, log_audit, query_audit_logs
    from backend.app.core.exceptions import (
        AWSClientError,
        AWSPermissionError,
        AWSResourceNotFoundError,
        ConfigurationError,
        JobError,
        RegionBoundaryError,
        StateTransitionError,
        WPFleetError,
    )

__all__ = [
    "WPFleetError",
    "AWSClientError",
    "RegionBoundaryError",
    "AWSPermissionError",
    "AWSResourceNotFoundError",
    "ConfigurationError",
    "JobError",
    "StateTransitionError",
    "log_audit",
    "query_audit_logs",
    "export_audit_logs",
    "export_audit",
]
