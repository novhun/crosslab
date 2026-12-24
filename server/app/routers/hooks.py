"""Slack slash commands and Discord interactions. Both need this server to be reachable from the internet
through HTTPS (a reverse proxy or tunnel to these two paths only); Telegram does not."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..db import SessionLocal
from ..services import settings
from ..services.bot import run_command

router = APIRouter(prefix="/hooks")


def _config(channel):
    with SessionLocal() as db:
        c = settings.get(db, channel)
    if not c.enabled:
        raise HTTPException(404, "Not found")
    return c


def _fresh(ts: str) -> bool:
    return ts.isdigit() and abs(time.time() - int(ts)) < 300


@router.post("/slack")
async def slack(request: Request):
    """Slash command /crosslab, for example: /crosslab block 192.168.1.50"""
    c, body, ts = await run_in_threadpool(_config, "slack"), await request.body(), request.headers.get("x-slack-request-timestamp", "")
    want = "v0=" + hmac.new(c.signing_secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    if not c.signing_secret or not _fresh(ts) or not hmac.compare_digest(want.encode(), request.headers.get("x-slack-signature", "").encode()):
        raise HTTPException(401, "Bad signature")
    form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
    reply = await run_in_threadpool(run_command, "slack", form.get("user_id", ""), form.get("user_name", ""), form.get("text", "help"))
    return {"response_type": "ephemeral", "text": reply}


@router.post("/discord")
async def discord(request: Request):
    """Application command /crosslab with one text option."""
    c, body, ts = await run_in_threadpool(_config, "discord"), await request.body(), request.headers.get("x-signature-timestamp", "")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(c.public_key)).verify(bytes.fromhex(request.headers.get("x-signature-ed25519", "")), ts.encode() + body)
    except (InvalidSignature, ValueError):
        raise HTTPException(401, "Bad signature")
    if not _fresh(ts):
        raise HTTPException(401, "Bad signature")
    data = json.loads(body)
    if data.get("type") == 1:
        return {"type": 1}
    user = (data.get("member") or {}).get("user") or data.get("user") or {}
    options = (data.get("data") or {}).get("options") or []
    text = str(options[0].get("value", "help")) if options else "help"
    reply = await run_in_threadpool(run_command, "discord", str(user.get("id", "")), user.get("username", ""), text)
    return {"type": 4, "data": {"content": reply[:1900], "flags": 64, "allowed_mentions": {"parse": []}}}
