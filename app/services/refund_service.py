"""Refund reconciliation: cancel-before-payout vs. clawback-after-payout.

Never a forced reversal of an already-sent transfer. If the charge hasn't been
paid out, the entry is zeroed and marked refunded. If it has, a negative
clawback is created and netted against the artist's next payout.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.logging import get_logger
from app.models.ledger import LedgerEntryStatus
from app.models.payment import Payment, PaymentStatus
from app.services import ledger_service

log = get_logger(__name__)


def handle_refund(session: Session, payment: Payment, refund_amount: int,
                  stripe_event_id: str | None) -> None:
    """Reconcile a refund against the ledger. Caller owns the transaction."""
    payment.refunded_amount += refund_amount
    payment.status = (
        PaymentStatus.refunded
        if payment.refunded_amount >= payment.gross_amount
        else PaymentStatus.partially_refunded
    )

    charge = ledger_service.get_charge_entry(session, payment.id)
    if charge is None:
        # Refund arrived before the charge was recorded (out-of-order webhook).
        # Record the charge first so the clawback has something to net against.
        charge = ledger_service.record_charge(session, payment, stripe_event_id)

    if charge.status == LedgerEntryStatus.paid:
        ledger_service.record_clawback(session, payment, refund_amount, stripe_event_id)
        log.info("refund_clawback", payment_id=str(payment.id),
                 artist_id=str(payment.artist_id), refund_amount=refund_amount)
    else:
        ledger_service.zero_and_refund(session, charge)
        log.info("refund_cancelled", payment_id=str(payment.id),
                 artist_id=str(payment.artist_id), refund_amount=refund_amount)
