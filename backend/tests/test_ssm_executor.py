"""Unit tests for SSM RunShellScript executor, versioned script registry, secret redaction, and S3 large output retrieval."""
import asyncio
import io
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AWSClientError,
    AWSPermissionError,
    SSMError,
    SSMTimeoutError,
    ScriptNotFoundError,
    ScriptRegistryError,
    ScriptValidationError,
)
from app.services.script_registry import (
    Script,
    ScriptRegistry,
    get_script,
    list_scripts,
    register_script,
    reset_registry,
)
from app.services.ssm_executor import (
    REDACTED_SECRET,
    SSMExecutor,
    download_s3_text,
    parse_s3_url,
    redact_secrets,
)
from tests.fixtures.secret_lines import (
    FEEDBACK_LEAK_ROWS,
    NON_SECRET_METADATA_LINES,
    SECRET_FIXTURE_PAIRS,
    SECRET_LINES,
    SECRET_LITERALS,
)


def _make_client_error(
    code: str, message: str = "Test AWS Error", operation_name: str = "TestOp"
) -> ClientError:
    """Helper to construct a botocore ClientError."""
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


# ===========================================================================
# Inverted Secret Redaction Tests (C3 / R7)
# ===========================================================================


def test_feedback_leak_table_rows_redacted():
    """Verify all 7 rows from the feedback leak table (sprint1_feedback.md C3) are fully redacted."""
    for line, secret_literals in FEEDBACK_LEAK_ROWS:
        redacted = redact_secrets(line)
        for secret in secret_literals:
            assert secret not in redacted, (
                f"Secret '{secret}' leaked in redacted output: {redacted!r}"
            )
        assert REDACTED_SECRET in redacted, (
            f"Expected '{REDACTED_SECRET}' in redacted output: {redacted!r}"
        )


def test_inverted_secret_redaction_no_literals_survive():
    """Inverted test: run all ~20+ realistic secret fixtures through redact_secrets and assert NO secret literal survives."""
    for line, secrets in SECRET_FIXTURE_PAIRS:
        redacted = redact_secrets(line)
        for secret in secrets:
            assert secret not in redacted, (
                f"Secret literal '{secret}' survived redaction in fixture:\n"
                f"  Input:    {line!r}\n"
                f"  Redacted: {redacted!r}"
            )
        assert REDACTED_SECRET in redacted, (
            f"Expected '{REDACTED_SECRET}' in {redacted!r}"
        )

    # Also assert across all compiled SECRET_LITERALS that none survive across any redacted output
    for line in SECRET_LINES:
        redacted = redact_secrets(line)
        for secret in SECRET_LITERALS:
            assert secret not in redacted, (
                f"Secret literal '{secret}' found in redacted output for line {line!r}: {redacted!r}"
            )


def test_redact_preserves_non_secret_metadata():
    """Verify non-secret content (paths, DB names, hostnames, versions, flags, public keys) is preserved intact."""
    for line in NON_SECRET_METADATA_LINES:
        redacted = redact_secrets(line)
        assert redacted == line, (
            f"Non-secret metadata was modified by redaction:\n  Original: {line!r}\n  Redacted: {redacted!r}"
        )

    # Verify specific discovery metadata preservation in secret-bearing lines
    uri_line = "mysql://wpuser:Sup3rS3cret@prod-db.xyz.rds.amazonaws.com:3306/wp"
    redacted_uri = redact_secrets(uri_line)
    assert "mysql://wpuser:" in redacted_uri
    assert "@prod-db.xyz.rds.amazonaws.com:3306/wp" in redacted_uri
    assert "Sup3rS3cret" not in redacted_uri

    cli_line = "mysql -uwp -pSup3rS3cret wordpress_db"
    redacted_cli = redact_secrets(cli_line)
    assert "mysql -uwp -p" in redacted_cli
    assert "wordpress_db" in redacted_cli
    assert "Sup3rS3cret" not in redacted_cli

    dump_line = "MYSQL_PWD=Sup3rS3cret mysqldump wordpress"
    redacted_dump = redact_secrets(dump_line)
    assert "MYSQL_PWD=" in redacted_dump
    assert "mysqldump wordpress" in redacted_dump
    assert "Sup3rS3cret" not in redacted_dump

    aws_key_line = "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    redacted_aws = redact_secrets(aws_key_line)
    assert "AWS_SECRET_ACCESS_KEY=" in redacted_aws
    assert "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" not in redacted_aws

    cookie_line = (
        "Set-Cookie: wordpress_logged_in_abc=admin%7C1234%7Cdeadbeef; path=/"
    )
    redacted_cookie = redact_secrets(cookie_line)
    assert "Set-Cookie:" in redacted_cookie
    assert "admin%7C1234%7Cdeadbeef" not in redacted_cookie


def test_redact_secrets_idempotency():
    """Verify redaction is strictly idempotent: redact_secrets(redact_secrets(text)) == redact_secrets(text)."""
    # Test on all secret lines
    for line in SECRET_LINES:
        first_pass = redact_secrets(line)
        second_pass = redact_secrets(first_pass)
        assert second_pass == first_pass, (
            f"Idempotency failed for {line!r}:\n  Pass 1: {first_pass!r}\n  Pass 2: {second_pass!r}"
        )

    # Test on non-secret metadata
    for line in NON_SECRET_METADATA_LINES:
        first_pass = redact_secrets(line)
        second_pass = redact_secrets(first_pass)
        assert second_pass == first_pass

    # Test on combined multi-line block
    combined_text = "\n".join(SECRET_LINES[:5] + NON_SECRET_METADATA_LINES[:5])
    first_pass = redact_secrets(combined_text)
    second_pass = redact_secrets(first_pass)
    assert second_pass == first_pass


def test_redact_handles_none_and_empty():
    """Verify redaction gracefully handles None, empty, and non-string inputs."""
    assert redact_secrets(None) == ""
    assert redact_secrets("") == ""
    assert redact_secrets(12345) == "12345"


# ===========================================================================
# S3 URL Parsing Tests
# ===========================================================================


def test_parse_s3_url_formats():
    """Verify parse_s3_url correctly handles various S3 URI and HTTPS URL schemes."""
    # s3:// URI
    b, k = parse_s3_url("s3://my-bucket/logs/run1/stdout")
    assert b == "my-bucket"
    assert k == "logs/run1/stdout"

    # https://s3.region.amazonaws.com/bucket/key
    b, k = parse_s3_url("https://s3.us-west-2.amazonaws.com/my-bucket/prefix/stdout")
    assert b == "my-bucket"
    assert k == "prefix/stdout"

    # https://s3.amazonaws.com/bucket/key
    b, k = parse_s3_url("https://s3.amazonaws.com/my-bucket/prefix/stdout")
    assert b == "my-bucket"
    assert k == "prefix/stdout"

    # https://bucket.s3.region.amazonaws.com/key
    b, k = parse_s3_url("https://my-bucket.s3.us-west-2.amazonaws.com/output/stdout")
    assert b == "my-bucket"
    assert k == "output/stdout"

    # https://bucket.s3.amazonaws.com/key
    b, k = parse_s3_url("https://my-bucket.s3.amazonaws.com/output/stdout")
    assert b == "my-bucket"
    assert k == "output/stdout"

    # Empty / None
    assert parse_s3_url(None) == (None, None)
    assert parse_s3_url("") == (None, None)
    assert parse_s3_url("   ") == (None, None)


# ===========================================================================
# Script Registry Unit Tests (H5 / R16)
# ===========================================================================


def test_script_registry_get_builtin_scripts():
    """Verify predefined builtin scripts are registered with semver, schema, and sha256."""
    script_ids = ["system_discovery", "discover_wordpress", "discover_runtime_model"]
    for sid in script_ids:
        script = get_script(sid)
        assert script.id == sid
        assert script.version == "1.0.0"
        assert isinstance(script.parameter_schema, dict)
        assert len(script.sha256_hash) == 64
        assert script.content != ""


def test_script_registry_unknown_script_raises():
    """Verify get_script raises ScriptNotFoundError for unknown script IDs."""
    with pytest.raises(ScriptNotFoundError) as exc_info:
        get_script("non_existent_exploit_script")
    assert "non_existent_exploit_script" in str(exc_info.value)
    assert isinstance(exc_info.value, KeyError)


def test_script_registry_parameter_validation_success():
    """Verify valid parameters populate defaults and pass schema validation."""
    script = get_script("system_discovery")
    # With defaults
    validated = script.validate_parameters({})
    assert validated["target_dir"] == "/var/www"
    assert validated["scan_depth"] == 2

    # With overrides
    validated_custom = script.validate_parameters(
        {"target_dir": "/var/www/site1", "scan_depth": 4}
    )
    assert validated_custom["target_dir"] == "/var/www/site1"
    assert validated_custom["scan_depth"] == 4


def test_script_registry_rejects_unknown_parameter_keys():
    """Verify parameter validation rejects unknown keys not defined in parameter_schema."""
    script = get_script("system_discovery")
    with pytest.raises(ScriptValidationError) as exc_info:
        script.validate_parameters({"target_dir": "/var/www", "evil_key": "bad_value"})
    assert "evil_key" in str(exc_info.value)
    assert "Unknown parameter key" in str(exc_info.value)


def test_script_registry_rejects_missing_required_parameters():
    """Verify parameter validation rejects missing required parameters without defaults."""
    custom_script = Script(
        id="test_required",
        filename="test.sh",
        version="1.0.0",
        content="echo $REQUIRED_VAR",
        parameter_schema={
            "required_var": {"type": "str", "required": True},
        },
    )
    with pytest.raises(ScriptValidationError) as exc_info:
        custom_script.validate_parameters({})
    assert "Missing required parameter 'required_var'" in str(exc_info.value)


def test_script_registry_rejects_invalid_types():
    """Verify parameter validation enforces schema types (str, int, bool, float)."""
    script = get_script("system_discovery")
    # scan_depth expects int
    with pytest.raises(ScriptValidationError) as exc_info:
        script.validate_parameters({"scan_depth": "two"})
    assert "must be an integer" in str(exc_info.value)

    # Boolean schema
    bool_script = get_script("discover_runtime_model")
    with pytest.raises(ScriptValidationError) as exc_info:
        bool_script.validate_parameters({"check_fpm": "true_str"})
    assert "must be a boolean" in str(exc_info.value)


def test_script_registry_rejects_nul_bytes_and_newlines():
    """Verify parameter validation rejects injection payloads containing NUL bytes or unescaped newlines."""
    script = get_script("system_discovery")

    # NUL byte
    with pytest.raises(ScriptValidationError) as exc_info:
        script.validate_parameters({"target_dir": "/var/www\x00/injected"})
    assert "forbidden NUL byte" in str(exc_info.value)

    # Newline
    with pytest.raises(ScriptValidationError) as exc_info:
        script.validate_parameters({"target_dir": "/var/www\nrm -rf /"})
    assert "forbidden newline character" in str(exc_info.value)


def test_script_render_quotes_malicious_parameters():
    """Verify shell-quoting with shlex.quote prevents shell injection breakouts."""
    import shlex

    script = get_script("system_discovery")

    malicious_inputs = [
        "; rm -rf /",
        "$(whoami)",
        "`cat /etc/passwd`",
        "& echo injected &",
        "| rm -rf /",
        "'; shutdown -h now; '",
    ]

    for evil_input in malicious_inputs:
        rendered = script.render({"target_dir": evil_input})
        quoted = shlex.quote(evil_input)
        assert quoted in rendered, (
            f"Expected quoted parameter {quoted!r} in rendered script:\n{rendered}"
        )
        assert f"target_dir={quoted}" in rendered


def test_script_registry_custom_registration():
    """Verify custom script registration, listing, and global reset."""
    custom = Script(
        id="custom_backup_verify",
        filename="verify.sh",
        version="2.1.0",
        content="#!/bin/bash\necho verify",
        parameter_schema={"verify_depth": {"type": "int", "default": 1}},
    )
    register_script(custom)
    retrieved = get_script("custom_backup_verify")
    assert retrieved.id == "custom_backup_verify"
    assert retrieved.version == "2.1.0"
    assert len(retrieved.sha256_hash) == 64

    all_scripts = list_scripts()
    assert any(s.id == "custom_backup_verify" for s in all_scripts)

    # Reset registry to clean state
    reset_registry()
    with pytest.raises(ScriptNotFoundError):
        get_script("custom_backup_verify")


# ===========================================================================
# SSM Executor — send_command Tests (H5 / R16)
# ===========================================================================


async def test_send_command_success():
    """Verify send_command renders script template, calls boto3 send_command, and returns command_id."""
    import shlex

    mock_ssm = MagicMock()
    mock_ssm.send_command.return_value = {
        "Command": {
            "CommandId": "cmd-12345-abcde",
            "DocumentName": "AWS-RunShellScript",
            "InstanceIds": ["i-0123456789abcdef0"],
            "Status": "Pending",
        }
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    cmd_id = await executor.send_command(
        instance_id="i-0123456789abcdef0",
        script_id="system_discovery",
        parameters={"target_dir": "/var/www", "scan_depth": 3},
        timeout_seconds=120,
    )

    assert cmd_id == "cmd-12345-abcde"
    mock_ssm.send_command.assert_called_once()
    call_kwargs = mock_ssm.send_command.call_args.kwargs

    assert call_kwargs["InstanceIds"] == ["i-0123456789abcdef0"]
    assert call_kwargs["DocumentName"] == "AWS-RunShellScript"
    assert call_kwargs["TimeoutSeconds"] == 120
    commands = call_kwargs["Parameters"]["commands"]
    assert len(commands) == 1
    assert f"target_dir={shlex.quote('/var/www')}" in commands[0]
    assert "scan_depth=3" in commands[0]



async def test_send_command_with_s3_destination():
    """Verify send_command passes S3 bucket and prefix when configured."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.return_value = {
        "Command": {
            "CommandId": "cmd-s3-99999",
            "DocumentName": "AWS-RunShellScript",
        }
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    cmd_id = await executor.send_command(
        instance_id="i-0123456789abcdef0",
        script_id="discover_wordpress",
        parameters={"search_path": "/var/www/html"},
        timeout_seconds=300,
        s3_bucket="wpfleet-discovery-logs",
        s3_key_prefix="ssm-runs/run-1",
    )

    assert cmd_id == "cmd-s3-99999"
    mock_ssm.send_command.assert_called_once()
    call_kwargs = mock_ssm.send_command.call_args.kwargs
    assert call_kwargs["OutputS3BucketName"] == "wpfleet-discovery-logs"
    assert call_kwargs["OutputS3KeyPrefix"] == "ssm-runs/run-1"


async def test_send_command_unknown_script_raises():
    """Verify send_command raises ScriptNotFoundError when script_id is not in registry."""
    mock_ssm = MagicMock()
    executor = SSMExecutor(ssm_client=mock_ssm)

    with pytest.raises(ScriptNotFoundError):
        await executor.send_command(
            instance_id="i-123",
            script_id="unknown_exploit",
        )
    mock_ssm.send_command.assert_not_called()


async def test_send_command_rejects_unknown_parameter_keys():
    """Verify send_command rejects unknown parameter keys before contacting AWS."""
    mock_ssm = MagicMock()
    executor = SSMExecutor(ssm_client=mock_ssm)

    with pytest.raises(ScriptValidationError) as exc_info:
        await executor.send_command(
            instance_id="i-123",
            script_id="system_discovery",
            parameters={"non_existent_key": "value"},
        )
    assert "non_existent_key" in str(exc_info.value)
    mock_ssm.send_command.assert_not_called()


async def test_send_command_shell_quotes_malicious_breakout():
    """Verify send_command quotes malicious parameters containing '; rm -rf /' so it cannot break out."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.return_value = {
        "Command": {"CommandId": "cmd-safe-quoted"}
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    await executor.send_command(
        instance_id="i-123",
        script_id="system_discovery",
        parameters={"target_dir": "; rm -rf /"},
    )

    call_kwargs = mock_ssm.send_command.call_args.kwargs
    commands = call_kwargs["Parameters"]["commands"]
    assert "target_dir='; rm -rf /'" in commands[0]


async def test_send_command_records_audit_log():
    """Verify send_command writes audit entry with script_id, version, and content hash."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.return_value = {
        "Command": {"CommandId": "cmd-audit-123"}
    }

    mock_db = MagicMock(spec=AsyncSession)
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    script = get_script("system_discovery")
    executor = SSMExecutor(ssm_client=mock_ssm)

    await executor.send_command(
        instance_id="i-0123456789abcdef0",
        script_id="system_discovery",
        parameters={"target_dir": "/var/www"},
        db=mock_db,
    )

    assert mock_db.add.called
    added_entry = mock_db.add.call_args[0][0]
    assert added_entry.actor == "ssm-executor"
    assert added_entry.action == "ssm.run_script"
    assert added_entry.resource_type == "ec2_instance"
    assert added_entry.resource_id == "i-0123456789abcdef0"
    assert script.id in added_entry.details_json
    assert script.version in added_entry.details_json
    assert script.sha256_hash in added_entry.details_json
    assert "cmd-audit-123" in added_entry.details_json


async def test_send_command_permission_error():
    """Verify send_command raises AWSPermissionError on IAM access denied."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.side_effect = _make_client_error(
        "AccessDeniedException", "User cannot ssm:SendCommand"
    )

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(AWSPermissionError) as exc_info:
        await executor.send_command(
            instance_id="i-123",
            script_id="system_discovery",
        )

    assert "AccessDeniedException" in str(exc_info.value)
    assert exc_info.value.error_code == "AccessDeniedException"


async def test_send_command_client_error():
    """Verify send_command raises AWSClientError on generic AWS failures."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.side_effect = _make_client_error(
        "InvalidInstanceId", "Instance not found"
    )

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(AWSClientError) as exc_info:
        await executor.send_command(
            instance_id="i-invalid",
            script_id="system_discovery",
        )

    assert "InvalidInstanceId" in str(exc_info.value)


# ===========================================================================
# SSM Executor — poll_command Tests (H5 / R16)
# ===========================================================================


async def test_poll_command_terminates_on_success():
    """Verify async poll_command returns successfully on terminal 'Success' status with secret redaction."""
    mock_ssm = MagicMock()
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-success-1",
        "InstanceId": "i-0123456789abcdef0",
        "Status": "Success",
        "StatusDetails": "Success",
        "ResponseCode": 0,
        "StandardOutputContent": "WordPress 6.4.2\ndefine('DB_PASSWORD', 'secret123');\nAll OK",
        "StandardErrorContent": "",
        "ExecutionStartDateTime": "2026-08-14T10:00:00Z",
        "ExecutionEndDateTime": "2026-08-14T10:00:02Z",
        "ExecutionElapsedTime": "PT2S",
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    result = await executor.poll_command(
        command_id="cmd-success-1",
        instance_id="i-0123456789abcdef0",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["command_id"] == "cmd-success-1"
    assert result["instance_id"] == "i-0123456789abcdef0"
    assert result["status"] == "Success"
    assert result["status_details"] == "Success"
    assert result["exit_code"] == 0
    assert "secret123" not in result["stdout"]
    assert REDACTED_SECRET in result["stdout"]
    assert "WordPress 6.4.2" in result["stdout"]
    assert result["stderr"] == ""


async def test_poll_command_terminates_on_failed():
    """Verify async poll_command terminates on 'Failed' status, capturing exit code and stderr."""
    mock_ssm = MagicMock()
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-failed-1",
        "InstanceId": "i-0123456789abcdef0",
        "Status": "Failed",
        "StatusDetails": "Failed",
        "ResponseCode": 1,
        "StandardOutputContent": "Starting script execution...",
        "StandardErrorContent": "Error: could not connect with DB_PASSWORD=my_secret_db_pass",
        "ExecutionStartDateTime": "2026-08-14T10:00:00Z",
        "ExecutionEndDateTime": "2026-08-14T10:00:01Z",
        "ExecutionElapsedTime": "PT1S",
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    result = await executor.poll_command(
        command_id="cmd-failed-1",
        instance_id="i-0123456789abcdef0",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["status"] == "Failed"
    assert result["exit_code"] == 1
    assert "my_secret_db_pass" not in result["stderr"]
    assert REDACTED_SECRET in result["stderr"]
    assert "Starting script execution..." in result["stdout"]


async def test_poll_command_terminates_on_cancelled_and_timed_out():
    """Verify async poll_command terminates on Cancelled and TimedOut SSM terminal states."""
    mock_ssm = MagicMock()

    # Cancelled
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-cancel-1",
        "InstanceId": "i-123",
        "Status": "Cancelled",
        "StatusDetails": "Command was cancelled by user",
        "ResponseCode": -1,
        "StandardOutputContent": "",
        "StandardErrorContent": "Execution cancelled",
    }
    executor = SSMExecutor(ssm_client=mock_ssm)
    res_cancel = await executor.poll_command(
        "cmd-cancel-1", "i-123", timeout_seconds=5, poll_interval=0.01
    )
    assert res_cancel["status"] == "Cancelled"

    # TimedOut reported by SSM agent
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-timeout-ssm",
        "InstanceId": "i-123",
        "Status": "TimedOut",
        "StatusDetails": "Execution Timed Out",
        "ResponseCode": -1,
        "StandardOutputContent": "Partial output before timeout",
        "StandardErrorContent": "",
    }
    res_timeout = await executor.poll_command(
        "cmd-timeout-ssm", "i-123", timeout_seconds=5, poll_interval=0.01
    )
    assert res_timeout["status"] == "TimedOut"
    assert res_timeout["status_details"] == "Execution Timed Out"


async def test_poll_command_iterates_until_terminal():
    """Verify async poll_command loops while status is InProgress/Pending and completes on terminal state."""
    mock_ssm = MagicMock()
    mock_ssm.get_command_invocation.side_effect = [
        {"Status": "Pending"},
        {"Status": "InProgress"},
        {"Status": "InProgress"},
        {
            "Status": "Success",
            "ResponseCode": 0,
            "StandardOutputContent": "Finished successfully",
            "StandardErrorContent": "",
        },
    ]

    executor = SSMExecutor(ssm_client=mock_ssm)
    result = await executor.poll_command(
        command_id="cmd-loop-1",
        instance_id="i-123",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    assert result["stdout"] == "Finished successfully"
    assert mock_ssm.get_command_invocation.call_count == 4


async def test_poll_command_handles_invocation_does_not_exist_retry():
    """Verify async poll_command retries on initial InvocationDoesNotExist ClientError until invocation registers."""
    mock_ssm = MagicMock()
    inv_err = _make_client_error(
        "InvocationDoesNotExist", "Invocation does not exist yet"
    )
    mock_ssm.get_command_invocation.side_effect = [
        inv_err,
        inv_err,
        {
            "Status": "Success",
            "ResponseCode": 0,
            "StandardOutputContent": "Command output",
            "StandardErrorContent": "",
        },
    ]

    executor = SSMExecutor(ssm_client=mock_ssm)
    result = await executor.poll_command(
        command_id="cmd-delayed-1",
        instance_id="i-123",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    assert result["stdout"] == "Command output"
    assert mock_ssm.get_command_invocation.call_count == 3


async def test_poll_command_enforces_timeout():
    """Verify async poll_command raises SSMTimeoutError when execution exceeds timeout limit."""
    mock_ssm = MagicMock()
    # Always return InProgress
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-stuck-1",
        "InstanceId": "i-123",
        "Status": "InProgress",
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(SSMTimeoutError) as exc_info:
        await executor.poll_command(
            command_id="cmd-stuck-1",
            instance_id="i-123",
            timeout_seconds=0.05,
            poll_interval=0.01,
        )

    assert "timed out" in str(exc_info.value).lower()
    assert "cmd-stuck-1" in str(exc_info.value)
    assert isinstance(exc_info.value, TimeoutError)
    assert isinstance(exc_info.value, SSMError)


async def test_poll_command_yields_control_to_event_loop():
    """Verify async poll_command yields control to event loop so concurrent tasks make progress."""
    mock_ssm = MagicMock()
    # Simulate a 3-step poll
    mock_ssm.get_command_invocation.side_effect = [
        {"Status": "InProgress"},
        {"Status": "InProgress"},
        {"Status": "Success", "ResponseCode": 0, "StandardOutputContent": "Done"},
    ]

    executor = SSMExecutor(ssm_client=mock_ssm)
    concurrent_ticks = 0

    async def concurrent_task():
        nonlocal concurrent_ticks
        for _ in range(5):
            await asyncio.sleep(0.01)
            concurrent_ticks += 1

    # Run poll_command and concurrent_task simultaneously
    task = asyncio.create_task(concurrent_task())
    result = await executor.poll_command(
        command_id="cmd-async-test",
        instance_id="i-123",
        timeout_seconds=5,
        poll_interval=0.02,
    )
    await task

    assert result["status"] == "Success"
    assert (
        concurrent_ticks > 0
    ), "Concurrent task did not advance; poll_command blocked event loop!"


# ===========================================================================
# Large Output (>24KB) Retrieval via S3 Tests
# ===========================================================================


async def test_poll_command_downloads_large_output_from_s3():
    """Verify large stdout (>24KB) is retrieved from S3 when StandardOutputUrl is present."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    # Generate a large payload (> 32KB) containing secrets that must also be redacted
    large_stdout = (
        "DISCOVERY_START\n"
        + ("line of data...\n" * 2500)
        + "define('DB_PASSWORD', 'secret_large_pass');\nDISCOVERY_END"
    )
    assert len(large_stdout) > 24 * 1024

    # Setup mocked S3 response
    stream = io.BytesIO(large_stdout.encode("utf-8"))
    mock_s3.get_object.return_value = {
        "Body": StreamingBody(stream, len(large_stdout)),
    }

    # SSM returns truncated inline output with S3 URL
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-large-1",
        "InstanceId": "i-0123456789abcdef0",
        "Status": "Success",
        "ResponseCode": 0,
        "StandardOutputContent": "Truncated content...\n--output truncated--",
        "StandardOutputUrl": "https://s3.us-west-2.amazonaws.com/wpfleet-backups/ssm-output/cmd-large-1/stdout",
        "StandardErrorContent": "",
        "StandardErrorUrl": None,
    }

    executor = SSMExecutor(ssm_client=mock_ssm, s3_client=mock_s3)
    result = await executor.poll_command(
        command_id="cmd-large-1",
        instance_id="i-0123456789abcdef0",
        timeout_seconds=5,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    # Ensure S3 was accessed with right bucket and key
    mock_s3.get_object.assert_called_once_with(
        Bucket="wpfleet-backups",
        Key="ssm-output/cmd-large-1/stdout",
    )
    # Ensure full output was retrieved
    assert "DISCOVERY_START" in result["stdout"]
    assert "DISCOVERY_END" in result["stdout"]
    assert "secret_large_pass" not in result["stdout"]
    assert REDACTED_SECRET in result["stdout"]


async def test_poll_command_downloads_large_stderr_from_s3():
    """Verify large stderr is retrieved from S3 when StandardErrorUrl is present."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    large_stderr = (
        "STDERR_START\n"
        + ("error trace...\n" * 800)
        + "Authorization: Bearer token_secret_123\nSTDERR_END"
    )
    stream = io.BytesIO(large_stderr.encode("utf-8"))
    mock_s3.get_object.return_value = {
        "Body": StreamingBody(stream, len(large_stderr)),
    }

    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-large-err",
        "InstanceId": "i-123",
        "Status": "Failed",
        "ResponseCode": 2,
        "StandardOutputContent": "",
        "StandardOutputUrl": None,
        "StandardErrorContent": "Truncated error...",
        "StandardErrorUrl": "s3://wpfleet-backups/errors/cmd-large-err/stderr",
    }

    executor = SSMExecutor(ssm_client=mock_ssm, s3_client=mock_s3)
    result = await executor.poll_command(
        command_id="cmd-large-err",
        instance_id="i-123",
        timeout_seconds=5,
        poll_interval=0.01,
    )

    assert result["status"] == "Failed"
    mock_s3.get_object.assert_called_once_with(
        Bucket="wpfleet-backups",
        Key="errors/cmd-large-err/stderr",
    )
    assert "STDERR_START" in result["stderr"]
    assert "STDERR_END" in result["stderr"]
    assert "token_secret_123" not in result["stderr"]
    assert REDACTED_SECRET in result["stderr"]


async def test_poll_command_s3_fallback_on_download_error():
    """Verify poll_command falls back to inline content if S3 object retrieval fails."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    mock_s3.get_object.side_effect = _make_client_error(
        "NoSuchKey", "The specified key does not exist"
    )

    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-fallback-1",
        "InstanceId": "i-123",
        "Status": "Success",
        "ResponseCode": 0,
        "StandardOutputContent": "Inline stdout content",
        "StandardOutputUrl": "s3://wpfleet-backups/nonexistent/stdout",
        "StandardErrorContent": "",
    }

    executor = SSMExecutor(ssm_client=mock_ssm, s3_client=mock_s3)
    result = await executor.poll_command(
        command_id="cmd-fallback-1",
        instance_id="i-123",
        timeout_seconds=5,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    assert result["stdout"] == "Inline stdout content"


# ===========================================================================
# SSM Executor — cancel_command Tests
# ===========================================================================


async def test_cancel_command_success_with_instance():
    """Verify async cancel_command passes CommandId and InstanceIds and returns True."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.return_value = {}

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = await executor.cancel_command(
        "cmd-cancel-100", instance_id="i-0123456789abcdef0"
    )

    assert success is True
    mock_ssm.cancel_command.assert_called_once_with(
        CommandId="cmd-cancel-100",
        InstanceIds=["i-0123456789abcdef0"],
    )


async def test_cancel_command_success_without_instance():
    """Verify async cancel_command works when instance_id is omitted."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.return_value = {}

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = await executor.cancel_command("cmd-cancel-200")

    assert success is True
    mock_ssm.cancel_command.assert_called_once_with(
        CommandId="cmd-cancel-200",
    )


async def test_cancel_command_returns_false_on_client_error():
    """Verify async cancel_command returns False when SSM raises ClientError (e.g. already complete)."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.side_effect = _make_client_error(
        "InvalidCommandId", "Command already finished"
    )

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = await executor.cancel_command("cmd-finished-300")

    assert success is False
