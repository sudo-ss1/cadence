from __future__ import annotations

import uuid

from sqlalchemy import Boolean, String, text
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class Artist(Base, TimestampMixin):
    __tablename__ = "artists"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(CITEXT, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)

    # Populated once the artist onboards to Stripe Connect.
    stripe_connect_account_id: Mapped[str | None] = mapped_column(
        String, unique=True, nullable=True
    )
    # Mirrored from the Connect ``account.updated`` webhook, but the payout job
    # re-checks the live flag before transferring — see payout_service.
    payouts_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
