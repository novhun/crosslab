import time
from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, true
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column as col, relationship

from .db import Base, now


# MySQL's TEXT holds only 64 KB, about 21,000 Khmer characters.
LongText = Text().with_variant(MEDIUMTEXT(), "mysql", "mariadb")


def uid() -> str:
    return uuid4().hex


def ordered_uid() -> str:
    """Sorts by creation: times are stored in whole seconds, too coarse to keep commands in order."""
    return f"{time.time_ns():016x}{uuid4().hex[:16]}"


def pk():
    return col(Integer, primary_key=True, autoincrement=True)


def device_fk(nullable=False):
    return col(String(32), ForeignKey("devices.id", ondelete="CASCADE"), nullable=nullable, index=True)


def dept_fk():
    return col(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)


# ---------- people ----------
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = pk()
    username: Mapped[str] = col(String(80), unique=True)
    full_name: Mapped[str] = col(String(120), default="")
    password_hash: Mapped[str] = col(String(255))
    role: Mapped[str] = col(String(20), default="viewer")
    totp_secret: Mapped[str | None] = col(String(255))
    totp_enabled: Mapped[bool] = col(Boolean, default=False)
    is_active: Mapped[bool] = col(Boolean, default=True)
    failed_logins: Mapped[int] = col(Integer, default=0)
    locked_until: Mapped[datetime | None] = col(DateTime)
    last_login: Mapped[datetime | None] = col(DateTime)
    created_at: Mapped[datetime] = col(DateTime, default=now)


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[int] = pk()
    token_hash: Mapped[str] = col(String(64), unique=True)
    user_id: Mapped[int] = col(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    ip: Mapped[str] = col(String(64), default="")
    created_at: Mapped[datetime] = col(DateTime, default=now)
    expires_at: Mapped[datetime] = col(DateTime)


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120), unique=True)
    description: Mapped[str] = col(String(255), default="")
    # Internet speed of each machine in the department, in kbit/s; 0 is unlimited. Set on the router.
    limit_down: Mapped[int] = col(Integer, default=0, server_default="0")
    limit_up: Mapped[int] = col(Integer, default=0, server_default="0")


# ---------- endpoints ----------
class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = col(String(32), primary_key=True, default=uid)
    # agent: the installed program. mobile: a phone's browser, which can only send requests and show messages.
    kind: Mapped[str] = col(String(10), default="agent", server_default="agent")
    hostname: Mapped[str] = col(String(255), index=True)
    label: Mapped[str] = col(String(120), default="")
    location: Mapped[str] = col(String(120), default="")
    assigned_user: Mapped[str] = col(String(120), default="")
    # server_default: rows that existed before this column was added (migration 0002) need a value.
    notes: Mapped[str] = col(String(1000), default="", server_default="")
    department_id: Mapped[int | None] = dept_fk()
    os: Mapped[str] = col(String(40), default="")
    os_version: Mapped[str] = col(String(255), default="")
    ip: Mapped[str] = col(String(64), default="", index=True)
    mac: Mapped[str] = col(String(32), default="")
    agent_version: Mapped[str] = col(String(20), default="")
    key_hash: Mapped[str] = col(String(64))
    cert_fingerprint: Mapped[str] = col(String(64), default="")
    revoked: Mapped[bool] = col(Boolean, default=False)
    isolated: Mapped[bool] = col(Boolean, default=False)
    isolate_reason: Mapped[str] = col(String(255), default="")
    auto_isolate_exempt: Mapped[bool] = col(Boolean, default=False)
    enforcing: Mapped[bool] = col(Boolean, default=False)
    # Must people sign in here with a computer user? default: as set for the company; on / off: this machine always or never.
    signin_mode: Mapped[str] = col(String(10), default="default", server_default="default")
    # With people assigned, nobody else may sign in.
    only_assigned: Mapped[bool] = col(Boolean, default=True, server_default=true())
    os_user: Mapped[str] = col(String(120), default="", server_default="")
    hardware: Mapped[dict | None] = col(JSON)
    metrics: Mapped[dict | None] = col(JSON)
    enrolled_at: Mapped[datetime] = col(DateTime, default=now)
    last_seen: Mapped[datetime | None] = col(DateTime)
    department: Mapped[Department | None] = relationship(lazy="joined")

    @property
    def name(self) -> str:
        return self.label or self.hostname


class NetworkHost(Base):
    """Anything seen on the network, with or without an agent. Known by its MAC address."""
    __tablename__ = "network_hosts"
    id: Mapped[int] = pk()
    mac: Mapped[str] = col(String(17), unique=True)
    ip: Mapped[str] = col(String(64), default="", index=True)
    hostname: Mapped[str] = col(String(255), default="")
    vendor: Mapped[str] = col(String(190), default="")
    label: Mapped[str] = col(String(120), default="")
    trusted: Mapped[bool] = col(Boolean, default=False)
    online: Mapped[bool] = col(Boolean, default=False)
    blocked: Mapped[bool] = col(Boolean, default=False)
    block_reason: Mapped[str] = col(String(255), default="")
    limit_down: Mapped[int] = col(Integer, default=0)
    limit_up: Mapped[int] = col(Integer, default=0)
    kind: Mapped[str] = col(String(20), default="", server_default="")     # router, printer, phone...
    ports: Mapped[str] = col(String(255), default="", server_default="")   # open services: 22,80
    checked_at: Mapped[datetime | None] = col(DateTime)                    # when kind and ports were looked at
    first_seen: Mapped[datetime] = col(DateTime, default=now)
    last_seen: Mapped[datetime] = col(DateTime, default=now)

    @property
    def name(self) -> str:
        return self.label or self.hostname or self.ip


class EnrollmentToken(Base):
    __tablename__ = "enrollment_tokens"
    id: Mapped[int] = pk()
    token_hash: Mapped[str] = col(String(64), unique=True)
    label: Mapped[str] = col(String(120), default="")
    department_id: Mapped[int | None] = dept_fk()
    max_uses: Mapped[int] = col(Integer, default=1)
    uses: Mapped[int] = col(Integer, default=0)
    expires_at: Mapped[datetime] = col(DateTime)
    revoked: Mapped[bool] = col(Boolean, default=False)
    created_by: Mapped[str] = col(String(80), default="")


class HardwareChange(Base):
    __tablename__ = "hardware_changes"
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    at: Mapped[datetime] = col(DateTime, default=now)
    component: Mapped[str] = col(String(40))
    change: Mapped[str] = col(String(20))
    old: Mapped[str] = col(String(255), default="")
    new: Mapped[str] = col(String(255), default="")


class MetricSample(Base):
    __tablename__ = "metric_samples"
    __table_args__ = (Index("ix_metric_device_at", "device_id", "at"),)
    id: Mapped[int] = pk()
    device_id: Mapped[str] = col(String(32), ForeignKey("devices.id", ondelete="CASCADE"))
    at: Mapped[datetime] = col(DateTime, default=now)
    cpu: Mapped[float] = col(Float, default=0)
    mem: Mapped[float] = col(Float, default=0)
    disk: Mapped[float] = col(Float, default=0)
    temp: Mapped[float | None] = col(Float)
    battery_health: Mapped[float | None] = col(Float)
    sent: Mapped[int] = col(BigInteger, default=0)
    recv: Mapped[int] = col(BigInteger, default=0)
    ext_sent: Mapped[int | None] = col(BigInteger)


class InstalledSoftware(Base):
    __tablename__ = "installed_software"
    __table_args__ = (UniqueConstraint("device_id", "name", name="uq_software_device_name"),)
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    name: Mapped[str] = col(String(255), index=True)
    version: Mapped[str] = col(String(120), default="")
    publisher: Mapped[str] = col(String(255), default="")
    first_seen: Mapped[datetime] = col(DateTime, default=now)


class RejoinRequest(Base):
    """A computer whose agent is still installed, but which was deleted here. Its certificate proves that it was once ours."""
    __tablename__ = "rejoin_requests"
    id: Mapped[int] = pk()
    cert_fingerprint: Mapped[str] = col(String(64), unique=True)
    device_id: Mapped[str] = col(String(32))
    key_hash: Mapped[str] = col(String(64))
    hostname: Mapped[str] = col(String(255), default="")
    os: Mapped[str] = col(String(40), default="")
    os_version: Mapped[str] = col(String(255), default="")
    ip: Mapped[str] = col(String(64), default="")
    refused: Mapped[bool] = col(Boolean, default=False)  # kept, so that it is not asked again
    first_seen: Mapped[datetime] = col(DateTime, default=now)
    last_seen: Mapped[datetime] = col(DateTime, default=now)


class AppIcon(Base):
    """One per program name, sent by the first machine that has it."""
    __tablename__ = "app_icons"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(255), unique=True)  # lower case
    digest: Mapped[str] = col(String(64), index=True)
    png: Mapped[bytes] = col(LargeBinary)  # at most 40 KB; MySQL keeps up to 64 KB in this type


class SoftwareLicense(Base):
    __tablename__ = "software_licenses"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120))
    pattern: Mapped[str] = col(String(255))
    vendor: Mapped[str] = col(String(120), default="")
    seats: Mapped[int] = col(Integer, default=1)
    expires_on: Mapped[str | None] = col(String(10))
    notes: Mapped[str] = col(Text, default="")


class SoftwarePolicy(Base):
    __tablename__ = "software_policies"
    id: Mapped[int] = pk()
    pattern: Mapped[str] = col(String(255))
    action: Mapped[str] = col(String(10), default="blocked")
    label: Mapped[str] = col(String(80), default="")
    department_id: Mapped[int | None] = dept_fk()


# ---------- DLP ----------
class UsbDevice(Base):
    __tablename__ = "usb_devices"
    id: Mapped[int] = pk()
    serial: Mapped[str] = col(String(190), unique=True)
    label: Mapped[str] = col(String(120), default="")
    owner: Mapped[str] = col(String(120), default="")
    approved: Mapped[bool] = col(Boolean, default=True)
    created_at: Mapped[datetime] = col(DateTime, default=now)


class UsbEvent(Base):
    __tablename__ = "usb_events"
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    at: Mapped[datetime] = col(DateTime, default=now, index=True)
    serial: Mapped[str] = col(String(190), default="")
    name: Mapped[str] = col(String(255), default="")
    action: Mapped[str] = col(String(20))


class FileTransfer(Base):
    __tablename__ = "file_transfers"
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    at: Mapped[datetime] = col(DateTime, default=now, index=True)
    channel: Mapped[str] = col(String(20))
    target: Mapped[str] = col(String(255), default="")
    filename: Mapped[str] = col(String(500), default="")
    size: Mapped[int] = col(BigInteger, default=0)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = pk()
    device_id: Mapped[str | None] = device_fk(nullable=True)
    at: Mapped[datetime] = col(DateTime, default=now, index=True)
    type: Mapped[str] = col(String(40), index=True)
    severity: Mapped[str] = col(String(10))
    title: Mapped[str] = col(String(255))
    message: Mapped[str] = col(Text, default="")
    status: Mapped[str] = col(String(10), default="open", index=True)
    dedupe: Mapped[str] = col(String(190), default="", index=True)
    count: Mapped[int] = col(Integer, default=1)
    handled_by: Mapped[str] = col(String(80), default="")


# ---------- automation ----------
class Script(Base):
    __tablename__ = "scripts"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120))
    description: Mapped[str] = col(String(255), default="")
    shell: Mapped[str] = col(String(20), default="auto")
    content: Mapped[str] = col(LongText)


class Package(Base):
    __tablename__ = "packages"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120))
    filename: Mapped[str] = col(String(255))
    platform: Mapped[str] = col(String(20), default="windows")
    install_args: Mapped[str] = col(String(500), default="")
    sha256: Mapped[str] = col(String(64))
    size: Mapped[int] = col(BigInteger)
    uploaded_by: Mapped[str] = col(String(80), default="")
    created_at: Mapped[datetime] = col(DateTime, default=now)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(190))
    kind: Mapped[str] = col(String(30))
    created_by: Mapped[str] = col(String(80))
    created_at: Mapped[datetime] = col(DateTime, default=now)


class Command(Base):
    __tablename__ = "commands"
    id: Mapped[str] = col(String(32), primary_key=True, default=ordered_uid)
    job_id: Mapped[int | None] = col(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[str] = device_fk()
    type: Mapped[str] = col(String(30))
    payload: Mapped[dict] = col(JSON, default=dict)
    status: Mapped[str] = col(String(12), default="queued", index=True)
    exit_code: Mapped[int | None] = col(Integer)
    output: Mapped[str] = col(Text, default="")
    created_by: Mapped[str] = col(String(80), default="")
    created_at: Mapped[datetime] = col(DateTime, default=now)
    sent_at: Mapped[datetime | None] = col(DateTime)
    finished_at: Mapped[datetime | None] = col(DateTime)
    expires_at: Mapped[datetime] = col(DateTime)


class PowerSchedule(Base):
    __tablename__ = "power_schedules"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120))
    department_id: Mapped[int | None] = dept_fk()
    days: Mapped[str] = col(String(20), default="0,1,2,3,4,5")
    shutdown_time: Mapped[str | None] = col(String(5))
    wake_time: Mapped[str | None] = col(String(5))
    idle_minutes: Mapped[int] = col(Integer, default=15)
    enabled: Mapped[bool] = col(Boolean, default=True)
    last_shutdown: Mapped[str | None] = col(String(10))
    last_wake: Mapped[str | None] = col(String(10))


# ---------- productivity ----------
class ActivityDay(Base):
    __tablename__ = "activity_days"
    __table_args__ = (UniqueConstraint("device_id", "day", "app", "domain", name="uq_activity"),)
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    day: Mapped[str] = col(String(10), index=True)
    app: Mapped[str] = col(String(120))
    domain: Mapped[str] = col(String(120), default="")
    seconds: Mapped[int] = col(Integer, default=0)


class IdlePeriod(Base):
    __tablename__ = "idle_periods"
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    day: Mapped[str] = col(String(10), index=True)
    start: Mapped[datetime] = col(DateTime)
    seconds: Mapped[int] = col(Integer)


class ActivityLog(Base):
    """What was in front and when. Only filled when an admin switches the detailed history on."""
    __tablename__ = "activity_logs"
    __table_args__ = (Index("ix_activity_logs_device_at", "device_id", "at"),)
    id: Mapped[int] = pk()
    device_id: Mapped[str] = col(String(32), ForeignKey("devices.id", ondelete="CASCADE"))
    at: Mapped[datetime] = col(DateTime)
    seconds: Mapped[int] = col(Integer)
    user: Mapped[str] = col(String(120), default="")
    app: Mapped[str] = col(String(120))
    domain: Mapped[str] = col(String(120), default="")
    title: Mapped[str] = col(String(255), default="")
    url: Mapped[str] = col(String(500), default="")


class CategoryRule(Base):
    __tablename__ = "category_rules"
    id: Mapped[int] = pk()
    kind: Mapped[str] = col(String(10))
    pattern: Mapped[str] = col(String(190))
    category: Mapped[str] = col(String(20))
    department_id: Mapped[int | None] = dept_fk()


class AccessRule(Base):
    __tablename__ = "access_rules"
    id: Mapped[int] = pk()
    name: Mapped[str] = col(String(120), default="")
    department_id: Mapped[int | None] = dept_fk()
    kind: Mapped[str] = col(String(10))
    pattern: Mapped[str] = col(String(190))
    action: Mapped[str] = col(String(10), default="block")
    days: Mapped[str] = col(String(20), default="0,1,2,3,4,5,6")
    start_time: Mapped[str | None] = col(String(5))
    end_time: Mapped[str | None] = col(String(5))
    enabled: Mapped[bool] = col(Boolean, default=True)


# ---------- accountability & support ----------
class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = pk()
    at: Mapped[datetime] = col(DateTime, default=now, index=True)
    actor: Mapped[str] = col(String(120), index=True)
    action: Mapped[str] = col(String(60), index=True)
    target: Mapped[str] = col(String(255), default="")
    detail: Mapped[dict | None] = col(JSON)
    ip: Mapped[str] = col(String(64), default="")
    seal_no: Mapped[int | None] = col(Integer, unique=True)
    seal: Mapped[str] = col(String(64), default="")


class Screenshot(Base):
    __tablename__ = "screenshots"
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    at: Mapped[datetime] = col(DateTime, default=now)
    requested_by: Mapped[str] = col(String(80), default="")
    reason: Mapped[str] = col(String(255), default="")
    filename: Mapped[str] = col(String(255))


class ComputerUser(Base):
    """Someone who uses the managed computers. Not a dashboard user: this account opens nothing here."""
    __tablename__ = "computer_users"
    id: Mapped[int] = pk()
    username: Mapped[str] = col(String(80), unique=True)
    full_name: Mapped[str] = col(String(120), default="")
    password_hash: Mapped[str] = col(String(255))
    must_change: Mapped[bool] = col(Boolean, default=True)
    is_active: Mapped[bool] = col(Boolean, default=True)
    department_id: Mapped[int | None] = dept_fk()
    days: Mapped[str] = col(String(20), default="0,1,2,3,4,5,6")
    start_time: Mapped[str | None] = col(String(5))
    end_time: Mapped[str | None] = col(String(5))
    minutes_per_day: Mapped[int] = col(Integer, default=0)
    expires_on: Mapped[str | None] = col(String(10))
    # Limited to these apps: names from services/apps.py or of program files.
    apps_only: Mapped[bool] = col(Boolean, default=False, server_default="0")
    apps: Mapped[list | None] = col(JSON)
    failed_logins: Mapped[int] = col(Integer, default=0)
    locked_until: Mapped[datetime | None] = col(DateTime)
    created_at: Mapped[datetime] = col(DateTime, default=now)


def computer_user_fk():
    return col(Integer, ForeignKey("computer_users.id", ondelete="CASCADE"), index=True)


class DeviceUser(Base):
    """People assigned to a machine."""
    __tablename__ = "device_users"
    __table_args__ = (UniqueConstraint("device_id", "user_id", name="uq_device_users_pair"),)
    id: Mapped[int] = pk()
    device_id: Mapped[str] = device_fk()
    user_id: Mapped[int] = computer_user_fk()


class SeatSession(Base):
    __tablename__ = "seat_sessions"
    id: Mapped[int] = pk()
    user_id: Mapped[int] = computer_user_fk()
    device_id: Mapped[str] = device_fk()
    day: Mapped[str] = col(String(10), index=True)
    started_at: Mapped[datetime] = col(DateTime, default=now)
    last_seen: Mapped[datetime] = col(DateTime, default=now)
    ended_at: Mapped[datetime | None] = col(DateTime)
    seconds: Mapped[int] = col(Integer, default=0)
    end_reason: Mapped[str] = col(String(20), default="")


class TimeRequest(Base):
    __tablename__ = "time_requests"
    id: Mapped[int] = pk()
    user_id: Mapped[int] = computer_user_fk()
    device_id: Mapped[str | None] = device_fk(nullable=True)
    day: Mapped[str] = col(String(10), index=True)
    minutes: Mapped[int] = col(Integer)
    reason: Mapped[str] = col(String(255), default="")
    status: Mapped[str] = col(String(10), default="pending", index=True)
    granted: Mapped[int] = col(Integer, default=0)
    decided_by: Mapped[str] = col(String(120), default="")
    decided_at: Mapped[datetime | None] = col(DateTime)
    created_at: Mapped[datetime] = col(DateTime, default=now)


class RemoteSession(Base):
    __tablename__ = "remote_sessions"
    id: Mapped[str] = col(String(32), primary_key=True, default=uid)
    device_id: Mapped[str] = device_fk()
    kind: Mapped[str] = col(String(10))
    started_by: Mapped[str] = col(String(80))
    reason: Mapped[str] = col(String(255), default="")
    created_at: Mapped[datetime] = col(DateTime, default=now, index=True)
    ended_at: Mapped[datetime | None] = col(DateTime)
    end_reason: Mapped[str] = col(String(255), default="")
    has_transcript: Mapped[bool] = col(Boolean, default=False)


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = pk()
    device_id: Mapped[str | None] = device_fk(nullable=True)
    reporter: Mapped[str] = col(String(120), default="")
    title: Mapped[str] = col(String(255))
    description: Mapped[str] = col(Text, default="")
    priority: Mapped[str] = col(String(10), default="normal")
    status: Mapped[str] = col(String(12), default="open", index=True)
    assigned_to: Mapped[str] = col(String(80), default="")
    device_info: Mapped[dict | None] = col(JSON)
    screenshot_id: Mapped[int | None] = col(ForeignKey("screenshots.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = col(DateTime, default=now)
    updated_at: Mapped[datetime] = col(DateTime, default=now)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_kind_start", "kind", "start"),)
    id: Mapped[int] = pk()
    kind: Mapped[str] = col(String(10))
    start: Mapped[str] = col(String(10))
    end: Mapped[str] = col(String(10))
    created_at: Mapped[datetime] = col(DateTime, default=now)
    created_by: Mapped[str] = col(String(80), default="")
    filename: Mapped[str] = col(String(64))
    delivery: Mapped[str] = col(String(255), default="")


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = col(String(60), primary_key=True)
    value: Mapped[dict] = col(JSON)
