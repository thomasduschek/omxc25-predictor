"""Resolve one XCSE session for the entire daily pipeline."""
import argparse
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.trading_calendar import get_calendar, last_trading_day

COPENHAGEN = ZoneInfo("Europe/Copenhagen")


def run_session(now, *, scheduled=False, replay=None):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("A timezone-aware start time is required")
    if replay is not None:
        latest = run_session(now, scheduled=True)
        if replay != latest:
            raise ValueError(f"Replay must match the latest completed XCSE session ({latest})")
        return replay
    local_day = now.astimezone(COPENHAGEN).date()
    session = last_trading_day(local_day)
    # A delayed scheduled run before the next close still belongs to the last
    # completed session. A manual pre-close run retains today's freshness gate.
    if scheduled and session == local_day and now < get_calendar().session_close(str(session)):
        session = last_trading_day(local_day - timedelta(days=1))
    return session


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--replay", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        session = run_session(datetime.now(timezone.utc), scheduled=args.scheduled, replay=args.replay)
    except ValueError as exc:
        parser.error(str(exc))
    print(session)
