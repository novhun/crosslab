"""Periodic work. tick() runs every 20 seconds in one background thread."""
import logging
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from ..config import config, lan_ip
from ..db import SessionLocal, now
from ..models import ActivityDay, ActivityLog, Command, Device, IdlePeriod, InstalledSoftware, MetricSample, PowerSchedule, RejoinRequest, Report, Screenshot, SeatSession, TimeRequest, SoftwareLicense, UserSession
from . import anomaly, audit, bot, discovery, locate, remote, reports, router, seats, settings, updates
from .alerts import clear_alert, raise_alert
from .commands import is_online, queue, wake_device
from .policy import matches

log = logging.getLogger("crosslab.scheduler")


def due(hhmm: str | None, local: datetime, last: str | None) -> bool:
    """Within five minutes after the set time, once per day. A server that was down at 19:00 must not
    start shutting machines down at 21:00."""
    if not hhmm or last == local.date().isoformat():
        return False
    h, m = map(int, hhmm.split(":"))
    late = local - local.replace(hour=h, minute=m, second=0, microsecond=0)
    return timedelta(0) <= late < timedelta(minutes=5)


def power(db, local: datetime) -> None:
    for s in db.scalars(select(PowerSchedule).where(PowerSchedule.enabled.is_(True))):
        if str(local.weekday()) not in s.days.split(","):
            continue
        q = select(Device).where(Device.revoked.is_(False), Device.kind == "agent")
        if s.department_id:
            q = q.where(Device.department_id == s.department_id)
        if due(s.shutdown_time, local, s.last_shutdown):
            s.last_shutdown = local.date().isoformat()
            for d in db.scalars(q):
                if is_online(d):
                    queue(db, d, "shutdown", {"delay": 300, "idle_minutes": s.idle_minutes}, f"schedule: {s.name}")
            audit.log(db, "system", "power.shutdown", s.name)
        if due(s.wake_time, local, s.last_wake):
            s.last_wake = local.date().isoformat()
            for d in db.scalars(q):
                if not is_online(d) and d.mac:
                    try:
                        wake_device(db, d, f"schedule: {s.name}")
                    except ValueError as e:
                        log.warning("%s: %s", d.name, e)
            audit.log(db, "system", "power.wake", s.name)


def expire(db) -> None:
    for c in db.scalars(select(Command).where(Command.status.in_(["queued", "sent"]), Command.expires_at < now())):
        c.status, c.finished_at = "expired", now()
    # An agent that died mid-command never reports back.
    for c in db.scalars(select(Command).where(Command.status == "running", Command.sent_at < now() - timedelta(hours=3))):
        c.status, c.finished_at, c.output = "failed", now(), "The agent never reported a result"


def offline(db) -> None:
    minutes = settings.get(db, "health").offline_alert_minutes
    if not minutes:
        return
    for d in db.scalars(select(Device).where(Device.revoked.is_(False), Device.kind == "agent")):  # a phone is only online while its page is open
        if d.last_seen and now() - d.last_seen > timedelta(minutes=minutes):
            raise_alert(db, "offline", "warning", "Machine is offline", f"Last seen {d.last_seen} UTC", d)
        else:
            clear_alert(db, "offline", d)


def daily(db) -> None:
    r = settings.get(db, "retention")
    db.execute(delete(MetricSample).where(MetricSample.at < now() - timedelta(days=r.metrics_days)))
    old = (now() - timedelta(days=r.activity_days)).date().isoformat()
    db.execute(delete(ActivityDay).where(ActivityDay.day < old))
    db.execute(delete(IdlePeriod).where(IdlePeriod.day < old))
    db.execute(delete(RejoinRequest).where(RejoinRequest.refused.is_(False), RejoinRequest.last_seen < now() - timedelta(days=30)))
    db.execute(delete(UserSession).where(UserSession.expires_at < now()))
    for s in db.scalars(select(Screenshot).where(Screenshot.at < now() - timedelta(days=r.screenshots_days))):
        config.path("screenshots", s.filename).unlink(missing_ok=True)
        db.delete(s)
    seats.clean_up(db)
    db.execute(delete(SeatSession).where(SeatSession.day < old))
    db.execute(delete(TimeRequest).where(TimeRequest.day < old))
    remote.clean_up(db, r.screenshots_days)
    db.execute(delete(ActivityLog).where(ActivityLog.at < now() - timedelta(days=r.history_days)))
    for x in db.scalars(select(Report).where(Report.created_at < now() - timedelta(days=r.reports_days))):
        reports.remove_files(x)
        db.delete(x)
    limit = settings.get(db, "health").disk_forecast_days
    for d in db.scalars(select(Device).where(Device.revoked.is_(False))):
        days = anomaly.days_to_full(db, d)
        if days is not None and days <= limit:
            raise_alert(db, "disk_forecast", "warning", f"Disk will be full in about {days:.0f} days", "Based on the growth of the last two weeks", d)
        else:
            clear_alert(db, "disk_forecast", d)
    installs = db.execute(select(InstalledSoftware.name, InstalledSoftware.device_id)).all()
    for lic in db.scalars(select(SoftwareLicense)):
        used = len({dev for n, dev in installs if matches("software", lic.pattern, n)})
        if used > lic.seats:
            raise_alert(db, "license_overuse", "warning", f"{lic.name}: {used} installs, {lic.seats} seats", key=str(lic.id))
        if lic.expires_on and lic.expires_on <= (now() + timedelta(days=30)).date().isoformat():
            raise_alert(db, "license_expiry", "warning", f"{lic.name} license ends on {lic.expires_on}", key=f"{lic.id}:{lic.expires_on}")


class Scheduler:
    def __init__(self):
        self.stop = threading.Event()
        self.last_daily = 0.0
        self.address = ""

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="scheduler").start()
        threading.Thread(target=self._slow_loop, daemon=True, name="discovery").start()
        threading.Thread(target=router.loop, args=(self.stop,), daemon=True, name="router").start()
        threading.Thread(target=bot.telegram_loop, args=(self.stop,), daemon=True, name="telegram").start()

    def _step(self, fn, *args):
        try:
            with SessionLocal() as db:
                fn(db, *args)
                db.commit()
        except Exception:
            log.exception("%s failed", fn.__name__)

    def tick(self):
        with SessionLocal() as db:
            tz = ZoneInfo(settings.get(db, "general").timezone)
            auto_check = settings.get(db, "updates").auto_check
        self._step(power, datetime.now(tz))
        self._step(expire)
        self._step(offline)
        audit.seal_pending()
        if time.time() - self.last_daily > 86400:
            self.last_daily = time.time()
            self._step(daily)
            if auto_check:
                self._step(updates.check)

    def _slow_loop(self):
        """Work that takes seconds, kept apart so that power schedules stay on time."""
        while not self.stop.wait(20 if self.address else 3):
            self._step(self._call_agents)
            self._step(lambda db: discovery.due(db) and discovery.scan(db))
            self._step(reports.scheduled)

    def _call_agents(self, db):
        """Another address than before: tell everyone. After a start only those who are missing, at their last address."""
        ip = lan_ip()
        if ip != self.address and not ip.startswith("127."):
            locate.call(db, discovery.networks(settings.get(db, "network").subnets) if self.address else ())
            self.address = ip

    def _loop(self):
        while not self.stop.wait(20 if self.last_daily else 3):
            try:
                self.tick()
            except Exception:
                log.exception("tick failed")
