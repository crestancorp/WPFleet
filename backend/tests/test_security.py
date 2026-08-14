"""Unit tests for WPFleet security core utilities."""

from datetime import timedelta
import pyotp
import pytest

from app.core.security import (
    create_access_token,
    decode_token,
    generate_totp_secret,
    get_totp_uri,
    hash_password,
    verify_password,
    verify_totp,
)


class TestPasswordHashing:
    """Tests for password hashing and verification."""

    def test_password_hash_and_verify_roundtrip(self):
        password = "SuperSecretPassword123!"
        hashed = hash_password(password)

        assert hashed != password
        assert hashed.startswith("$2")
        assert verify_password(password, hashed) is True

    def test_password_verify_wrong_password(self):
        password = "CorrectPassword123"
        wrong_password = "WrongPassword456"
        hashed = hash_password(password)

        assert verify_password(wrong_password, hashed) is False
        assert verify_password("", hashed) is False


class TestJWTTokenManagement:
    """Tests for JWT token creation, decoding, and validation."""

    def test_jwt_roundtrip_payload(self):
        payload = {"sub": "user-uuid-1234", "role": "admin", "username": "admin"}
        token = create_access_token(data=payload)

        decoded = decode_token(token)
        assert decoded is not None
        assert decoded["sub"] == "user-uuid-1234"
        assert decoded["role"] == "admin"
        assert decoded["username"] == "admin"
        assert "exp" in decoded
        assert "iat" in decoded

    def test_jwt_custom_secret_key(self):
        custom_key = "my-custom-test-secret-key-12345-min-32-chars"
        payload = {"sub": "custom-user"}
        token = create_access_token(data=payload, secret_key=custom_key)

        # Decoding with correct key succeeds
        decoded = decode_token(token, secret_key=custom_key)
        assert decoded is not None
        assert decoded["sub"] == "custom-user"

        # Decoding with different key fails
        wrong_key = "wrong-secret-key-1234567890-min-32-chars"
        assert decode_token(token, secret_key=wrong_key) is None

    def test_jwt_tampered_signature_rejected(self):
        payload = {"sub": "legit-user"}
        token = create_access_token(data=payload)

        # Tamper with the token by modifying characters in the signature
        parts = token.split(".")
        tampered_signature = parts[2][:-4] + "XXXX"
        tampered_token = f"{parts[0]}.{parts[1]}.{tampered_signature}"

        assert decode_token(tampered_token) is None
        assert decode_token("invalid.token.structure") is None

    def test_jwt_expired_token_rejected(self):
        payload = {"sub": "expired-user"}
        # Negative timedelta creates an already expired token
        expired_token = create_access_token(
            data=payload,
            expires_delta=timedelta(seconds=-60),
        )

        assert decode_token(expired_token) is None


class TestTOTPMultiFactorAuth:
    """Tests for TOTP secret generation, URI construction, and code verification."""

    def test_totp_generate_secret(self):
        secret1 = generate_totp_secret()
        secret2 = generate_totp_secret()

        assert isinstance(secret1, str)
        assert len(secret1) == 32
        assert secret1 != secret2

    def test_totp_get_uri(self):
        secret = generate_totp_secret()
        uri = get_totp_uri(secret, username="admin@wpfleet.local", issuer_name="WPFleet")

        assert uri.startswith("otpauth://totp/")
        assert "admin%40wpfleet.local" in uri or "admin@wpfleet.local" in uri
        assert "issuer=WPFleet" in uri
        assert f"secret={secret}" in uri

    def test_totp_verify_valid_code(self):
        secret = generate_totp_secret()
        totp = pyotp.TOTP(secret)
        current_code = totp.now()

        assert verify_totp(secret, current_code) is True

    def test_totp_verify_invalid_or_different_secret_code(self):
        secret1 = generate_totp_secret()
        secret2 = generate_totp_secret()

        # Code generated from secret2 tested against secret1
        code_from_secret2 = pyotp.TOTP(secret2).now()
        assert verify_totp(secret1, code_from_secret2) is False

        # Invalid string code
        assert verify_totp(secret1, "000000") is False
        assert verify_totp(secret1, "") is False
        assert verify_totp("", "123456") is False
        assert verify_totp("invalid_secret", "123456") is False
