"""SQLAlchemy database engine and session management (PostgreSQL-first with local SQLite fallback)."""

from __future__ import annotations

import logging
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from formpilot.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def _build_engine():
    """Connect to configured PostgreSQL URL, or fall back cleanly to local SQLite."""
    configured_url = settings.database_url.strip()
    if configured_url:
        try:
            eng = create_engine(
                configured_url,
                pool_pre_ping=True,
                pool_size=10,
                max_overflow=20,
                pool_recycle=1800,
                future=True,
            )
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            backend = "postgresql" if configured_url.startswith("postgresql") else "custom"
            logger.info("Connected to primary database (%s).", backend)
            return eng, backend
        except Exception as exc:
            logger.warning(
                "Could not connect to FORMPILOT_DATABASE_URL (%s); falling back to local SQLite.",
                exc,
            )

    settings.ensure_directories()
    sqlite_path = settings.data_dir / "formpilot.db"
    sqlite_url = f"sqlite:///{sqlite_path.as_posix()}"
    eng = create_engine(
        sqlite_url,
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _configure_sqlite_wal(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=15000;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    logger.info("Using local SQLite (WAL mode) at %s (set FORMPILOT_DATABASE_URL for PostgreSQL).", sqlite_path)
    return eng, "sqlite"


engine, DATABASE_BACKEND = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    """Create all tables and safely migrate additive columns on existing databases."""
    import formpilot.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    # Safe additive migration for existing SQLite/Postgres databases missing users.role
    try:
        with engine.begin() as conn:
            if DATABASE_BACKEND == "sqlite":
                cols = [row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()]
                if "role" not in cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(24) NOT NULL DEFAULT 'user'"))
            else:
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(24) NOT NULL DEFAULT 'user'"))
    except Exception as exc:
        logger.debug("Role column migration check skipped: %s", exc)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
