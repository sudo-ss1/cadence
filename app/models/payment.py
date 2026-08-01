from __future__ import annotations

import enum
import uuid

from sqlalchemy import CHAR, BigInteger, Enum, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    succeeded = "succeeded"
    refunded = "refunded"
    partially_refunded = "partially_refunded"
    failed = "failed"


class Payment(Base, TimestampMixin):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tracks.id"), nullable=False, index=True
    )
    # Denormalized and immutable at charge time so payout batching never has to
    # join through tracks (and so re-parenting a track can't move old money).
    artist_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("artists.id"), nullable=False, index=True
    )

    stripe_checkout_session_id: Mapped[str | None] = mapped_column(
        String, unique=True, nullable=True
    )
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(
        String, unique=True, nullable=True
    )

    gross_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"),
        nullable=False,
        server_default=PaymentStatus.pending.value,
    )
    refunded_amount: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
