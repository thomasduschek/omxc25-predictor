from datetime import date
import json
import ssl

import duckdb
import pytest

from src.company_status_email import build_report, send_day, smtp_send


@pytest.fixture
def con():
    c = duckdb.connect()
    c.execute("""
        CREATE TABLE universe (ticker VARCHAR, company VARCHAR);
        INSERT INTO universe VALUES ('X','Eksempel'),('Y','Udenfor');
        CREATE TABLE daily_market (date DATE,ticker VARCHAR,volume DOUBLE,turnover DOUBLE);
        INSERT INTO daily_market VALUES
          ('2026-11-30','X',150,10000000), ('2026-12-04','X',200,20000000),
          ('2026-12-04','Y',55,1000000), ('2026-12-05','X',999,999999999);
        CREATE TABLE free_float_snapshot (as_of_date DATE,ticker VARCHAR,market_cap_rank INTEGER);
        INSERT INTO free_float_snapshot VALUES ('2026-12-04','X',32),('2026-12-04','Y',37);
        CREATE TABLE forecast_snapshots (snapshot_id VARCHAR,created_at TIMESTAMP,calculation_mode VARCHAR,market_cutoff DATE,payload JSON);
    """)
    payload = json.dumps({
        "period_id": "2027-06", "remaining_days": 98,
        "reference_start": "2026-11-01", "free_float_date": "2026-12-04",
        "table": [{
            "ticker": "X", "current_liquidity_rank": 25, "projected_liquidity_rank": 26,
            "accumulated_turnover": 400000000, "avg_daily_turnover": 40000000,
            "required_future_avg": 50000000, "projected_cutoff_competitor": "Z",
            "projected_total_turnover": 4400000000
        }]
    })
    c.execute("INSERT INTO forecast_snapshots VALUES ('id',now(),'forecast','2026-12-04',?)", [payload])
    yield c
    c.close()


def test_daily_and_weekly_distinguish_totals_and_ranks(con):
    day = date(2026, 12, 4)
    _, daily = build_report(con, "X", day, "daily", require_fresh=True)
    subject, weekly = build_report(con, "X", day, "weekly", require_fresh=True)
    assert subject.endswith("uge 49, 2026")
    assert "(registrerede): 200" in daily
    assert "(registrerede): 350" in weekly
    assert "30,00 mio." in weekly
    assert "2/5 handelsdage" in weekly
    assert "nr. 32" in weekly and "nr. 25 nu, nr. 26" in weekly
    assert "50,00 mio. pr. handelsdag" in weekly


def test_outside_candidate_and_unavailable_fresh_forecast(con):
    _, body = build_report(con, "Y", date(2026, 12, 4), "daily")
    assert "nr. 37" in body and "ingen likviditetsplacering" in body
    with pytest.raises(ValueError, match="samme handelsdag"):
        build_report(con, "Y", date(2026, 12, 3), "daily", require_fresh=True)
    _, preview = build_report(con, "Y", date(2026, 12, 3), "daily")
    assert "ikke tilgængelig" in preview and "Ingen arkiveret" in preview


def test_calendar_handles_good_friday():
    assert not send_day(date(2026, 4, 3), "daily")
    assert send_day(date(2026, 4, 1), "weekly")  # Maundy Thursday and Good Friday closed
    assert not send_day(date(2026, 12, 3), "weekly")
    assert send_day(date(2026, 12, 4), "weekly")


def test_smtp_contract_uses_tls_single_recipient():
    calls = []

    class Fake:
        def __init__(self, host, port, timeout, context):
            assert host == "mail.example.test" and port == 465
            assert context.verify_mode == ssl.CERT_REQUIRED

        def __enter__(self):
            return self

        def __exit__(self, *exc): pass

        def login(self, user, password):
            assert (user, password) == ("fake", "not-a-secret")

        def send_message(self, message, *, from_addr, to_addrs):
            calls.append((message["Subject"], message.get_content(), from_addr, to_addrs))

    env = {"STATUS_SMTP_HOST": "mail.example.test", "STATUS_SMTP_USER": "fake",
           "STATUS_SMTP_PASSWORD": "not-a-secret", "STATUS_MAIL_FROM": "test@example.test",
           "STATUS_MAIL_TO": "recipient@example.test"}
    smtp_send("Status", "Rapport", env, Fake)
    assert calls == [("Status", "Rapport\n", "test@example.test", ["recipient@example.test"])]
    with pytest.raises(ValueError):
        smtp_send("Status", "Rapport", {}, Fake)
