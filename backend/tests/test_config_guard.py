"""Tests for the startup configuration guard on SECRET_KEY and APP_ENV (Task R6)."""

import importlib
import logging
import pytest

try:
    from app.config import (
        DEFAULT_SECRET_KEY,
        INSECURE_SECRET_KEYS,
        Settings,
        get_settings,
        validate_runtime_secrets,
    )
except ImportError:
    from backend.app.config import (
        DEFAULT_SECRET_KEY,
        INSECURE_SECRET_KEYS,
        Settings,
        get_settings,
        validate_runtime_secrets,
    )


def test_default_key_production_raises_runtime_error():
    """Default SECRET_KEY + APP_ENV=production must raise RuntimeError."""
    settings = Settings(
        _env_file=None,
        SECRET_KEY=DEFAULT_SECRET_KEY,
        APP_ENV="production",
    )
    with pytest.raises(RuntimeError, match=r"Production SECRET_KEY must be set in environment"):
        validate_runtime_secrets(settings)


def test_default_key_staging_raises_runtime_error():
    """Default SECRET_KEY in any non-development environment (e.g. staging) must raise RuntimeError."""
    settings = Settings(
        _env_file=None,
        SECRET_KEY=DEFAULT_SECRET_KEY,
        APP_ENV="staging",
    )
    with pytest.raises(RuntimeError, match=r"Production SECRET_KEY must be set in environment"):
        validate_runtime_secrets(settings)


def test_default_key_development_logs_warning_and_succeeds(caplog):
    """Default SECRET_KEY + APP_ENV=development logs a warning and succeeds."""
    settings = Settings(
        _env_file=None,
        SECRET_KEY=DEFAULT_SECRET_KEY,
        APP_ENV="development",
    )
    with caplog.at_level(logging.WARNING):
        validate_runtime_secrets(settings)

    assert any(
        "Using default insecure SECRET_KEY in development environment" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize("env", ["development", "production", "staging", "test", "demo"])
def test_short_key_raises_runtime_error_in_any_environment(env: str):
    """A SECRET_KEY shorter than 32 characters must raise RuntimeError in any environment."""
    short_key = "too-short-key-12345"  # 19 characters (< 32)
    assert len(short_key) < 32

    settings = Settings(
        _env_file=None,
        SECRET_KEY=short_key,
        APP_ENV=env,
    )
    with pytest.raises(RuntimeError, match=r"SECRET_KEY must be at least 32 characters"):
        validate_runtime_secrets(settings)


def test_example_placeholder_in_production_raises_runtime_error():
    """.env.example placeholder key used in production must raise RuntimeError."""
    placeholder_key = "change-me-to-a-secure-random-secret-key"
    assert placeholder_key in INSECURE_SECRET_KEYS

    settings = Settings(
        _env_file=None,
        SECRET_KEY=placeholder_key,
        APP_ENV="production",
    )
    with pytest.raises(RuntimeError, match=r"Production SECRET_KEY must be set in environment"):
        validate_runtime_secrets(settings)


@pytest.mark.parametrize("env", ["development", "production", "staging", "test"])
def test_strong_32_char_key_passes(env: str):
    """A strong key of exactly 32 characters passes validation in all environments."""
    exact_32_key = "x" * 32
    settings = Settings(
        _env_file=None,
        SECRET_KEY=exact_32_key,
        APP_ENV=env,
    )
    # Should not raise
    validate_runtime_secrets(settings)


@pytest.mark.parametrize("env", ["development", "production", "staging"])
def test_strong_64_char_key_passes(env: str):
    """A strong key of 64 characters passes validation in all environments."""
    strong_key = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2w3x4y5z6a7b8c9d0e1f2"
    settings = Settings(
        _env_file=None,
        SECRET_KEY=strong_key,
        APP_ENV=env,
    )
    # Should not raise
    validate_runtime_secrets(settings)


def test_validate_runtime_secrets_default_arg_reads_environment(monkeypatch):
    """validate_runtime_secrets() without arguments reads from get_settings() and environment."""
    get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", DEFAULT_SECRET_KEY)

    with pytest.raises(RuntimeError, match=r"Production SECRET_KEY must be set in environment"):
        validate_runtime_secrets()

    # With strong key, should pass
    get_settings.cache_clear()
    monkeypatch.setenv("SECRET_KEY", "super-secure-production-random-secret-key-12345")
    validate_runtime_secrets()
    get_settings.cache_clear()
