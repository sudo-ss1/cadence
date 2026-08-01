from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class LedgerEntryType(str, enum.Enum):
    """What kind of money movement this is."""

    charge = "charge"
    clawback = "clawback"


class LedgerEntryStatus(str, enum.Enum):
    """Where the entry is in its lifecycle (orthogonal to entry_type)."""

    pending = "pending"
    payable = "payable"
    paid = "paid"
    refunded = "refunded"
    void = "void"


class LedgerEntry(Base, TimestampMixin):
    """The source of truth for what an artist is owed.

    Correctness primitives enforced at the DB layer:
      * ``UNIQUE(payment_id, entry_type)`` — one charge + one clawback per
        payment, never a duplicate charge (the historical double-credit bug).
      * ``CHECK(platform_share = gross_amount - artist_share)`` — the split
        always sums exactly to gross, with no rounding drift.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("payment_id", "entry_type", name="uq_ledger_payment_entry_type"),
        CheckConstraint(
            "platform_share = gross_amount - artist_share",
            name="ck_ledger_split_sums",
        ),
        # Exact working set the nightly payout batcher scans.
        Index(
            "ix_ledger_payable_unpaid",
            "artist_id",
            postgresql_where=text("status = 'payable' AND payout_id IS NULL"),
        ),
        Index("ix_ledger_payout_id", "payout_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payments.id"), nullable=False
    )
    # Payout batch key; set once at write time.
    artist_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("artists.id"), nullable=False
    )

    entry_type: Mapped[LedgerEntryType] = mapped_column(
        Enum(LedgerEntryType, name="ledger_entry_type"), nullable=False
    )
    status: Mapped[LedgerEntryStatus] = mapped_column(
        Enum(LedgerEntryStatus, name="ledger_entry_status"), nullable=False
    )

    # Minor units (cents). Negative for clawback entries.
    gross_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    artist_share: Mapped[int] = mapped_column(BigInteger, nullable=False)
    platform_share: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)

    payout_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payouts.id"), nullable=True
    )
    # The webhook event that produced this entry (audit trail).
    stripe_event_id: Mapped[str | None] = mapped_column(String, nullable=True)
