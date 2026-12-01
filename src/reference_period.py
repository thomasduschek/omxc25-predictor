
from datetime import date, timedelta
from dataclasses import dataclass

from src.trading_calendar import (
    last_trading_day,
    first_trading_day,
)


@dataclass(frozen=True)
class ReferencePeriod:
    review_month: int
    review_year: int
    start_date: date
    end_date: date
    methodology: str

    @property
    def period_id(self):
        return f"{self.review_year}-{self.review_month:02d}"

    @property
    def review_name(self):
        if self.review_month == 6:
            return "June review"
        return "December review"

    @property
    def methodology_name(self):
        if self.methodology == "legacy":
            return "Legacy methodology"
        return "Nasdaq 2026 methodology"

    @property
    def reference_date(self):
        return last_trading_day(self.end_date)

    @property
    def effective_date(self):
        first_day = date(
            self.review_year,
            self.review_month,
            1,
        )

        if self.methodology == "nasdaq_2026":
            return first_trading_day(first_day)

        # Legacy methodology:
        # First trading day after the third Friday.
        days_to_friday = (
            4 - first_day.weekday()
        ) % 7

        third_friday = first_day + timedelta(
            days=days_to_friday + 14
        )

        return first_trading_day(
            third_friday + timedelta(days=1)
        )


def get_reference_period(review_month, year):
    """
    Return the official reference period for a given
    OMXC25 index review.

    Reviews through June 2026 use the legacy methodology.
    Reviews from December 2026 use the new methodology.
    """

    if review_month not in (6, 12):
        raise ValueError("review_month must be 6 or 12")

    if (year, review_month) < (2026, 12):
        methodology = "legacy"

        if review_month == 6:
            start = date(year - 1, 12, 1)
            end = date(year, 5, 31)
        else:
            start = date(year, 6, 1)
            end = date(year, 11, 30)

    else:
        methodology = "nasdaq_2026"

        if review_month == 6:
            start = date(year - 1, 11, 1)
            end = date(year, 4, 30)
        else:
            start = date(year, 5, 1)
            end = date(year, 10, 31)

    return ReferencePeriod(
        review_month=review_month,
        review_year=year,
        start_date=start,
        end_date=end,
        methodology=methodology,
    )


def period_for_review(review_month, year):
    """
    Backward-compatible function returning start and end.
    """

    period = get_reference_period(review_month, year)

    return period.start_date, period.end_date


def get_active_reference_period(as_of=None):
    """
    Return the active reference period.

    During the May 2026 overlap, the new December 2026
    reference period takes priority.
    """

    as_of = as_of or date.today()

    if as_of >= date(2026, 5, 1):

        if as_of.month >= 11:
            return get_reference_period(6, as_of.year + 1)

        if as_of.month >= 5:
            return get_reference_period(12, as_of.year)

        return get_reference_period(6, as_of.year)

    if as_of.month == 12:
        return get_reference_period(6, as_of.year + 1)

    if as_of.month >= 6:
        return get_reference_period(12, as_of.year)

    return get_reference_period(6, as_of.year)


def active_period(as_of=None):
    """
    Backward-compatible function used by existing modules.
    """

    period = get_active_reference_period(as_of)

    return (
        period.start_date,
        period.end_date,
        period.review_name,
    )