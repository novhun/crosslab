import ipaddress
import re

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from ..models import Setting
from ..security import decrypt, encrypt
from .texts import PATTERN


def hhmm(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("Time must look like 19:00")
    return v


class General(BaseModel):
    org_name: str = "CrossLab"
    timezone: str = "Asia/Phnom_Penh"
    # What the people at the machines and on their phones see. Everyone picks the dashboard language for themselves.
    language: str = Field("km", pattern=PATTERN)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(v)
        except Exception:
            raise ValueError("Unknown time zone")
        return v


class Health(BaseModel):
    disk_pct: int = Field(90, ge=50, le=100)
    disk_forecast_days: int = Field(14, ge=1, le=90)
    cpu_temp: int = Field(85, ge=40, le=120)
    battery_health: int = Field(60, ge=1, le=100)
    offline_alert_minutes: int = Field(0, ge=0)


class Dlp(BaseModel):
    usb_whitelist: bool = True
    log_file_transfers: bool = True
    anomaly_gb_per_hour: float = Field(2.0, gt=0)
    anomaly_sigma: float = Field(4.0, ge=2)
    auto_isolate: bool = True
    isolate_on_attack: bool = False
    clipboard_watch: bool = False
    clipboard_words: str = Field("", max_length=1000)


class Productivity(BaseModel):
    tracking: bool = True
    idle_minutes: int = Field(10, ge=1, le=120)


class Monitoring(BaseModel):
    """More intrusive than the rest, so everything here starts switched off."""
    history: bool = False
    window_titles: bool = False
    full_urls: bool = False
    screenshot_minutes: int = Field(0, ge=0, le=480)
    screenshot_department_id: int | None = None
    screenshot_start: str | None = "08:00"
    screenshot_end: str | None = "17:00"

    @field_validator("screenshot_minutes")
    @classmethod
    def _interval(cls, v):
        if 0 < v < 5:
            raise ValueError("Use 0 (never) or at least 5 minutes")
        return v

    @field_validator("screenshot_start", "screenshot_end")
    @classmethod
    def _time(cls, v):
        return hhmm(v)


class SignIn(BaseModel):
    """People sign in with a computer user before they can use a machine."""
    enabled: bool = False
    department_id: int | None = None
    # When the server cannot be reached nobody can sign in. Open: the machine stays usable; locked: it does not.
    offline: str = Field("open", pattern="^(open|locked)$")


class Remote(BaseModel):
    terminal: bool = True
    screen: bool = True
    # The person at the machine must accept before anyone sees the screen. They are told in any case.
    ask_user: bool = True
    require_2fa: bool = False


class Network(BaseModel):
    scan_enabled: bool = False
    scan_minutes: int = Field(5, ge=1, le=1440)
    subnets: str = ""
    server_addresses: str = ""  # where agents in other networks can reach this server: VPN, public name
    rogue_alerts: bool = True
    block_unknown: bool = False

    @field_validator("server_addresses")
    @classmethod
    def _addresses(cls, v):
        for a in ids(v):
            m = re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,250}[A-Za-z0-9])?(?::(\d{1,5}))?", a)
            if not m or m[2] and not 0 < int(m[2]) < 65536:
                raise ValueError(f"{a} is not an address such as 10.8.0.1 or crosslab.example.com:8443")
        if len(ids(v)) > 10:
            raise ValueError("At most 10 addresses")
        return v

    @field_validator("subnets")
    @classmethod
    def _subnets(cls, v):
        for n in ids(v):
            try:
                net = ipaddress.ip_network(n, strict=False)
            except ValueError:
                raise ValueError(f"{n} is not a network such as 192.168.1.0/24")
            if net.version != 4 or not net.is_private or net.num_addresses > 1024:
                raise ValueError(f"{n}: use private IPv4 networks of at most 1024 addresses (/22)")
        return v


class Router(BaseModel):
    """MikroTik by default; the others are in vendors.py. username, password and site mean what that maker calls them."""
    enabled: bool = False
    kind: Literal["mikrotik", "omada", "unifi", "meraki", "iosxe", "snmp"] = "mikrotik"
    site: str = Field("", pattern=r"^[\w .\-]{0,100}$")
    url: str = ""
    username: str = ""
    password: str = ""
    cert_sha256: str = ""
    dns_filter: bool = True

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        return v.strip().rstrip("/")

    @model_validator(mode="after")
    def _address(self):
        if self.kind == "meraki" and not self.url:
            self.url = "https://api.meraki.com"
        if self.kind == "snmp" and self.url:
            self.url = "snmp://" + self.url.split("://")[-1]
            if not re.fullmatch(r"snmp://[A-Za-z0-9.\-]+(:\d{1,5})?", self.url):
                raise ValueError("Use an address such as 192.168.1.1")
        elif self.url and not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:\d{1,5})?", self.url):
            raise ValueError("Use an address such as https://192.168.88.1")
        return self

    @field_validator("cert_sha256")
    @classmethod
    def _pin(cls, v):
        v = re.sub(r"[\s:]", "", v).lower()
        if v and not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError("A SHA-256 fingerprint has 64 hexadecimal digits")
        return v


class Reports(BaseModel):
    daily: bool = False
    weekly: bool = False
    monthly: bool = False
    time: str = "07:00"
    language: str = Field("km", pattern=PATTERN)
    email: bool = True
    recipients: str = ""

    @field_validator("time")
    @classmethod
    def _time(cls, v):
        return hhmm(v) or "07:00"


class Oversight(BaseModel):
    """How the people at the machines are told about detailed monitoring and remote access, and whether admins are
    alerted when someone who is not an admin controls or watches a machine."""
    staff_notice: Literal["written", "consent", "none"] = "written"
    alert_admin: bool = False


class Software(BaseModel):
    mode: str = Field("blocklist", pattern="^(blocklist|allowlist)$")


class Notify(BaseModel):
    min_severity: str = Field("warning", pattern="^(info|warning|critical)$")


class Telegram(BaseModel):
    enabled: bool = False
    token: str = ""
    chat_ids: str = ""
    allowed_user_ids: str = ""


class Slack(BaseModel):
    enabled: bool = False
    webhook_url: str = ""
    signing_secret: str = ""
    allowed_user_ids: str = ""


class Discord(BaseModel):
    enabled: bool = False
    webhook_url: str = ""
    public_key: str = ""
    allowed_user_ids: str = ""


class Email(BaseModel):
    enabled: bool = False
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    sender: str = ""
    recipients: str = ""
    security: str = Field("starttls", pattern="^(starttls|ssl|none)$")


class Updates(BaseModel):
    repo_url: str = ""
    branch: str = "main"
    auto_check: bool = True
    auto_update_agents: bool = False


class Retention(BaseModel):
    metrics_days: int = Field(30, ge=1)
    screenshots_days: int = Field(30, ge=1)
    activity_days: int = Field(365, ge=1)
    history_days: int = Field(90, ge=1)
    reports_days: int = Field(730, ge=1)


SECTIONS = {"general": General, "health": Health, "dlp": Dlp, "productivity": Productivity, "monitoring": Monitoring, "software": Software,
            "remote": Remote, "oversight": Oversight, "signin": SignIn, "network": Network, "router": Router, "reports": Reports,
            "notify": Notify, "telegram": Telegram, "slack": Slack, "discord": Discord, "email": Email,
            "updates": Updates, "retention": Retention}
SECRETS = {"telegram": ["token"], "slack": ["webhook_url", "signing_secret"], "discord": ["webhook_url"], "email": ["password"], "router": ["password"]}
MASK = "********"


def get(db: Session, section: str):
    row = db.get(Setting, section)
    data = dict(row.value) if row else {}
    for k in SECRETS.get(section, []):
        if data.get(k):
            data[k] = decrypt(data[k])
    return SECTIONS[section](**data)


def put(db: Session, section: str, data: dict):
    """A secret sent back as the mask means "unchanged"."""
    current = get(db, section)
    for k in SECRETS.get(section, []):
        if data.get(k) == MASK:
            data[k] = getattr(current, k)
    value = SECTIONS[section](**{**current.model_dump(), **data}).model_dump()
    for k in SECRETS.get(section, []):
        if value[k]:
            value[k] = encrypt(value[k])
    row = db.get(Setting, section)
    if row:
        row.value = value
    else:
        db.add(Setting(key=section, value=value))


def masked(db: Session, section: str) -> dict:
    d = get(db, section).model_dump()
    for k in SECRETS.get(section, []):
        d[k] = MASK if d[k] else ""
    return d


def ids(csv: str) -> set[str]:
    return {x.strip() for x in csv.replace("\n", ",").split(",") if x.strip()}
