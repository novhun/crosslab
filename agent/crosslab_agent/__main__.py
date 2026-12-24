"""python -m crosslab_agent enroll | run | watchdog | session | install | uninstall | status"""
import argparse
import getpass
import sys


def main() -> int:
    p = argparse.ArgumentParser(prog="crosslab_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enroll", help="register this machine with the server")
    e.add_argument("--server", required=True)
    e.add_argument("--token", required=True)
    e.add_argument("--ca", required=True, help="fingerprint of the server's CA, from the dashboard")
    e.add_argument("--no-enforce", action="store_true", help="observe only: never block, close, isolate, install or shut down")
    for name in ("run", "watchdog", "session", "install", "uninstall", "status"):
        sub.add_parser(name)
    w = sub.add_parser("window", help="used by the tray app")
    w.add_argument("mode", choices=["lock", "time"])
    a = p.parse_args()

    if a.cmd == "run":
        from .agent import main as run
        return run()
    if a.cmd == "watchdog":
        from .watchdog import main as run
        return run()
    if a.cmd == "window":
        from .windows import main as run
        return run(a.mode)
    if a.cmd == "session":
        from .session import main as run
        return run()

    from . import VERSION
    from .store import HOME, STATE, is_admin, read_json
    if a.cmd == "status":
        from .watchdog import ALIVE, SELF_ALIVE, alive, pid_running
        s = read_json(STATE, {})
        print(f"version   {VERSION}\nhome      {HOME}\nserver    {s.get('server', 'not enrolled, or run this as administrator')}\nenforcing {bool(s.get('enforce'))}")
        for name, path in (("agent", ALIVE), ("watchdog", SELF_ALIVE)):
            pid, age = alive(path)
            print(f"{name:<9} {'running, pid ' + str(pid) if pid_running(pid) and age < 60 else 'not running'}")
        return 0
    if a.cmd == "enroll":
        from .client import enroll
        from .inventory import os_version
        s = enroll(a.server, a.token, a.ca, os_version(), not a.no_enforce)
        print(f"Enrolled as {s['device_id']}")
        return 0

    if not is_admin():
        print("Run this as administrator (sudo)", file=sys.stderr)
        return 1
    from . import service
    if a.cmd == "install":
        service.protect()
        service.install()
        print("CrossLab agent is installed and running")
    else:
        try:
            from .client import Client
            Client().post("/events", {"events": [{"kind": "tamper", "detail": f"The agent was uninstalled by {getpass.getuser()}"}]})
        except (Exception, SystemExit) as err:
            print(f"The server was not told: {err}", file=sys.stderr)
        service.uninstall()
        print(f"Removed. You can now delete {HOME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
