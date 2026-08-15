import logging
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

DEFAULT_SECRET_KEY: str = "dev-secret-key-change-in-production-min-32-chars"
INSECURE_SECRET_KEYS: set[str] = {
    DEFAULT_SECRET_KEY,
    "change-me-to-a-secure-random-secret-key",
}


class Settings(BaseSettings):
    APP_ENV: str = "development"
    DATABASE_URL: str = "sqlite+aiosqlite:///./wpfleet.db"
    SECRET_KEY: str = DEFAULT_SECRET_KEY
    AWS_REGION: str = "us-west-2"
    BACKUP_S3_BUCKET: str = "wpfleet-backups"
    LOG_LEVEL: str = "INFO"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    # Background job runner (finding H2). Disable to run the API without a
    # polling worker — used by tests, which must not have a background loop
    # reaching for the real database between cases.
    JOB_RUNNER_ENABLED: bool = True
    JOB_RUNNER_POLL_INTERVAL: float = 1.0
    JOB_RUNNER_HEARTBEAT_INTERVAL: float = 2.0
    JOB_RUNNER_MAX_CONCURRENT_JOBS: int = 5

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_runtime_secrets(settings: Settings | None = None) -> None:
    """Validate runtime secrets and environment configuration on startup.

    Raises:
        RuntimeError: If SECRET_KEY is too short (< 32 chars) or default/insecure SECRET_KEY
                      is used in a non-development environment.
    """
    if settings is None:
        settings = get_settings()

    if len(settings.SECRET_KEY) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters")

    is_insecure_default = (
        settings.SECRET_KEY in INSECURE_SECRET_KEYS or settings.SECRET_KEY == DEFAULT_SECRET_KEY
    )
    is_development = settings.APP_ENV.lower() == "development"

    if is_insecure_default:
        if not is_development:
            raise RuntimeError(
                f"Production SECRET_KEY must be set in environment (cannot use default secret key when APP_ENV='{settings.APP_ENV}')"
            )
        logger.warning("Using default insecure SECRET_KEY in development environment")
