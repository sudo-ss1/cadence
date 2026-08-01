"""Create Stripe Checkout sessions and the matching pending payment row."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.payment import Payment, PaymentStatus
from app.models.track import Track
from app.services import stripe_client


async def create_checkout(
    db: AsyncSession,
    track: Track,
    amount: int,
    currency: str,
    success_url: str,
    cancel_url: str,
) -> tuple[Payment, str]:
    if amount <= 0:
        raise ValueError("amount must be positive")

    payment = Payment(
        track_id=track.id,
        artist_id=track.artist_id,
        gross_amount=amount,
        currency=currency.lower(),
        status=PaymentStatus.pending,
    )
    db.add(payment)
    await db.flush()  # assign payment.id before we reference it in metadata

    session = stripe_client.create_checkout_session(
        amount=amount,
        currency=currency.lower(),
        track_title=track.title,
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={"payment_id": str(payment.id), "track_id": str(track.id)},
    )
    payment.stripe_checkout_session_id = session.id
    await db.commit()
    await db.refresh(payment)
    return payment, session.url
