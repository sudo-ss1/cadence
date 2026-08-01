"""The revenue-split computation.

Pure integer math, no I/O. The artist share is computed from the gross; the
platform share is the *remainder*, never an independently rounded number, so
the two always sum exactly to gross with no floating-point drift.
"""
from __future__ import annotations

from app.config import settings

_BPS_DENOMINATOR = 10_000


def compute_split(
    gross_amount: int, artist_bps: int | None = None
) -> tuple[int, int]:
    """Return ``(artist_share, platform_share)`` in minor units.

    ``gross_amount`` may be negative (clawback of a refunded charge); the split
    is computed with truncation toward zero so the invariant
    ``artist_share + platform_share == gross_amount`` holds for either sign.
    """
    bps = settings.artist_share_bps if artist_bps is None else artist_bps
    if not 0 <= bps <= _BPS_DENOMINATOR:
        raise ValueError(f"artist_bps out of range: {bps}")

    # Pure integer math (no float precision loss at large amounts). Truncate
    # toward zero on the magnitude so a clawback of -gross mirrors the original
    # charge's split exactly: compute_split(-g) == (-a, -p) of compute_split(g).
    sign = -1 if gross_amount < 0 else 1
    artist_share = sign * (abs(gross_amount) * bps // _BPS_DENOMINATOR)
    platform_share = gross_amount - artist_share
    return artist_share, platform_share
