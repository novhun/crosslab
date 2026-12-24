"""Two separate apps: the dashboard (admin port) and the agent API (agent port). Neither exposes the other."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from .config import ROOT_DIR, config, version
from .db import SessionLocal, engine
from .models import User
from .routers import agent, auth, crud, devices, hooks, mobile, network, operations, remote, reports, seats
from .security import COOKIE, session_user
from .services.hub import hub
from .services.migrate import upgrade
from .services.scheduler import Scheduler
from .services.seed import seed

DIST = ROOT_DIR / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    upgrade(engine)
    hub.loop = asyncio.get_running_loop()
    with SessionLocal() as db:
        seed(db)
        if not db.scalar(select(func.count(User.id))):
            print(f"\n  First start: open the dashboard and create the admin account.\n  Setup code: {auth.setup_code()}\n", flush=True)
    scheduler = Scheduler()
    if config.background_jobs:
        scheduler.start()
    yield
    scheduler.stop.set()


app = FastAPI(title="CrossLab", version=version(), lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    # A custom header cannot be sent cross-site without CORS, which is never granted: this stops CSRF,
    # including from other apps on localhost, which SameSite cookies do not.
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD") and request.headers.get("x-crosslab") != "1":
        return JSONResponse({"detail": "Missing X-CrossLab header"}, 403)
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith("/api/docs"):
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-ancestors 'none'"
    if config.admin_tls:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    return r


api = APIRouter(prefix="/api")
for r in (auth.router, devices.router, network.router, operations.router, remote.router, reports.router, seats.router, *crud.routers):
    api.include_router(r)
app.include_router(api)
app.include_router(hooks.router)


def _ws_user(token):
    with SessionLocal() as db:
        return session_user(db, token) is not None


@app.websocket("/api/ws")
async def admin_ws(ws: WebSocket):
    if not await run_in_threadpool(_ws_user, ws.cookies.get(COOKIE)):
        await ws.close(4401)
        return
    await ws.accept()
    hub.admins.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.admins.discard(ws)


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "hooks/")):
            return JSONResponse({"detail": "Not found"}, 404)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})

agent_app = FastAPI(title="CrossLab agent API", docs_url=None, redoc_url=None, openapi_url=None)
agent_app.include_router(agent.router)

mobile_app = FastAPI(title="CrossLab for phones", docs_url=None, redoc_url=None, openapi_url=None)
mobile_app.include_router(mobile.router)
mobile_app.middleware("http")(mobile.guard)
