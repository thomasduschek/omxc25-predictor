"""Private mail transport for confirmed subscriptions and verification links."""
from email.headerregistry import Address
import os

import requests

from src.company_status_email import smtp_send

RESEND_URL = "https://api.resend.com/emails"


def validate_configuration(env):
    mode = env.get("STATUS_MAIL_TRANSPORT", "smtp")
    if mode == "resend":
        keys = ("STATUS_RESEND_API_KEY", "STATUS_MAIL_FROM")
    elif mode == "smtp":
        keys = ("STATUS_SMTP_HOST", "STATUS_SMTP_USER", "STATUS_SMTP_PASSWORD", "STATUS_MAIL_FROM")
    else:
        raise ValueError("Ukendt mailtransport.")
    if not all(env.get(k) for k in keys):
        raise ValueError("Mailopsætning mangler.")
    address(env["STATUS_MAIL_FROM"])
    return mode


def address(value):
    out = Address(addr_spec=value)
    if not out.username or not out.domain:
        raise ValueError("Kræver én mailadresse.")
    return out.addr_spec


def send_mail(subject, body, *, recipient_email, env=None, post=None):
    env = os.environ if env is None else env
    transport = validate_configuration(env)
    if transport == "smtp":
        smtp_send(subject, body, env=env, recipient_email=recipient_email)
        return
    post = requests.post if post is None else post
    try:
        response = post(
            RESEND_URL,
            headers={"Authorization": "Bearer " + env["STATUS_RESEND_API_KEY"]},
            json={
                "from": address(env["STATUS_MAIL_FROM"]),
                "to": [address(recipient_email)],
                "subject": subject,
                "text": body,
            },
            timeout=15,
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300 or not response.json().get("id"):
            raise OSError("Mailudbyderen bekræftede ikke afsendelsen.")
    except (requests.RequestException, ValueError, AttributeError) as exc:
        # Never pass provider response bodies, recipient names, or tokens upstream.
        raise OSError("Mailudbyderen bekræftede ikke afsendelsen.") from None
