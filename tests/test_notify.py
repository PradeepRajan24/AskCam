import ssl

import pytest

from vs.notify import send

SID = "AC" + "0" * 32


def test_slack_and_whatsapp_messages_go_to_their_services():
    posted = []

    class Ok:
        def raise_for_status(self):
            pass

    def post(url, **kwargs):
        posted.append((url, kwargs))
        return Ok()

    send("slack", {"webhook": "https://hooks.slack.com/services/x"}, "hello", post=post)
    send("whatsapp", {"sid": SID, "token": "t", "from": "+14155238886", "to": "+910000000000"}, "hello", post=post)
    assert posted[0] == ("https://hooks.slack.com/services/x", {"json": {"text": "hello"}, "timeout": 10})
    url, kwargs = posted[1]
    assert url == f"https://api.twilio.com/2010-04-01/Accounts/{SID}/Messages.json" and kwargs["auth"] == (SID, "t")
    assert kwargs["data"] == {"From": "whatsapp:+14155238886", "To": "whatsapp:+910000000000", "Body": "hello"}


@pytest.mark.parametrize("port, secured", [("465", ["checked"]), ("587", ["starttls"])], ids=["tls_from_the_start", "starttls"])
def test_email_is_sent_only_over_an_encrypted_connection(port, secured):
    done = []

    class Server:
        def __init__(self, host, port, timeout, context=None):
            done.append(host)
            if context:
                assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
                done.append("checked")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, context):
            done.append("starttls")

        def login(self, user, password):
            done.append("login")

        def send_message(self, message):
            done.append(message["To"])

    config = {"host": "smtp.example.com", "port": port, "user": "u", "password": "p", "from": "a@example.com", "to": "b@example.com"}
    send("email", config, "hello", smtp=Server, smtp_tls=Server)
    assert done == ["smtp.example.com", *secured, "login", "b@example.com"]
