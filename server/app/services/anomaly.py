"""Upload anomalies and disk forecasts, computed from the metric samples with pandas."""
from datetime import timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import Device, MetricSample
from . import settings
from .alerts import raise_alert
from .commands import set_isolated

GB = 1024 ** 3
MIN_HISTORY_HOURS = 24
# Below this an upload is never called unusual, however quiet the machine normally is.
FLOOR_GB = 0.25


def uploaded(m: MetricSample) -> int:
    """Traffic to the internet when the agent can tell it apart, all sent traffic otherwise."""
    return m.sent if m.ext_sent is None else m.ext_sent


def analyse(samples: pd.DataFrame, at, limit_gb: float, sigma: float) -> dict:
    """samples: columns at, bytes. Compares the last hour with the hourly history before it."""
    hour_ago = at - timedelta(hours=1)
    last = float(samples.loc[samples["at"] > hour_ago, "bytes"].sum()) / GB
    past = samples[samples["at"] <= hour_ago]
    hourly = past.set_index("at")["bytes"].resample("1h").sum() / GB if len(past) else pd.Series(dtype=float)
    limit, reason = limit_gb, f"more than {limit_gb:g} GB in one hour"
    if len(hourly) >= MIN_HISTORY_HOURS:
        usual = float(hourly.mean() + sigma * hourly.std())
        if max(usual, FLOOR_GB) < limit:
            limit = max(usual, FLOOR_GB)
            reason = f"far above this machine's usual {hourly.mean():.2f} GB per hour"
    return {"last_gb": round(last, 3), "limit_gb": round(limit, 3), "anomaly": last > limit, "reason": reason,
            "mean_gb": round(float(hourly.mean()), 3) if len(hourly) else 0.0}


def report(db: Session, d: Device) -> dict:
    s = settings.get(db, "dlp")
    rows = db.scalars(select(MetricSample).where(MetricSample.device_id == d.id, MetricSample.at > now() - timedelta(days=14)))
    frame = pd.DataFrame([(m.at, uploaded(m)) for m in rows], columns=["at", "bytes"])
    if frame.empty:
        return {"last_gb": 0.0, "limit_gb": s.anomaly_gb_per_hour, "anomaly": False, "reason": "", "mean_gb": 0.0}
    frame["at"] = pd.to_datetime(frame["at"])
    return analyse(frame, now(), s.anomaly_gb_per_hour, s.anomaly_sigma)


def check(db: Session, d: Device) -> None:
    r = report(db, d)
    if not r["anomaly"]:
        return
    isolate = settings.get(db, "dlp").auto_isolate and not d.auto_isolate_exempt
    new = raise_alert(db, "network_anomaly", "critical", "Unusual upload traffic",
                      f"Sent {r['last_gb']:.2f} GB in the last hour, {r['reason']}." + (" The network was cut off automatically." if isolate else ""), d)
    # Only on a new alert: once an admin reconnects the machine, the same hour must not cut it off again.
    if new and isolate and not d.isolated:
        set_isolated(db, d, True, "Automatic: unusual upload traffic")


def days_to_full(db: Session, d: Device) -> float | None:
    """Straight-line forecast from daily disk use; None while there is too little data or no growth."""
    rows = db.execute(select(MetricSample.at, MetricSample.disk).where(MetricSample.device_id == d.id, MetricSample.at > now() - timedelta(days=14))).all()
    if not rows:
        return None
    s = pd.DataFrame(rows, columns=["at", "disk"]).set_index("at")["disk"]
    s.index = pd.to_datetime(s.index)
    daily = s.resample("1D").mean().dropna()
    if len(daily) < 3:
        return None
    x = pd.Series((daily.index - daily.index[0]).days, index=daily.index, dtype=float)
    slope = float(x.cov(daily) / x.var())
    return round((100 - float(daily.iloc[-1])) / slope, 1) if slope > 0.05 else None
