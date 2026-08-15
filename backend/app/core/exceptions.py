"""Custom exception classes for WPFleet."""
from typing import Any, Optional


class WPFleetError(Exception):
    """Base exception for all WPFleet application errors."""

    def __init__(self, message: str = "", *args: Any) -> None:
        super().__init__(message, *args)
        self.message = message


class AWSClientError(WPFleetError):
    """Base exception for AWS client operations."""

    def __init__(
        self,
        message: str = "",
        error_code: Optional[str] = None,
        response: Optional[dict] = None,
        *args: Any,
    ) -> None:
        super().__init__(message, *args)
        self.error_code = error_code
        self.response = response or {}


class RegionBoundaryError(AWSClientError):
    """Raised when an AWS operation attempts to access a region outside the configured workspace region."""

    pass


class AWSPermissionError(AWSClientError):
    """Raised when an AWS operation fails due to missing IAM permissions and raise_on_permission_gap is enabled."""

    pass


class AWSResourceNotFoundError(AWSClientError):
    """Raised when an AWS resource is not found."""

    pass


class ConfigurationError(WPFleetError):
    """Raised when application configuration is missing or invalid."""

    pass


class JobError(WPFleetError):
    """Base exception for job execution errors."""

    pass


class StateTransitionError(JobError):
    """Raised when an invalid state transition is attempted."""

    pass


class SSMError(AWSClientError):
    """Base exception for SSM operations."""

    pass


class SSMTimeoutError(SSMError, TimeoutError):
    """Raised when an SSM command execution or polling exceeds the timeout limit."""

    pass


class ScriptRegistryError(WPFleetError):
    """Base exception for script registry errors."""

    pass


class ScriptNotFoundError(ScriptRegistryError, KeyError):
    """Raised when a requested script_id is not in the registry."""

    pass


class ScriptValidationError(ScriptRegistryError, ValueError):
    """Raised when script parameter validation or formatting fails."""

    pass

