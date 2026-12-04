import pytest
import requests

from src.status_mail_transport import RESEND_URL, send_mail


ENV = {"STATUS_MAIL_TRANSPORT": "resend", "STATUS_RESEND_API_KEY": "fake-secret",
       "STATUS_MAIL_FROM": "c25@news.example.test"}


def test_https_payload_has_one_recipient_and_no_redirects():
    def post(url, **values):
        assert url == RESEND_URL
        assert values["allow_redirects"] is False
        assert values["headers"]["Authorization"] == "Bearer fake-secret"
        assert values["json"] == {"from":"c25@news.example.test",
                                  "to":["alice@example.test"],"subject":"Status","text":"Tekst"}
        class Result:
            status_code = 200
            def json(self):
                return {"id": "test-provider-id"}
        return Result()
    send_mail("Status", "Tekst", recipient_email="alice@example.test", env=ENV, post=post)


def test_failed_transport_does_not_expose_provider_payload():
    def post(*args, **kwargs):
        raise requests.ConnectionError("fake-secret alice@example.test")
    with pytest.raises(OSError, match="bekræftede ikke") as failure:
        send_mail("Status", "Tekst", recipient_email="alice@example.test", env=ENV, post=post)
    assert "fake-secret" not in str(failure.value)
    assert "alice@example.test" not in str(failure.value)
