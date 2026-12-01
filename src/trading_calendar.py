
from datetime import timedelta
from functools import lru_cache

import pandas as pd
import exchange_calendars as xcals


@lru_cache(maxsize=1)
def get_calendar():
    """
    Return the Nasdaq Copenhagen equity trading calendar.
    """
    return xcals.get_calendar(
        "XCSE",
        start="1990-01-01",
        end="2050-12-31",
    )


def trading_days(start, end):
    """
    Return all trading dates in an inclusive date range.
    """
    start = pd.Timestamp(start).date()
    end = pd.Timestamp(end).date()

    if start > end:
        return []

    sessions = get_calendar().sessions_in_range(
        pd.Timestamp(start),
        pd.Timestamp(end),
    )

    return [session.date() for session in sessions]


def is_trading_day(day):
    """
    Return True if Nasdaq Copenhagen is open.
    """
    return get_calendar().is_session(pd.Timestamp(day))


def count_trading_days(start, end):
    """
    Count trading days in an inclusive date range.
    """
    return len(trading_days(start, end))


def last_trading_day(day):
    """
    Return the last trading day on or before a date.
    """
    return get_calendar().date_to_session(
        pd.Timestamp(day),
        direction="previous",
    ).date()


def first_trading_day(day):
    """
    Return the first trading day on or after a date.
    """
    return get_calendar().date_to_session(
        pd.Timestamp(day),
        direction="next",
    ).date()


def remaining_trading_days(cutoff, end):
    """
    Count trading days after the latest observed date
    through the end of the reference period.
    """
    cutoff = pd.Timestamp(cutoff).date()
    end = pd.Timestamp(end).date()

    if cutoff >= end:
        return 0

    return count_trading_days(
        cutoff + timedelta(days=1),
        end,
    )