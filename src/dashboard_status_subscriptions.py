"""Self-service status email signup for the Predictor."""
from datetime import datetime
import os
import smtplib

import psycopg
import streamlit as st

from src.status_mail_transport import send_mail, validate_configuration
from src.db import DB_PATH
import duckdb
from src.company_status_email import COPENHAGEN, build_report, send_day
from src.status_subscriptions import (
    confirm, connection, finish, link, request_confirmation, reserve, unsubscribe, unsubscribe_link,
)

CONFIRM = "c25_confirm"
UNSUBSCRIBE = "c25_unsubscribe"
GENERIC_SUCCESS = "Hvis anmodningen kan behandles, modtager du en mail med et bekræftelseslink."


def render_subscriptions():
    if os.environ.get("C25_SUBSCRIPTIONS_ENABLED") != "true":
        return

    params = st.query_params
    if CONFIRM in params or UNSUBSCRIBE in params:
        key = CONFIRM if CONFIRM in params else UNSUBSCRIBE
        st.title("Statusmail")
        token = params[key]
        confirmation = key == CONFIRM
        if not confirmation and _stage_recipient():
            # The first staging messages attached a literal newline marker to the URL.
            # Remove only that exact suffix; unsubscribe() still verifies the full HMAC.
            token = token.removesuffix(r"\n")
        action = "Bekræft tilmelding eller ændring" if confirmation else "Bekræft afmelding"
        st.write("Klik nedenfor for at gennemføre. Intet ændres, blot fordi linket er åbnet.")
        if st.button(action, type="primary"):
            try:
                ok = confirm(token) if confirmation else unsubscribe(token)
            except (ValueError, psycopg.Error):
                st.error("Kunne ikke gennemføre. Prøv igen senere.")
            else:
                del params[key]
                st.session_state["c25_subscription_notice"] = (
                    "Tilmelding eller ændring er bekræftet." if confirmation and ok else
                    "Abonnementet er afmeldt." if ok else
                    "Linket er udløbet, allerede brugt eller ugyldigt."
                )
                st.rerun()
        st.stop()

    notice = st.session_state.pop("c25_subscription_notice", None)
    if notice:
        st.info(notice)
    _render_stage_report()
    with st.sidebar.expander("Statusmail · tilmeld eller skift frekvens"):
        # No chart computation or database writes on form load.
        try:
            with duckdb.connect(str(DB_PATH), read_only=True) as db:
                rows = db.execute("SELECT ticker, company FROM universe ORDER BY ticker").fetchall()
        except (OSError, duckdb.Error):
            st.info("Tilmelding er midlertidigt utilgængelig.")
            return
        if not rows:
            return
        companies = {ticker: f"{company or ticker} ({ticker})" for ticker, company in rows}
        with st.form("c25_subscription", clear_on_submit=True):
            ticker = st.selectbox("Værdipapir", list(companies), format_func=companies.get)
            frequency = st.radio("Frekvens", ["weekly", "daily"],
                                 format_func={"daily": "Daglig", "weekly": "Ugentlig"}.get)
            email = st.text_input("Mailadresse", max_chars=254)
            st.caption("Du får først statusmails, når du har bekræftet. Du kan afmelde fra hver statusmail.")
            if not st.form_submit_button("Send bekræftelseslink"):
                return
        test_recipient = os.environ.get("C25_SUBSCRIPTIONS_TEST_RECIPIENT", "").strip().lower()
        if os.environ.get("C25_SUBSCRIPTIONS_STAGE") == "true" and (
            not test_recipient or email.strip().lower() != test_recipient
        ):
            st.info("Denne testside sender kun til den godkendte testadresse.")
            return
        try:
            validate_configuration(os.environ)
            requested = request_confirmation(email, ticker, frequency)
            if requested:
                recipient, token = requested
                cadence = "daglig" if frequency == "daily" else "ugentlig"
                body = (f"Bekræft {cadence} C25-status for {ticker}:\n\n"
                        f"{link(CONFIRM, token)}\n\nLinket udløber efter 24 timer. "
                        "Hvis du ikke har bedt om dette, kan du ignorere mailen.")
                send_mail("Bekræft din C25-statusmail", body, recipient_email=recipient)
        except (psycopg.Error, smtplib.SMTPException, OSError):
            st.error("Mail kunne ikke bekræftes af afsenderen. Prøv igen senere.")
        except ValueError:
            st.error("Kontrollér mailadressen, eller prøv igen senere.")
        else:
            st.success(GENERIC_SUCCESS)

# The pilot is deliberately excluded from production and from scheduled sends.
_STAGE_HOST = "omxc25-statusmail-test.onrender.com"
_STAGE_DAY_SLOT = "staging:manual-status-report-v1"
_STAGE_WEEK_SLOT = "staging:manual-weekly-report-v1"


def _stage_recipient():
    if (
        os.environ.get("RENDER_EXTERNAL_HOSTNAME") != _STAGE_HOST
        or os.environ.get("C25_SUBSCRIPTIONS_STAGE") != "true"
        or os.environ.get("C25_SUBSCRIPTIONS_ENABLED") != "true"
    ):
        return ""
    return os.environ.get("C25_SUBSCRIPTIONS_TEST_RECIPIENT", "").strip().lower()


def _stage_report(recipient):
    # Inspect only the designated recipient's confirmed test subscription.
    with connection() as conn:
        subscriptions = conn.execute(
            "SELECT id, ticker, frequency FROM status_subscriptions WHERE lower(email) = %s LIMIT 2",
            (recipient,),
        ).fetchall()
    if len(subscriptions) != 1:
        return None
    sub_id, ticker, frequency = subscriptions[0]
    with duckdb.connect(str(DB_PATH), read_only=True) as db:
        dates = db.execute("""
            SELECT DISTINCT f.market_cutoff FROM forecast_snapshots f
            JOIN daily_market m ON m.date = f.market_cutoff AND m.ticker = ?
            WHERE f.calculation_mode = 'forecast' AND f.market_cutoff <= ?
            ORDER BY f.market_cutoff DESC LIMIT 25
        """, [ticker, datetime.now(COPENHAGEN).date()]).fetchall()
        as_of = next((day for (day,) in dates if send_day(day, frequency)), None)
        partial_week = as_of is None and frequency == "weekly" and bool(dates)
        if partial_week:
            # Staging can carry a frozen snapshot taken before the last trading day.
            as_of = dates[0][0]
        if as_of is None:
            raise ValueError("Ingen afsluttet periode med både handelstal og en arkiveret prognose.")
        subject, body = build_report(db, ticker, as_of, frequency, require_fresh=True)
    prefix = "Test | Uge til dato | " if partial_week else "Test | "
    if partial_week:
        body = "Test af ugeformatet med tal til dato. Ugen er ikke afsluttet i testdata.\n\n" + body
    return sub_id, frequency, as_of, prefix + subject, body


def _stage_send(recipient, report):
    if not recipient or recipient != _stage_recipient():
        raise ValueError("Testafsendelse er slået fra.")
    sub_id, frequency, _, subject, body = report
    slot = _STAGE_WEEK_SLOT if frequency == "weekly" else _STAGE_DAY_SLOT
    validate_configuration(os.environ)
    body += (
        "\nEngangstest fra Predictorens testside. Faste udsendelser er ikke slået til.\n"
        "Ændr frekvens ved at vælge samme aktie og mailadresse på Predictoren og bekræfte igen.\n"
        f"Afmeld: {unsubscribe_link(sub_id)}\n"
    )
    if not reserve(sub_id, slot, frequency):
        return "already_reserved"
    try:
        send_mail(subject, body, recipient_email=recipient)
    except (smtplib.SMTPException, OSError, ValueError):
        finish(sub_id, slot, False)
        return "uncertain"
    finish(sub_id, slot, True)
    return "accepted"


def _render_stage_report():
    recipient = _stage_recipient()
    if not recipient:
        return
    with st.sidebar.expander("Statusmail · send én testmail"):
        st.caption("Send én rapport pr. frekvens med de seneste tilgængelige testdata. Kun til testadressen. Ingen faste udsendelser.")
        try:
            report = _stage_report(recipient)
            if report is None:
                st.info("Testen kræver præcis én bekræftet tilmelding til testadressen.")
                return
            sub_id, frequency, as_of, subject, body = report
            st.write(subject)
            st.text(body)
            st.caption("Mailen indeholder også et link til afmelding.")
            if not st.button("Send én testmail", key=f"stage-status:{sub_id}:{frequency}:{as_of}"):
                return
            result = _stage_send(recipient, report)
        except (duckdb.Error, psycopg.Error, OSError, ValueError):
            st.error("Kunne ikke gennemføre testen. Prøv ikke igen, hvis mailen allerede er kommet.")
            return
        if result == "accepted":
            st.success("Mailen er accepteret af afsenderen. Tjek din indbakke.")
        elif result == "uncertain":
            st.warning("Det kunne ikke bekræftes, at afsenderen accepterede mailen. Der sendes ikke igen automatisk.")
        else:
            st.info("Testmailen er allerede forsøgt sendt, eller tilmeldingen er ændret.")
