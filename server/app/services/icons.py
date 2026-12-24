"""Icons of the installed programs."""
import base64
import binascii
import hashlib
import io

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AppIcon

MAX_BYTES = 40_000


def missing(db: Session, names: list[str]) -> list[str]:
    have = set(db.scalars(select(AppIcon.name)))
    return [n for n in dict.fromkeys(names) if n[:255].lower() not in have][:3000]


def digests(db: Session) -> dict[str, str]:
    """{program name in lower case: digest}"""
    return dict(db.execute(select(AppIcon.name, AppIcon.digest)).all())


def store(db: Session, name: str, data: str) -> bool:
    """Drawn anew, so that only a plain picture is kept, whatever the machine sent. The first one for a name stays."""
    key = name.strip()[:255].lower()
    try:
        raw = base64.b64decode(data, validate=True)
        img = Image.open(io.BytesIO(raw), formats=["PNG"])
        if len(raw) > 4 * MAX_BYTES or max(img.size) > 256:
            return False
        img = img.convert("RGBA")
    except (binascii.Error, ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        return False
    img.thumbnail((64, 64))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    png = out.getvalue()
    if not key or len(png) > MAX_BYTES or db.scalar(select(AppIcon.id).where(AppIcon.name == key)):
        return False
    db.add(AppIcon(name=key, digest=hashlib.sha256(png).hexdigest(), png=png))
    db.flush()
    return True
