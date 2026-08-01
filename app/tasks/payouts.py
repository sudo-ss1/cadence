"""Scheduled payout sweep task (Celery beat)."""
from __future__ import annotations

import datetime

from app.logging import get_logger
from app.services import payout_service
from app.worker import celery_app

log = get_logger(__name__)


@celery_app.task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=3,
)
def nightly_payout_sweep(self, cycle_date: str | None = None) -> int:
    """Run the sweep for ``cycle_date`` (defaults to today, UTC)."""
    day = (
        datetime.date.fromisoformat(cycle_date)
        if cycle_date
        else datetime.datetime.now(datetime.UTC).date()
    )
    paid = payout_service.run_nightly_sweep(day)
    log.info("payout_sweep_complete", cycle_date=str(day), payouts=len(paid))
    return len(paid)
