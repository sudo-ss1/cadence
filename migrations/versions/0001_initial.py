"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-07-11

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# create_type=False: we create/drop these explicitly below so table creation
# doesn't try to emit CREATE TYPE a second time.
track_status = postgresql.ENUM(
    "uploading", "processing", "ready", "failed", name="track_status",
    create_type=False,
)
payment_status = postgresql.ENUM(
    "pending", "succeeded", "refunded", "partially_refunded", "failed",
    name="payment_status", create_type=False,
)
ledger_entry_type = postgresql.ENUM(
    "charge", "clawback", name="ledger_entry_type", create_type=False
)
ledger_entry_status = postgresql.ENUM(
    "pending", "payable", "paid", "refunded", "void", name="ledger_entry_status",
    create_type=False,
)
payout_status = postgresql.ENUM(
    "pending", "processing", "paid", "failed", "skipped", name="payout_status",
    create_type=False,
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    bind = op.get_bind()
    for enum in (
        track_status, payment_status, ledger_entry_type,
        ledger_entry_status, payout_status,
    ):
        enum.create(bind, checkfirst=True)

    def ts_cols() -> list[sa.Column]:
        return [
            sa.Column("created_at", sa.DateTime(timezone=True),
                      server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True),
                      server_default=sa.text("now()"), nullable=False),
        ]

    op.create_table(
        "artists",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("stripe_connect_account_id", sa.String(), nullable=True),
        sa.Column("payouts_enabled", sa.Boolean(), nullable=False,
                  server_default=sa.text("false")),
        *ts_cols(),
        sa.UniqueConstraint("email", name="uq_artists_email"),
        sa.UniqueConstraint("stripe_connect_account_id",
                            name="uq_artists_connect_account"),
    )

    op.create_table(
        "tracks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("artist_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("artists.id"), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("status", track_status, nullable=False,
                  server_default="uploading"),
        sa.Column("raw_object_key", sa.String(), nullable=True),
        sa.Column("raw_content_type", sa.String(), nullable=True),
        sa.Column("transcode_version", sa.String(), nullable=True),
        sa.Column("hls_master_key", sa.String(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("play_count", sa.BigInteger(), nullable=False,
                  server_default=sa.text("0")),
        sa.Column("transcode_attempts", sa.Integer(), nullable=False,
                  server_default=sa.text("0")),
        sa.Column("failure_reason", sa.String(), nullable=True),
        *ts_cols(),
    )
    op.create_index("ix_tracks_artist_id", "tracks", ["artist_id"])
    op.create_index(
        "ix_tracks_ops_status", "tracks", ["status"],
        postgresql_where=sa.text("status IN ('processing','failed')"),
    )

    op.create_table(
        "payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("track_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tracks.id"), nullable=False),
        sa.Column("artist_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("artists.id"), nullable=False),
        sa.Column("stripe_checkout_session_id", sa.String(), nullable=True),
        sa.Column("stripe_payment_intent_id", sa.String(), nullable=True),
        sa.Column("gross_amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("status", payment_status, nullable=False,
                  server_default="pending"),
        sa.Column("refunded_amount", sa.BigInteger(), nullable=False,
                  server_default=sa.text("0")),
        *ts_cols(),
        sa.UniqueConstraint("stripe_checkout_session_id",
                            name="uq_payments_checkout_session"),
        sa.UniqueConstraint("stripe_payment_intent_id",
                            name="uq_payments_payment_intent"),
    )
    op.create_index("ix_payments_track_id", "payments", ["track_id"])
    op.create_index("ix_payments_artist_id", "payments", ["artist_id"])

    op.create_table(
        "payouts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("artist_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("artists.id"), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("status", payout_status, nullable=False,
                  server_default="pending"),
        sa.Column("stripe_transfer_id", sa.String(), nullable=True),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("skip_reason", sa.String(), nullable=True),
        sa.Column("cycle_date", sa.Date(), nullable=False),
        *ts_cols(),
        sa.UniqueConstraint("stripe_transfer_id", name="uq_payouts_transfer"),
        sa.UniqueConstraint("idempotency_key", name="uq_payouts_idempotency"),
        sa.UniqueConstraint("artist_id", "cycle_date", name="uq_payout_artist_cycle"),
    )
    op.create_index("ix_payouts_artist_id", "payouts", ["artist_id"])

    op.create_table(
        "ledger_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("payments.id"), nullable=False),
        sa.Column("artist_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("artists.id"), nullable=False),
        sa.Column("entry_type", ledger_entry_type, nullable=False),
        sa.Column("status", ledger_entry_status, nullable=False),
        sa.Column("gross_amount", sa.BigInteger(), nullable=False),
        sa.Column("artist_share", sa.BigInteger(), nullable=False),
        sa.Column("platform_share", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("payout_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("payouts.id"), nullable=True),
        sa.Column("stripe_event_id", sa.String(), nullable=True),
        *ts_cols(),
        sa.UniqueConstraint("payment_id", "entry_type",
                            name="uq_ledger_payment_entry_type"),
        sa.CheckConstraint("platform_share = gross_amount - artist_share",
                           name="ck_ledger_split_sums"),
    )
    op.create_index(
        "ix_ledger_payable_unpaid", "ledger_entries", ["artist_id"],
        postgresql_where=sa.text("status = 'payable' AND payout_id IS NULL"),
    )
    op.create_index("ix_ledger_payout_id", "ledger_entries", ["payout_id"])

    op.create_table(
        "processed_webhook_events",
        sa.Column("stripe_event_id", sa.String(), primary_key=True),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False,
                  server_default="processed"),
        sa.Column("received_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("processed_webhook_events")
    op.drop_index("ix_ledger_payout_id", table_name="ledger_entries")
    op.drop_index("ix_ledger_payable_unpaid", table_name="ledger_entries")
    op.drop_table("ledger_entries")
    op.drop_index("ix_payouts_artist_id", table_name="payouts")
    op.drop_table("payouts")
    op.drop_index("ix_payments_artist_id", table_name="payments")
    op.drop_index("ix_payments_track_id", table_name="payments")
    op.drop_table("payments")
    op.drop_index("ix_tracks_ops_status", table_name="tracks")
    op.drop_index("ix_tracks_artist_id", table_name="tracks")
    op.drop_table("tracks")
    op.drop_table("artists")

    bind = op.get_bind()
    for enum in (
        payout_status, ledger_entry_status, ledger_entry_type,
        payment_status, track_status,
    ):
        enum.drop(bind, checkfirst=True)
