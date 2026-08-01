"""Ledger writes — the only place charge/clawback entries are created or moved.

All functions take a sync ``Session`` and do NOT commit; the caller owns the
transaction boundary so the ledger write and its sibling effects (webhook
dedup marker, payment status) commit or roll back together.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerEntry, LedgerEntryStatus, LedgerEntryType
from app.models.payment import Payment
from app.services.split_service import compute_split


def get_charge_entry(session: Session, payment_id) -> LedgerEntry | None:
    return session.scalar(
        select(LedgerEntry).where(
            LedgerEntry.payment_id == payment_id,
            LedgerEntry.entry_type == LedgerEntryType.charge,
        )
    )


def record_charge(
    session: Session, payment: Payment, stripe_event_id: str | None
) -> LedgerEntry:
    """Insert the ``charge`` entry for a succeeded payment as ``payable``.

    The ``UNIQUE(payment_id, entry_type)`` constraint makes a duplicate charge
    physically impossible; the caller relies on that rather than on a prior
    read. If an entry already exists, this returns it unchanged.
    """
    existing = get_charge_entry(session, payment.id)
    if existing is not None:
        return existing

    artist_share, platform_share = compute_split(payment.gross_amount)
    entry = LedgerEntry(
        payment_id=payment.id,
        artist_id=payment.artist_id,
        entry_type=LedgerEntryType.charge,
        status=LedgerEntryStatus.payable,
        gross_amount=payment.gross_amount,
        artist_share=artist_share,
        platform_share=platform_share,
        currency=payment.currency,
        stripe_event_id=stripe_event_id,
    )
    session.add(entry)
    session.flush()
    return entry


def zero_and_refund(session: Session, entry: LedgerEntry) -> None:
    """Refund-before-payout: zero the amounts and mark the entry refunded.

    Zeroing (rather than deleting) preserves the audit trail and keeps the
    ``(payment_id, entry_type)`` slot occupied so a late duplicate webhook
    cannot create a fresh positive charge.
    """
    entry.gross_amount = 0
    entry.artist_share = 0
    entry.platform_share = 0
    entry.status = LedgerEntryStatus.refunded
    session.flush()


def record_clawback(
    session: Session,
    payment: Payment,
    refund_amount: int,
    stripe_event_id: str | None,
) -> LedgerEntry:
    """Refund-after-payout: create a negative ``clawback`` entry as ``payable``.

    Netted against the artist's next payout. The ``UNIQUE(payment_id,
    entry_type)`` constraint permits exactly one clawback per payment.
    """
    existing = session.scalar(
        select(LedgerEntry).where(
            LedgerEntry.payment_id == payment.id,
            LedgerEntry.entry_type == LedgerEntryType.clawback,
        )
    )
    if existing is not None:
        return existing

    artist_share, platform_share = compute_split(-refund_amount)
    entry = LedgerEntry(
        payment_id=payment.id,
        artist_id=payment.artist_id,
        entry_type=LedgerEntryType.clawback,
        status=LedgerEntryStatus.payable,
        gross_amount=-refund_amount,
        artist_share=artist_share,
        platform_share=platform_share,
        currency=payment.currency,
        stripe_event_id=stripe_event_id,
    )
    session.add(entry)
    session.flush()
    return entry
