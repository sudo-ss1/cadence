"""Priority 3: refund reconciliation — cancel-before vs clawback-after."""
from __future__ import annotations

from sqlalchemy import func, select

from app.models.ledger import LedgerEntry, LedgerEntryStatus, LedgerEntryType
from app.services import ledger_service, refund_service


def _commit(session, fn):
    with session.begin():
        fn(session)


def test_refund_before_payout_zeroes_entry(session, artist_factory, payment_factory):
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)
    with session.begin():
        ledger_service.record_charge(session, payment, "evt_charge")

    with session.begin():
        refund_service.handle_refund(session, payment, 1000, "evt_refund")

    session.expire_all()
    entry = session.scalar(
        select(LedgerEntry).where(LedgerEntry.payment_id == payment.id)
    )
    assert entry.status == LedgerEntryStatus.refunded
    assert entry.artist_share == 0
    assert entry.platform_share == 0
    assert entry.gross_amount == 0


def test_refund_after_payout_creates_clawback(session, artist_factory, payment_factory):
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)
    with session.begin():
        charge = ledger_service.record_charge(session, payment, "evt_charge")
        charge.status = LedgerEntryStatus.paid  # already paid out

    with session.begin():
        refund_service.handle_refund(session, payment, 1000, "evt_refund")

    session.expire_all()
    entries = session.scalars(
        select(LedgerEntry).where(LedgerEntry.payment_id == payment.id)
    ).all()
    by_type = {e.entry_type: e for e in entries}
    assert by_type[LedgerEntryType.charge].status == LedgerEntryStatus.paid
    clawback = by_type[LedgerEntryType.clawback]
    assert clawback.status == LedgerEntryStatus.payable
    assert clawback.artist_share == -880
    assert clawback.gross_amount == -1000


def test_duplicate_refund_single_clawback(session, artist_factory, payment_factory):
    artist = artist_factory()
    payment = payment_factory(artist, gross=1000)
    with session.begin():
        charge = ledger_service.record_charge(session, payment, "evt_charge")
        charge.status = LedgerEntryStatus.paid

    with session.begin():
        refund_service.handle_refund(session, payment, 1000, "evt_r1")
    with session.begin():
        refund_service.handle_refund(session, payment, 1000, "evt_r2")

    count = session.scalar(
        select(func.count()).select_from(LedgerEntry).where(
            LedgerEntry.payment_id == payment.id,
            LedgerEntry.entry_type == LedgerEntryType.clawback,
        )
    )
    assert count == 1
