"""Authentication and Authorization API routes for WPFleet.

Implements login, TOTP MFA challenge/verification/setup/enablement,
current user profile retrieval (/me), and password change.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from app.core.audit import client_ip_from_request, log_audit
    from app.core.throttle import (
        LOCKOUT_MINUTES,
        MAX_FAILED_ATTEMPTS,
        apply_ip_backoff,
        clear_ip_failures,
        record_ip_failure,
    )
    from app.core.security import (
        create_access_token,
        decode_token,
        generate_totp_secret,
        get_totp_uri,
        hash_password,
        verify_password,
        verify_totp,
    )
    from app.database import get_db
    from app.models.user import User
except ImportError:
    from backend.app.core.audit import client_ip_from_request, log_audit
    from backend.app.core.throttle import (
        LOCKOUT_MINUTES,
        MAX_FAILED_ATTEMPTS,
        apply_ip_backoff,
        clear_ip_failures,
        record_ip_failure,
    )
    from backend.app.core.security import (
        create_access_token,
        decode_token,
        generate_totp_secret,
        get_totp_uri,
        hash_password,
        verify_password,
        verify_totp,
    )
    from backend.app.database import get_db
    from backend.app.models.user import User


# Audit resource type for all authentication events.
AUTH_RESOURCE_TYPE = "auth"

# Deliberately identical for wrong-password, unknown-user, and locked-account
# responses. Distinguishing them would confirm which usernames exist and when an
# account is locked, which is free reconnaissance for an attacker (finding M10).
GENERIC_AUTH_FAILURE_DETAIL = "Invalid username or password"


def _as_iso(dt: Optional[datetime]) -> Optional[str]:
    """Render a datetime as a UTC ISO-8601 string for audit details."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def is_locked(user: User, now: Optional[datetime] = None) -> bool:
    """Return True if the account is currently within its lockout window."""
    if user is None or user.locked_until is None:
        return False
    now = now or datetime.now(timezone.utc)
    locked_until = user.locked_until
    if locked_until.tzinfo is None:
        # SQLite does not preserve tzinfo; stored values are UTC.
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    return locked_until > now


async def _clear_login_failures(
    db: AsyncSession, user: User, client_ip: Optional[str] = None
) -> None:
    """Reset both throttling layers after a complete, successful authentication."""
    if user.failed_login_attempts or user.locked_until:
        user.failed_login_attempts = 0
        user.locked_until = None
        await db.commit()
    clear_ip_failures(client_ip)


async def _audit_auth_event(
    db: AsyncSession,
    actor: str,
    action: str,
    http_request: Optional[Request] = None,
    resource_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Write an authentication audit entry (PRD §10).

    Never records passwords, TOTP secrets, or issued tokens — only the actor,
    the outcome, and the originating IP.
    """
    await log_audit(
        db=db,
        actor=actor,
        action=action,
        resource_type=AUTH_RESOURCE_TYPE,
        resource_id=resource_id,
        details=details,
        ip_address=client_ip_from_request(http_request),
    )


# ==============================================================================
# Pydantic Schemas
# ==============================================================================

class UserResponse(BaseModel):
    """User profile response model."""

    id: int
    username: str
    role: str
    totp_enabled: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    """Credentials login request payload."""

    username: str
    password: str
    mfa_code: Optional[str] = None


class TokenResponse(BaseModel):
    """Authentication token response payload."""

    access_token: Optional[str] = None
    token_type: Optional[str] = "bearer"
    mfa_required: bool = False
    mfa_token: Optional[str] = None
    user: Optional[UserResponse] = None


class MFALoginRequest(BaseModel):
    """MFA challenge completion request payload."""

    mfa_token: str
    code: str


class MFASetupResponse(BaseModel):
    """TOTP MFA setup response containing secret and QR URI."""

    secret: str
    qr_uri: str


class MFAVerifyRequest(BaseModel):
    """TOTP code verification request payload."""

    code: str
    mfa_token: Optional[str] = None


class ChangePasswordRequest(BaseModel):
    """Password change request payload."""

    current_password: str
    new_password: str


class MessageResponse(BaseModel):
    """Standard message response."""

    status: str = "success"
    message: str
    user: Optional[UserResponse] = None


# ==============================================================================
# Auth Dependencies
# ==============================================================================

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Extract and validate JWT Bearer token and return the active User entity."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    payload = decode_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") == "mfa_challenge":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA challenge token cannot be used for full API authentication",
            headers={"WWW-Authenticate": "Bearer"},
        )

    username: Optional[str] = payload.get("sub")
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload: missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    stmt = select(User).where(User.username == username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user account",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure current user is active."""
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user account",
        )
    return current_user


async def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure current user has administrator role."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    return current_user


# ==============================================================================
# Router
# ==============================================================================

router = APIRouter()


@router.post("/login", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate user with username and password, returning JWT or MFA challenge."""
    client_ip = client_ip_from_request(http_request)

    stmt = select(User).where(User.username == request.username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    # A locked account is rejected before the password is even checked, and with
    # the same message as any other failure — see GENERIC_AUTH_FAILURE_DETAIL.
    if user is not None and is_locked(user):
        await _audit_auth_event(
            db=db,
            actor=user.username,
            action="auth.login_failed",
            http_request=http_request,
            resource_id=str(user.id),
            details={
                "reason": "account_locked",
                "authenticated": False,
                "locked_until": _as_iso(user.locked_until),
            },
        )
        record_ip_failure(client_ip)
        await apply_ip_backoff(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_AUTH_FAILURE_DETAIL,
        )

    if not user or not user.is_active or not verify_password(request.password, user.hashed_password):
        # Audit the failure before raising. Unknown usernames are recorded with the
        # attempted string as actor so brute-force attempts are visible (PRD §10).
        if user is None:
            reason = "unknown_user"
        elif not user.is_active:
            reason = "inactive_user"
        else:
            reason = "bad_password"

        just_locked = False
        if user is not None:
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            user.last_failed_login_at = datetime.now(timezone.utc)
            if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                user.locked_until = datetime.now(timezone.utc) + timedelta(
                    minutes=LOCKOUT_MINUTES
                )
                just_locked = True
            await db.commit()

        await _audit_auth_event(
            db=db,
            actor=request.username,
            action="auth.login_failed",
            http_request=http_request,
            resource_id=str(user.id) if user else None,
            details={
                "reason": reason,
                "authenticated": False,
                "failed_attempts": user.failed_login_attempts if user else None,
            },
        )

        if just_locked:
            await _audit_auth_event(
                db=db,
                actor=user.username,
                action="auth.login_locked",
                http_request=http_request,
                resource_id=str(user.id),
                details={
                    "failed_attempts": user.failed_login_attempts,
                    "locked_until": _as_iso(user.locked_until),
                    "lockout_minutes": LOCKOUT_MINUTES,
                },
            )

        record_ip_failure(client_ip)
        await apply_ip_backoff(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_AUTH_FAILURE_DETAIL,
        )

    # NOTE: throttling counters are cleared only on *complete* authentication —
    # see _clear_login_failures calls below. Resetting here, on a correct password
    # alone, would let an attacker who knows the password retry TOTP codes forever
    # because each attempt would start the counter from zero again.

    if user.totp_enabled:
        if request.mfa_code:
            if not user.totp_secret or not verify_totp(user.totp_secret, request.mfa_code):
                # A wrong second factor is a failed authentication and counts
                # toward lockout, same as a wrong password.
                user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
                user.last_failed_login_at = datetime.now(timezone.utc)
                if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                    user.locked_until = datetime.now(timezone.utc) + timedelta(
                        minutes=LOCKOUT_MINUTES
                    )
                await db.commit()
                await _audit_auth_event(
                    db=db,
                    actor=user.username,
                    action="auth.mfa_verify_failed",
                    http_request=http_request,
                    resource_id=str(user.id),
                    details={
                        "reason": "invalid_totp_code",
                        "stage": "login",
                        "failed_attempts": user.failed_login_attempts,
                    },
                )
                record_ip_failure(client_ip)
                await apply_ip_backoff(client_ip)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid MFA code",
                )
            await _clear_login_failures(db, user, client_ip)
            access_token = create_access_token(
                data={"sub": user.username, "user_id": user.id, "role": user.role}
            )
            await _audit_auth_event(
                db=db,
                actor=user.username,
                action="auth.login",
                http_request=http_request,
                resource_id=str(user.id),
                details={"mfa": True, "stage": "login_with_code"},
            )
            return TokenResponse(
                access_token=access_token,
                token_type="bearer",
                mfa_required=False,
                user=UserResponse.model_validate(user),
            )
        else:
            # Issue temporary MFA challenge token (valid for 5 minutes)
            mfa_token = create_access_token(
                data={"sub": user.username, "user_id": user.id, "type": "mfa_challenge"},
                expires_delta=timedelta(minutes=5),
            )
            await _audit_auth_event(
                db=db,
                actor=user.username,
                action="auth.mfa_challenge_issued",
                http_request=http_request,
                resource_id=str(user.id),
                details={"mfa": True},
            )
            return TokenResponse(
                mfa_required=True,
                mfa_token=mfa_token,
                access_token=None,
                token_type=None,
                user=None,
            )

    await _clear_login_failures(db, user, client_ip)
    access_token = create_access_token(
        data={"sub": user.username, "user_id": user.id, "role": user.role}
    )
    await _audit_auth_event(
        db=db,
        actor=user.username,
        action="auth.login",
        http_request=http_request,
        resource_id=str(user.id),
        details={"mfa": False},
    )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        mfa_required=False,
        user=UserResponse.model_validate(user),
    )


@router.post("/mfa/verify", response_model=TokenResponse)
async def mfa_verify(
    request: MFAVerifyRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> TokenResponse:
    """Verify TOTP code using MFA challenge token or Bearer token and return a full access token."""
    username = None

    if request.mfa_token:
        payload = decode_token(request.mfa_token)
        if not payload or payload.get("type") != "mfa_challenge":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired MFA token",
            )
        username = payload.get("sub")
    elif credentials and credentials.credentials:
        payload = decode_token(credentials.credentials)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authorization token",
            )
        username = payload.get("sub")

    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing MFA challenge token or Bearer authorization",
        )

    stmt = select(User).where(User.username == username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    if not user.totp_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="TOTP MFA is not configured for this user",
        )

    client_ip = client_ip_from_request(http_request)

    if is_locked(user):
        await _audit_auth_event(
            db=db,
            actor=user.username,
            action="auth.mfa_verify_failed",
            http_request=http_request,
            resource_id=str(user.id),
            details={"reason": "account_locked", "locked_until": _as_iso(user.locked_until)},
        )
        record_ip_failure(client_ip)
        await apply_ip_backoff(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_AUTH_FAILURE_DETAIL,
        )

    if not verify_totp(user.totp_secret, request.code):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        user.last_failed_login_at = datetime.now(timezone.utc)
        if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
            user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_MINUTES)
        await db.commit()
        await _audit_auth_event(
            db=db,
            actor=user.username,
            action="auth.mfa_verify_failed",
            http_request=http_request,
            resource_id=str(user.id),
            details={
                "reason": "invalid_totp_code",
                "stage": "mfa_verify",
                "failed_attempts": user.failed_login_attempts,
            },
        )
        record_ip_failure(client_ip)
        await apply_ip_backoff(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA code",
        )

    await _clear_login_failures(db, user, client_ip)
    access_token = create_access_token(
        data={"sub": user.username, "user_id": user.id, "role": user.role}
    )
    await _audit_auth_event(
        db=db,
        actor=user.username,
        action="auth.mfa_verify",
        http_request=http_request,
        resource_id=str(user.id),
    )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        mfa_required=False,
        user=UserResponse.model_validate(user),
    )


@router.post("/mfa/setup", response_model=MFASetupResponse)
async def mfa_setup(
    http_request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MFASetupResponse:
    """Generate a new TOTP secret and provisioning URI for the authenticated user."""
    secret = generate_totp_secret()
    qr_uri = get_totp_uri(secret, current_user.username)

    current_user.totp_secret = secret
    # totp_enabled remains False until /mfa/enable confirms code
    await db.commit()
    await db.refresh(current_user)

    # The secret itself is never audited — only the fact that setup occurred.
    await _audit_auth_event(
        db=db,
        actor=current_user.username,
        action="auth.mfa_setup",
        http_request=http_request,
        resource_id=str(current_user.id),
    )

    return MFASetupResponse(secret=secret, qr_uri=qr_uri)


@router.post("/mfa/enable", response_model=UserResponse)
async def mfa_enable(
    request: MFAVerifyRequest,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Verify code against pending TOTP secret and enable MFA."""
    if not current_user.totp_secret:
        await _audit_auth_event(
            db=db,
            actor=current_user.username,
            action="auth.mfa_enable_failed",
            http_request=http_request,
            resource_id=str(current_user.id),
            details={"reason": "setup_not_initiated"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA setup has not been initiated. Call /mfa/setup first.",
        )

    if not verify_totp(current_user.totp_secret, request.code):
        await _audit_auth_event(
            db=db,
            actor=current_user.username,
            action="auth.mfa_enable_failed",
            http_request=http_request,
            resource_id=str(current_user.id),
            details={"reason": "invalid_totp_code"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid MFA verification code",
        )

    current_user.totp_enabled = True
    await db.commit()
    await db.refresh(current_user)

    await _audit_auth_event(
        db=db,
        actor=current_user.username,
        action="auth.mfa_enable",
        http_request=http_request,
        resource_id=str(current_user.id),
    )

    return UserResponse.model_validate(current_user)


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return currently authenticated user profile."""
    return UserResponse.model_validate(current_user)


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    request: ChangePasswordRequest,
    http_request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Verify current password, update to hashed new password."""
    if not verify_password(request.current_password, current_user.hashed_password):
        await _audit_auth_event(
            db=db,
            actor=current_user.username,
            action="auth.password_change_failed",
            http_request=http_request,
            resource_id=str(current_user.id),
            details={"reason": "incorrect_current_password"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect current password",
        )

    if len(request.new_password) < 8:
        await _audit_auth_event(
            db=db,
            actor=current_user.username,
            action="auth.password_change_failed",
            http_request=http_request,
            resource_id=str(current_user.id),
            details={"reason": "new_password_too_short"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters long",
        )

    current_user.hashed_password = hash_password(request.new_password)
    await db.commit()

    await _audit_auth_event(
        db=db,
        actor=current_user.username,
        action="auth.password_changed",
        http_request=http_request,
        resource_id=str(current_user.id),
    )

    return MessageResponse(
        status="success",
        message="Password updated successfully",
    )
