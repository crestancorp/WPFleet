"""Unit tests for SSM RunShellScript executor, secret redaction, and S3 large output retrieval."""
import io
from unittest.mock import MagicMock, patch
import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from app.core.exceptions import (
    AWSClientError,
    AWSPermissionError,
    SSMError,
    SSMTimeoutError,
)
from app.services.ssm_executor import (
    REDACTED_SECRET,
    SSMExecutor,
    download_s3_text,
    parse_s3_url,
    redact_secrets,
)


def _make_client_error(code: str, message: str = "Test AWS Error", operation_name: str = "TestOp") -> ClientError:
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
# Secret Redaction Tests
# ===========================================================================

def test_redact_db_passwords():
    """Verify secret redaction for database passwords in all formats."""
    # define('DB_PASSWORD', '...') single quotes
    t1 = "define('DB_PASSWORD', 's3cr3t_p@ss!');"
    assert redact_secrets(t1) == REDACTED_SECRET + ";"

    # define("DB_PASSWORD", "...") double quotes and spacing
    t2 = 'define( "DB_PASSWORD" , "another_secret_password" );'
    assert redact_secrets(t2) == REDACTED_SECRET + ";"

    # DB_PASSWORD=env_var
    t3 = "export DB_PASSWORD=super_secret_db_pass\necho 'done'"
    res3 = redact_secrets(t3)
    assert "super_secret_db_pass" not in res3
    assert f"export {REDACTED_SECRET}\necho 'done'" == res3

    # DB_PASSWORD="quoted env"
    t4 = 'DB_PASSWORD="secret with spaces"'
    assert redact_secrets(t4) == REDACTED_SECRET

    # --password=cli_flag
    t5 = "mysql -u wp_user --password=cli_secret_pass -h db.internal"
    res5 = redact_secrets(t5)
    assert "cli_secret_pass" not in res5
    assert f"mysql -u wp_user {REDACTED_SECRET} -h db.internal" == res5

    # --password='quoted'
    t6 = "wp db check --password='complex!password'"
    assert redact_secrets(t6) == f"wp db check {REDACTED_SECRET}"


def test_redact_wp_salts_and_keys():
    """Verify secret redaction for all 8 standard WordPress salts and auth keys."""
    salt_names = [
        "AUTH_KEY",
        "SECURE_AUTH_KEY",
        "LOGGED_IN_KEY",
        "NONCE_KEY",
        "AUTH_SALT",
        "SECURE_AUTH_SALT",
        "LOGGED_IN_SALT",
        "NONCE_SALT",
    ]
    for salt in salt_names:
        text = f"define('{salt}', 'random_unique_salt_string_#12345_{salt}');"
        redacted = redact_secrets(text)
        assert f"random_unique_salt_string_#12345_{salt}" not in redacted
        assert redacted == REDACTED_SECRET + ";"

        # Also double quotes
        text_dq = f'define("{salt}", "dq_salt_val_{salt}");'
        redacted_dq = redact_secrets(text_dq)
        assert f"dq_salt_val_{salt}" not in redacted_dq
        assert redacted_dq == REDACTED_SECRET + ";"


def test_redact_private_keys():
    """Verify secret redaction for various private key formats (RSA, OpenSSH, EC, generic, encrypted)."""
    # RSA private key
    rsa_key = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEA0Y1x...\n"
        "-----END RSA PRIVATE KEY-----"
    )
    assert redact_secrets(rsa_key) == REDACTED_SECRET

    # OpenSSH private key
    openssh_key = (
        "-----BEGIN OPENSSH PRIVATE KEY-----\n"
        "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAA...\n"
        "-----END OPENSSH PRIVATE KEY-----"
    )
    assert redact_secrets(openssh_key) == REDACTED_SECRET

    # EC private key
    ec_key = (
        "-----BEGIN EC PRIVATE KEY-----\n"
        "MHQCAQEEIB...\n"
        "-----END EC PRIVATE KEY-----"
    )
    assert redact_secrets(ec_key) == REDACTED_SECRET

    # Generic private key
    generic_key = (
        "-----BEGIN PRIVATE KEY-----\n"
        "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC6...\n"
        "-----END PRIVATE KEY-----"
    )
    assert redact_secrets(generic_key) == REDACTED_SECRET

    # Encrypted private key
    encrypted_key = (
        "-----BEGIN ENCRYPTED PRIVATE KEY-----\n"
        "MIIFDjBABgkqhkiG9w0BBQ0wMzAbBgkqhkiG9w0BBQwwDgQI...\n"
        "-----END ENCRYPTED PRIVATE KEY-----"
    )
    assert redact_secrets(encrypted_key) == REDACTED_SECRET

    # Public keys must NOT be redacted
    pub_key = (
        "-----BEGIN PUBLIC KEY-----\n"
        "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0Y1x...\n"
        "-----END PUBLIC KEY-----"
    )
    assert redact_secrets(pub_key) == pub_key


def test_redact_authorization_headers():
    """Verify secret redaction for Bearer and Basic authorization headers."""
    # Bearer token (JWT format)
    bearer_jwt = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.do_not_leak"
    res1 = redact_secrets(bearer_jwt)
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in res1
    assert "do_not_leak" not in res1
    assert res1 == f"Authorization: {REDACTED_SECRET}"

    # Bearer token (alphanumeric with dashes and underscores)
    bearer_simple = "curl -H 'Bearer token-abc_123.xyz' https://api.wpfleet.local"
    res2 = redact_secrets(bearer_simple)
    assert "token-abc_123.xyz" not in res2
    assert res2 == f"curl -H '{REDACTED_SECRET}' https://api.wpfleet.local"

    # Basic auth (base64)
    basic_header = "Authorization: Basic YWRtaW46cGFzc3dvcmQxMjM="
    res3 = redact_secrets(basic_header)
    assert "YWRtaW46cGFzc3dvcmQxMjM=" not in res3
    assert res3 == f"Authorization: {REDACTED_SECRET}"


def test_redact_preserves_normal_logs():
    """Verify redaction leaves non-secret log content completely intact."""
    normal_log = (
        "WordPress 6.4.2 discovered at /var/www/html/site1\n"
        "Database host: rds-wp.internal:3306\n"
        "Database name: wp_production\n"
        "Database user: wp_app_user\n"
        "Table prefix: wp_\n"
        "Plugins: woocommerce (8.5.1), contact-form-7 (5.8.7)\n"
        "DocumentRoot: /var/www/html/site1\n"
        "Apache vhost: /etc/apache2/sites-enabled/site1.conf\n"
        "HTTP 200 OK response from health check"
    )
    assert redact_secrets(normal_log) == normal_log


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
# SSM Executor — send_command Tests
# ===========================================================================

def test_send_command_success():
    """Verify send_command constructs correct parameters and returns command_id."""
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
    cmd_id = executor.send_command(
        instance_id="i-0123456789abcdef0",
        command="wp core version",
        timeout_seconds=120,
    )

    assert cmd_id == "cmd-12345-abcde"
    mock_ssm.send_command.assert_called_once_with(
        InstanceIds=["i-0123456789abcdef0"],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": ["wp core version"]},
        TimeoutSeconds=120,
    )


def test_send_command_with_s3_destination():
    """Verify send_command passes S3 bucket and prefix when configured."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.return_value = {
        "Command": {
            "CommandId": "cmd-s3-99999",
            "DocumentName": "AWS-RunShellScript",
        }
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    cmd_id = executor.send_command(
        instance_id="i-0123456789abcdef0",
        command="bash /opt/wpfleet/discover.sh",
        timeout_seconds=300,
        s3_bucket="wpfleet-discovery-logs",
        s3_key_prefix="ssm-runs/run-1",
    )

    assert cmd_id == "cmd-s3-99999"
    mock_ssm.send_command.assert_called_once_with(
        InstanceIds=["i-0123456789abcdef0"],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": ["bash /opt/wpfleet/discover.sh"]},
        TimeoutSeconds=300,
        OutputS3BucketName="wpfleet-discovery-logs",
        OutputS3KeyPrefix="ssm-runs/run-1",
    )


def test_send_command_permission_error():
    """Verify send_command raises AWSPermissionError on IAM access denied."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.side_effect = _make_client_error("AccessDeniedException", "User cannot ssm:SendCommand")

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(AWSPermissionError) as exc_info:
        executor.send_command(instance_id="i-123", command="echo test")

    assert "AccessDeniedException" in str(exc_info.value)
    assert exc_info.value.error_code == "AccessDeniedException"


def test_send_command_client_error():
    """Verify send_command raises AWSClientError on generic AWS failures."""
    mock_ssm = MagicMock()
    mock_ssm.send_command.side_effect = _make_client_error("InvalidInstanceId", "Instance not found")

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(AWSClientError) as exc_info:
        executor.send_command(instance_id="i-invalid", command="echo test")

    assert "InvalidInstanceId" in str(exc_info.value)


# ===========================================================================
# SSM Executor — poll_command Tests
# ===========================================================================

def test_poll_command_terminates_on_success():
    """Verify poll_command returns successfully on terminal 'Success' status."""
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
    result = executor.poll_command(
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


def test_poll_command_terminates_on_failed():
    """Verify poll_command terminates on 'Failed' status, capturing exit code and stderr."""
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
    result = executor.poll_command(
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


def test_poll_command_terminates_on_cancelled_and_timed_out():
    """Verify poll_command terminates on Cancelled and TimedOut SSM terminal states."""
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
    res_cancel = executor.poll_command("cmd-cancel-1", "i-123", timeout_seconds=5, poll_interval=0.01)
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
    res_timeout = executor.poll_command("cmd-timeout-ssm", "i-123", timeout_seconds=5, poll_interval=0.01)
    assert res_timeout["status"] == "TimedOut"
    assert res_timeout["status_details"] == "Execution Timed Out"


def test_poll_command_iterates_until_terminal():
    """Verify poll_command loops while status is InProgress/Pending and completes on terminal state."""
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
    result = executor.poll_command(
        command_id="cmd-loop-1",
        instance_id="i-123",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    assert result["stdout"] == "Finished successfully"
    assert mock_ssm.get_command_invocation.call_count == 4


def test_poll_command_handles_invocation_does_not_exist_retry():
    """Verify poll_command retries on initial InvocationDoesNotExist ClientError until invocation registers."""
    mock_ssm = MagicMock()
    inv_err = _make_client_error("InvocationDoesNotExist", "Invocation does not exist yet")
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
    result = executor.poll_command(
        command_id="cmd-delayed-1",
        instance_id="i-123",
        timeout_seconds=10,
        poll_interval=0.01,
    )

    assert result["status"] == "Success"
    assert result["stdout"] == "Command output"
    assert mock_ssm.get_command_invocation.call_count == 3


def test_poll_command_enforces_timeout():
    """Verify poll_command raises SSMTimeoutError when execution exceeds timeout limit."""
    mock_ssm = MagicMock()
    # Always return InProgress
    mock_ssm.get_command_invocation.return_value = {
        "CommandId": "cmd-stuck-1",
        "InstanceId": "i-123",
        "Status": "InProgress",
    }

    executor = SSMExecutor(ssm_client=mock_ssm)
    with pytest.raises(SSMTimeoutError) as exc_info:
        executor.poll_command(
            command_id="cmd-stuck-1",
            instance_id="i-123",
            timeout_seconds=0.05,
            poll_interval=0.01,
        )

    assert "timed out" in str(exc_info.value).lower()
    assert "cmd-stuck-1" in str(exc_info.value)
    assert isinstance(exc_info.value, TimeoutError)
    assert isinstance(exc_info.value, SSMError)


# ===========================================================================
# Large Output (>24KB) Retrieval via S3 Tests
# ===========================================================================

def test_poll_command_downloads_large_output_from_s3():
    """Verify large stdout (>24KB) is retrieved from S3 when StandardOutputUrl is present."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    # Generate a large payload (> 32KB) containing secrets that must also be redacted
    large_stdout = "DISCOVERY_START\n" + ("line of data...\n" * 2500) + "define('DB_PASSWORD', 'secret_large_pass');\nDISCOVERY_END"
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
    result = executor.poll_command(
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


def test_poll_command_downloads_large_stderr_from_s3():
    """Verify large stderr is retrieved from S3 when StandardErrorUrl is present."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    large_stderr = "STDERR_START\n" + ("error trace...\n" * 800) + "Authorization: Bearer token_secret_123\nSTDERR_END"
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
    result = executor.poll_command(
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


def test_poll_command_s3_fallback_on_download_error():
    """Verify poll_command falls back to inline content if S3 object retrieval fails."""
    mock_ssm = MagicMock()
    mock_s3 = MagicMock()

    mock_s3.get_object.side_effect = _make_client_error("NoSuchKey", "The specified key does not exist")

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
    result = executor.poll_command(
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

def test_cancel_command_success_with_instance():
    """Verify cancel_command passes CommandId and InstanceIds and returns True."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.return_value = {}

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = executor.cancel_command("cmd-cancel-100", instance_id="i-0123456789abcdef0")

    assert success is True
    mock_ssm.cancel_command.assert_called_once_with(
        CommandId="cmd-cancel-100",
        InstanceIds=["i-0123456789abcdef0"],
    )


def test_cancel_command_success_without_instance():
    """Verify cancel_command works when instance_id is omitted."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.return_value = {}

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = executor.cancel_command("cmd-cancel-200")

    assert success is True
    mock_ssm.cancel_command.assert_called_once_with(
        CommandId="cmd-cancel-200",
    )


def test_cancel_command_returns_false_on_client_error():
    """Verify cancel_command returns False when SSM raises ClientError (e.g. already complete)."""
    mock_ssm = MagicMock()
    mock_ssm.cancel_command.side_effect = _make_client_error("InvalidCommandId", "Command already finished")

    executor = SSMExecutor(ssm_client=mock_ssm)
    success = executor.cancel_command("cmd-finished-300")

    assert success is False
