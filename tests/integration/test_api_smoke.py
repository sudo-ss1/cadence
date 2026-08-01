"""End-to-end API smoke: auth flow + DB-level invariant enforcement."""
from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def client(_engine, monkeypatch):
    """TestClient whose async DB session is backed by the container.

    The app's async engine is unused here (auth path is exercised via a sync
    shim), so we override get_db to hand out sync-backed sessions wrapped for
    the async endpoints using SQLAlchemy's async facade over the same URL.
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    from app import db as app_db
    from app.config import settings

    async_url = settings.database_url_sync.replace(
        "postgresql+psycopg2", "postgresql+asyncpg"
    ).replace("postgresql://", "postgresql+asyncpg://")
    aengine = create_async_engine(async_url)
    app_db.AsyncSessionLocal.configure(bind=aengine)

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_register_login_me(client):
    r = client.post(
        "/auth/register",
        json={"email": "e2e@example.com", "password": "supersecret", "display_name": "E2E"},
    )
    assert r.status_code == 201, r.text

    r = client.post(
        "/auth/login", json={"email": "e2e@example.com", "password": "supersecret"}
    )
    assert r.status_code == 200
    token = r.json()["access_token"]

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["email"] == "e2e@example.com"

    # No token -> rejected.
    assert client.get("/auth/me").status_code in (401, 403)


def test_duplicate_email_rejected(client):
    body = {"email": "dup@example.com", "password": "supersecret", "display_name": "D"}
    assert client.post("/auth/register", json=body).status_code == 201
    assert client.post("/auth/register", json=body).status_code == 409


def test_ledger_check_constraint_enforced(session, artist_factory, payment_factory):
    """The DB itself must reject a split that doesn't sum to gross."""
    from app.models.ledger import LedgerEntry, LedgerEntryStatus, LedgerEntryType

    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)
    bad = LedgerEntry(
        payment_id=payment.id,
        artist_id=artist.id,
        entry_type=LedgerEntryType.charge,
        status=LedgerEntryStatus.payable,
        gross_amount=1000,
        artist_share=880,
        platform_share=200,  # 880 + 200 != 1000 -> must violate CHECK
        currency="usd",
    )
    session.add(bad)
    with pytest.raises(IntegrityError):
        session.commit()
