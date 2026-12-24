"""What the person at the machine reads. The server sends these in the chosen language with the policy (its
langs/<language>/agent.json); the English here is for the time before that, and the second line of each message."""
from __future__ import annotations

import html
import re

EN = {
    "isolated": "This computer was cut off the network. Please contact IT.",
    "released": "The network is connected again.",
    "app_blocked": "{app}: this app is not allowed at this time.",
    "shutdown_minutes": "This computer shuts down in {n} minutes. Please save your work.",
    "shutdown_seconds": "This computer will shut down in {n} seconds. Please save your work.",
    "restart_seconds": "This computer will restart in {n} seconds. Please save your work.",
    "screenshot": "IT ({by}) took a screenshot of this screen. Reason: {reason}",
    "not_running": "CrossLab is not running.",
    "switched_on": "{org} switched on: {list}",
    "menu_support": "Ask IT for help",
    "menu_about": "What can IT see?",
    "about": "IT can see: machine details, programs used, idle time, USB drives and files copied out. Screenshots are always announced.",
    "also_on": "Also switched on: {list}",
    "sees_history": "when each program and website was used",
    "sees_titles": "window titles",
    "sees_urls": "addresses of visited pages",
    "sees_screenshots": "scheduled screenshots",
    "sees_clipboard": "a check for sensitive data when copying (the text is not sent)",
    "form_title": "IT support request",
    "form_intro": "This computer's details are attached automatically.",
    "form_problem": "Problem",
    "form_details": "Details",
    "form_priority": "Priority",
    "form_normal": "Normal",
    "form_high": "Urgent",
    "form_low": "Low",
    "form_shot": "Attach this screenshot",
    "form_send": "Send",
    "form_expired": "This page has expired",
    "form_expired_help": "Open the form again from the tray icon.",
    "form_failed": "Not sent",
    "form_failed_help": "The server cannot be reached. Go back and try again; your text is still there.",
    "form_sent": "Request #{id} was sent",
    "form_sent_help": "You can close this page.",
    "ticket_open": "Support request #{id} was reopened: {title}",
    "ticket_in_progress": "Support request #{id} is being worked on: {title}",
    "ticket_closed": "Support request #{id} is closed: {title}",
}


def say(texts: dict | None, key: str, **values) -> str:
    """In the chosen language only."""
    text = (texts or {}).get(key) or EN[key]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), text)


def both(texts: dict | None, key: str, **values) -> str:
    """The chosen language, then English below it."""
    own, en = say(texts, key, **values), say(None, key, **values)
    return own if own == en else f"{own}\n{en}"


def label(texts: dict | None, key: str) -> str:
    """On one line, safe inside HTML."""
    own, en = say(texts, key), EN[key]
    return html.escape(own if own == en else f"{own} / {en}")
