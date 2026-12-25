"""Which apps a person may use. An app is known by the name of its program file, which differs per system, so the common
ones are listed here once under the name people know. Anything else is taken as it was typed: "acad" or "photoshop*"."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ActivityDay, ComputerUser, Device
from . import seats

CATALOG = {
    "Google Chrome": ["chrome", "google chrome", "google-chrome"], "Microsoft Edge": ["msedge", "microsoft edge", "microsoft-edge"], "Firefox": ["firefox", "firefox-bin", "firefox-esr"],
    "Safari": ["safari"], "Brave": ["brave", "brave browser"], "Opera": ["opera"],
    "Microsoft Word": ["winword", "microsoft word"], "Microsoft Excel": ["excel", "microsoft excel"], "Microsoft PowerPoint": ["powerpnt", "microsoft powerpoint"],
    "Microsoft Outlook": ["outlook", "olk", "microsoft outlook"], "Microsoft OneNote": ["onenote", "microsoft onenote"], "Microsoft Access": ["msaccess"], "Microsoft Teams": ["ms-teams", "teams", "msteams", "microsoft teams"],
    "LibreOffice": ["soffice", "soffice.bin"], "WPS Office": ["wps", "et", "wpp", "wpspdf", "wpsoffice"], "Adobe Acrobat Reader": ["acrord32", "acrobat", "acrobat reader", "adobe acrobat*"], "Adobe Photoshop": ["photoshop", "adobe photoshop*"],
    "Telegram": ["telegram", "telegram desktop", "telegram-desktop"], "WhatsApp": ["whatsapp", "whatsapp.root"], "Zoom": ["zoom", "zoom.us"], "LINE": ["line"], "WeChat": ["wechat", "weixin"], "Zalo": ["zalo"],
    "Calculator": ["calc", "calculator", "calculatorapp", "win32calc", "gnome-calculator"], "Notepad / TextEdit": ["notepad", "textedit", "gedit", "gnome-text-editor"], "Paint": ["mspaint", "paint"],
    "Photos": ["photos", "microsoft.photos"], "Snipping Tool": ["snippingtool", "screensketch", "screenclippinghost"], "VLC": ["vlc"], "AutoCAD": ["acad", "autocad*"], "QuickBooks": ["qbw", "qbw32", "quickbooks*"],
    "Visual Studio Code": ["code", "visual studio code"], "AnyDesk": ["anydesk"], "System Settings": ["systemsettings", "system settings", "gnome-control-center"],
}
_BY_NAME = {k.lower(): v for k, v in CATALOG.items()}
_KNOWN = {p for v in CATALOG.values() for p in v}


def limit(db: Session, d: Device) -> dict | None:
    """{"names": program names, "show": as the admin chose them}, or None when everything may be used.
    It follows the person who signed in with CrossLab. On a machine without that sign-in nobody knows who of its assigned
    people sits there, so they may use what any one of them may use."""
    s = seats.active(db, d)
    if s:
        people = [db.get(ComputerUser, s.user_id)]
    elif seats.required(db, d):
        return None  # the sign-in screen is up
    else:
        people = [u for id in seats.assigned(db, d) if (u := db.get(ComputerUser, id)).is_active]
    if not people or not all(u.apps_only for u in people):
        return None
    show = sorted({a for u in people for a in u.apps or []}, key=str.lower)
    return {"names": sorted({p for a in show for p in _BY_NAME.get(a.lower(), [a.lower()])}), "show": show}


def choices(db: Session) -> dict:
    """seen: what the machines have reported and has no entry of its own."""
    seen = {a.removesuffix(".exe") for a in db.scalars(select(ActivityDay.app).distinct())}
    return {"catalog": sorted(CATALOG, key=str.lower), "seen": sorted((a for a in seen if a and a.lower() not in _KNOWN and a.lower() not in _BY_NAME), key=str.lower)[:500]}
