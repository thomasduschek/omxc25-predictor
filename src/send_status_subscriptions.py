"""Send opted-in C25 status emails. The default is disabled preview."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import smtplib
import sys

import duckdb
import psycopg

from src.company_status_email import COPENHAGEN, build_report, send_day, smtp_send
from src.db import DB_PATH
from src.status_subscriptions import active, base_url, finish, reserve, signature_for, unsubscribe_link


def dispatch(con, day, *, send=False, transport=smtp_send):
    due, accepted, uncertain = 0, 0, 0
    reports = {}
    subscriptions = active()
    for sub_id, email, ticker, frequency in subscriptions:
        if not send_day(day, frequency):
            continue
        key = ticker, frequency
        if key not in reports:
            reports[key] = build_report(con, ticker, day, frequency, require_fresh=True)
        due += 1
    if not send:
        return due, accepted, uncertain

    for sub_id, email, ticker, frequency in subscriptions:
        key = ticker, frequency
        if key not in reports:
            continue
        year, week, _ = day.isocalendar()
        slot = f"weekly:{year}-W{week:02d}" if frequency == "weekly" else f"daily:{day.isoformat()}"
        if not reserve(sub_id, slot, frequency):
            continue
        subject, body = reports[key]
        body += (
            "\nÆndr frekvens ved at vælge samme aktie og mailadresse på Predictoren og bekræfte igen.\n"
            f"Afmeld: {unsubscribe_link(sub_id)}\n"
        )
        try:
            transport(subject, body, recipient_email=email)
        except (smtplib.SMTPException, OSError, ValueError):
            # A timeout can follow SMTP acceptance. Never retry a reserved slot automatically.
            uncertain += 1
            finish(sub_id, slot, False)
        else:
            accepted += 1
            finish(sub_id, slot, True)
    return due, accepted, uncertain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    if args.send and os.environ.get("C25_SUBSCRIPTIONS_ENABLED") != "true":
        parser.error("Udsendelse er deaktiveret.")
    try:
        if args.send:
            base_url()
            signature_for("test-configuration")
            mandatory = ("STATUS_SMTP_HOST", "STATUS_SMTP_USER", "STATUS_SMTP_PASSWORD", "STATUS_MAIL_FROM")
            if not all(os.environ.get(k) for k in mandatory):
                raise ValueError("Mailopsætning mangler.")
        day = datetime.now(COPENHAGEN).date()
        if not send_day(day, "daily"):
            print("Ingen handel i dag; der sendes ikke.")
            return 0
        with duckdb.connect(str(args.db), read_only=True) as db:
            due, accepted, uncertain = dispatch(db, day, send=args.send)
        print(f"Forfalder: {due}. Accepteret af SMTP: {accepted}. Usikre: {uncertain}.")
        return int(bool(uncertain))
    except (duckdb.Error, psycopg.Error, ValueError, OSError) as exc:
        # Never include PII, links, or DSNs in GitHub logs.
        print(f"Statusudsendelse afbrudt ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
