"""Priority 2: payout sweep correctness and idempotency."""
from __future__ import annotations

import datetime

import pytest

from app.models.ledger import LedgerEntry, LedgerEntryStatus, LedgerEntryType
from app.models.payout import Payout, PayoutStatus
from app.services import payout_service, stripe_client

CYCLE = datetime.date(2026, 7, 11)


class _FakeTransfer:
    def __init__(self, id: str) -> None:
        self.id = id


class _FakeAccount:
    def __init__(self, enabled: bool) -> None:
        self.payouts_enabled = enabled


@pytest.fixture
def stub_stripe(monkeypatch):
    calls: list[dict] = []

    def fake_transfer(*, amount, currency, destination, idempotency_key):
        calls.append(
            {"amount": amount, "destination": destination, "key": idempotency_key}
        )
        return _FakeTransfer(id=f"tr_{idempotency_key}")

    monkeypatch.setattr(stripe_client, "create_transfer", fake_transfer)
    monkeypatch.setattr(
        stripe_client, "retrieve_account", lambda acct: _FakeAccount(True)
    )
    return calls


def _payable_charge(session, artist, payment, artist_share):
    entry = LedgerEntry(
        payment_id=payment.id,
        artist_id=artist.id,
        entry_type=LedgerEntryType.charge,
        status=LedgerEntryStatus.payable,
        gross_amount=artist_share + 10,
        artist_share=artist_share,
        platform_share=10,
        currency="usd",
    )
    session.add(entry)
    session.commit()
    return entry


def test_sweep_pays_eligible_artist(
    session, artist_factory, payment_factory, stub_stripe
):
    artist = artist_factory(payouts_enabled=True)
    payment = payment_factory(artist)
    _payable_charge(session, artist, payment, 880)

    paid = payout_service.run_nightly_sweep(CYCLE)

    assert len(paid) == 1
    assert len(stub_stripe) == 1
    assert stub_stripe[0]["amount"] == 880

    session.expire_all()
    payout = session.query(Payout).one()
    assert payout.status == PayoutStatus.paid
    assert payout.idempotency_key == f"payout:{payout.id}"
    entry = session.query(LedgerEntry).one()
    assert entry.status == LedgerEntryStatus.paid
    assert entry.payout_id == payout.id


def test_double_sweep_does_not_double_pay(
    session, artist_factory, payment_factory, stub_stripe
):
    artist = artist_factory(payouts_enabled=True)
    payment = payment_factory(artist)
    _payable_charge(session, artist, payment, 880)

    payout_service.run_nightly_sweep(CYCLE)
    payout_service.run_nightly_sweep(CYCLE)  # same cycle again

    assert len(stub_stripe) == 1  # only one transfer
    assert session.query(Payout).count() == 1


def test_ineligible_artist_skipped(
    session, artist_factory, payment_factory, monkeypatch
):
    artist = artist_factory(payouts_enabled=True)
    payment = payment_factory(artist)
    _payable_charge(session, artist, payment, 880)

    # Live check says NOT enabled, overriding the stored flag.
    monkeypatch.setattr(
        stripe_client, "retrieve_account", lambda acct: _FakeAccount(False)
    )
    monkeypatch.setattr(
        stripe_client, "create_transfer",
        lambda **kw: pytest.fail("must not transfer"),
    )

    paid = payout_service.run_nightly_sweep(CYCLE)
    assert paid == []
    payout = session.query(Payout).one()
    assert payout.status == PayoutStatus.skipped
    assert payout.skip_reason == "payouts_disabled"
    # Entry preserved for a future cycle.
    entry = session.query(LedgerEntry).one()
    assert entry.status == LedgerEntryStatus.payable
    assert entry.payout_id is None


def test_negative_net_skips_cycle(
    session, artist_factory, payment_factory, stub_stripe
):
    artist = artist_factory(payouts_enabled=True)
    payment = payment_factory(artist)
    # A lone clawback with no offsetting charge -> negative net.
    clawback = LedgerEntry(
        payment_id=payment.id,
        artist_id=artist.id,
        entry_type=LedgerEntryType.clawback,
        status=LedgerEntryStatus.payable,
        gross_amount=-1000,
        artist_share=-880,
        platform_share=-120,
        currency="usd",
    )
    session.add(clawback)
    session.commit()

    paid = payout_service.run_nightly_sweep(CYCLE)
    assert paid == []
    assert len(stub_stripe) == 0
    payout = session.query(Payout).one()
    assert payout.status == PayoutStatus.skipped
    assert payout.skip_reason == "would_go_negative"
    # Clawback carries forward.
    session.expire_all()
    assert session.query(LedgerEntry).one().payout_id is None
