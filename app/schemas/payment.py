from __future__ import annotations

from pydantic import BaseModel, Field


class CreateCheckoutRequest(BaseModel):
    track_id: str
    amount: int = Field(gt=0, description="Amount in minor units (cents)")
    currency: str = Field(default="usd", min_length=3, max_length=3)
    success_url: str
    cancel_url: str


class CreateCheckoutResponse(BaseModel):
    payment_id: str
    checkout_url: str
