import asyncio
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

from botocore.exceptions import ClientError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit
from app.core.exceptions import (
    AWSClientError,
    AWSPermissionError,
    SSMError,
    SSMTimeoutError,
    ScriptNotFoundError,
    ScriptValidationError,
)
from app.services.aws_client import get_client, is_permission_error_code
from app.services.script_registry import get_script

logger = logging.getLogger(__name__)

REDACTED_SECRET = "[REDACTED_SECRET]"

# Regex patterns and replacement rules for sensitive credentials, salts, private keys, cookies, and URIs.
# Ordered from specific patterns to generic ones to prevent partial matching.
SECRET_PATTERNS: List[Union[Tuple[re.Pattern, str], re.Pattern]] = [
    # 1. Multi-line Private keys (RSA, OPENSSH, EC, generic, encrypted)
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    ),
    # 2. Cookies: Set-Cookie: and Cookie: header lines — redact value, keep header name
    (
        re.compile(r"(?i)\b(Set-Cookie|Cookie):\s*[^\r\n]+"),
        r"\1: " + REDACTED_SECRET,
    ),
    # 3. Authorization headers (Bearer, Basic, generic header values)
    (
        re.compile(r"(?i)\b(Authorization:\s*Bearer\s+)[A-Za-z0-9\-_.=]+"),
        r"\1" + REDACTED_SECRET,
    ),
    (
        re.compile(r"(?i)\b(Authorization:\s*Basic\s+)[A-Za-z0-9+/=]+"),
        r"\1" + REDACTED_SECRET,
    ),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-_.=]+"),
    re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/=]+"),
    # 4. URI-embedded credentials: scheme://user:pass@host
    # schemes: mysql, mysqli, postgres, postgresql, redis, rediss, amqp, amqps, http, https, ftp, ftps, mongodb, ssh
    (
        re.compile(
            r"(?i)\b((?:mysql|mysqli|postgres|postgresql|redis|rediss|amqp|amqps|http|https|ftp|ftps|mongodb|ssh)://[^:\s/@]*:)(?:[^@\s/]+)(@[^\s/]+)"
        ),
        r"\g<1>" + REDACTED_SECRET + r"\g<2>",
    ),
    # 5. WordPress wp-config.php defines
    re.compile(
        r"define\(\s*['\"]DB_PASSWORD['\"]\s*,\s*['\"][^'\"]*['\"]\s*\)",
        re.IGNORECASE,
    ),
    re.compile(
        r"define\(\s*['\"](AUTH_KEY|SECURE_AUTH_KEY|LOGGED_IN_KEY|NONCE_KEY|AUTH_SALT|SECURE_AUTH_SALT|LOGGED_IN_SALT|NONCE_SALT)['\"]\s*,\s*['\"][^'\"]*['\"]\s*\)",
        re.IGNORECASE,
    ),
    # 6. MySQL CLI forms (-p<value> with no space or '=', MYSQL_PWD=<value>, --password=)
    (
        re.compile(r"(^|\s)-p(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"),
        r"\g<1>-p" + REDACTED_SECRET,
    ),
    re.compile(
        r"--password\s*=\s*(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)",
        re.IGNORECASE,
    ),
    (
        re.compile(r"(?i)\b(MYSQL_PWD\s*=\s*)(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"),
        r"\g<1>" + REDACTED_SECRET,
    ),
    # 7. AWS Key Material (AKIA..., ASIA..., aws_secret_access_key, 40-char base64 shape)
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    (
        re.compile(
            r"(?i)\b((?:aws_)?access_key_id\s*=\s*)(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"
        ),
        r"\g<1>" + REDACTED_SECRET,
    ),
    (
        re.compile(
            r"(?i)\b(aws_secret_access_key\s*=\s*)(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"
        ),
        r"\g<1>" + REDACTED_SECRET,
    ),
    (
        re.compile(
            r"(?i)\b((?:aws_)?(?:session_token|security_token)\s*=\s*)(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"
        ),
        r"\g<1>" + REDACTED_SECRET,
    ),
    (
        re.compile(
            r"(?i)(['\"]?(?:aws_)?(?:secret_access_key|secret_key|secretkey|api_key|apikey)['\"]?\s*[:=]\s*['\"]?)[A-Za-z0-9/+=]{40}(['\"]?)"
        ),
        r"\g<1>" + REDACTED_SECRET + r"\g<2>",
    ),
    # 8. Generic connection strings / passwords (keep DB_HOST, DB_USER intact)
    (
        re.compile(
            r"(?i)\b((?:DB_|DATABASE_|MYSQL_|POSTGRES_|REDIS_|PG)?(?:PASSWORD|PASSWD|PASS|SECRET|TOKEN|CLIENT_SECRET|API_SECRET)\s*[:=]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)"
        ),
        r"\g<1>" + REDACTED_SECRET,
    ),
    re.compile(
        r"DB_PASSWORD\s*=\s*(?:'[^']*'|\"[^\"]*\"|[^\s;&|\r\n]+)",
        re.IGNORECASE,
    ),
]

# Terminal SSM invocation statuses
TERMINAL_STATUSES: set[str] = {
    "Success",
    "Failed",
    "TimedOut",
    "Cancelled",
    "Undeliverable",
    "Terminated",
}


def redact_secrets(text: Optional[str]) -> str:
    """Redact sensitive values such as DB passwords, WP salts, private keys, cookies, URI credentials, and auth headers.

    Replaces matched secret substrings with '[REDACTED_SECRET]'. Preserves normal log output.
    """
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return text

    redacted = text
    for item in SECRET_PATTERNS:
        if isinstance(item, tuple):
            pattern, replacement = item
            redacted = pattern.sub(replacement, redacted)
        else:
            redacted = item.sub(REDACTED_SECRET, redacted)
    return redacted


def parse_s3_url(url: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parse S3 bucket name and object key from an S3 URI or HTTPS S3 URL.

    Supports:
    - s3://bucket-name/key/path
    - https://s3.amazonaws.com/bucket-name/key/path
    - https://s3.region.amazonaws.com/bucket-name/key/path
    - https://s3-region.amazonaws.com/bucket-name/key/path
    - https://bucket-name.s3.amazonaws.com/key/path
    - https://bucket-name.s3.region.amazonaws.com/key/path
    - https://bucket-name.s3-region.amazonaws.com/key/path
    """
    if not url or not isinstance(url, str):
        return None, None

    url = url.strip()
    if not url:
        return None, None

    if url.startswith("s3://"):
        without_scheme = url[5:]
        if "/" in without_scheme:
            bucket, key = without_scheme.split("/", 1)
            return bucket, key
        return without_scheme, ""

    parsed = urlparse(url)
    if not parsed.netloc:
        return None, None

    netloc = parsed.netloc.lower()
    path = parsed.path.lstrip("/")

    # Format: s3.region.amazonaws.com/bucket/key or s3.amazonaws.com/bucket/key
    if netloc.startswith("s3.") or netloc.startswith("s3-") or netloc == "s3.amazonaws.com":
        if "/" in path:
            bucket, key = path.split("/", 1)
            return bucket, key
        return path, ""

    # Format: bucket.s3.amazonaws.com/key or bucket.s3.region.amazonaws.com/key
    if ".s3." in netloc or ".s3-" in netloc or netloc.endswith(".s3.amazonaws.com"):
        parts = netloc.split(".s3", 1)
        bucket = parts[0]
        return bucket, path

    # Generic path fallback: first segment of path is bucket
    if "/" in path:
        bucket, key = path.split("/", 1)
        return bucket, key
    return path, ""


def download_s3_text(s3_client: Any, bucket: str, key: str) -> Optional[str]:
    """Download and decode text content from an S3 object."""
    try:
        response = s3_client.get_object(Bucket=bucket, Key=key)
        body = response.get("Body")
        if body is None:
            return None
        if hasattr(body, "read"):
            data = body.read()
        else:
            data = body
        if isinstance(data, bytes):
            return data.decode("utf-8", errors="replace")
        return str(data)
    except Exception as e:
        logger.warning("Failed to download S3 object s3://%s/%s: %s", bucket, key, e)
        return None


class SSMExecutor:
    """SSM RunShellScript command executor with output polling, secret redaction, and S3 output retrieval."""

    def __init__(
        self,
        ssm_client: Optional[Any] = None,
        s3_client: Optional[Any] = None,
        region_name: Optional[str] = None,
    ) -> None:
        """Initialize the SSMExecutor.

        Args:
            ssm_client: Optional pre-configured boto3 SSM client.
            s3_client: Optional pre-configured boto3 S3 client.
            region_name: Optional AWS region override.
        """
        self.region_name = region_name
        self._ssm_client = ssm_client
        self._s3_client = s3_client

    @property
    def ssm(self) -> Any:
        """Get or lazily initialize the boto3 SSM client."""
        if self._ssm_client is None:
            self._ssm_client = get_client("ssm", region_name=self.region_name)
        return self._ssm_client

    @property
    def s3(self) -> Any:
        """Get or lazily initialize the boto3 S3 client."""
        if self._s3_client is None:
            self._s3_client = get_client("s3", region_name=self.region_name)
        return self._s3_client

    async def send_command(
        self,
        instance_id: str,
        script_id: str,
        parameters: Optional[Dict[str, Any]] = None,
        timeout_seconds: int = 300,
        s3_bucket: Optional[str] = None,
        s3_key_prefix: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> str:
        """Send a versioned allow-listed script command via SSM client.

        Looks up the script in the script registry, validates parameters against schema,
        shell-quotes all parameter values, interpolates into script template, and sends
        via AWS-RunShellScript document.

        Records invocation in audit log (actor='ssm-executor', action='ssm.run_script')
        when a database session is provided.

        Args:
            instance_id: Target EC2 instance ID (e.g. 'i-0123456789abcdef0').
            script_id: Allow-listed script identifier registered in the script registry.
            parameters: Optional dictionary of parameter values matching script schema.
            timeout_seconds: Timeout in seconds for script execution on target.
            s3_bucket: Optional S3 bucket name for command output.
            s3_key_prefix: Optional S3 key prefix for command output.
            db: Optional active AsyncSession to write audit log entry.

        Returns:
            SSM command_id string.

        Raises:
            ScriptNotFoundError: If script_id is not registered.
            ScriptValidationError: If parameter validation or quoting fails.
            AWSPermissionError: If IAM permissions are missing.
            AWSClientError: If SSM client call fails.
        """
        script = get_script(script_id)
        rendered_script = script.render(parameters)

        params: Dict[str, Any] = {
            "InstanceIds": [instance_id],
            "DocumentName": "AWS-RunShellScript",
            "Parameters": {"commands": [rendered_script]},
            "TimeoutSeconds": timeout_seconds,
        }

        if s3_bucket:
            params["OutputS3BucketName"] = s3_bucket
        if s3_key_prefix:
            params["OutputS3KeyPrefix"] = s3_key_prefix

        try:
            loop = asyncio.get_running_loop()
            response = await loop.run_in_executor(
                None, lambda: self.ssm.send_command(**params)
            )
            command_obj = response.get("Command", {})
            command_id = command_obj.get("CommandId", "")
            if not command_id:
                raise SSMError(
                    "SSM send_command did not return a valid CommandId",
                    response=response,
                )
            logger.info(
                "Sent SSM script '%s' (v%s, hash=%s) as command %s to instance %s",
                script.id,
                script.version,
                script.sha256_hash,
                command_id,
                instance_id,
            )

            # Record in audit log if DB session is provided
            if db is not None:
                await log_audit(
                    db=db,
                    actor="ssm-executor",
                    action="ssm.run_script",
                    resource_type="ec2_instance",
                    resource_id=instance_id,
                    details={
                        "script_id": script.id,
                        "version": script.version,
                        "sha256_hash": script.sha256_hash,
                        "command_id": command_id,
                        "parameters": parameters or {},
                    },
                )

            return command_id
        except ClientError as e:
            error_response = (
                e.response.get("Error", {}) if hasattr(e, "response") else {}
            )
            error_code = error_response.get("Code", "Unknown")
            error_msg = error_response.get("Message", str(e))

            if is_permission_error_code(error_code):
                raise AWSPermissionError(
                    f"SSM send_command permission gap [{error_code}]: {error_msg}",
                    error_code=error_code,
                    response=e.response if hasattr(e, "response") else {},
                ) from e

            raise AWSClientError(
                f"SSM send_command failed [{error_code}]: {error_msg}",
                error_code=error_code,
                response=e.response if hasattr(e, "response") else {},
            ) from e

    async def poll_command(
        self,
        command_id: str,
        instance_id: str,
        timeout_seconds: int = 300,
        poll_interval: float = 1.0,
        s3_bucket: Optional[str] = None,
        s3_key_prefix: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Poll get_command_invocation asynchronously until a terminal state is reached.

        Redacts secrets in stdout and stderr. Handles large output (>24KB) by downloading
        from S3 if configured. Non-blocking with asyncio event loop.

        Args:
            command_id: The SSM Command ID returned by send_command.
            instance_id: The target EC2 instance ID.
            timeout_seconds: Maximum time in seconds to poll before raising SSMTimeoutError.
            poll_interval: Time in seconds between polling attempts.
            s3_bucket: Optional S3 bucket name if output was directed to S3.
            s3_key_prefix: Optional S3 key prefix.

        Returns:
            Dictionary containing:
                - command_id (str)
                - instance_id (str)
                - status (str): Success, Failed, TimedOut, Cancelled, etc.
                - status_details (str)
                - exit_code (int)
                - stdout (str): Redacted standard output
                - stderr (str): Redacted standard error
                - execution_start (Any)
                - execution_end (Any)
                - execution_elapsed_time (Any)
                - standard_output_url (Optional[str])
                - standard_error_url (Optional[str])

        Raises:
            SSMTimeoutError: If execution or polling exceeds timeout_seconds.
            AWSPermissionError: If IAM permissions are missing.
            AWSClientError: If SSM client call fails.
        """
        start_time = time.monotonic()
        loop = asyncio.get_running_loop()

        while True:
            elapsed = time.monotonic() - start_time
            if elapsed >= timeout_seconds:
                raise SSMTimeoutError(
                    f"SSM command {command_id} timed out after {elapsed:.1f}s on instance {instance_id}"
                )

            try:
                response = await loop.run_in_executor(
                    None,
                    lambda: self.ssm.get_command_invocation(
                        CommandId=command_id,
                        InstanceId=instance_id,
                    ),
                )
            except ClientError as e:
                error_response = (
                    e.response.get("Error", {}) if hasattr(e, "response") else {}
                )
                error_code = error_response.get("Code", "Unknown")
                error_msg = error_response.get("Message", str(e))

                # InvocationDoesNotExist may occur briefly right after send_command
                if error_code == "InvocationDoesNotExist":
                    await asyncio.sleep(poll_interval)
                    continue

                if is_permission_error_code(error_code):
                    raise AWSPermissionError(
                        f"SSM get_command_invocation permission gap [{error_code}]: {error_msg}",
                        error_code=error_code,
                        response=e.response if hasattr(e, "response") else {},
                    ) from e

                raise AWSClientError(
                    f"SSM get_command_invocation failed [{error_code}]: {error_msg}",
                    error_code=error_code,
                    response=e.response if hasattr(e, "response") else {},
                ) from e

            status = response.get("Status", "Pending")

            if status in TERMINAL_STATUSES:
                status_details = response.get("StatusDetails", status)
                exit_code = response.get(
                    "ResponseCode", 0 if status == "Success" else -1
                )

                stdout = response.get("StandardOutputContent", "")
                stderr = response.get("StandardErrorContent", "")

                stdout_url = response.get("StandardOutputUrl")
                stderr_url = response.get("StandardErrorUrl")

                # Retrieve large stdout from S3 if URL is present
                if stdout_url:
                    bucket, key = parse_s3_url(stdout_url)
                    if bucket and key:
                        s3_content = await loop.run_in_executor(
                            None, download_s3_text, self.s3, bucket, key
                        )
                        if s3_content is not None:
                            stdout = s3_content
                elif s3_bucket and (
                    len(stdout) >= 24000 or stdout.endswith("--output truncated--")
                ):
                    prefix = f"{s3_key_prefix.rstrip('/')}/" if s3_key_prefix else ""
                    key = f"{prefix}{command_id}/{instance_id}/awsrunShellScript/0.awsrunShellScript/stdout"
                    s3_content = await loop.run_in_executor(
                        None, download_s3_text, self.s3, s3_bucket, key
                    )
                    if s3_content is not None:
                        stdout = s3_content

                # Retrieve large stderr from S3 if URL is present
                if stderr_url:
                    bucket, key = parse_s3_url(stderr_url)
                    if bucket and key:
                        s3_content = await loop.run_in_executor(
                            None, download_s3_text, self.s3, bucket, key
                        )
                        if s3_content is not None:
                            stderr = s3_content
                elif s3_bucket and (
                    len(stderr) >= 8000 or stderr.endswith("--output truncated--")
                ):
                    prefix = f"{s3_key_prefix.rstrip('/')}/" if s3_key_prefix else ""
                    key = f"{prefix}{command_id}/{instance_id}/awsrunShellScript/0.awsrunShellScript/stderr"
                    s3_content = await loop.run_in_executor(
                        None, download_s3_text, self.s3, s3_bucket, key
                    )
                    if s3_content is not None:
                        stderr = s3_content

                # Redact secrets before returning
                stdout_redacted = redact_secrets(stdout)
                stderr_redacted = redact_secrets(stderr)

                return {
                    "command_id": command_id,
                    "instance_id": instance_id,
                    "status": status,
                    "status_details": status_details,
                    "exit_code": exit_code,
                    "stdout": stdout_redacted,
                    "stderr": stderr_redacted,
                    "execution_start": response.get("ExecutionStartDateTime"),
                    "execution_end": response.get("ExecutionEndDateTime"),
                    "execution_elapsed_time": response.get("ExecutionElapsedTime"),
                    "standard_output_url": stdout_url,
                    "standard_error_url": stderr_url,
                }

            await asyncio.sleep(poll_interval)

    async def cancel_command(
        self, command_id: str, instance_id: Optional[str] = None
    ) -> bool:
        """Cancel an in-flight SSM command asynchronously.

        Args:
            command_id: The ID of the SSM command to cancel.
            instance_id: Optional target instance ID.

        Returns:
            True if the cancel request succeeded, False otherwise.
        """
        params: Dict[str, Any] = {"CommandId": command_id}
        if instance_id:
            params["InstanceIds"] = [instance_id]

        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, lambda: self.ssm.cancel_command(**params))
            logger.info(
                "Cancelled SSM command %s (instance=%s)", command_id, instance_id
            )
            return True
        except ClientError as e:
            logger.warning("Failed to cancel SSM command %s: %s", command_id, e)
            return False

