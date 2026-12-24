"""Outgoing messages: Telegram, Slack, Discord, email."""
import logging
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

import httpx

from ..db import SessionLocal
from . import settings

log = logging.getLogger("crosslab.notify")
_pool = ThreadPoolExecutor(4, thread_name_prefix="notify")
RANK = {"info": 0, "warning": 1, "critical": 2}
ICON = {"info": "ℹ️", "warning": "⚠️", "critical": "🚨"}


def _telegram(c, text):
    for chat in settings.ids(c.chat_ids):
        r = httpx.post(f"https://api.telegram.org/bot{c.token}/sendMessage", json={"chat_id": chat, "text": text[:4000]}, timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"Telegram answered {r.status_code}: {r.json().get('description', '')}")


def _webhook(url, body):
    r = httpx.post(url, json=body, timeout=15)
    if r.status_code >= 300:
        raise RuntimeError(f"Webhook answered {r.status_code}")


def _email(c, text, files=(), to=""):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = text.splitlines()[0][:150], c.sender or c.username, ", ".join(sorted(settings.ids(to or c.recipients)))
    msg.set_content(text)
    for name, data, mime in files:
        msg.add_attachment(data, maintype=mime.split("/")[0], subtype=mime.split("/")[1], filename=name)
    ctx = ssl.create_default_context()
    with (smtplib.SMTP_SSL(c.host, c.port, timeout=20, context=ctx) if c.security == "ssl" else smtplib.SMTP(c.host, c.port, timeout=20)) as s:
        if c.security == "starttls":
            s.starttls(context=ctx)
        if c.username:
            s.login(c.username, c.password)
        s.send_message(msg)


SENDERS = {
    "telegram": _telegram,
    "slack": lambda c, t: _webhook(c.webhook_url, {"text": t}),
    "discord": lambda c, t: _webhook(c.webhook_url, {"content": t[:1900], "allowed_mentions": {"parse": []}}),
    "email": _email,
}


def _safe_error(e: Exception, c) -> str:
    """httpx puts the URL in its messages, and these URLs hold tokens."""
    text = str(e) or type(e).__name__
    for field in ("token", "webhook_url", "password"):
        secret = getattr(c, field, "")
        if secret:
            text = text.replace(secret, "***")
    return text


def send_one(channel: str, text: str) -> None:
    """Raises RuntimeError with a message safe to show."""
    with SessionLocal() as db:
        c = settings.get(db, channel)
    try:
        SENDERS[channel](c, text)
    except Exception as e:
        raise RuntimeError(_safe_error(e, c)) from None


def send_files(text: str, files: list[tuple[str, bytes, str]], to: str = "") -> None:
    """By email, to the given people or else to those who get the alerts. Raises RuntimeError like send_one."""
    with SessionLocal() as db:
        c = settings.get(db, "email")
    if not c.enabled:
        raise RuntimeError("Email is not set up")
    try:
        _email(c, text, files, to)
    except Exception as e:
        raise RuntimeError(_safe_error(e, c)) from None


def _broadcast(text: str, severity: str) -> None:
    with SessionLocal() as db:
        if RANK[severity] < RANK[settings.get(db, "notify").min_severity]:
            return
        channels = [c for c in SENDERS if settings.get(db, c).enabled]
    for c in channels:
        try:
            send_one(c, text)
        except RuntimeError as e:
            log.warning("%s notification failed: %s", c, e)


def broadcast(title: str, message: str, severity: str = "info") -> None:
    _pool.submit(_broadcast, f"{ICON[severity]} {title}\n{message}".strip(), severity)
