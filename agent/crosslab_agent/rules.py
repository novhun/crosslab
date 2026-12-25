"""Evaluates the department access rules on this machine, so they also hold while it is offline."""
from __future__ import annotations

from datetime import datetime
from fnmatch import fnmatch

# Never closed, whatever a rule says: without these the desktop, the machine or the agent stops working.
PROTECTED = {"system", "registry", "smss", "csrss", "wininit", "winlogon", "services", "lsass", "svchost", "explorer", "dwm", "fontdrvhost", "conhost",
             "launchd", "kernel_task", "windowserver", "loginwindow", "finder", "dock", "systemuiserver", "systemd", "init", "dbus-daemon", "xorg",
             "xwayland", "gnome-shell", "plasmashell", "python", "python3", "pythonw", "crosslab_agent", "sshd"}

# Where a person is limited to chosen apps, the parts of the system itself stay open too: start menu, search, keyboards, help
# for people who see or hear badly, questions of the system, printing.
SHELL = {"applicationframehost", "shellexperiencehost", "shellhost", "startmenuexperiencehost", "searchhost", "searchapp", "searchui", "textinputhost", "lockapp", "logonui", "consent", "credentialuibroker",
         "sihost", "ctfmon", "taskhostw", "tabtip", "osk", "narrator", "magnify", "dllhost", "rundll32", "openwith", "pickerhost", "werfault", "splwow64", "printdialog", "smartscreen", "securityhealthsystray",
         "msedgewebview2", "runtimebroker", "backgroundtaskhost", "widgets", "keyman", "kmshell", "unikeynt",
         "control center", "controlcenter", "notificationcenter", "spotlight", "securityagent", "coreautha", "universalaccessauthwarn", "usernotificationcenter", "screencaptureui", "voiceover", "wallpaper",
         "nautilus", "nemo", "thunar", "dolphin", "pcmanfm", "caja", "gnome-session-binary", "gjs", "xfce4-panel", "xfce4-session", "xfdesktop", "xfwm4", "cinnamon", "mate-panel", "marco", "lxpanel", "openbox", "kwin_x11", "kwin_wayland",
         "ksmserver", "xdg-desktop-portal", "xdg-desktop-portal-gtk", "xdg-desktop-portal-gnome", "polkit-gnome-authentication-agent-1", "polkit-kde-authentication-agent-1", "ibus-ui-gtk3", "ibus-extension-gtk3", "fcitx5", "onboard", "orca"}


def base(name: str) -> str:
    return name.lower().removesuffix(".exe").removesuffix(".app")


def matches(kind: str, pattern: str, value: str) -> bool:
    p, v = pattern.lower().strip(), value.lower().strip()
    if not p or not v:
        return False
    if kind == "domain":
        p = p.removeprefix("*.")
        return v == p or v.endswith("." + p)
    return fnmatch(base(v), base(p))


def assigned(names: list[str], app: str) -> bool:
    return base(app) in PROTECTED or base(app) in SHELL or any(matches("app", n, app) for n in names)


def active(rule: dict, at: datetime) -> bool:
    days, start, end = rule["days"].split(","), rule.get("start"), rule.get("end")
    now, today, yesterday = at.strftime("%H:%M"), str(at.weekday()), str((at.weekday() - 1) % 7)
    if not start and not end:
        return today in days
    start, end = start or "00:00", end or "24:00"
    if start < end:
        return today in days and start <= now < end
    # Over midnight, such as 20:00 to 06:00: the early hours belong to the day it started.
    return (today in days and now >= start) or (yesterday in days and now < end)


def decide(rules: list[dict], kind: str, value: str, at: datetime | None = None) -> str:
    """First matching rule that applies right now wins; the server sends the department's own rules first."""
    at = at or datetime.now()
    return next((r["action"] for r in rules if r["kind"] == kind and matches(kind, r["pattern"], value) and active(r, at)), "allow")


def blocked_domains(rules: list[dict], at: datetime | None = None) -> list[str]:
    names = {r["pattern"].lower().removeprefix("*.").strip() for r in rules if r["kind"] == "domain"}
    return sorted(d for d in names if "*" not in d and decide(rules, "domain", d, at) == "block")
