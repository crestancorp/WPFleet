"""Authentication and Authorization API routes for WPFleet.

Implements login, TOTP MFA challenge/verification/setup/enablement,
current user profile retrieval (/me), and password change.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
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
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate user with username and password, returning JWT or MFA challenge."""
    stmt = select(User).where(User.username == request.username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if not user or not user.is_active or not verify_password(request.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    if user.totp_enabled:
        if request.mfa_code:
            if not user.totp_secret or not verify_totp(user.totp_secret, request.mfa_code):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid MFA code",
                )
            access_token = create_access_token(
                data={"sub": user.username, "user_id": user.id, "role": user.role}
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
            return TokenResponse(
                mfa_required=True,
                mfa_token=mfa_token,
                access_token=None,
                token_type=None,
                user=None,
            )

    access_token = create_access_token(
        data={"sub": user.username, "user_id": user.id, "role": user.role}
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

    if not verify_totp(user.totp_secret, request.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA code",
        )

    access_token = create_access_token(
        data={"sub": user.username, "user_id": user.id, "role": user.role}
    )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        mfa_required=False,
        user=UserResponse.model_validate(user),
    )


@router.post("/mfa/setup", response_model=MFASetupResponse)
async def mfa_setup(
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

    return MFASetupResponse(secret=secret, qr_uri=qr_uri)


@router.post("/mfa/enable", response_model=UserResponse)
async def mfa_enable(
    request: MFAVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Verify code against pending TOTP secret and enable MFA."""
    if not current_user.totp_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MFA setup has not been initiated. Call /mfa/setup first.",
        )

    if not verify_totp(current_user.totp_secret, request.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid MFA verification code",
        )

    current_user.totp_enabled = True
    await db.commit()
    await db.refresh(current_user)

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
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Verify current password, update to hashed new password."""
    if not verify_password(request.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect current password",
        )

    if len(request.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters long",
        )

    current_user.hashed_password = hash_password(request.new_password)
    await db.commit()

    return MessageResponse(
        status="success",
        message="Password updated successfully",
    )
