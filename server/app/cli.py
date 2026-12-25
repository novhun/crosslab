"""python -m app.cli run | db ... | create-admin | check-update | update"""
import argparse
import asyncio
import getpass
import ssl
import subprocess
import sys

from .config import ROOT_DIR, config, version


async def renew(servers):
    """This computer got another address, or the certificate gets old: new connections get the new one, without a restart."""
    from pathlib import Path

    from .services import pki
    used = Path(pki.server_cert()[0]).read_bytes()
    while True:
        await asyncio.sleep(20)
        try:
            crt, key = await asyncio.to_thread(pki.server_cert)
            if (new := Path(crt).read_bytes()) != used:
                for s in servers:
                    s.config.ssl.load_cert_chain(crt, key)
                used = new
                print(f"This computer has another address now. Agents: {config.agent_url}", flush=True)
        except Exception as e:  # tried again in 20 seconds
            print(f"The server certificate could not be renewed: {e}", file=sys.stderr, flush=True)


async def serve():
    import uvicorn

    from .main import agent_app, app, mobile_app
    from .services import pki
    from .tls import CertProtocol

    crt, key = pki.server_cert()
    tls = {"ssl_certfile": crt, "ssl_keyfile": key}
    # Agents hold their WebSocket open for good, so a stop must not wait for them.
    common = {"log_level": "warning", "proxy_headers": False, "timeout_graceful_shutdown": 2}
    servers = [
        uvicorn.Server(uvicorn.Config(app, host=config.admin_host, port=config.admin_port, **common, **(tls if config.admin_tls else {}))),
        # CERT_OPTIONAL, because a new machine has no certificate until it enrolls; every other call demands one.
        uvicorn.Server(uvicorn.Config(agent_app, host=config.agent_host, port=config.agent_port, **common, lifespan="off",
                                      http=CertProtocol, ssl_ca_certs=str(config.path("pki", "ca.crt")), ssl_cert_reqs=ssl.CERT_OPTIONAL, **tls)),
    ]
    if config.mobile_port:
        own = {"ssl_certfile": config.mobile_cert, "ssl_keyfile": config.mobile_key} if config.mobile_cert else tls
        servers.append(uvicorn.Server(uvicorn.Config(mobile_app, host=config.agent_host, port=config.mobile_port, **common, lifespan="off", **own)))
    print(f"CrossLab {version()}\n  Dashboard  {'https' if config.admin_tls else 'http'}://{config.admin_host}:{config.admin_port}\n  Agents     {config.agent_url}" + (f"\n  Phones     {config.mobile_link}" if config.mobile_port else ""), flush=True)
    tasks = [asyncio.create_task(s.serve()) for s in servers]
    renewal = asyncio.create_task(renew([s for s in servers if s.config.ssl_certfile == crt]))
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    # uvicorn handles Ctrl+C per server, so when one stops the other must follow.
    for s in servers:
        s.should_exit = True
    renewal.cancel()
    await asyncio.gather(*tasks)


def create_admin(a):
    from sqlalchemy import select

    from .db import SessionLocal, engine
    from .models import User
    from .security import hash_password
    from .services import audit
    from .services.migrate import upgrade
    upgrade(engine)
    pw = getpass.getpass("Password (10+ characters): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    if len(pw) < 10:
        sys.exit("The password must have at least 10 characters")
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == a.username)) or User(username=a.username)
        u.password_hash, u.role, u.is_active, u.locked_until = hash_password(pw), "admin", True, None
        db.add(u)
        audit.log(db, "server console", "user.create-admin", a.username)
        db.commit()
    print(f"Admin {a.username} is ready")


def database(a):
    from .db import engine, make_engine
    from .services import migrate
    if a.action == "status":
        s = migrate.status(engine)
        print(f"engine:  {engine.dialect.name}\ncurrent: {s['current'] or '(empty)'}\nlatest:  {s['head']}\nknown:   {', '.join(s['revisions'])}")
    elif a.action == "upgrade":
        saved = migrate.upgrade(engine, a.arg or "head")
        print(f"Database is at {migrate.status(engine)['current']}" + (f"\nBackup: {saved}" if saved else ""))
    elif a.action == "downgrade":
        if not a.arg:
            sys.exit("Say which version, for example: db downgrade 0001")
        saved = migrate.downgrade(engine, a.arg)
        print(f"Database is at {migrate.status(engine)['current']}" + (f"\nBackup: {saved}" if saved else ""))
    elif a.action == "backup":
        saved = migrate.backup(engine)
        print(f"Backup: {saved}" if saved else "Use pg_dump or mysqldump for this engine")
    else:
        if not a.arg:
            sys.exit("Give the target address, for example: db copy postgresql+psycopg://user:password@host/crosslab")
        counts = migrate.copy_all(engine, make_engine(a.arg))
        print(f"Copied {sum(counts.values())} rows in {len(counts)} tables. Now set CROSSLAB_DATABASE_URL to the new address and restart.")


def check_update(_):
    from .db import SessionLocal, engine
    from .services import updates
    from .services.migrate import upgrade
    upgrade(engine)
    with SessionLocal() as db:
        r = updates.check(db)
    if not r["configured"]:
        sys.exit("Set the repository address first: Settings > Updates")
    if r["error"]:
        sys.exit(r["error"])
    print(f"Installed {r['current']}, latest {r['latest'] or 'no version tags'}: " + ("update available" if r["update_available"] else "up to date"))


def update(_):
    """Move this checkout to the newest version tag, then dependencies, dashboard and database."""
    from .db import SessionLocal
    from .services import updates
    if not (ROOT_DIR / ".git").exists():
        sys.exit("This folder is not a Git checkout. Install CrossLab with git clone to use this command.")
    if updates.git("status", "--porcelain"):
        sys.exit("There are local changes in this folder. Commit or undo them first; nothing was changed.")
    with SessionLocal() as db:
        r = updates.check(db)
    if r["error"] or not r["configured"]:
        sys.exit(r["error"] or "Set the repository address first: Settings > Updates")
    if not r["update_available"]:
        sys.exit(f"Already up to date ({r['current']})")
    with SessionLocal() as db:
        from .services import settings
        url = settings.get(db, "updates").repo_url
    tag = r["latest"]
    updates.git("fetch", "--", url, f"refs/tags/{tag}:refs/tags/{tag}", timeout=600)
    updates.git("checkout", "--detach", tag)
    run = lambda *c, cwd: subprocess.run(c, cwd=cwd, check=True)
    run(sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt", cwd=ROOT_DIR / "server")
    run("npm", "ci", cwd=ROOT_DIR / "web")
    run("npm", "run", "build", cwd=ROOT_DIR / "web")
    # A new process, so the migration runs with the new code.
    run(sys.executable, "-m", "app.cli", "db", "upgrade", cwd=ROOT_DIR / "server")
    print(f"Updated to {tag}. Restart the server.")


def update_agents(a):
    """Queues the update; every agent fetches it from the running server at its next contact, within a minute."""
    from sqlalchemy import select

    from .db import SessionLocal, engine
    from .models import Command, Device
    from .services import audit, updates
    from .services.commands import find_devices, is_online, queue
    from .services.migrate import status
    if not status(engine)["up_to_date"]:
        sys.exit("The server has not been started with this version yet. Start it (or restart it), then run this again.")
    want = updates.agent_version()
    with SessionLocal() as db:
        every = select(Device).where(Device.revoked.is_(False), Device.kind == "agent").order_by(Device.hostname)
        targets = [d for n in a.name for d in find_devices(db, n)] if a.name else list(db.scalars(every))
        missing = [n for n in a.name if not find_devices(db, n)]
        if missing:
            sys.exit(f"No machine is called {', '.join(missing)}")
        sent = 0
        for d in targets:
            waiting = db.scalar(select(Command.id).where(Command.device_id == d.id, Command.type == "update_agent", Command.status.in_(["queued", "running"])).limit(1))
            if d.kind != "agent" or d.agent_version == want:
                note = f"already {want}"
            elif waiting:
                note = "is updating already"
            else:
                queue(db, d, "update_agent", {"version": want, "sha256": updates.agent_update()[1]}, "server console")
                sent += 1
                note = f"{d.agent_version} -> {want}" + ("" if is_online(d) else ", when it is online again")
            print(f"  {d.name:<32} {note}")
        if sent:
            audit.log(db, "server console", "job.update_agent", want, {"devices": sent})
        db.commit()
    print(f"{sent} update(s) sent. They take about a minute; the result is on each machine's page under Commands." if sent else "Nothing to do.")


def main():
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="start the server").set_defaults(fn=lambda _: asyncio.run(serve()))
    d = sub.add_parser("db", help="database versions and moving to another engine")
    d.add_argument("action", choices=["status", "upgrade", "downgrade", "backup", "copy"])
    d.add_argument("arg", nargs="?", help="version, or target database address for copy")
    d.set_defaults(fn=database)
    c = sub.add_parser("create-admin", help="create an admin, or reset one's password")
    c.add_argument("username")
    c.set_defaults(fn=create_admin)
    sub.add_parser("check-update").set_defaults(fn=check_update)
    sub.add_parser("update").set_defaults(fn=update)
    g = sub.add_parser("update-agents", help="update the agent on all machines, or on those named")
    g.add_argument("name", nargs="*", help="name or IP address of a machine")
    g.set_defaults(fn=update_agents)
    a = p.parse_args()
    try:
        a.fn(a)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
