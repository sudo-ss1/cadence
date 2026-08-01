from __future__ import annotations

import stripe
from fastapi import APIRouter, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.logging import get_logger
from app.security import verify_stripe_signature
from app.services import webhook_service

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
log = get_logger(__name__)


@router.post("/stripe")
async def stripe_webhook(request: Request):
    """Receive a Stripe webhook.

    Signature is verified on the raw body BEFORE any processing. Processing
    itself is synchronous and transactional, so it runs in a threadpool to
    keep the event loop free.
    """
    payload = await request.body()
    signature = request.headers.get("stripe-signature", "")

    try:
        event = verify_stripe_signature(payload, signature)
    except (stripe.SignatureVerificationError, ValueError) as exc:
        log.warning("webhook_bad_signature", error=str(exc))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid signature") from exc

    await run_in_threadpool(webhook_service.process_event, dict(event))
    return {"received": True}
