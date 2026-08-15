"""AWS client factory and safe executor wrapper for WPFleet."""
import functools
import inspect
import logging
from typing import Any, Callable, Dict, Optional, TypeVar

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import get_settings
from app.core.exceptions import (
    AWSClientError,
    AWSPermissionError,
    RegionBoundaryError,
)

logger = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT: int = 5
DEFAULT_READ_TIMEOUT: int = 15
DEFAULT_MAX_ATTEMPTS: int = 3
DEFAULT_RETRY_MODE: str = "standard"

PERMISSION_ERROR_CODES: set[str] = {
    "AccessDenied",
    "AccessDeniedException",
    "UnauthorizedOperation",
    "AuthFailure",
    "AuthorizationError",
    "ForbiddenException",
    "NotAuthorized",
    "NotAuthorizedException",
    "Client.UnauthorizedOperation",
    "Client.InvalidClientTokenId",
    "InvalidClientTokenId",
    "MissingAuthenticationToken",
    "AccessDeniedBySystemPolicy",
}


def is_permission_error_code(code: Optional[str]) -> bool:
    """Determine whether an AWS error code corresponds to an IAM/permission gap."""
    if not code:
        return False
    if code in PERMISSION_ERROR_CODES:
        return True
    code_lower = code.lower()
    return any(
        term in code_lower
        for term in (
            "accessdenied",
            "unauthorized",
            "forbidden",
            "notauthorized",
            "permission",
        )
    )


def is_permission_gap(result: Any) -> bool:
    """Return True if the result is a structured permission gap dictionary."""
    return isinstance(result, dict) and result.get("permission_gap") is True


def get_default_boto_config() -> Config:
    """Return the default botocore Config with timeouts and standard retry policies."""
    return Config(
        connect_timeout=DEFAULT_CONNECT_TIMEOUT,
        read_timeout=DEFAULT_READ_TIMEOUT,
        retries={
            "max_attempts": DEFAULT_MAX_ATTEMPTS,
            "mode": DEFAULT_RETRY_MODE,
        },
    )


def get_effective_region(workspace_config: Any = None) -> str:
    """Return the effective AWS region from WorkspaceConfig or fallback to settings.AWS_REGION.

    Args:
        workspace_config: Optional WorkspaceConfig instance, dict, or region string.

    Returns:
        str: The effective AWS region to use.
    """
    if workspace_config is not None:
        if isinstance(workspace_config, str) and workspace_config.strip():
            return workspace_config.strip()
        aws_region = getattr(workspace_config, "aws_region", None)
        if aws_region and str(aws_region).strip():
            return str(aws_region).strip()
        if isinstance(workspace_config, dict) and workspace_config.get("aws_region"):
            return str(workspace_config["aws_region"]).strip()
    settings = get_settings()
    return settings.AWS_REGION or "us-west-2"


def get_boto3_session(region_name: Optional[str] = None) -> boto3.Session:
    """Return a boto3 Session configured with the specified region or the workspace default.

    Uses the default AWS credential chain (environment variables, local AWS CLI profile,
    or EC2 instance profile / IAM role).
    """
    settings = get_settings()
    region = region_name or settings.AWS_REGION
    return boto3.Session(region_name=region)


def get_client(
    service_name: str,
    region_name: Optional[str] = None,
    workspace_region: Optional[str] = None,
    config: Optional[Config] = None,
    session: Optional[boto3.Session] = None,
) -> Any:
    """Return a boto3 client scoped to the workspace configured region.

    Args:
        service_name: AWS service identifier (e.g. 'ec2', 'ssm', 'elbv2', 'rds', 's3').
        region_name: Optional region override. If provided, must match the configured
                     workspace region (workspace_region or settings.AWS_REGION), otherwise RegionBoundaryError is raised.
        workspace_region: Optional explicit workspace region authority. If provided, takes precedence
                          over settings.AWS_REGION for region boundary enforcement and target region.
        config: Optional custom botocore Config to merge with default config.
        session: Optional existing boto3.Session. If None, a new session is created.

    Raises:
        RegionBoundaryError: If an explicit region_name is provided that does not match
                             the workspace configured region.
    """
    settings = get_settings()
    configured_region = workspace_region or settings.AWS_REGION

    if region_name is not None and region_name != configured_region:
        raise RegionBoundaryError(
            f"Requested AWS region '{region_name}' violates region boundary guard. "
            f"Workspace is configured for '{configured_region}'."
        )

    target_region = region_name or configured_region
    boto_config = get_default_boto_config()
    if config is not None:
        boto_config = boto_config.merge(config)

    sess = session or get_boto3_session(region_name=target_region)
    return sess.client(service_name, region_name=target_region, config=boto_config)


def _handle_client_error(
    e: ClientError,
    raise_on_permission_gap: bool,
) -> Dict[str, Any]:
    error_response = (
        e.response.get("Error", {})
        if hasattr(e, "response") and isinstance(e.response, dict)
        else {}
    )
    error_code = error_response.get("Code", "Unknown")
    error_message = error_response.get("Message", str(e))

    if is_permission_error_code(error_code):
        logger.warning(
            "AWS permission gap encountered: code=%s, message=%s",
            error_code,
            error_message,
        )
        if raise_on_permission_gap:
            raise AWSPermissionError(
                f"AWS permission gap [{error_code}]: {error_message}",
                error_code=error_code,
                response=e.response if hasattr(e, "response") else {},
            ) from e
        return {
            "permission_gap": True,
            "error_code": error_code,
            "message": error_message,
        }

    logger.error(
        "AWS ClientError encountered: code=%s, message=%s",
        error_code,
        error_message,
    )
    raise AWSClientError(
        f"AWS ClientError [{error_code}]: {error_message}",
        error_code=error_code,
        response=e.response if hasattr(e, "response") else {},
    ) from e


def safe_aws_call(
    func: Callable[..., Any],
    *args: Any,
    raise_on_permission_gap: bool = False,
    **kwargs: Any,
) -> Any:
    """Safely execute a boto3 callable, catching botocore.exceptions.ClientError.

    If the error indicates missing permissions (e.g. AccessDenied, UnauthorizedOperation):
      - When raise_on_permission_gap is False (default): logs a warning and returns a structured gap marker:
        {"permission_gap": True, "error_code": code, "message": msg}
      - When raise_on_permission_gap is True: raises AWSPermissionError.

    If the error is not a permission error, raises AWSClientError.
    Supports both synchronous functions and async coroutines.
    """
    if inspect.iscoroutinefunction(func):

        async def _async_call() -> Any:
            try:
                return await func(*args, **kwargs)
            except ClientError as e:
                return _handle_client_error(e, raise_on_permission_gap)

        return _async_call()

    try:
        return func(*args, **kwargs)
    except ClientError as e:
        return _handle_client_error(e, raise_on_permission_gap)


def safe_aws_wrapper(raise_on_permission_gap: bool = False) -> Callable:
    """Decorator to wrap a function with safe AWS error handling."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return await safe_aws_call(
                    func,
                    *args,
                    raise_on_permission_gap=raise_on_permission_gap,
                    **kwargs,
                )

            return async_wrapper
        else:

            @functools.wraps(func)
            def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                return safe_aws_call(
                    func,
                    *args,
                    raise_on_permission_gap=raise_on_permission_gap,
                    **kwargs,
                )

            return sync_wrapper

    return decorator
