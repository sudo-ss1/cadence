"""Idempotent Stripe webhook processing.

The dedup insert and the ledger write happen in ONE transaction: either both
commit or both roll back. A crash mid-handler leaves no dedup marker, so
Stripe's retry re-runs the event cleanly rather than skipping a ledger write
that never landed.

Signature verification happens in the router, before anything here runs.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db import SyncSessionLocal
from app.logging import bind_context, clear_context, get_logger
from app.models.payment import Payment, PaymentStatus
from app.models.webhook_event import ProcessedWebhookEvent
from app.services import ledger_service, refund_service

log = get_logger(__name__)

# Event types we act on. Everything else is deduped and acknowledged.
_CHARGE_EVENTS = {"checkout.session.completed", "payment_intent.succeeded"}
_REFUND_EVENTS = {"charge.refunded", "refund.created"}
_ACCOUNT_EVENTS = {"account.updated"}


def process_event(event: dict) -> None:
    """Handle one verified Stripe event exactly once."""
    event_id = event["id"]
    event_type = event["type"]
    bind_context(stripe_event_id=event_id, event_type=event_type)
    try:
        with SyncSessionLocal() as session:
            with session.begin():
                if _already_processed(session, event_id, event_type):
                    log.info("webhook_duplicate_skipped")
                    return
                _dispatch(session, event)
            log.info("webhook_processed")
    finally:
        clear_context()


def _already_processed(session: Session, event_id: str, event_type: str) -> bool:
    """Insert the dedup marker; return True if the event was already seen."""
    stmt = (
        pg_insert(ProcessedWebhookEvent)
        .values(stripe_event_id=event_id, event_type=event_type, status="processed")
        .on_conflict_do_nothing(index_elements=["stripe_event_id"])
    )
    result = session.execute(stmt)
    return result.rowcount == 0


def _dispatch(session: Session, event: dict) -> None:
    event_type = event["type"]
    obj = event["data"]["object"]

    if event_type in _CHARGE_EVENTS:
        _handle_charge(session, event["id"], obj)
    elif event_type in _REFUND_EVENTS:
        _handle_refund(session, event["id"], obj)
    elif event_type in _ACCOUNT_EVENTS:
        _handle_account_updated(session, obj)
    else:
        log.info("webhook_ignored", event_type=event_type)


def _resolve_payment(session: Session, obj: dict) -> Payment | None:
    """Locate the internal payment from a Stripe object's identifiers."""
    session_id = obj.get("id") if obj.get("object") == "checkout.session" else None
    payment_intent = (
        obj.get("payment_intent")
        or (obj.get("id") if obj.get("object") == "payment_intent" else None)
    )
    stmt = select(Payment)
    if session_id:
        stmt = stmt.where(Payment.stripe_checkout_session_id == session_id)
    elif payment_intent:
        stmt = stmt.where(Payment.stripe_payment_intent_id == payment_intent)
    else:
        return None
    return session.scalar(stmt)


def _handle_charge(session: Session, event_id: str, obj: dict) -> None:
    payment = _resolve_payment(session, obj)
    if payment is None:
        log.warning("webhook_charge_no_payment")
        return

    # Capture the payment intent id (checkout.session.completed carries it).
    pi = obj.get("payment_intent")
    if pi and not payment.stripe_payment_intent_id:
        payment.stripe_payment_intent_id = pi

    payment.status = PaymentStatus.succeeded
    ledger_service.record_charge(session, payment, event_id)
    bind_context(payment_id=str(payment.id), artist_id=str(payment.artist_id))
    log.info("webhook_charge_recorded")


def _handle_refund(session: Session, event_id: str, obj: dict) -> None:
    payment = _resolve_payment(session, obj)
    if payment is None:
        log.warning("webhook_refund_no_payment")
        return

    refund_amount = int(obj.get("amount_refunded") or obj.get("amount") or 0)
    if refund_amount <= 0:
        log.warning("webhook_refund_zero_amount")
        return
    refund_service.handle_refund(session, payment, refund_amount, event_id)


def _handle_account_updated(session: Session, obj: dict) -> None:
    from app.models.artist import Artist

    account_id = obj.get("id")
    if not account_id:
        return
    artist = session.scalar(
        select(Artist).where(Artist.stripe_connect_account_id == account_id)
    )
    if artist is None:
        return
    artist.payouts_enabled = bool(obj.get("payouts_enabled", False))
    log.info("webhook_account_updated", artist_id=str(artist.id),
             payouts_enabled=artist.payouts_enabled)
