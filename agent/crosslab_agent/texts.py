"""What the person at the machine reads. The server sends these in the chosen language with the policy (its
langs/<language>/agent.json); the English here is for the time before that, and the second line of each message."""
from __future__ import annotations

import html
import re

EN = {
    "isolated": "This computer was cut off the network. Please contact IT.",
    "released": "The network is connected again.",
    "app_blocked": "{app}: this app is not allowed at this time.",
    "apps_only": "Here you can use only these apps: {list}. Please save your work: other open apps close in 1 minute.",
    "app_not_assigned": "{app}: this app is not on your list. Ask IT if you need it.",
    "i_understand": "I understand",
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
    "remote_terminal": "IT ({by}) started a remote terminal on this computer. Reason: {reason}",
    "remote_ask": "{by} from IT asks to see and control your screen.\nReason: {reason}\n\nClose private windows first. Do you allow it?",
    "remote_yes": "Allow",
    "remote_no": "Refuse",
    "remote_started": "IT ({by}) can see and control this screen now. To end it, use the CrossLab icon.",
    "remote_ended": "The remote session has ended. Nobody sees this screen any more.",
    "remote_watching": "{by} sees this screen",
    "remote_stop": "End the remote session of {by}",
    "menu_time": "My time",
    "time_left": "{n} minutes left. Save your work, or ask for more time from the CrossLab icon.",
    "time_approved": "You were given {n} more minutes.",
    "time_denied": "Your request for more time was refused.",
    "seat_username": "Username",
    "seat_password": "Password",
    "seat_sign_in": "Sign in",
    "seat_sign_out": "Sign out",
    "seat_change_password": "Change password",
    "seat_ask_more": "Ask for more time",
    "seat_time_left": "Time left today",
    "seat_no_limit": "No limit",
    "seat_nobody": "Nobody is signed in.",
    "seat_waiting": "Waiting for an answer to your request for {n} minutes.",
    "seat_how_long": "How much longer?",
    "seat_minutes": "{n} min",
    "seat_reason": "Reason",
    "seat_back": "Back",
    "seat_old_password": "Current password",
    "seat_new_password": "New password (at least 8 characters)",
    "seat_new_again": "New password again",
    "seat_not_same": "The two new passwords are not the same.",
    "seat_password_changed": "Your password was changed.",
    "seat_asked": "Your request was sent. You will see the answer here.",
    "seat_must_change": "Please choose your own password first.",
    "seat_wrong": "Wrong username or password.",
    "seat_locked_out": "Too many wrong tries. Wait 15 minutes, or ask IT.",
    "seat_disabled": "This account is switched off. Please ask IT.",
    "seat_expired": "This account has expired. Please ask IT.",
    "seat_not_today": "You cannot use the computers today.",
    "seat_too_early": "You can sign in from {at}.",
    "seat_hours_over": "The hours for today are over.",
    "seat_used_up": "Your time for today is used up.",
    "seat_elsewhere": "You signed in on another computer.",
    "seat_by_it": "IT ended your session.",
    "seat_weak_password": "Choose a different password with at least 8 characters.",
    "seat_already_asked": "You have already asked. Please wait for the answer.",
    "seat_too_many": "You have asked too often today.",
    "seat_no_server": "The server cannot be reached. Please try again.",
    "seat_not_here": "You are not assigned to this computer. Please use your own, or ask IT.",
    "language_name": "English",
    "menu_language": "Language",
    "menu_update": "Check for updates",
    "update_current": "You have the newest version ({v}).",
    "update_started": "Version {v} is being installed. CrossLab restarts by itself in about a minute.",
    "update_by_it": "This copy of CrossLab is updated by IT.",
}


def say(texts: dict | None, key: str, **values) -> str:
    """In the chosen language only."""
    text = (texts or {}).get(key) or EN[key]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), text)


def both(texts: dict | None, key: str, **values) -> str:
    """The chosen language, then English below it."""
    own, en = say(texts, key, **values), say(None, key, **values)
    return own if own == en else f"{own}\n{en}"


def label(texts: dict | None, key: str, alone=False) -> str:
    """On one line, safe inside HTML. alone: for someone who chose the language, without English next to it."""
    own, en = say(texts, key), EN[key]
    return html.escape(own if own == en or alone else f"{own} / {en}")
