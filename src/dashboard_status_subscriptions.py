"""Self-service status email signup for the Predictor."""
import os
import smtplib

import psycopg
import streamlit as st

from src.status_mail_transport import send_mail, validate_configuration
from src.db import DB_PATH
import duckdb
from src.status_subscriptions import confirm, link, request_confirmation, unsubscribe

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
