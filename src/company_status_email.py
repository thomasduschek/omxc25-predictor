"""Generate an OMXC25 company status email from the read-only market database."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from email.headerregistry import Address
from email.message import EmailMessage
import json
import math
import os
from pathlib import Path
import smtplib
import ssl
import sys
from zoneinfo import ZoneInfo

import duckdb

from src.db import DB_PATH
from src.trading_calendar import trading_days

COPENHAGEN = ZoneInfo("Europe/Copenhagen")


def report_window(as_of, frequency):
    start = as_of if frequency == "daily" else as_of - timedelta(days=as_of.weekday())
    return start, trading_days(start, as_of)


def send_day(as_of, frequency):
    start = as_of - timedelta(days=as_of.weekday())
    sessions = trading_days(start, start + timedelta(days=6))
    return as_of in sessions and (frequency == "daily" or as_of == sessions[-1])


def forecast_at(con, as_of):
    row = con.execute("""
        SELECT payload FROM forecast_snapshots
        WHERE calculation_mode = 'forecast' AND market_cutoff = ?
        ORDER BY created_at DESC, snapshot_id DESC LIMIT 1
    """, [as_of]).fetchone()
    return json.loads(row[0]) if row else None


def number(value, decimals=0):
    if value is None or not math.isfinite(value):
        return "ikke tilgængelig"
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


def millions(value):
    return "ikke tilgængelig" if value is None or not math.isfinite(value) else f"{number(value / 1e6, 2)} mio."


def rank(value):
    return "ikke rangeret" if value is None else f"nr. {value}"


def build_report(con, ticker, as_of, frequency, *, require_fresh=False):
    company_row = con.execute("SELECT company FROM universe WHERE ticker = ?", [ticker]).fetchone()
    if not company_row:
        raise ValueError(f"Ukendt ticker: {ticker}")
    # Compact, single-line subject even if a source display name contains line breaks.
    company = " ".join((company_row[0] or ticker).split())
    start, sessions = report_window(as_of, frequency)
    if not sessions:
        raise ValueError("Ingen Nasdaq Copenhagen-handelsdage i perioden.")
    rows = con.execute("""
        SELECT date, volume, turnover FROM daily_market
        WHERE ticker = ? AND date IN (SELECT unnest(?::DATE[]))
        ORDER BY date
    """, [ticker, sessions]).fetchall()
    volumes = [v for _, v, _ in rows if v is not None and math.isfinite(v)]
    turnovers = [t for _, _, t in rows if t is not None and math.isfinite(t)]
    volume = sum(volumes) if volumes else None
    turnover = sum(turnovers) if turnovers else None
    forecast = forecast_at(con, as_of)
    if require_fresh and forecast is None:
        raise ValueError("Ingen forecast fra samme handelsdag; mailen er ikke sendt.")
    iso = as_of.isocalendar()
    when = f"{as_of:%d.%m.%Y}" if frequency == "daily" else f"uge {iso.week}, {iso.year}"
    subject = f"C25-status | {ticker} | {when}"
    lines = [
        f"{company} ({ticker})",
        f"Handel: {start:%d.%m.%Y} til {as_of:%d.%m.%Y}",
        f"Antal handlede aktier (registrerede): {number(volume)}",
        f"Handelsværdi (registrerede): {millions(turnover)}",
        f"Dækning: antal aktier {len(volumes)}/{len(sessions)} handelsdage; "
        f"handelsværdi {len(turnovers)}/{len(sessions)}.",
    ]
    if len(volumes) < len(sessions) or len(turnovers) < len(sessions):
        lines.append("Manglende rækker kan være handelsstille dage eller manglende data; de regnes ikke som nul i denne opgørelse.")
    if forecast is None:
        lines += ["", "Ingen arkiveret C25-prognose for denne dag; placering og model-runrates er ikke tilgængelige."]
    else:
        latest_ff = forecast.get("free_float_date")
        ff = con.execute("""
            SELECT market_cap_rank FROM free_float_snapshot
            WHERE ticker = ? AND as_of_date = try_cast(? AS DATE)
        """, [ticker, latest_ff]).fetchone()
        row = next((r for r in forecast["table"] if r["ticker"] == ticker), None)
        lines += [
            "",
            f"C25-prognose: {forecast['period_id']} · data til {as_of:%d.%m.%Y}"
            f" · {forecast['remaining_days']} handelsdage tilbage i referenceperioden.",
            f"Placering efter free-float-markedsværdi: {rank(ff[0] if ff else None)} (snapshot {latest_ff or 'ukendt'}).",
        ]
        if row is not None:
            current = row.get("current_liquidity_rank")
            projected = row.get("projected_liquidity_rank")
            required = row.get("required_future_avg")
            competitor = row.get("projected_cutoff_competitor") or "ikke angivet"
            lines += [
                f"Likviditetsplacering blandt modelkandidater: {rank(current)} nu, {rank(projected)} ved periodens udløb.",
                f"Handelsværdi i referenceperioden hidtil: {millions(row.get('accumulated_turnover'))}",
                f"Aktuel runrate i referenceperioden: {millions(row.get('avg_daily_turnover'))} pr. handelsdag.",
                f"Nødvendig runrate resten af perioden for Top 25: {millions(required)} pr. handelsdag (grænsekandidat: {competitor}).",
                f"Forventet samlet handelsværdi ved uændret tempo: {millions(row.get('projected_total_turnover'))}",
                "Den nødvendige runrate er et modelestimat ved uændret fremskrivning for de øvrige kandidater.",
            ]
        else:
            amount, days = con.execute("""
                SELECT SUM(turnover), count(turnover) FROM daily_market
                WHERE ticker = ? AND date BETWEEN ? AND ?
            """, [ticker, forecast["reference_start"], as_of]).fetchone()
            observed = amount / days if amount is not None and days else None
            lines += [
                "Aktien indgår ikke i denne C25-prognoses kandidatfelt. Derfor ingen likviditetsplacering eller Top 25-runrate.",
                f"Observeret handelsværdi pr. dag med data i referenceperioden: {millions(observed)} ({days} dage).",
            ]
    lines += ["", "Handelsværdier bruger den lagrede Nasdaq-enhed. Valutakoden gemmes ikke pr. række."]
    return subject, "\n".join(lines) + "\n"


def smtp_send(subject, body, env=None, smtp_cls=smtplib.SMTP_SSL, *, recipient_email=None):
    env = os.environ if env is None else env
    names = ("STATUS_SMTP_HOST", "STATUS_SMTP_USER", "STATUS_SMTP_PASSWORD", "STATUS_MAIL_FROM")
    recipient_email = recipient_email or env.get("STATUS_MAIL_TO")
    if not recipient_email or not all(env.get(k) for k in names):
        raise ValueError("Mailopsætning mangler; intet er sendt.")
    sender = Address(addr_spec=env["STATUS_MAIL_FROM"])
    recipient = Address(addr_spec=recipient_email)
    if not all(a.username and a.domain for a in (sender, recipient)):
        raise ValueError("Afsender og modtager skal være hver én gyldig mailadresse.")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtp_cls(env["STATUS_SMTP_HOST"], port=int(env.get("STATUS_SMTP_PORT", "465")),
                  timeout=20, context=ssl.create_default_context()) as client:
        client.login(env["STATUS_SMTP_USER"], env["STATUS_SMTP_PASSWORD"])
        client.send_message(msg, from_addr=sender.addr_spec, to_addrs=[recipient.addr_spec])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--ticker", required=True, help="En børsnoteret aktieklasse, fx BAVA eller NOVO B")
    parser.add_argument("--frequency", choices=("daily", "weekly"), default="daily")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Kun til historisk forhåndsvisning")
    parser.add_argument("--send", action="store_true", help="Send via konfigureret TLS-SMTP")
    args = parser.parse_args()
    today = datetime.now(COPENHAGEN).date()
    if args.send and args.as_of is not None:
        parser.error("--as-of kan ikke kombineres med --send")
    if args.send and not send_day(today, args.frequency):
        print("Ingen udsendelse: ikke en valideret udsendelsesdag.")
        return 0
    try:
        with duckdb.connect(str(args.db), read_only=True) as con:
            as_of = today if args.send else args.as_of or con.execute("SELECT max(date) FROM daily_market").fetchone()[0]
            if as_of is None:
                raise ValueError("Databasen indeholder ingen handelsdata.")
            subject, body = build_report(con, args.ticker.strip().upper(), as_of, args.frequency,
                                         require_fresh=args.send)
        if args.send:
            smtp_send(subject, body)
            print("Statusmail accepteret af SMTP.")
        else:
            print(f"Emne: {subject}\n\n{body}", end="")
        return 0
    except smtplib.SMTPException as exc:
        # SMTP response details can contain account names or recipient addresses.
        print(f"SMTP-afsendelse ikke bekræftet ({type(exc).__name__}); kontrollér leverandøren før gentagelse.", file=sys.stderr)
        return 1
    except (ValueError, duckdb.Error, OSError) as exc:
        print(f"Statusmail afbrudt ({type(exc).__name__})." if args.send else str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
