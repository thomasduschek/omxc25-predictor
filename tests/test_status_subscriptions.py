from datetime import date
import os
from pathlib import Path
import smtplib
from urllib.parse import parse_qs, urlsplit

import duckdb
import pytest
from streamlit.testing.v1 import AppTest

from src import dashboard_status_subscriptions as dashboard
from src import send_status_subscriptions as sender
from src import status_subscriptions as store


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("C25_SUBSCRIPTIONS_ENABLED", "true")
    monkeypatch.setenv("C25_SUBSCRIPTIONS_URL", "https://predictor.example.test/")
    monkeypatch.setenv("C25_SUBSCRIPTIONS_SIGNING_KEY", "not-a-live-key-for-tests-only-0123456789")


def test_dashboard_signup_has_both_frequencies_and_produces_confirmation(settings, monkeypatch):
    monkeypatch.setattr(dashboard, "DB_PATH", Path("db/omxc25.duckdb").resolve())
    captured = []
    calls = []

    def signup(email, ticker, frequency):
        calls.append((email, ticker, frequency))
        return email, "T" * 43

    monkeypatch.setattr(dashboard, "request_confirmation", signup)
    monkeypatch.setattr(dashboard, "validate_configuration", lambda env: "resend")
    monkeypatch.setattr(dashboard, "send_mail", lambda s,b,**k: captured.append((s,b,k)))
    at = AppTest.from_string("from src.dashboard_status_subscriptions import render_subscriptions\nrender_subscriptions()").run()
    assert not at.exception
    assert at.sidebar.radio[0].options == ["Ugentlig", "Daglig"]
    at.sidebar.selectbox[0].set_value("BAVA")
    at.sidebar.radio[0].set_value("daily")
    at.sidebar.text_input[0].set_value("owner@example.test")
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert calls == [("owner@example.test", "BAVA", "daily")]
    assert "https://predictor.example.test/?c25_confirm=" in captured[0][1]
    assert captured[0][2]["recipient_email"] == "owner@example.test"


def test_confirmation_links_require_explicit_click(settings, monkeypatch):
    received=[]
    monkeypatch.setattr(dashboard, "confirm", lambda token: received.append(token) or True)
    at = AppTest.from_string("from src.dashboard_status_subscriptions import render_subscriptions\nrender_subscriptions()")
    token = "T" * 43
    at.query_params["c25_confirm"] = token
    at.run()
    assert not at.exception and not received
    at.button[0].click().run()
    assert not at.exception and received == [token]
    assert "c25_confirm" not in at.query_params


def test_preview_does_not_reserve_or_send(monkeypatch, settings):
    from uuid import uuid4
    sub_id = uuid4()
    monkeypatch.setattr(sender, "active", lambda: [(sub_id,"e@example.test","BAVA","weekly")])
    monkeypatch.setattr(sender, "reserve", lambda *_: pytest.fail("Preview must not reserve"))
    with duckdb.connect("db/omxc25.duckdb", read_only=True) as db:
        # Weekly mail isn't due on this Thursday.
        assert sender.dispatch(db, date(2026,12,3)) == (0,0,0)


def test_postgres_opt_in_frequency_and_delivery_idempotency(settings, monkeypatch, postgres_for_test):
    with store.connection() as conn:
        conn.execute(store.SCHEMA)
    email, token = store.request_confirmation("person@example.test", "BAVA", "weekly")
    assert email == "person@example.test"
    assert not store.active()
    assert store.confirm(token)
    assert not store.confirm(token)
    assert store.request_confirmation(email,"BAVA","daily") is None
    with store.connection() as conn:
        conn.execute("UPDATE status_confirm_quota SET requested_at = now() - interval '6 minutes'")
    _, new = store.request_confirmation(email,"BAVA","daily")
    assert store.active()[0][-1] == "weekly"
    assert store.confirm(new)
    sub_id, *_ = store.active()[0]
    assert store.active()[0][-1] == "daily"
    captured = []
    def unreliable(subject, body, *, recipient_email):
        captured.append((body, recipient_email))
        raise smtplib.SMTPServerDisconnected("mock failure")
    with duckdb.connect("db/omxc25.duckdb", read_only=True) as db:
        assert sender.dispatch(db,date(2026,12,3),send=True,transport=unreliable) == (1,0,1)
        assert sender.dispatch(db,date(2026,12,3),send=True,transport=unreliable) == (1,0,0)
    assert len(captured) == 1
    url = store.unsubscribe_link(sub_id)
    unsubscribe_token = parse_qs(urlsplit(url).query)["c25_unsubscribe"][0]
    assert not store.unsubscribe(unsubscribe_token + "0")
    assert store.unsubscribe(unsubscribe_token)
    assert not store.active()
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM status_deliveries").fetchone()[0] in (0,"0")


@pytest.fixture
def postgres_for_test(monkeypatch):
    # This fixture requires an isolated, empty test database. Never point it at production.
    dsn = os.environ.get("C25_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set C25_TEST_POSTGRES_DSN to an empty test database for integration testing.")
    monkeypatch.setenv("C25_SUBSCRIPTIONS_DB", dsn)
    with store.connection() as conn:
        tables = conn.execute("""SELECT count(*) FROM information_schema.tables
                                 WHERE table_schema=current_schema() AND table_name LIKE 'status_%'""").fetchone()[0]
        if tables:
            pytest.fail("Integration tests need an empty test schema.")
