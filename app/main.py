"""FastAPI application factory."""
from __future__ import annotations

from fastapi import FastAPI

from app.logging import configure_logging
from app.routers import auth, health, payments, tracks, uploads, webhooks


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="Cadence", version="0.1.0")

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(uploads.router)
    app.include_router(tracks.router)
    app.include_router(payments.router)
    app.include_router(webhooks.router)
    return app


app = create_app()
