"""Starting rules, added once. Admins edit or delete them freely afterwards."""
from sqlalchemy.orm import Session

from ..models import CategoryRule, Script, Setting, SoftwarePolicy

PRODUCTIVE_APPS = ["excel", "winword", "powerpnt", "outlook", "Microsoft Excel", "Microsoft Word", "Microsoft PowerPoint", "Microsoft Outlook", "code",
                   "Visual Studio Code", "devenv", "pycharm*", "idea*", "Terminal", "WindowsTerminal", "acad", "photoshop", "libreoffice*", "soffice*"]
UNPRODUCTIVE_APPS = ["steam", "epicgameslauncher", "roblox*", "minecraft*", "vlc", "spotify"]
PRODUCTIVE_SITES = ["docs.google.com", "mail.google.com", "outlook.office.com", "github.com", "gitlab.com", "stackoverflow.com", "office.com"]
UNPRODUCTIVE_SITES = ["youtube.com", "facebook.com", "tiktok.com", "instagram.com", "netflix.com", "x.com", "twitch.tv"]
GAMES = ["Steam", "Epic Games", "Roblox", "Minecraft", "Garena", "League of Legends", "VALORANT", "Mobile Legends", "Free Fire", "BlueStacks"]
RISKY = ["uTorrent", "BitTorrent", "qBittorrent", "AnyDesk", "TeamViewer"]


def seed(db: Session) -> None:
    if db.get(Setting, "seeded"):
        return
    for kind, category, items in (("app", "productive", PRODUCTIVE_APPS), ("app", "unproductive", UNPRODUCTIVE_APPS),
                                  ("domain", "productive", PRODUCTIVE_SITES), ("domain", "unproductive", UNPRODUCTIVE_SITES)):
        db.add_all(CategoryRule(kind=kind, category=category, pattern=p) for p in items)
    db.add_all(SoftwarePolicy(pattern=p, label="game") for p in GAMES)
    db.add_all(SoftwarePolicy(pattern=p, label="risky") for p in RISKY)
    db.add(Script(name="Disk usage (Linux/macOS)", shell="bash", content="df -h", description="Free space on every disk"))
    db.add(Script(name="Clear temp files (Windows)", shell="powershell", description="Deletes temp files older than 7 days",
                  content="Get-ChildItem $env:TEMP -Recurse -Force -ErrorAction SilentlyContinue |\n  Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } |\n  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue"))
    db.add(Setting(key="seeded", value={"version": 1}))
    db.commit()
