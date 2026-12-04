"""Access subscriptions in a separate PostgreSQL database (never in market data)."""
import argparse
from contextlib import contextmanager
from email.headerregistry import Address
import hashlib
import hmac
import os
import re
import secrets
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from requests.certs import where as application_ca_bundle

SCHEMA = """
CREATE TABLE IF NOT EXISTS status_subscriptions (
    id UUID PRIMARY KEY, email TEXT NOT NULL, ticker TEXT NOT NULL,
    frequency TEXT NOT NULL CHECK (frequency IN ('daily','weekly')),
    confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(email,ticker)
);
CREATE TABLE IF NOT EXISTS status_pending (
    token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, ticker TEXT NOT NULL,
    frequency TEXT NOT NULL CHECK (frequency IN ('daily','weekly')),
    sent_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE(email,ticker)
);
CREATE TABLE IF NOT EXISTS status_confirm_quota (
    email_key TEXT NOT NULL, requested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS status_confirm_quota_time ON status_confirm_quota(requested_at);
CREATE TABLE IF NOT EXISTS status_deliveries (
    subscription_id UUID REFERENCES status_subscriptions(id) ON DELETE CASCADE,
    slot TEXT NOT NULL, started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    state TEXT NOT NULL DEFAULT 'reserved' CHECK (state IN ('reserved','accepted','uncertain')),
    PRIMARY KEY(subscription_id,slot)
);
"""
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


@contextmanager
def connection():
    uri = os.environ.get("C25_SUBSCRIPTIONS_DB", "")
    if not uri:
        raise ValueError("Abonnementsdatabase er ikke konfigureret.")
    # Apply the timeout inside the transaction so pooled endpoints do not
    # have to accept a libpq startup options parameter.
    params = conninfo_to_dict(uri)
    overrides = {}
    if params.get("sslmode") == "verify-full" and params.get("sslrootcert") == "system":
        # Use the app's public CA bundle rather than libpq's compiled-in path.
        overrides["sslrootcert"] = application_ca_bundle()
    with psycopg.connect(uri, connect_timeout=7, **overrides) as conn:
        conn.execute("SET LOCAL statement_timeout = '7s'")
        yield conn


def normalize_email(value):
    email = value.strip()
    if not email.isascii() or len(email) > 254 or not re.fullmatch(r"[^\s,<>@]+@[^\s,<>@]+", email):
        raise ValueError("Indtast én gyldig mailadresse.")
    addr = Address(addr_spec=email)
    if not addr.username or "." not in addr.domain:
        raise ValueError("Indtast én gyldig mailadresse.")
    return email.lower()


def base_url():
    value = os.environ.get("C25_SUBSCRIPTIONS_URL", "")
    raw = urlsplit(value)
    if (raw.scheme != "https" or not raw.hostname or raw.username or raw.password
            or raw.query or raw.fragment):
        raise ValueError("Kræver en fast, offentlig HTTPS-adresse til Predictoren.")
    return value


def link(key, token):
    return base_url() + "?" + urlencode({key: token})


def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def request_confirmation(email, ticker, frequency):
    email = normalize_email(email)
    if frequency not in {"daily", "weekly"} or not re.fullmatch(r"[A-Z0-9. &-]{1,24}", ticker):
        raise ValueError("Ugyldigt selskab eller frekvens.")
    token = secrets.token_urlsafe(32)
    email_key = signature_for("quota:" + email)
    with connection() as conn:
        with conn.cursor() as c:
            # One global, short DB lock serializes quota reservations, not SMTP.
            c.execute("SELECT pg_advisory_xact_lock(1568041172)")
            c.execute("DELETE FROM status_pending WHERE sent_at < now() - interval '24 hours'")
            c.execute("DELETE FROM status_confirm_quota WHERE requested_at < now() - interval '1 day'")
            recent = c.execute("""
                SELECT count(*) FILTER (WHERE requested_at > now() - interval '15 minutes'),
                       count(*) FILTER (WHERE email_key = %s AND requested_at > now() - interval '5 minutes')
                FROM status_confirm_quota
            """, (email_key,)).fetchone()
            if recent[0] >= 30 or recent[1] > 0:
                return None
            c.execute("INSERT INTO status_confirm_quota(email_key) VALUES (%s)", (email_key,))
            c.execute("""
                INSERT INTO status_pending (token_hash,email,ticker,frequency) VALUES (%s,%s,%s,%s)
                ON CONFLICT (email,ticker) DO UPDATE SET token_hash=excluded.token_hash,
                    frequency=excluded.frequency,sent_at=now()
            """, (digest(token), email, ticker, frequency))
    return email, token


def confirm(token):
    if not TOKEN.fullmatch(token):
        return False
    with connection() as conn:
        row = conn.execute("""
            DELETE FROM status_pending
            WHERE token_hash = %s AND sent_at >= now() - interval '24 hours'
            RETURNING email,ticker,frequency
        """, (digest(token),)).fetchone()
        if row is None:
            return False
        conn.execute("""
            INSERT INTO status_subscriptions (id,email,ticker,frequency)
            VALUES (%s,%s,%s,%s) ON CONFLICT (email,ticker)
            DO UPDATE SET frequency=excluded.frequency,confirmed_at=now()
        """, (uuid4(), *row))
        return True


def signature_for(message):
    secret = os.environ.get("C25_SUBSCRIPTIONS_SIGNING_KEY", "").encode()
    if len(secret) < 32:
        raise ValueError("Mangler sikker nøgle til afmeldingslink.")
    return hmac.digest(secret, message.encode(), "sha256").hex()


def unsubscribe_signature(sub_id):
    return signature_for("unsubscribe:" + str(sub_id))


def unsubscribe_link(sub_id):
    return link("c25_unsubscribe", str(sub_id) + "." + unsubscribe_signature(sub_id))


def unsubscribe(value):
    user_id, sep, signature = value.partition(".")
    if not sep or not re.fullmatch("[0-9a-f]{64}", signature):
        return False
    try:
        sub_id = UUID(user_id)
    except ValueError:
        return False
    if not hmac.compare_digest(signature, unsubscribe_signature(sub_id)):
        return False
    with connection() as conn:
        row = conn.execute("DELETE FROM status_subscriptions WHERE id = %s RETURNING email,ticker",
                           (sub_id,)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM status_pending WHERE email = %s AND ticker = %s", row)
        return True


def active():
    with connection() as conn:
        conn.execute("DELETE FROM status_pending WHERE sent_at < now() - interval '24 hours'")
        conn.execute("DELETE FROM status_confirm_quota WHERE requested_at < now() - interval '1 day'")
        conn.execute("DELETE FROM status_deliveries WHERE started_at < now() - interval '90 days'")
        return conn.execute("SELECT id,email,ticker,frequency FROM status_subscriptions ORDER BY id").fetchall()


def reserve(sub_id, slot, frequency):
    with connection() as conn:
        return conn.execute("""
            INSERT INTO status_deliveries(subscription_id,slot)
            SELECT id,%s FROM status_subscriptions WHERE id=%s AND frequency=%s
            ON CONFLICT DO NOTHING RETURNING subscription_id
        """, (slot, sub_id, frequency)).fetchone() is not None


def finish(sub_id, slot, accepted):
    with connection() as conn:
        conn.execute("UPDATE status_deliveries SET state=%s WHERE subscription_id=%s AND slot=%s",
                     ("accepted" if accepted else "uncertain", sub_id, slot))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--init-db", action="store_true")
    mode.add_argument("--check-db", action="store_true")
    args = parser.parse_args()
    if args.check_db:
        try:
            with connection() as conn:
                row = conn.execute(
                    "SELECT current_setting('statement_timeout'), "
                    "has_table_privilege(current_user, 'status_pending', 'SELECT,INSERT,UPDATE,DELETE')"
                ).fetchone()
            if row != ("7s", True):
                parser.exit(1, "Statusmail DB check: unexpected timeout or grants.\n")
        except (ValueError, psycopg.Error) as exc:
            err = str(exc).casefold()
            category = next((name for value, name in (
                ("resolve host", "dns"),
                ("unable to get local issuer", "tls-issuer"),
                ("hostname mismatch", "tls-hostname"),
                ("certificate verify failed", "tls-verification"),
                ("root certificate", "tls-roots"),
                ("certificate", "tls"),
                ("channel binding", "channel-binding"),
                ("password authentication", "authentication"),
                ("timed out", "network-timeout"),
                ("timeout expired", "network-timeout"),
                ("unsupported startup parameter", "startup-parameter"),
                ("connection refused", "connection-refused"),
                ("does not exist", "missing-schema"),
                ("permission denied", "permissions"),
            ) if value in err), "unclassified")
            parser.exit(1, f"Statusmail DB check: {type(exc).__name__} ({category}).\n")
        print("Statusmail DB check: OK (TLS connection, timeout, staging grants).")
        return
    with connection() as conn:
        conn.execute(SCHEMA)
    print("Abonnementstabeller klar.")


if __name__ == "__main__":
    main()
