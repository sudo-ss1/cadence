# Cadence

A small end-to-end streaming and payout platform: artists upload audio,
listeners stream adaptive-bitrate audio via a CDN, and listener payments
flow through a transparent, idempotent ledger into scheduled artist
payouts.

Built solo to explore three problems that matter most in this domain:
**streaming performance, payment correctness, and privacy-conscious
architecture.**

## What it does

1. Artist authenticates and requests a presigned upload URL, uploads
   directly to object storage
2. A background worker transcodes the file into adaptive-bitrate HLS
3. Listener streams the track directly from a CDN edge, not the API
4. Listener optionally pays to support the artist (Checkout)
5. Payment is recorded in an internal ledger, split (e.g. 88/12) between
   artist and platform
6. A scheduled job batches unpaid ledger entries and pays out via Connect
   transfers, gated on the artist's payout eligibility
7. Refunds are reconciled against the ledger — either cancelled before
   payout or netted against the artist's next payout if funds already went out

## Stack

- **API**: FastAPI (async, plays well with range requests and background jobs)
- **DB**: PostgreSQL — source of truth for tracks, payments, ledger, payouts
- **Jobs**: Celery + Redis — transcoding, nightly payouts, retries with backoff
- **Storage**: S3-compatible object storage (raw uploads + HLS output)
- **CDN**: Cloudflare in front of the storage bucket
- **Transcoding**: ffmpeg, shelled out from a Celery worker
- **Payments**: Checkout + Connect (Stripe)
- **Auth**: JWT-based session auth for artist-facing endpoints

## Architecture

```
Artist (authed) → Presigned URL → S3 (raw)
                                     |
                              Celery (ffmpeg → HLS)
                                     |
                     S3 (content-addressed segments) → CDN → Listener
                                                                |
                                                             Checkout
                                                                |
                                                         Payment Webhook
                                                                |
                                                     Ledger (Postgres)
                                                                |
                                          Nightly Payout Job (eligibility-gated)
                                                                |
                                                      Connect Transfer
```

The API never proxies audio bytes, in either direction. Uploads go
browser → storage directly via a presigned URL; playback goes CDN →
listener directly. The API's only job is issuing short-lived URLs and
tracking state — its load stays flat regardless of upload volume or
concurrent listeners.

## Key design decisions

**Presigned uploads, not API-proxied uploads.**
The API generates a short-lived presigned PUT URL scoped to a specific
S3 key; the client uploads directly to storage. This avoids holding a
large file in the API process's memory/connection for the duration of
an upload and keeps the API stateless and cheap under upload load.

**Two distinct storage credential paths.**
The client only ever gets short-lived, single-key presigned URLs for the
raw upload — it can never write HLS output. The transcoding worker holds
server-side S3 credentials (out of band, never exposed to clients) and is
the only actor that writes transcoded segments and playlists back to the
bucket under the content-addressed `hls/` prefix.

**Auth on every artist-facing and payout-facing endpoint.**
Upload, track management, and payout-related reads require a valid
session tied to the artist record — nothing is inferred from a
client-supplied ID alone. This is table stakes for a system that moves
money, not an add-on.

**Adaptive bitrate over a single fixed-quality stream.**
Tracks are transcoded into three renditions (96k/160k/320k AAC) with HLS,
so playback quality adapts to the listener's connection instead of buffering
or forcing a single quality tier on everyone.

**6-second HLS segments.**
Shorter segments mean faster bitrate switching but more HTTP overhead and
worse compression efficiency; longer segments are the opposite. 6 seconds
matches Apple's own reference examples for HLS and is a reasonable default
to start from rather than an arbitrary number.

**Content-addressed storage keys for transcoded output.**
HLS output is stored under a key that includes a transcode version/hash
(e.g. `hls/{track_id}/{transcode_version}/master.m3u8`), not a fixed
per-track path. If a track is ever re-transcoded, it gets a new
immutable key rather than overwriting an old one — so the CDN can cache
segments forever with no invalidation logic, and there's no window where
a playlist and its segments are out of sync mid-deploy.

**Postgres ledger as the source of truth, not the payment processor's
dashboard.**
Every payment webhook writes a ledger entry inside the same transaction
that computes the artist/platform split. Payouts are calculated from this
ledger and can be reconciled against the payment processor's records, but
the application never trusts a single external system as the only record
of what an artist is owed.

**Ledger entries are typed, not just signed.**
Each entry has an explicit `entry_type` (`charge` or `clawback`), with a
unique constraint on `(payment_id, entry_type)` — not a single unique
constraint on `payment_id` alone. This was a real bug in an earlier pass:
relaxing the constraint to allow refund clawback rows also silently
allowed duplicate original charge entries. The discriminator fixes that
without reopening the door to double-crediting.

**Type and lifecycle are separate axes.**
`entry_type` answers "what kind of money movement is this?"; a separate
`status` field answers "where is it in its lifecycle?" — `pending` →
`payable` → `paid`, or the terminal states `refunded` and `void`. This
separation is what makes the refund-before-payout case work: the charge
entry stays a `charge` (keeping its `(payment_id, entry_type)` slot
occupied so a late duplicate webhook can't re-credit it) but its amounts
are zeroed and its status flips to `refunded`.

**Idempotency at every money-touching boundary.**
- Webhook events are deduplicated on the processor's event ID before any
  ledger write happens. Critically, the dedup insert and the ledger write
  happen inside the *same* database transaction: either both commit or
  both roll back. A crash mid-handler leaves no dedup marker, so the
  processor's retry re-runs the event cleanly rather than skipping a
  ledger write that never actually landed.
- Payout transfers use an idempotency key derived from the internal payout
  ID, so a retried network call after a timeout can't double-pay an artist.

Webhook retries and job retries are not edge cases here — they are
expected, routine behavior in any payments system, so the schema and job
logic are built assuming they will happen rather than treating them as
failures to patch around later.

**Split computed once, on one side.**
The artist's share is computed directly from the gross amount; the
platform's share is the remainder (`gross - artist_share`), not an
independently rounded calculation. This guarantees the two numbers always
sum exactly to the original charge, with no floating-point or rounding
drift between them.

**Payouts are gated on payout eligibility, not just account existence.**
Having a Connect account ID on file isn't sufficient — onboarding can be
incomplete or restricted. The payout job checks the account's
`payouts_enabled` flag before attempting a transfer, and skips (rather
than fails) artists who aren't yet eligible, logging why for follow-up.

**Refunds: cancel vs. clawback, never a forced reversal.**
- If a refund arrives before the related ledger entry has been paid out,
  the entry is simply zeroed and marked refunded.
- If the artist has already been paid, the platform does not attempt to
  reverse the transfer. Instead, a negative `clawback` ledger entry is
  created and netted against the artist's next payout. If netting would
  take an artist's balance negative, that payout cycle is skipped
  entirely rather than attempting to collect funds back from the artist.

**Privacy-by-design in what gets stored.**
The system deliberately does not persist per-listener playback history
tied to identity. Play counts are aggregate, not attributed to individual
accounts. This is a constraint applied from the schema up, not a policy
layered on afterward.

**Job reliability.**
Transcoding and payout tasks use exponential backoff with jitter on
retry, rather than fixed-interval retries or silent failure. A track that
fails transcoding after all retries is marked `failed` and surfaced for
manual review rather than left in a `processing` state indefinitely.

## Security notes

- All Stripe webhooks are signature-verified before any processing.
- Presigned upload URLs are scoped (single key, short expiry, content-type
  restricted) so they can't be reused to write arbitrary objects.
- Artist-facing endpoints require authentication; no endpoint accepts a
  bare artist ID as sufficient proof of identity.
- Playback URLs are currently public/unsigned, which is a deliberate
  simplicity trade-off for an MVP — a production version serving paid or
  exclusive content would need signed, expiring CDN URLs instead.

## Observability (minimum viable)

- Structured logging on every job (`track_id`/`artist_id`/`payment_id`
  included) so a failure can be traced without grepping blind.
- Failed transcodes and failed payouts are queryable states in Postgres
  (`status = 'failed'`), not just log lines — a human-facing admin view
  over these tables is the next piece to build.
- Ledger totals vs. processor balance reconciliation is not yet
  automated (see Known limitations).

## Tests

The suite concentrates on the money-touching paths, where the failure
modes are silent rather than loud:

- `tests/unit/test_split.py` — the artist and platform shares sum exactly
  to the gross across a spread of amounts (0, 1, odd values, 10^12) and
  custom basis-point splits, with no rounding drift.
- `tests/integration/test_webhook_idempotency.py` — a charge is recorded
  exactly once; a replayed processor event is a no-op; a second charge
  for the same payment is blocked by the unique constraint.
- `tests/integration/test_refund_netting.py` — refund before payout
  zeroes the entry; refund after payout creates a clawback; a duplicate
  refund produces only one clawback.
- `tests/integration/test_payout_sweep.py` — an eligible artist is paid;
  a second sweep does not double-pay; ineligible artists are skipped;
  a negative net balance skips the cycle rather than clawing back.
- `tests/integration/test_transcode.py` — three renditions plus a master
  playlist are produced, and bad input raises rather than silently
  emitting a partial ladder.

```bash
pytest                       # unit + integration
pytest tests/unit            # fast, no infrastructure needed
```

Integration tests spin up a real `postgres:16` via testcontainers and run
the Alembic migrations against it, rather than mocking the database. The
design leans on Postgres-specific behavior — native enums, partial
indexes, CHECK constraints, `INSERT ... ON CONFLICT` — so the constraints
*are* the thing under test and an in-memory substitute would validate
nothing. If Docker isn't available the integration tests skip and the
unit tests still run.

## Known limitations / what's next

- No automated reconciliation report yet comparing internal ledger totals
  against the payment processor's balance.
- No signed/expiring playback URLs — fine for free streaming, not for
  gated content.
- Discovery is currently manual/curated rather than algorithmic by
  design, but has no ranking logic at all yet — it's a flat list.
- No load testing done yet on the transcoding pipeline under concurrent
  uploads.
- Payout job currently runs as a single scheduled sweep; at scale this
  would need sharding or queue-based fan-out with backpressure.
- No CI pipeline configured yet — the suite runs locally only.

## Running locally

Dependencies are declared in `pyproject.toml`; local infrastructure
(Postgres, Redis, and a MinIO S3-compatible bucket standing in for
production S3 + Cloudflare) is defined in `docker-compose.yml`. Copy
`.env.example` to `.env` and fill in the values before starting.

```bash
cp .env.example .env         # then edit
docker-compose up -d         # postgres, redis, minio
alembic upgrade head         # run migrations
uvicorn app.main:app --reload
celery -A app.worker worker --loglevel=info
celery -A app.worker beat    # scheduled payout job
```

Environment variables required (see `.env.example` for the full list):
`DATABASE_URL`, `REDIS_URL`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`,
`S3_ENDPOINT_URL` (MinIO locally; empty for real AWS), `S3_BUCKET`,
`S3_ACCESS_KEY`, `S3_SECRET_KEY`, `CDN_BASE_URL`, `JWT_SECRET`.