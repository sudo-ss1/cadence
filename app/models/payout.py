from __future__ import annotations

import datetime
import enum
import uuid

from sqlalchemy import (
    CHAR,
    BigInteger,
    Date,
    Enum,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class PayoutStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    paid = "paid"
    failed = "failed"
    skipped = "skipped"


class Payout(Base, TimestampMixin):
    """One row per artist per payout cycle attempt.

    ``UNIQUE(artist_id, cycle_date)`` guarantees a single batch per artist per
    night, so a double sweep can't create two payouts. ``idempotency_key`` is
    threaded to the Stripe transfer so a retried network call can't double-pay.
    """

    __tablename__ = "payouts"
    __table_args__ = (
        UniqueConstraint("artist_id", "cycle_date", name="uq_payout_artist_cycle"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    artist_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("artists.id"), nullable=False, index=True
    )
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    status: Mapped[PayoutStatus] = mapped_column(
        Enum(PayoutStatus, name="payout_status"),
        nullable=False,
        server_default=PayoutStatus.pending.value,
    )
    stripe_transfer_id: Mapped[str | None] = mapped_column(
        String, unique=True, nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    # payouts_disabled | would_go_negative | zero_balance
    skip_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    cycle_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
