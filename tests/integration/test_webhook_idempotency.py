"""Priority 1: the webhook handler's exactly-once guarantee."""
from __future__ import annotations

from sqlalchemy import func, select

from app.models.ledger import LedgerEntry, LedgerEntryType
from app.services import webhook_service


def _charge_event(payment, event_id: str) -> dict:
    return {
        "id": event_id,
        "type": "payment_intent.succeeded",
        "data": {
            "object": {
                "object": "payment_intent",
                "id": payment.stripe_payment_intent_id,
                "amount": payment.gross_amount,
            }
        },
    }


def test_charge_recorded_once(session, artist_factory, payment_factory):
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)

    webhook_service.process_event(_charge_event(payment, "evt_1"))

    entries = session.scalars(
        select(LedgerEntry).where(LedgerEntry.payment_id == payment.id)
    ).all()
    assert len(entries) == 1
    assert entries[0].entry_type == LedgerEntryType.charge
    assert entries[0].artist_share == 880
    assert entries[0].platform_share == 120


def test_duplicate_event_is_noop(session, artist_factory, payment_factory):
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)

    # Same event id delivered twice.
    webhook_service.process_event(_charge_event(payment, "evt_dup"))
    webhook_service.process_event(_charge_event(payment, "evt_dup"))

    count = session.scalar(
        select(func.count()).select_from(LedgerEntry).where(
            LedgerEntry.payment_id == payment.id
        )
    )
    assert count == 1


def test_second_charge_blocked_by_unique_constraint(
    session, artist_factory, payment_factory
):
    """A distinct event id that would create a second charge for the same
    payment must not double-credit — the UNIQUE(payment_id, entry_type)
    constraint (via record_charge's existing-entry check) prevents it."""
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)

    webhook_service.process_event(_charge_event(payment, "evt_a"))
    webhook_service.process_event(_charge_event(payment, "evt_b"))

    count = session.scalar(
        select(func.count()).select_from(LedgerEntry).where(
            LedgerEntry.payment_id == payment.id,
            LedgerEntry.entry_type == LedgerEntryType.charge,
        )
    )
    assert count == 1


def test_unknown_event_type_acknowledged(session):
    # Should not raise; simply deduped and ignored.
    webhook_service.process_event(
        {"id": "evt_x", "type": "customer.created", "data": {"object": {}}}
    )
