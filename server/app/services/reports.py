"""Daily, weekly and monthly reports as PDF and Excel, made on schedule or on request."""
import io
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import config
from ..db import now
from ..models import Alert, Device, FileTransfer, HardwareChange, NetworkHost, Report, Ticket, UsbEvent, uid
from ..security import _fernet, write_private
from . import notify, productivity, settings
from .commands import is_online

log = logging.getLogger("crosslab.reports")
FONTS = Path(__file__).resolve().parent.parent / "fonts"
MIME = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
KM = {
    "Daily report": "របាយការណ៍ប្រចាំថ្ងៃ", "Weekly report": "របាយការណ៍ប្រចាំសប្ដាហ៍", "Monthly report": "របាយការណ៍ប្រចាំខែ", "Report": "របាយការណ៍",
    "Summary": "សង្ខេប", "Machines": "ម៉ាស៊ីន", "Machines online now": "ម៉ាស៊ីន Online ឥឡូវនេះ", "Cut off the network": "ផ្តាច់ពីបណ្តាញ", "Unknown devices on the network": "ឧបករណ៍មិនស្គាល់ក្នុងបណ្តាញ",
    "Alerts": "ការជូនដំណឹង", "Critical alerts": "ការជូនដំណឹងធ្ងន់ធ្ងរ", "USB drives blocked": "USB ត្រូវបានបិទ", "Files copied out": "ឯកសារចម្លងចេញ", "Hardware changes": "ការដោះដូរគ្រឿងបន្លាស់",
    "New tickets": "សំណើជំនួយថ្មី", "Open tickets": "សំណើមិនទាន់ដោះស្រាយ", "Productivity score": "ពិន្ទុផលិតភាព",
    "Productivity by machine": "ផលិតភាពតាមម៉ាស៊ីន", "Machine": "ម៉ាស៊ីន", "User": "អ្នកប្រើ", "Department": "ផ្នែក", "Productive": "មានផលិតភាព", "Unproductive": "គ្មានផលិតភាព", "Neutral": "អព្យាក្រឹត", "Idle": "ទំនេរ", "Score": "ពិន្ទុ",
    "Most used apps and websites": "កម្មវិធី និងវេបសាយប្រើច្រើន", "Name": "ឈ្មោះ", "Category": "ក្រុម", "Time": "រយៈពេល", "When": "ពេលវេលា", "Severity": "កម្រិត", "Status": "ស្ថានភាព",
    "What": "អ្វី", "File": "ឯកសារ", "To": "ទៅកាន់", "Size (MB)": "ទំហំ (MB)", "Number": "ចំនួន", "Type": "ប្រភេទ", "Problem": "បញ្ហា", "Reporter": "អ្នករាយការណ៍", "Tickets": "សំណើជំនួយ",
    "critical": "ធ្ងន់ធ្ងរ", "warning": "ប្រុងប្រយ័ត្ន", "info": "ព័ត៌មាន", "open": "បើក", "ack": "បានទទួលដឹង", "resolved": "ដោះស្រាយរួច", "closed": "បិទ", "in_progress": "កំពុងដោះស្រាយ",
    "productive": "មានផលិតភាព", "unproductive": "គ្មានផលិតភាព", "neutral": "អព្យាក្រឹត", "Nothing in this period": "គ្មានទិន្នន័យក្នុងចន្លោះនេះ", "Made on": "បង្កើតនៅ", "more rows in the Excel file": "ជួរទៀតក្នុងឯកសារ Excel",
}


def _hours(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}"


def collect(db: Session, kind: str, start: date, end: date, lang: str) -> dict:
    """{"title", "period", "org", "made", "facts": [(label, value)], "tables": [{"title", "head", "rows", "widths"}]}"""
    T = (lambda s: KM.get(s, s)) if lang == "km" else (lambda s: s)
    g = settings.get(db, "general")
    tz = ZoneInfo(g.timezone)
    # Events are stored in UTC, the report is about local days.
    utc = lambda d: datetime(d.year, d.month, d.day, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    a, b = utc(start), utc(end + timedelta(days=1))
    local = lambda t: t.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%d/%m %H:%M")
    within = lambda m, col=None: ((c := m.at if col is None else col) >= a, c < b)
    ds = {d.id: d for d in db.scalars(select(Device).where(Device.revoked.is_(False)))}
    who = lambda id: ds[id].name if id in ds else "–"
    count = lambda m, *w: db.scalar(select(func.count(m.id)).where(*w))
    alerts = list(db.scalars(select(Alert).where(*within(Alert)).order_by(Alert.at.desc())))
    files = list(db.scalars(select(FileTransfer).where(*within(FileTransfer)).order_by(FileTransfer.size.desc()).limit(5000)))
    tickets = list(db.scalars(select(Ticket).where(*within(Ticket, Ticket.created_at)).order_by(Ticket.id.desc())))
    work = productivity.summary(db, start, end)
    score = lambda v: "–" if v is None else f"{v}%"
    tables = [
        {"title": T("Productivity by machine"), "head": [T(x) for x in ("Machine", "User", "Department", "Productive", "Unproductive", "Neutral", "Idle", "Score")], "widths": [34, 28, 28, 22, 24, 20, 16, 14],
         "rows": [[r["name"], r["user"], r["department"] or "–", *(_hours(r[k]) for k in ("productive", "unproductive", "neutral", "idle")), score(r["score"])] for r in work["devices"]]},
        {"title": T("Most used apps and websites"), "head": [T(x) for x in ("Name", "Category", "Time")], "widths": [90, 50, 30], "rows": [[r["name"], T(r["category"]), _hours(r["seconds"])] for r in work["top"]]},
        {"title": T("Alerts"), "head": [T(x) for x in ("When", "Severity", "What", "Status")], "widths": [26, 26, 104, 30], "rows": [[local(x.at), T(x.severity), x.title, T(x.status)] for x in alerts]},
        {"title": T("Files copied out"), "head": [T(x) for x in ("When", "Machine", "File", "To", "Size (MB)")], "widths": [26, 34, 62, 42, 22],
         "rows": [[local(x.at), who(x.device_id), x.filename, x.target, round(x.size / 1024 ** 2, 1)] for x in files]},
        {"title": T("Tickets"), "head": [T(x) for x in ("When", "Machine", "Reporter", "Problem", "Status")], "widths": [26, 34, 32, 64, 30], "rows": [[local(x.created_at), who(x.device_id), x.reporter, x.title, T(x.status)] for x in tickets]},
    ]
    severity = Counter(x.severity for x in alerts)
    facts = [(T("Machines"), len(ds)), (T("Machines online now"), sum(map(is_online, ds.values()))), (T("Cut off the network"), sum(d.isolated for d in ds.values())),
             (T("Unknown devices on the network"), count(NetworkHost, NetworkHost.trusted.is_(False), NetworkHost.online.is_(True))),
             (T("Alerts"), len(alerts)), (T("Critical alerts"), severity["critical"]), (T("USB drives blocked"), count(UsbEvent, UsbEvent.action == "blocked", *within(UsbEvent))),
             (T("Files copied out"), count(FileTransfer, *within(FileTransfer))), (T("Hardware changes"), count(HardwareChange, *within(HardwareChange))),
             (T("New tickets"), len(tickets)), (T("Open tickets"), count(Ticket, Ticket.status != "closed")), (T("Productivity score"), score(work["total"]["score"]))]
    f = lambda d: d.strftime("%d/%m/%Y")
    return {"title": T({"daily": "Daily report", "weekly": "Weekly report", "monthly": "Monthly report"}.get(kind, "Report")), "period": f(start) if start == end else f"{f(start)} – {f(end)}",
            "org": g.org_name, "made": f"{T('Made on')} {datetime.now(tz):%d/%m/%Y %H:%M}", "summary": T("Summary"), "empty": T("Nothing in this period"), "more": T("more rows in the Excel file"), "facts": facts, "tables": tables}


PDF_ROWS = 200


def pdf(d: dict) -> bytes:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    class Doc(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font("latin", "", 8)
            self.set_text_color(110)
            self.cell(0, 6, f"{d['org']} · {d['made']} · {self.page_no()}/{{nb}}", align="C")

    p = Doc(format="A4")
    for name in ("khmer", "latin"):
        for style, weight in (("", "Regular"), ("B", "Bold")):
            p.add_font(name, style, FONTS / f"NotoSansKhmer-{name}-{weight}.ttf")
    p.set_fallback_fonts(["khmer"], exact_match=False)
    p.set_text_shaping(True)  # Khmer vowels and subscripts are unreadable without it
    p.set_margins(12, 14, 12)
    p.set_auto_page_break(True, 16)
    p.set_title(f"{d['title']} {d['period']}")
    p.add_page()
    p.set_font("latin", "B", 18)
    p.cell(0, 11, d["title"], new_x="LMARGIN", new_y="NEXT")
    p.set_font("latin", "", 11)
    p.set_text_color(90)
    p.cell(0, 8, f"{d['org']} · {d['period']}", new_x="LMARGIN", new_y="NEXT")
    p.set_text_color(25)
    p.ln(3)
    head = FontFace(emphasis="BOLD", color=25, fill_color=(232, 239, 250))

    def title(text):
        if p.will_page_break(40):
            p.add_page()
        p.ln(5)
        p.set_font("latin", "B", 13)
        p.cell(0, 9, text, new_x="LMARGIN", new_y="NEXT")
        p.set_font("latin", "", 9)

    title(d["summary"])
    p.set_draw_color(215)
    with p.table(col_widths=(62, 31, 62, 31), first_row_as_headings=False, line_height=6.5, text_align=("LEFT", "RIGHT", "LEFT", "RIGHT")) as t:
        for i in range(0, len(d["facts"]), 2):
            row = t.row()
            for label, value in d["facts"][i:i + 2]:
                row.cell(label)
                row.cell(str(value))
    for x in d["tables"]:
        title(x["title"])
        if not x["rows"]:
            p.cell(0, 7, d["empty"], new_x="LMARGIN", new_y="NEXT")
            continue
        with p.table(col_widths=x["widths"], headings_style=head, line_height=5.5, text_align="LEFT") as t:
            for r in [x["head"], *x["rows"][:PDF_ROWS]]:
                row = t.row()
                for c in r:
                    row.cell(str(c))
        if len(x["rows"]) > PDF_ROWS:
            p.cell(0, 7, f"+ {len(x['rows']) - PDF_ROWS} {d['more']}", new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())


def xlsx(d: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="E8EFFA")

    def put(ws, row, col, v):
        c = ws.cell(row, col)
        c.value = ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v
        if isinstance(v, str):
            c.data_type = "s"  # file names and window titles come from outside: never a formula
        return c

    ws = wb.active
    ws.title = d["summary"][:31]
    put(ws, 1, 1, d["title"]).font = Font(bold=True, size=15)
    put(ws, 2, 1, f"{d['org']} · {d['period']}")
    put(ws, 3, 1, d["made"])
    for i, (label, value) in enumerate(d["facts"], 5):
        put(ws, i, 1, label)
        put(ws, i, 2, value)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 42, 16
    for x in d["tables"]:
        ws = wb.create_sheet(x["title"][:31])
        for c, h in enumerate(x["head"], 1):
            cell = put(ws, 1, c, h)
            cell.font, cell.fill = bold, fill
            ws.column_dimensions[get_column_letter(c)].width = max(12, x["widths"][c - 1] * 0.62)
        for r, row in enumerate(x["rows"], 2):
            for c, v in enumerate(row, 1):
                put(ws, r, c, v)
        ws.freeze_panes = "A2"
        if x["rows"]:
            ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def create(db: Session, kind: str, start: date, end: date, by: str) -> Report:
    data = collect(db, kind, start, end, settings.get(db, "reports").language)
    r = Report(kind=kind, start=start.isoformat(), end=end.isoformat(), created_by=by, filename=uid())
    # Encrypted like the screenshots: this is staff data.
    for ext, make in (("pdf", pdf), ("xlsx", xlsx)):
        write_private(config.path("reports", f"{r.filename}.{ext}"), _fernet.encrypt(make(data)))
    db.add(r)
    db.flush()
    return r


def read(r: Report, ext: str) -> bytes:
    return _fernet.decrypt(config.path("reports", f"{r.filename}.{ext}").read_bytes())


def download_name(r: Report, ext: str) -> str:
    return f"crosslab-{r.kind}-{r.start}{'' if r.start == r.end else '_' + r.end}.{ext}"


def remove_files(r: Report) -> None:
    for ext in MIME:
        config.path("reports", f"{r.filename}.{ext}").unlink(missing_ok=True)


def send(db: Session, r: Report) -> None:
    """Emails it and notes the outcome on the report."""
    s, org = settings.get(db, "reports"), settings.get(db, "general").org_name
    try:
        notify.send_files(f"{org}: CrossLab {r.kind} report {r.start} – {r.end}", [(download_name(r, ext), read(r, ext), mime) for ext, mime in MIME.items()], s.recipients)
        r.delivery = "sent"
    except RuntimeError as e:
        r.delivery = f"failed: {e}"[:255]
        log.warning("report %s was not sent: %s", r.id, e)


def previous(kind: str, today: date) -> tuple[date, date]:
    """The last finished day, week (Monday to Sunday) or month."""
    if kind == "daily":
        return today - timedelta(days=1), today - timedelta(days=1)
    if kind == "weekly":
        monday = today - timedelta(days=today.weekday() + 7)
        return monday, monday + timedelta(days=6)
    last = today.replace(day=1) - timedelta(days=1)
    return last.replace(day=1), last


def scheduled(db: Session, at: datetime | None = None) -> list[Report]:
    """A server that was off at the set time makes the report when it is back; each period is made once."""
    s = settings.get(db, "reports")
    at = at or datetime.now(ZoneInfo(settings.get(db, "general").timezone))
    made = []
    if at.strftime("%H:%M") < s.time:
        return made
    for kind in ("daily", "weekly", "monthly"):
        if not getattr(s, kind):
            continue
        start, end = previous(kind, at.date())
        if db.scalar(select(Report.id).where(Report.kind == kind, Report.start == start.isoformat(), Report.created_by == "schedule").limit(1)):
            continue
        r = create(db, kind, start, end, "schedule")
        db.commit()  # before the email, so that a crash while sending cannot send it twice
        made.append(r)
        if s.email:
            send(db, r)
            db.commit()
    return made
