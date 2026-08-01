from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ProcessedWebhookEvent(Base):
    """Idempotency gate for Stripe webhooks.

    The webhook handler inserts here with ``ON CONFLICT DO NOTHING`` inside the
    same transaction as the ledger write. A conflict means the event was
    already processed, so the handler short-circuits. A rollback (crash before
    commit) removes the marker so Stripe's retry re-runs the event cleanly.
    """

    __tablename__ = "processed_webhook_events"

    stripe_event_id: Mapped[str] = mapped_column(String, primary_key=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="processed")
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
