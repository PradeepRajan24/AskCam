"""Sending a short message to Slack, email or WhatsApp. What is sent leaves this Mac."""
import re
import smtplib
import ssl
from email.message import EmailMessage

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool

from vs.store import Store

FIELDS = {"slack": ("webhook",), "email": ("host", "port", "user", "password", "from", "to"),
          "whatsapp": ("sid", "token", "from", "to")}
SECRET = {"webhook", "password", "token"}
PHONE = re.compile(r"\+\d{8,15}")
LONGEST = 1500  # characters; WhatsApp takes no more


def send(channel: str, config: dict, text: str, post=httpx.post, smtp=smtplib.SMTP, smtp_tls=smtplib.SMTP_SSL) -> None:
    if channel == "slack":
        post(config["webhook"], json={"text": text}, timeout=10).raise_for_status()
    elif channel == "whatsapp":  # through Twilio
        url = f"https://api.twilio.com/2010-04-01/Accounts/{config['sid']}/Messages.json"
        data = {"From": f"whatsapp:{config['from']}", "To": f"whatsapp:{config['to']}", "Body": text[:LONGEST]}
        post(url, data=data, auth=(config["sid"], config["token"]), timeout=10).raise_for_status()
    else:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = config["from"], config["to"], "Video search"
        message.set_content(text)
        direct = config["port"] == "465"  # encrypted from the start; other ports switch over with STARTTLS
        context = ssl.create_default_context()  # without it SMTP_SSL does not check the server's certificate
        secure = {"context": context} if direct else {}
        with (smtp_tls if direct else smtp)(config["host"], int(config["port"]), timeout=15, **secure) as server:
            if not direct:
                server.starttls(context=context)
            server.login(config["user"], config["password"])
            server.send_message(message)


def why(error: Exception) -> str:
    """What went wrong, without the address, which can hold a secret."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"the service answered {error.response.status_code}"
    return type(error).__name__


def _wrong(channel: str, config: dict) -> str:
    if missing := [f for f in FIELDS[channel] if not config.get(f)]:
        return f"Fill in {', '.join(missing)}."
    if channel == "slack" and not config["webhook"].startswith("https://hooks.slack.com/"):
        return "A Slack webhook starts with https://hooks.slack.com/"
    if channel == "whatsapp" and not (re.fullmatch(r"AC[0-9a-fA-F]{32}", config["sid"])
                                      and PHONE.fullmatch(config["from"]) and PHONE.fullmatch(config["to"])):
        return "The account SID starts with AC, and numbers look like +919876543210."
    if channel == "email" and not (config["port"].isdigit() and "@" in config["to"] and "@" in config["from"]):
        return "Check the port and the two addresses."
    return ""


def add_notify_routes(app: FastAPI, store: Store, on_first_channel) -> None:
    app.state.send = send
    app.state.send_error = ""

    def known(channel: str) -> None:
        if channel not in FIELDS:
            raise HTTPException(404, "No such channel")

    @app.get("/notify")
    async def settings():
        saved = store.setting("notify") or {}
        return {"error": app.state.send_error, "channels": {
            name: {"set": name in saved,
                   "fields": {f: saved.get(name, {}).get(f, "") for f in fields if f not in SECRET}}
            for name, fields in FIELDS.items()}}

    @app.put("/notify/{channel}")
    async def save(channel: str, body: dict[str, str]):
        known(channel)
        saved = store.setting("notify") or {}
        old = saved.get(channel, {})
        config = {f: body.get(f, "").strip() or old.get(f, "") for f in FIELDS[channel]}  # blank keeps the secret
        if wrong := _wrong(channel, config):
            raise HTTPException(400, wrong)
        if not saved:
            await on_first_channel()  # what is already there is not news
        store.save_setting("notify", saved | {channel: config})
        return {}

    @app.delete("/notify/{channel}")
    async def forget(channel: str):
        known(channel)
        saved = store.setting("notify") or {}
        store.save_setting("notify", {k: v for k, v in saved.items() if k != channel})
        return {}

    @app.post("/notify/{channel}/test")
    async def test(channel: str):
        known(channel)
        config = (store.setting("notify") or {}).get(channel)
        if not config:
            raise HTTPException(400, "Save the settings first.")
        try:
            await run_in_threadpool(app.state.send, channel, config, "Video search: this is a test message.")
        except Exception as error:
            raise HTTPException(502, f"Not sent: {why(error)}.") from error
        return {}
