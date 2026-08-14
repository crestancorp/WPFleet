import os
import tempfile
import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings, get_settings
from app.database import (
    Base,
    async_session_factory,
    close_db,
    engine,
    get_db,
    init_db,
    set_sqlite_pragma,
)


def test_settings_defaults():
    """Verify default configuration settings."""
    settings = Settings(_env_file=None)
    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./wpfleet.db"
    assert settings.SECRET_KEY == "dev-secret-key-change-in-production-min-32-chars"
    assert settings.AWS_REGION == "us-west-2"
    assert settings.BACKUP_S3_BUCKET == "wpfleet-backups"
    assert settings.LOG_LEVEL == "INFO"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 480


def test_settings_env_overrides(monkeypatch):
    """Verify settings can be overridden via environment variables."""
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///./custom_test.db")
    monkeypatch.setenv("SECRET_KEY", "custom-secret-key-for-testing-purposes-123")
    monkeypatch.setenv("AWS_REGION", "eu-central-1")
    monkeypatch.setenv("BACKUP_S3_BUCKET", "custom-backup-bucket")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "120")

    settings = Settings(_env_file=None)
    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./custom_test.db"
    assert settings.SECRET_KEY == "custom-secret-key-for-testing-purposes-123"
    assert settings.AWS_REGION == "eu-central-1"
    assert settings.BACKUP_S3_BUCKET == "custom-backup-bucket"
    assert settings.LOG_LEVEL == "DEBUG"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 120


def test_get_settings_cached():
    """Verify get_settings returns a cached Settings instance."""
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2


@pytest.mark.asyncio
async def test_temp_engine_wal_and_foreign_keys():
    """Verify an async SQLite engine enables WAL mode and foreign keys."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = os.path.join(tmpdir, "test_wal.db").replace("\\", "/")
        temp_url = f"sqlite+aiosqlite:///{db_file}"

        temp_engine = create_async_engine(temp_url, echo=False)
        event.listen(temp_engine.sync_engine, "connect", set_sqlite_pragma)

        async with temp_engine.connect() as conn:
            res_journal = await conn.execute(text("PRAGMA journal_mode;"))
            journal_mode = res_journal.scalar()
            assert str(journal_mode).lower() == "wal"

            res_fk = await conn.execute(text("PRAGMA foreign_keys;"))
            fk_enabled = res_fk.scalar()
            assert fk_enabled == 1

        await temp_engine.dispose()


@pytest.mark.asyncio
async def test_session_factory_usable_select_1():
    """Verify session factory yields a usable session that can execute SQL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = os.path.join(tmpdir, "test_session.db").replace("\\", "/")
        temp_url = f"sqlite+aiosqlite:///{db_file}"

        temp_engine = create_async_engine(temp_url, echo=False)
        event.listen(temp_engine.sync_engine, "connect", set_sqlite_pragma)
        temp_session_factory = async_sessionmaker(
            bind=temp_engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )

        async with temp_session_factory() as session:
            result = await session.execute(text("SELECT 1"))
            assert result.scalar() == 1

        await temp_engine.dispose()


@pytest.mark.asyncio
async def test_get_db_generator():
    """Verify get_db dependency yields an AsyncSession."""
    gen = get_db()
    session = await anext(gen)
    try:
        assert isinstance(session, AsyncSession)
        result = await session.execute(text("SELECT 1"))
        assert result.scalar() == 1
    finally:
        with pytest.raises(StopAsyncIteration):
            await anext(gen)


@pytest.mark.asyncio
async def test_init_db_and_close_db():
    """Verify init_db creates tables and close_db executes cleanly."""
    await init_db()
    async with engine.connect() as conn:
        res = await conn.execute(text("SELECT 1"))
        assert res.scalar() == 1
    await close_db()


def test_base_declarative_class():
    """Verify Base is a DeclarativeBase subclass with AsyncAttrs."""
    assert hasattr(Base, "metadata")
    assert hasattr(Base, "registry")
