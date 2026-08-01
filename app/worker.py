"""Celery application: ``celery -A app.worker worker`` and ``... beat``."""
from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.config import settings
from app.logging import configure_logging

configure_logging()

celery_app = Celery(
    "cadence",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.transcode", "app.tasks.payouts"],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    timezone="UTC",
    enable_utc=True,
)

# Nightly payout sweep at 02:00 UTC.
celery_app.conf.beat_schedule = {
    "nightly-payout-sweep": {
        "task": "app.tasks.payouts.nightly_payout_sweep",
        "schedule": crontab(hour=2, minute=0),
    },
}
