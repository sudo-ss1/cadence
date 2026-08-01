"""Split math — the most-tested pure function. No infrastructure needed."""
from __future__ import annotations

import pytest

from app.services.split_service import compute_split


@pytest.mark.parametrize("gross", [0, 1, 2, 3, 99, 100, 101, 999, 12_345, 10**12, 7])
def test_split_sums_exactly(gross: int) -> None:
    artist, platform = compute_split(gross)
    assert artist + platform == gross


def test_default_88_12_split() -> None:
    # 88% of 10000 cents = 8800; platform gets the remainder.
    assert compute_split(10_000) == (8800, 1200)


def test_one_cent_floors_to_artist_zero() -> None:
    # 88% of 1 cent floors to 0; platform gets the remaining cent.
    assert compute_split(1) == (0, 1)


def test_odd_amount_no_drift() -> None:
    artist, platform = compute_split(101)  # 101 * 0.88 = 88.88 -> 88
    assert (artist, platform) == (88, 13)


def test_clawback_mirrors_charge_exactly() -> None:
    # A clawback of -gross must be the exact negation of the charge split so
    # netting a full refund against its own charge lands on zero.
    for gross in [1, 7, 101, 999, 12_345]:
        ca, cp = compute_split(gross)
        na, np_ = compute_split(-gross)
        assert (na, np_) == (-ca, -cp)


def test_custom_bps() -> None:
    assert compute_split(1000, artist_bps=9000) == (900, 100)


def test_invalid_bps_rejected() -> None:
    with pytest.raises(ValueError):
        compute_split(100, artist_bps=10_001)
