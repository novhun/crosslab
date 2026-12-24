"""The agent's door for this machine's own user: the tray app, the support form and the browser extension.
Listens on 127.0.0.1 only."""
from __future__ import annotations


import html
import json
import logging
import re
import secrets
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .rules import blocked_domains
from .store import SESSION, write

log = logging.getLogger("agent.local")
PORT = 47615
BROWSERS = ("chrome", "google chrome", "msedge", "microsoft edge", "firefox", "brave", "brave browser", "opera", "vivaldi", "arc", "safari", "chromium", "google-chrome", "microsoft-edge")
# Chromium does not tell extensions about private windows, but the title still shows them.
PRIVATE = re.compile(r"incognito|inprivate|private browsing", re.I)
MAX_BODY = 20 * 1024 * 1024

FORM = """<!doctype html><html lang="km"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>ស្នើសុំជំនួយ IT</title>
<style>body{font:16px/1.6 system-ui,"Khmer OS","Noto Sans Khmer",sans-serif;max-width:560px;margin:40px auto;padding:0 20px;color:#1f2328}
label{display:block;margin:18px 0 6px;font-weight:600}input[type=text],textarea,select{width:100%;box-sizing:border-box;font:inherit;padding:9px 12px;border:1px solid #c9ced6;border-radius:8px}
button{margin-top:22px;font:inherit;font-weight:600;padding:10px 26px;border:0;border-radius:8px;background:#1677ff;color:#fff;cursor:pointer}img{width:100%;border:1px solid #c9ced6;border-radius:8px;margin-top:8px}
.row{display:flex;gap:8px;align-items:center;margin-top:20px}.row label{margin:0}p{color:#59636e}</style>
<h1>ស្នើសុំជំនួយ IT<br><small>IT support request</small></h1><p>ព័ត៌មានម៉ាស៊ីននេះនឹងភ្ជាប់ទៅដោយស្វ័យប្រវត្តិ។ This computer's details are attached automatically.</p>
<form method="post"><label for="t">បញ្ហា / Problem</label><input id="t" type="text" name="title" required minlength="3" maxlength="200" autofocus>
<label for="d">ពិពណ៌នា / Details</label><textarea id="d" name="description" rows="5" maxlength="5000"></textarea>
<label for="p">កម្រិតបន្ទាន់ / Priority</label><select id="p" name="priority"><option value="normal">ធម្មតា / Normal</option><option value="high">បន្ទាន់ / Urgent</option><option value="low">មិនប្រញាប់ / Low</option></select>
<!--SHOT--><button>ផ្ញើ / Send</button></form></html>"""
SHOT = """<div class="row"><input type="checkbox" id="s" name="shot" value="1" checked><label for="s">ភ្ជាប់រូបថតអេក្រង់នេះ / Attach this screenshot</label></div><img alt="Screenshot" src="data:image/jpeg;base64,%s">"""
DONE = """<!doctype html><html lang="km"><meta charset="utf-8"><title>CrossLab</title><body style="font:18px system-ui,'Khmer OS',sans-serif;text-align:center;margin-top:18vh"><h1>%s</h1><p>%s</p></body></html>"""


class LocalApi:
    def __init__(self, agent):
        self.agent = agent
        self.token = secrets.token_urlsafe(24)
        self.domain, self.domain_at, self.url = "", 0.0, ""
        self.window: dict | None = None        # what is in front now, for the detailed history
        self.outbox: list[dict] = []           # waiting for the tray app: messages, screenshots, lock
        self.drafts: dict[str, dict] = {}      # support forms that are open
        self.last_sync = 0.0
        self.idle_seconds = 0.0
        self.idle_since: datetime | None = None
        self.user = ""

    @property
    def has_session(self) -> bool:
        return time.time() - self.last_sync < 20

    def start(self) -> None:

        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                api.handle(self, "GET")

            def do_POST(self):
                api.handle(self, "POST")

            def do_OPTIONS(self):
                api.handle(self, "OPTIONS")

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = False  # on Windows it would let another program share the port

        server = Server(("127.0.0.1", PORT), Handler)
        write(SESSION, json.dumps({"port": PORT, "token": self.token}), 0o644)
        threading.Thread(target=server.serve_forever, daemon=True, name="local").start()

    # ---------- http ----------
    def reply(self, h, code: int, body, type="application/json", origin="") -> None:
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        h.send_response(code)
        h.send_header("Content-Type", f"{type}; charset=utf-8")
        h.send_header("Content-Length", str(len(data)))
        h.send_header("Cache-Control", "no-store")
        h.send_header("X-Frame-Options", "DENY")
        if origin:
            h.send_header("Access-Control-Allow-Origin", origin)
            h.send_header("Access-Control-Allow-Headers", "content-type")
        h.end_headers()
        h.wfile.write(data)

    def handle(self, h, method: str) -> None:
        try:
            # A web page cannot forge these: Host stops DNS rebinding, Origin tells an extension from a site.
            if h.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
                return self.reply(h, 403, {"error": "bad host"})
            size = int(h.headers.get("Content-Length") or 0)
            if size > MAX_BODY:
                return self.reply(h, 413, {"error": "too large"})
            raw = h.rfile.read(size) if size else b""
            path = h.path.split("?")[0]
            if path.startswith("/ext/"):
                origin = h.headers.get("Origin", "")
                if not origin.startswith(("chrome-extension://", "moz-extension://")):
                    return self.reply(h, 403, {"error": "extensions only"})
                return self.reply(h, 200, {} if method == "OPTIONS" else self.extension(path, json.loads(raw or b"{}")), origin=origin)
            if path.startswith("/ticket/"):
                return self.ticket(h, method, path.rsplit("/", 1)[1], raw)
            if path.startswith("/session/"):
                if not secrets.compare_digest(h.headers.get("X-CrossLab-Session", "").encode(), self.token.encode()):
                    return self.reply(h, 403, {"error": "bad token"})
                return self.reply(h, 200, self.session(path, json.loads(raw or b"{}")))
            self.reply(h, 404, {"error": "not found"})
        except (ValueError, KeyError, TypeError) as e:
            self.reply(h, 400, {"error": type(e).__name__})
        except OSError:
            pass

    # ---------- tray app ----------
    def session(self, path: str, d: dict) -> dict:
        if path == "/session/sync":
            self.activity(str(d.get("app") or ""), float(d.get("idle") or 0), str(d.get("user") or "")[:120], str(d.get("title") or "")[:255])
            out, self.outbox = self.outbox, []
            p = self.agent.policy
            return {"do": out, "tracking": p.get("tracking", False), "org": p.get("org_name", "CrossLab"), "titles": bool(p.get("tracking") and p.get("window_titles")), "clipboard": p.get("clipboard"),
                    "sees": [k for k, on in (("history", p.get("history")), ("titles", p.get("window_titles")), ("urls", p.get("full_urls")), ("screenshots", p.get("screenshot")), ("clipboard", p.get("clipboard") is not None)) if on]}
        if path == "/session/clipboard":
            if self.agent.policy.get("clipboard") is not None:
                self.agent.emit({"kind": "clipboard", "what": str(d["what"])[:100], "app": str(d.get("app") or "")[:120], "size": int(d.get("size") or 0)})
            return {}
        if path == "/session/screenshot":
            self.agent.screenshot_done(str(d["command_id"]), d.get("image"), str(d.get("error") or ""))
            return {}
        if path == "/session/draft":
            now = time.time()
            self.drafts = {k: v for k, v in self.drafts.items() if now - v["at"] < 3600}
            id = secrets.token_urlsafe(16)
            self.drafts[id] = {"at": now, "image": d.get("image")}
            return {"url": f"http://127.0.0.1:{PORT}/ticket/{id}"}
        raise KeyError(path)

    def activity(self, app: str, idle: float, user: str, title: str = "") -> None:
        """Called every five seconds by the tray app. The window title only comes along when an admin switched it on."""
        now, wall = time.time(), datetime.now()
        elapsed = min(10.0, now - self.last_sync) if self.last_sync else 0.0
        self.last_sync, self.idle_seconds, self.user = now, idle, user
        policy = self.agent.policy
        if not policy.get("tracking"):
            self.idle_since = None
            self.close_window()
            return
        limit = policy.get("idle_minutes", 10) * 60
        if idle >= limit:
            self.close_window()
            if self.idle_since is None:
                self.idle_since = datetime.fromtimestamp(now - idle)
            elif self.idle_since.date() != wall.date():
                self.close_idle(wall)  # split at midnight so each day gets its own part
                self.idle_since = wall.replace(hour=0, minute=0, second=0, microsecond=0)
            return
        self.close_idle(datetime.fromtimestamp(now - idle))
        if app:
            in_browser = app.lower().removesuffix(".exe") in BROWSERS
            domain = self.domain if in_browser and now - self.domain_at < 40 else ""
            self.agent.count_activity(wall.date().isoformat(), app[:120], domain, elapsed)
            self.track(now, app[:120], domain, "" if in_browser and not domain or PRIVATE.search(title) else title, self.url if domain else "", user)

    def track(self, now: float, app: str, domain: str, title: str, url: str, user: str) -> None:
        """One history row per stretch of time in the same window."""
        p = self.agent.policy
        if not p.get("history"):
            self.window = None
            return
        what = {"app": app, "domain": domain, "title": title if p.get("window_titles") else "", "url": url if p.get("full_urls") else "", "user": user}
        w = self.window
        if w and w["what"] == what and now - w["last"] < 20 and now - w["start"] < 600:
            w["last"] = now
            return
        self.close_window(now)
        self.window = {"what": what, "start": now, "last": now}

    def close_window(self, now: float | None = None) -> None:
        w, self.window = self.window, None
        if not w:
            return
        # The next window took over within one step; after a gap only the time that was seen counts.
        end = now if now and now - w["last"] < 20 else w["last"]
        if end - w["start"] >= 5 and self.agent.policy.get("history"):
            self.agent.queue.add({"kind": "window", "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(w["start"])), "seconds": round(end - w["start"]), **w["what"]})

    def close_idle(self, end: datetime) -> None:
        if self.idle_since:
            start, self.idle_since = self.idle_since, None
            midnight = datetime.combine(end.date(), datetime.min.time())
            end = min(end, midnight) if start.date() != end.date() else end
            secs = int((end - start).total_seconds())
            if secs > 0:
                utc = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(start.timestamp()))
                self.agent.queue.add({"kind": "idle", "day": start.date().isoformat(), "at": utc, "seconds": secs})

    # ---------- browser extension ----------
    def extension(self, path: str, d: dict) -> dict:
        if path == "/ext/activity":
            self.domain, self.domain_at = str(d.get("domain") or "").lower().removeprefix("www.")[:120], time.time()
            self.url = str(d.get("url") or "").split("?")[0].split("#")[0][:500] if self.agent.policy.get("full_urls") else ""
        elif path == "/ext/upload" and self.agent.policy.get("log_file_transfers"):
            domain = str(d.get("domain") or "")[:120]
            self.agent.queue.add(*({"kind": "file", "channel": "cloud", "target": domain, "filename": str(f.get("name"))[:500], "size": int(f.get("size") or 0)} for f in d.get("files", [])[:200]))
            self.agent.wake.set()
        return {"blocked": blocked_domains(self.agent.policy.get("rules", [])), "org": self.agent.policy.get("org_name", "CrossLab")}

    # ---------- support form ----------
    def ticket(self, h, method: str, id: str, raw: bytes) -> None:
        draft = self.drafts.get(id)
        page = lambda code, title, text: self.reply(h, code, DONE % (html.escape(title), html.escape(text)), "text/html")
        if not draft:
            return page(404, "ទំព័រនេះហួសសុពលភាព", "Open the form again from the tray icon.")
        if method == "GET":
            return self.reply(h, 200, FORM.replace("<!--SHOT-->", SHOT.replace("%s", draft["image"]) if draft.get("image") else ""), "text/html")
        from urllib.parse import parse_qs
        f = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
        try:
            r = self.agent.client.post("/tickets", {"reporter": self.user, "title": f["title"], "description": f.get("description", ""),
                                                    "priority": f.get("priority", "normal"), "image": draft["image"] if f.get("shot") else None})
        except Exception as e:
            log.warning("ticket not sent: %s", e)
            return page(502, "ផ្ញើមិនបាន", "The server cannot be reached. Go back and try again; your text is still there.")
        self.drafts.pop(id, None)
        page(200, f"✓ បានផ្ញើសំណើ #{r['id']}", "Your request was sent. You can close this page.")


