from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.track import Track, TrackStatus
from app.schemas.payment import CreateCheckoutRequest, CreateCheckoutResponse
from app.services import payment_service

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("/checkout", response_model=CreateCheckoutResponse, status_code=201)
async def create_checkout(body: CreateCheckoutRequest, db: AsyncSession = Depends(get_db)):
    """Listener-facing: start a Checkout session to support a track. No auth —
    anyone can pay to support an artist."""
    track = await db.get(Track, body.track_id)
    if track is None or track.status != TrackStatus.ready:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "track not available")

    payment, checkout_url = await payment_service.create_checkout(
        db, track, body.amount, body.currency, body.success_url, body.cancel_url
    )
    return CreateCheckoutResponse(
        payment_id=str(payment.id), checkout_url=checkout_url
    )
