"""Database engine/session factories.

Two flavors:
  * async (``AsyncSessionLocal``) for the FastAPI request path.
  * sync (``SyncSessionLocal``) for Celery workers, which are not
    latency-sensitive and are simpler with blocking sessions.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator, Iterator

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

# --- Async (API) ---
async_engine = create_async_engine(settings.database_url, pool_pre_ping=True)
AsyncSessionLocal = async_sessionmaker(
    async_engine, expire_on_commit=False, class_=AsyncSession
)

# --- Sync (Celery workers) ---
sync_engine = create_engine(settings.database_url_sync, pool_pre_ping=True)
SyncSessionLocal = sessionmaker(sync_engine, expire_on_commit=False, class_=Session)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async session."""
    async with AsyncSessionLocal() as session:
        yield session


def get_sync_db() -> Iterator[Session]:
    """Context-manager-friendly sync session for workers."""
    session = SyncSessionLocal()
    try:
        yield session
    finally:
        session.close()
