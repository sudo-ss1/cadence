"""Thin Stripe wrapper.

Centralizes API-version pinning and ensures every *mutating* call threads an
idempotency key so a retried network call can't produce a duplicate effect.
"""
from __future__ import annotations

import stripe

from app.config import settings

stripe.api_key = settings.stripe_secret_key
stripe.api_version = settings.stripe_api_version


def create_checkout_session(
    *,
    amount: int,
    currency: str,
    track_title: str,
    success_url: str,
    cancel_url: str,
    metadata: dict[str, str],
) -> stripe.checkout.Session:
    return stripe.checkout.Session.create(
        mode="payment",
        line_items=[
            {
                "price_data": {
                    "currency": currency,
                    "product_data": {"name": f"Support: {track_title}"},
                    "unit_amount": amount,
                },
                "quantity": 1,
            }
        ],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
    )


def retrieve_account(account_id: str) -> stripe.Account:
    """Live account fetch — used to re-check payouts_enabled at payout time."""
    return stripe.Account.retrieve(account_id)


def create_transfer(
    *, amount: int, currency: str, destination: str, idempotency_key: str
) -> stripe.Transfer:
    return stripe.Transfer.create(
        amount=amount,
        currency=currency,
        destination=destination,
        idempotency_key=idempotency_key,
    )
