"""How working time was used, per day, machine and program."""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ActivityDay, Device, IdlePeriod
from . import policy


def _blank() -> dict:
    return {"productive": 0, "neutral": 0, "unproductive": 0, "idle": 0}


def score(v: dict) -> int | None:
    """Productive share of the time that was judged, in percent. Neutral and idle time count neither way."""
    judged = v["productive"] + v["unproductive"]
    return round(100 * v["productive"] / judged) if judged else None


def summary(db: Session, start: date, end: date, department_id: int | None = None, device_id: str | None = None) -> dict:
    q = select(Device)
    if department_id:
        q = q.where(Device.department_id == department_id)
    if device_id:
        q = q.where(Device.id == device_id)
    ds = {d.id: d for d in db.scalars(q)}
    classify = policy.Classifier(db)
    a, b = start.isoformat(), end.isoformat()
    days = {(start + timedelta(days=i)).isoformat(): _blank() for i in range((end - start).days + 1)}
    people, top, total = {i: _blank() for i in ds}, defaultdict(int), _blank()
    for r in db.scalars(select(ActivityDay).where(ActivityDay.day >= a, ActivityDay.day <= b)):
        if r.device_id not in ds:
            continue
        c = classify(r.app, r.domain, ds[r.device_id].department_id)
        for bucket in (days[r.day], people[r.device_id], total):
            bucket[c] += r.seconds
        top[(r.domain or r.app, "domain" if r.domain else "app", c)] += r.seconds
    for r in db.scalars(select(IdlePeriod).where(IdlePeriod.day >= a, IdlePeriod.day <= b)):
        if r.device_id in ds:
            for bucket in (days[r.day], people[r.device_id], total):
                bucket["idle"] += r.seconds
    return {"days": [{"day": k, **v} for k, v in days.items()], "total": {**total, "score": score(total)},
            "devices": sorted(({"id": i, "name": ds[i].name, "user": ds[i].assigned_user, "department": ds[i].department.name if ds[i].department else None, **v, "score": score(v)}
                               for i, v in people.items() if any(v.values())), key=lambda x: -x["productive"]),
            "top": [{"name": n, "kind": k, "category": c, "seconds": s} for (n, k, c), s in sorted(top.items(), key=lambda x: -x[1])[:25]]}
