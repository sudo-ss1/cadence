"""Shared fixtures.

Integration tests run against a real Postgres (via testcontainers) because the
design leans on Postgres-specific features: native enums, partial indexes,
CHECK constraints, and ``INSERT ... ON CONFLICT``. If Docker is unavailable
the integration tests are skipped, but the pure unit tests still run.
"""
from __future__ import annotations

import uuid

import pytest

try:
    from testcontainers.postgres import PostgresContainer

    _HAVE_TESTCONTAINERS = True
except Exception:  # noqa: BLE001
    _HAVE_TESTCONTAINERS = False


@pytest.fixture(scope="session")
def pg_url() -> str:
    if not _HAVE_TESTCONTAINERS:
        pytest.skip("testcontainers/Docker not available")
    with PostgresContainer("postgres:16", driver="psycopg2") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def _engine(pg_url: str):
    from sqlalchemy import create_engine

    from app import db as app_db
    from app.config import settings

    # Point every SyncSessionLocal holder at the container and run migrations.
    settings.database_url_sync = pg_url
    engine = create_engine(pg_url)
    app_db.sync_engine = engine
    app_db.SyncSessionLocal.configure(bind=engine)

    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def session(_engine):
    """Fresh session per test; tables truncated afterward."""
    from sqlalchemy import text

    from app.db import SyncSessionLocal

    db = SyncSessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()
        with _engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE ledger_entries, payouts, payments, tracks, "
                    "artists, processed_webhook_events RESTART IDENTITY CASCADE"
                )
            )


@pytest.fixture
def artist_factory(session):
    from app.models.artist import Artist

    def make(*, payouts_enabled: bool = True, connect: bool = True) -> Artist:
        a = Artist(
            email=f"a-{uuid.uuid4().hex[:8]}@example.com",
            password_hash="x",
            display_name="Test Artist",
            stripe_connect_account_id=f"acct_{uuid.uuid4().hex[:8]}" if connect else None,
            payouts_enabled=payouts_enabled,
        )
        session.add(a)
        session.commit()
        return a

    return make


@pytest.fixture
def payment_factory(session):
    from app.models.payment import Payment, PaymentStatus
    from app.models.track import Track, TrackStatus

    def make(artist, *, gross: int = 1000, status=PaymentStatus.succeeded) -> Payment:
        track = Track(artist_id=artist.id, title="t", status=TrackStatus.ready)
        session.add(track)
        session.flush()
        p = Payment(
            track_id=track.id,
            artist_id=artist.id,
            gross_amount=gross,
            currency="usd",
            status=status,
            stripe_payment_intent_id=f"pi_{uuid.uuid4().hex[:10]}",
        )
        session.add(p)
        session.commit()
        return p

    return make
