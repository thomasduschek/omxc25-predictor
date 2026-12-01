
from datetime import date

import pytest

from src.reference_period import (
    period_for_review,
    get_reference_period,
    get_active_reference_period,
)


@pytest.mark.parametrize(
    "month, year, start, end",
    [
        (
            12, 2025,
            date(2025, 6, 1),
            date(2025, 11, 30),
        ),
        (
            6, 2026,
            date(2025, 12, 1),
            date(2026, 5, 31),
        ),
        (
            12, 2026,
            date(2026, 5, 1),
            date(2026, 10, 31),
        ),
        (
            6, 2027,
            date(2026, 11, 1),
            date(2027, 4, 30),
        ),
        (
            12, 2027,
            date(2027, 5, 1),
            date(2027, 10, 31),
        ),
    ],
)
def test_reference_period(
    month, year, start, end
):
    assert period_for_review(
        month, year
    ) == (start, end)


@pytest.mark.parametrize(
    "as_of, expected",
    [
        (date(2025, 12, 1), "2026-06"),
        (date(2026, 4, 30), "2026-06"),
        (date(2026, 5, 1), "2026-12"),
        (date(2026, 10, 31), "2026-12"),
        (date(2026, 11, 1), "2027-06"),
        (date(2026, 12, 1), "2027-06"),
        (date(2027, 4, 30), "2027-06"),
        (date(2027, 5, 1), "2027-12"),
    ],
)
def test_active_reference_period(
    as_of, expected
):
    assert (
        get_active_reference_period(
            as_of
        ).period_id
        == expected
    )


def test_methodology_transition():

    assert (
        get_reference_period(
            6, 2026
        ).methodology
        == "legacy"
    )

    assert (
        get_reference_period(
            12, 2026
        ).methodology
        == "nasdaq_2026"
    )


def test_december_2026_dates():

    p = get_reference_period(12, 2026)

    assert p.reference_date == date(
        2026, 10, 30
    )

    assert p.effective_date == date(
        2026, 12, 1
    )