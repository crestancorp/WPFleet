"""Unit tests for AWS client factory, region boundary, and safe error wrapper."""
import inspect
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import Settings, get_settings
from app.core.exceptions import (
    AWSClientError,
    AWSPermissionError,
    RegionBoundaryError,
    WPFleetError,
)
from app.services.aws_client import (
    get_boto3_session,
    get_client,
    get_default_boto_config,
    get_effective_region,
    is_permission_error_code,
    is_permission_gap,
    safe_aws_call,
    safe_aws_wrapper,
)


def _make_client_error(code: str, message: str = "Test AWS Error", operation_name: str = "TestOp") -> ClientError:
    """Helper to construct a realistic botocore ClientError."""
    error_response = {
        "Error": {
            "Code": code,
            "Message": message,
        },
        "ResponseMetadata": {
            "HTTPStatusCode": 400 if "NotFound" in code else 403,
            "RequestId": "fake-request-id-12345",
        },
    }
    return ClientError(error_response=error_response, operation_name=operation_name)


# ---------------------------------------------------------------------------
# Region Boundary & Session / Client Factory Tests
# ---------------------------------------------------------------------------

def test_session_created_with_default_region():
    """Verify get_boto3_session defaults to the workspace configured region."""
    get_settings.cache_clear()
    session = get_boto3_session()
    expected_region = get_settings().AWS_REGION
    assert session.region_name == expected_region


def test_session_created_with_explicit_region():
    """Verify get_boto3_session accepts an explicit region when requested."""
    session = get_boto3_session(region_name="eu-west-1")
    assert session.region_name == "eu-west-1"


def test_client_created_with_configured_region():
    """Verify get_client creates a client scoped to settings.AWS_REGION when region is omitted."""
    get_settings.cache_clear()
    client = get_client("ec2")
    assert client.meta.region_name == "us-west-2"


def test_client_created_with_matching_explicit_region():
    """Verify get_client succeeds when passed an explicit region matching workspace region."""
    get_settings.cache_clear()
    client = get_client("ec2", region_name="us-west-2")
    assert client.meta.region_name == "us-west-2"


def test_client_raises_region_boundary_error_on_mismatch():
    """Verify get_client raises RegionBoundaryError when an unauthorized region is requested."""
    get_settings.cache_clear()
    with pytest.raises(RegionBoundaryError) as exc_info:
        get_client("ec2", region_name="us-east-1")

    err = exc_info.value
    assert "us-east-1" in str(err)
    assert "us-west-2" in str(err)
    assert isinstance(err, AWSClientError)
    assert isinstance(err, WPFleetError)


def test_client_respects_custom_configured_region(monkeypatch):
    """Verify get_client respects environment-level workspace region configuration."""
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")
    get_settings.cache_clear()

    # Matching configured region succeeds
    client = get_client("s3", region_name="ap-southeast-1")
    assert client.meta.region_name == "ap-southeast-1"

    # Default without region arg uses new configured region
    default_client = get_client("s3")
    assert default_client.meta.region_name == "ap-southeast-1"

    # Old region (us-west-2) now triggers boundary error
    with pytest.raises(RegionBoundaryError):
        get_client("s3", region_name="us-west-2")

    get_settings.cache_clear()


def test_get_effective_region_resolution():
    """Verify get_effective_region correctly resolves from config object, dict, string, or fallback."""
    get_settings.cache_clear()
    default_region = get_settings().AWS_REGION

    # 1. WorkspaceConfig mock object
    class DummyConfig:
        aws_region = "eu-central-1"

    assert get_effective_region(DummyConfig()) == "eu-central-1"

    # 2. Dict with aws_region
    assert get_effective_region({"aws_region": "ap-southeast-1"}) == "ap-southeast-1"

    # 3. Explicit region string
    assert get_effective_region("us-east-1") == "us-east-1"

    # 4. None / empty falls back to settings
    assert get_effective_region(None) == default_region

    class EmptyConfig:
        aws_region = None

    assert get_effective_region(EmptyConfig()) == default_region
    assert get_effective_region({}) == default_region


def test_client_workspace_region_overrides_env_default():
    """Verify workspace_region overrides env AWS_REGION as the single authority."""
    get_settings.cache_clear()
    assert get_settings().AWS_REGION == "us-west-2"

    # Setting workspace_region to us-east-1 creates client for us-east-1 without region_name
    client = get_client("ec2", workspace_region="us-east-1")
    assert client.meta.region_name == "us-east-1"

    # Matching region_name and workspace_region succeeds
    client2 = get_client("ec2", region_name="us-east-1", workspace_region="us-east-1")
    assert client2.meta.region_name == "us-east-1"

    # Passing env region (us-west-2) when workspace is us-east-1 raises boundary error
    with pytest.raises(RegionBoundaryError) as exc_info:
        get_client("ec2", region_name="us-west-2", workspace_region="us-east-1")
    assert "us-west-2" in str(exc_info.value)
    assert "us-east-1" in str(exc_info.value)


def test_client_default_config_timeouts_and_retries():
    """Verify default botocore config applies timeouts and retry settings."""
    cfg = get_default_boto_config()
    assert cfg.connect_timeout == 5
    assert cfg.read_timeout == 15
    assert cfg.retries == {"max_attempts": 3, "mode": "standard"}


def test_client_custom_config_merge():
    """Verify custom config options are merged into the default botocore config."""
    custom_cfg = Config(read_timeout=30, connect_timeout=10)
    client = get_client("ec2", config=custom_cfg)
    assert client.meta.config.read_timeout == 30
    assert client.meta.config.connect_timeout == 10
    assert client.meta.config.retries.get("mode") == "standard"


# ---------------------------------------------------------------------------
# Safe Executor / Error Wrapper Tests
# ---------------------------------------------------------------------------

def test_safe_aws_call_success():
    """Verify safe_aws_call passes through successful return values."""
    def mock_operation(val: int, factor: int = 2) -> int:
        return val * factor

    result = safe_aws_call(mock_operation, 5, factor=3)
    assert result == 15


def test_safe_aws_call_catches_access_denied():
    """Verify safe_aws_call catches AccessDenied ClientError and returns structured gap marker."""
    def failing_op():
        raise _make_client_error("AccessDenied", "User is not authorized to perform: ec2:DescribeInstances")

    result = safe_aws_call(failing_op)
    assert is_permission_gap(result)
    assert result["permission_gap"] is True
    assert result["error_code"] == "AccessDenied"
    assert "not authorized" in result["message"]


def test_safe_aws_call_catches_unauthorized_operation():
    """Verify safe_aws_call catches UnauthorizedOperation ClientError and returns structured gap marker."""
    def failing_op():
        raise _make_client_error("UnauthorizedOperation", "You are not authorized to perform this operation.")

    result = safe_aws_call(failing_op)
    assert is_permission_gap(result)
    assert result["permission_gap"] is True
    assert result["error_code"] == "UnauthorizedOperation"


@pytest.mark.parametrize(
    "error_code",
    [
        "AccessDenied",
        "AccessDeniedException",
        "UnauthorizedOperation",
        "AuthFailure",
        "ForbiddenException",
        "NotAuthorized",
        "NotAuthorizedException",
        "Client.UnauthorizedOperation",
        "InvalidClientTokenId",
    ],
)
def test_safe_aws_call_permission_error_codes(error_code):
    """Verify all recognized permission error codes return structured gap markers."""
    def failing_op():
        raise _make_client_error(error_code, f"Permission error with code {error_code}")

    result = safe_aws_call(failing_op)
    assert is_permission_gap(result)
    assert result["error_code"] == error_code


def test_safe_aws_call_raises_permission_error_when_flag_set():
    """Verify safe_aws_call raises AWSPermissionError when raise_on_permission_gap=True."""
    def failing_op():
        raise _make_client_error("AccessDenied", "Permission denied for action")

    with pytest.raises(AWSPermissionError) as exc_info:
        safe_aws_call(failing_op, raise_on_permission_gap=True)

    err = exc_info.value
    assert err.error_code == "AccessDenied"
    assert isinstance(err, AWSClientError)


def test_safe_aws_call_raises_non_permission_client_error():
    """Verify safe_aws_call raises AWSClientError on non-permission ClientError."""
    def failing_op():
        raise _make_client_error("InvalidParameterValue", "Value 'xyz' is invalid for parameter")

    with pytest.raises(AWSClientError) as exc_info:
        safe_aws_call(failing_op)

    err = exc_info.value
    assert err.error_code == "InvalidParameterValue"
    assert not isinstance(err, AWSPermissionError)
    assert "InvalidParameterValue" in str(err)


@pytest.mark.asyncio
async def test_safe_aws_call_async_success():
    """Verify safe_aws_call supports async coroutines on success."""
    async def async_op(x: int):
        return x + 10

    result = await safe_aws_call(async_op, 20)
    assert result == 30


@pytest.mark.asyncio
async def test_safe_aws_call_async_permission_gap():
    """Verify safe_aws_call catches permission errors in async coroutines."""
    async def async_failing_op():
        raise _make_client_error("AccessDenied", "Async access denied")

    result = await safe_aws_call(async_failing_op)
    assert is_permission_gap(result)
    assert result["error_code"] == "AccessDenied"


@pytest.mark.asyncio
async def test_safe_aws_call_async_non_permission_error():
    """Verify safe_aws_call re-raises non-permission errors in async coroutines."""
    async def async_failing_op():
        raise _make_client_error("ResourceNotFoundException", "Resource not found")

    with pytest.raises(AWSClientError) as exc_info:
        await safe_aws_call(async_failing_op)

    assert exc_info.value.error_code == "ResourceNotFoundException"


# ---------------------------------------------------------------------------
# Decorator Tests
# ---------------------------------------------------------------------------

def test_safe_aws_wrapper_sync():
    """Verify @safe_aws_wrapper decorator on synchronous functions."""
    @safe_aws_wrapper(raise_on_permission_gap=False)
    def test_func():
        raise _make_client_error("UnauthorizedOperation", "Denied by decorator test")

    result = test_func()
    assert is_permission_gap(result)
    assert result["error_code"] == "UnauthorizedOperation"


def test_safe_aws_wrapper_sync_raise():
    """Verify @safe_aws_wrapper decorator raises AWSPermissionError when configured."""
    @safe_aws_wrapper(raise_on_permission_gap=True)
    def test_func():
        raise _make_client_error("AccessDenied", "Denied by decorator test")

    with pytest.raises(AWSPermissionError):
        test_func()


@pytest.mark.asyncio
async def test_safe_aws_wrapper_async():
    """Verify @safe_aws_wrapper decorator on async functions."""
    @safe_aws_wrapper(raise_on_permission_gap=False)
    async def async_test_func():
        raise _make_client_error("AccessDenied", "Async denied")

    result = await async_test_func()
    assert is_permission_gap(result)
    assert result["error_code"] == "AccessDenied"


# ---------------------------------------------------------------------------
# Helper Function Tests
# ---------------------------------------------------------------------------

def test_is_permission_gap_helper():
    """Verify is_permission_gap correctly identifies gap marker structures."""
    assert is_permission_gap({"permission_gap": True, "error_code": "AccessDenied", "message": "msg"}) is True
    assert is_permission_gap({"permission_gap": False}) is False
    assert is_permission_gap({"other_key": "val"}) is False
    assert is_permission_gap({}) is False
    assert is_permission_gap(None) is False
    assert is_permission_gap("a string") is False
    assert is_permission_gap([1, 2, 3]) is False


def test_is_permission_error_code_helper():
    """Verify is_permission_error_code identifies various permission error codes."""
    assert is_permission_error_code("AccessDenied") is True
    assert is_permission_error_code("accessdenied") is True
    assert is_permission_error_code("UnauthorizedOperation") is True
    assert is_permission_error_code("CustomServiceAccessDeniedException") is True
    assert is_permission_error_code("ForbiddenException") is True
    assert is_permission_error_code("InvalidInstanceID.NotFound") is False
    assert is_permission_error_code("ThrottlingException") is False
    assert is_permission_error_code("") is False
    assert is_permission_error_code(None) is False
