"""Nightly payout sweep.

For each artist with payable, unpaid ledger entries:
  * live-check Connect ``payouts_enabled`` (don't trust the stored mirror);
  * net the artist_share of charges and clawbacks; skip if <= 0 (clawbacks
    carry forward to a future cycle — funds are never clawed back from the
    artist directly);
  * reserve the entries under a row lock, create the payout, then transfer
    with an idempotency key derived from the payout id.
"""
from __future__ import annotations

import datetime
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SyncSessionLocal
from app.logging import bind_context, clear_context, get_logger
from app.models.artist import Artist
from app.models.ledger import LedgerEntry, LedgerEntryStatus
from app.models.payout import Payout, PayoutStatus
from app.services import stripe_client

log = get_logger(__name__)


def run_nightly_sweep(cycle_date: datetime.date) -> list[uuid.UUID]:
    """Run one sweep. Returns the ids of payouts that were paid."""
    paid: list[uuid.UUID] = []
    with SyncSessionLocal() as session:
        artist_ids = _artists_with_payable(session)
    for artist_id in artist_ids:
        payout_id = _process_artist(artist_id, cycle_date)
        if payout_id is not None:
            paid.append(payout_id)
    return paid


def _artists_with_payable(session: Session) -> list[uuid.UUID]:
    rows = session.execute(
        select(LedgerEntry.artist_id)
        .where(
            LedgerEntry.status == LedgerEntryStatus.payable,
            LedgerEntry.payout_id.is_(None),
        )
        .group_by(LedgerEntry.artist_id)
    ).all()
    return [r[0] for r in rows]


def _process_artist(artist_id: uuid.UUID, cycle_date: datetime.date) -> uuid.UUID | None:
    bind_context(artist_id=str(artist_id), cycle_date=str(cycle_date))
    try:
        with SyncSessionLocal() as session:
            with session.begin():
                return _process_artist_txn(session, artist_id, cycle_date)
    finally:
        clear_context()


def _process_artist_txn(
    session: Session, artist_id: uuid.UUID, cycle_date: datetime.date
) -> uuid.UUID | None:
    artist = session.get(Artist, artist_id)
    if artist is None:
        return None

    # Idempotency at the batch level: one payout per artist per cycle.
    existing = session.scalar(
        select(Payout).where(
            Payout.artist_id == artist_id, Payout.cycle_date == cycle_date
        )
    )
    if existing is not None:
        log.info("payout_already_exists", payout_id=str(existing.id))
        return None

    # Reserve the working set under a row lock so a concurrent sweep can't grab
    # the same entries.
    entries = session.scalars(
        select(LedgerEntry)
        .where(
            LedgerEntry.artist_id == artist_id,
            LedgerEntry.status == LedgerEntryStatus.payable,
            LedgerEntry.payout_id.is_(None),
        )
        .with_for_update()
    ).all()
    if not entries:
        return None

    net = sum(e.artist_share for e in entries)
    currency = entries[0].currency

    payout = Payout(
        artist_id=artist_id,
        amount=max(net, 0),
        currency=currency,
        cycle_date=cycle_date,
        idempotency_key=_pending_key(artist_id, cycle_date),
    )

    # Live eligibility check — a stored payouts_enabled=true can be stale.
    if not _payouts_enabled(artist):
        payout.status = PayoutStatus.skipped
        payout.skip_reason = "payouts_disabled"
        session.add(payout)
        log.info("payout_skipped", reason="payouts_disabled")
        return None

    if net <= 0:
        # Zero or negative balance: skip the cycle, leave entries unpaid so
        # clawbacks carry forward. Never collect funds back from the artist.
        payout.status = PayoutStatus.skipped
        payout.skip_reason = "would_go_negative" if net < 0 else "zero_balance"
        session.add(payout)
        log.info("payout_skipped", reason=payout.skip_reason, net=net)
        return None

    session.add(payout)
    session.flush()  # assign payout.id -> stable idempotency key
    payout.idempotency_key = f"payout:{payout.id}"
    payout.status = PayoutStatus.processing

    # Reserve entries before the external call.
    for entry in entries:
        entry.status = LedgerEntryStatus.paid
        entry.payout_id = payout.id
    session.flush()

    transfer = stripe_client.create_transfer(
        amount=net,
        currency=currency,
        destination=artist.stripe_connect_account_id,
        idempotency_key=payout.idempotency_key,
    )
    payout.stripe_transfer_id = transfer.id
    payout.status = PayoutStatus.paid
    log.info("payout_paid", payout_id=str(payout.id), amount=net,
             transfer_id=transfer.id)
    return payout.id


def _pending_key(artist_id: uuid.UUID, cycle_date: datetime.date) -> str:
    # Placeholder unique key until the payout id exists; replaced post-flush.
    return f"pending:{artist_id}:{cycle_date}"


def _payouts_enabled(artist: Artist) -> bool:
    if not artist.stripe_connect_account_id:
        return False
    try:
        account = stripe_client.retrieve_account(artist.stripe_connect_account_id)
        enabled = bool(getattr(account, "payouts_enabled", False))
    except Exception as exc:  # noqa: BLE001 - network/Stripe errors -> not eligible
        log.warning("payout_eligibility_check_failed", error=str(exc))
        return False
    # Keep the local mirror fresh as a side effect.
    artist.payouts_enabled = enabled
    return enabled
