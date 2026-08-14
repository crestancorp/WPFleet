"""Security core functions for WPFleet.

Provides password hashing, JWT token management, and TOTP MFA utilities.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import jwt
from passlib.context import CryptContext
import pyotp

from app.config import get_settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
    secret_key: Optional[str] = None,
) -> str:
    """Create a signed JWT access token containing data payload.

    Args:
        data: Dict payload to encode in the token.
        expires_delta: Optional custom expiration timedelta. Defaults to Settings.ACCESS_TOKEN_EXPIRE_MINUTES.
        secret_key: Optional secret key override. Defaults to Settings.SECRET_KEY.

    Returns:
        Encoded JWT string.
    """
    settings = get_settings()
    key = secret_key if secret_key is not None else settings.SECRET_KEY

    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({"exp": expire, "iat": now})
    return jwt.encode(to_encode, key, algorithm=ALGORITHM)


def decode_token(
    token: str,
    secret_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Decode and validate a JWT access token.

    Args:
        token: Encoded JWT string.
        secret_key: Optional secret key override. Defaults to Settings.SECRET_KEY.

    Returns:
        Decoded payload dictionary if valid, or None if expired or invalid.
    """
    settings = get_settings()
    key = secret_key if secret_key is not None else settings.SECRET_KEY
    try:
        payload = jwt.decode(token, key, algorithms=[ALGORITHM])
        return payload
    except (jwt.ExpiredSignatureError, jwt.PyJWTError):
        return None


def generate_totp_secret() -> str:
    """Generate a random Base32 TOTP secret."""
    return pyotp.random_base32()


def get_totp_uri(
    secret: str,
    username: str,
    issuer_name: str = "WPFleet",
) -> str:
    """Generate a TOTP provisioning URI for QR code generation."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=username, issuer_name=issuer_name)


def verify_totp(
    secret: str,
    code: str,
    valid_window: int = 1,
) -> bool:
    """Verify a TOTP code against a secret with a valid window of time steps."""
    if not secret or not code:
        return False
    try:
        totp = pyotp.TOTP(secret)
        return bool(totp.verify(code, valid_window=valid_window))
    except Exception:
        return False
