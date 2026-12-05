from datetime import date, datetime

import pytest

from src import archive_daily_forecast, update_daily_free_float
from src.predictor_run_session import run_session


@pytest.mark.parametrize(("start", "scheduled", "expected"), [
    ("2026-12-05T01:27:00+00:00", True, date(2026, 12, 4)),
    ("2026-12-07T06:00:00+00:00", True, date(2026, 12, 4)),
    ("2026-12-02T15:22:00+00:00", False, date(2026, 12, 2)),
    ("2026-12-03T20:01:00+00:00", True, date(2026, 12, 3)),
    ("2026-12-04T20:00:00+02:00", True, date(2026, 12, 4)),
])
def test_session_uses_copenhagen_calendar(start, scheduled, expected):
    assert run_session(datetime.fromisoformat(start), scheduled=scheduled) == expected


def test_updater_refuses_stale_market_data(monkeypatch):
    class StaleDatabase:
        def execute(self, query, params):
            assert params == [date(2026, 12, 4)]
            return self

        def fetchone(self):
            return (date(2026, 12, 3),)

        def close(self):
            pass

    outputs = {}
    monkeypatch.setattr(update_daily_free_float, "connect", StaleDatabase)
    monkeypatch.setattr(update_daily_free_float, "set_output", outputs.__setitem__)
    with pytest.raises(RuntimeError, match="market data are not available"):
        update_daily_free_float.update_daily(as_of=date(2026, 12, 4))
    assert outputs == {"snapshot_ready": "false", "status": "AWAITING_MARKET_DATA"}


def test_archiver_rejects_misaligned_snapshot(monkeypatch):
    day = date(2026, 12, 4)
    def analyze(*, as_of):
        assert as_of == day
        return dict(calculation_mode="forecast", period_id="test", methodology="test",
                    market_cutoff=day, free_float_date=date(2026, 12, 3))
    def must_not_save(_report):
        pytest.fail("A snapshot with mixed dates must not be archived")
    monkeypatch.setattr(archive_daily_forecast, "analyze_period", analyze)
    monkeypatch.setattr(archive_daily_forecast, "save_forecast", must_not_save)
    with pytest.raises(RuntimeError, match="must match the requested session"):
        archive_daily_forecast.main(as_of=day)


def test_nasdaq_request_end_date_matches_replay_session(monkeypatch, tmp_path):
    from src import fetch_nasdaq

    session = date(2026, 12, 4)
    seen = []

    class EmptyResponse:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return {}

    def fetch(url, **_kwargs):
        seen.append(url)
        return EmptyResponse()

    monkeypatch.setattr(fetch_nasdaq, "RAW_DIR", tmp_path)
    monkeypatch.setattr(fetch_nasdaq.requests, "get", fetch)
    result = fetch_nasdaq.download_share("DUMMY", "TX0000", session, as_of=session)
    assert result["status"] == "FAILED"
    assert len(seen) == 1
    assert "fromDate=2026-11-27&toDate=2026-12-04" in seen[0]


def test_forecast_sends_session_through_to_membership(monkeypatch):
    from src import projected_cutoff

    session = date(2026, 12, 4)
    seen = []

    class Database:
        def close(self):
            pass

    def membership(_con, _period, as_of=None):
        seen.append(as_of)
        raise RuntimeError("End of membership probe")

    for name in ("init", "latest_market_date", "latest_free_float_date",
                 "observed_market_days", "build_current_table"):
        monkeypatch.setattr(projected_cutoff, name, lambda *_a, **_kw: session)
    monkeypatch.setattr(projected_cutoff, "connect", Database)
    monkeypatch.setattr(projected_cutoff, "get_membership_context", membership)
    with pytest.raises(RuntimeError, match="End of membership probe"):
        projected_cutoff.build_forecast(as_of=session)
    assert seen == [session]


def test_explicit_replay_only_allows_latest_completed_session():
    saturday = datetime.fromisoformat("2026-12-05T13:00:00+00:00")
    assert run_session(saturday, replay=date(2026, 12, 4)) == date(2026, 12, 4)
    for disallowed in [date(2026, 12, 3), date(2026, 12, 5), date(2026, 12, 7)]:
        with pytest.raises(ValueError, match="latest completed"):
            run_session(saturday, replay=disallowed)
