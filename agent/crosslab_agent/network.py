"""Cutting the machine off the network, blocking websites, and measuring what leaves to the internet."""
from __future__ import annotations

import ipaddress
import logging
import socket
import threading
import time

import psutil

from .store import DATA, SYSTEM, run

log = logging.getLogger("agent.network")
HOSTS = {"windows": r"C:\Windows\System32\drivers\etc\hosts"}.get(SYSTEM, "/etc/hosts")
BEGIN, END = "# CrossLab begin", "# CrossLab end"
CHAIN = "CROSSLAB_ISOLATE"
CALL_PORT = 47616  # UDP: the server calls here when it has moved (find.py)
FW_BACKUP = DATA / "firewall.wfw"


def _must(cmd: list[str]) -> None:
    r = run(cmd)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]}: {(r.stderr or r.stdout).strip()[:200]}")


# ---------- isolation: only the CrossLab server (and DHCP, to keep the address) stays reachable ----------
def isolate(server_ip: str, port: int) -> None:
    if SYSTEM == "linux":
        release()
        for tool, own in (("iptables", True), ("ip6tables", False)):
            try:
                _must([tool, "-w", "-N", CHAIN])
            except (FileNotFoundError, RuntimeError):
                if own:
                    raise
                continue  # no IPv6 here
            allow = [["-i", "lo"], ["-o", "lo"], ["-p", "udp", "--dport", "67:68"]]
            if own:
                allow += [["-p", "tcp", "-d", server_ip, "--dport", str(port)], ["-p", "tcp", "-s", server_ip, "--sport", str(port)]]
            # "-i lo" only works in a chain reached from INPUT, "-o lo" from OUTPUT, so match on address instead.
            loop = "127.0.0.0/8" if own else "::1/128"
            allow[0:2] = [["-s", loop, "-d", loop]]
            if own:
                allow.append(["-p", "udp", "--dport", str(CALL_PORT), "-m", "addrtype", "--dst-type", "LOCAL"])  # incoming only
            for rule in allow:
                _must([tool, "-w", "-A", CHAIN, *rule, "-j", "ACCEPT"])
            _must([tool, "-w", "-A", CHAIN, "-j", "DROP"])
            for hook in ("INPUT", "OUTPUT", "FORWARD"):
                _must([tool, "-w", "-I", hook, "1", "-j", CHAIN])
    elif SYSTEM == "macos":
        rules = ("set skip on lo0\nblock drop all\n"
                 f"pass out quick proto tcp from any to {server_ip} port {port} keep state\npass quick proto udp from any to any port {{67, 68}}\npass in quick proto udp from any to any port {CALL_PORT} no state\n")
        path = DATA / "isolate.pf"
        path.write_text(rules)
        _must(["pfctl", "-f", str(path)])
        run(["pfctl", "-e"])  # fails harmlessly when pf is already on
        run(["pfctl", "-F", "states"])
    else:
        if not FW_BACKUP.exists():
            _must(["netsh", "advfirewall", "export", str(FW_BACKUP)])
        # Existing allow rules would win over the default block, so switch them all off; release() restores the export.
        _must(["netsh", "advfirewall", "firewall", "set", "rule", "name=all", "new", "enable=no"])
        run(["netsh", "advfirewall", "firewall", "delete", "rule", "name=CrossLab"])  # of an earlier address
        run(["netsh", "advfirewall", "firewall", "add", "rule", "name=CrossLab", "dir=in", "action=allow", "protocol=UDP", f"localport={CALL_PORT}"])
        _must(["netsh", "advfirewall", "firewall", "add", "rule", "name=CrossLab", "dir=out", "action=allow", "protocol=TCP", f"remoteip={server_ip}", f"remoteport={port}"])
        _must(["netsh", "advfirewall", "firewall", "add", "rule", "name=CrossLab DHCP", "dir=out", "action=allow", "protocol=UDP", "remoteport=67"])
        _must(["netsh", "advfirewall", "set", "allprofiles", "firewallpolicy", "blockinbound,blockoutbound"])
        _must(["netsh", "advfirewall", "set", "allprofiles", "state", "on"])


def release() -> None:
    if SYSTEM == "linux":
        for tool in ("iptables", "ip6tables"):
            try:
                for hook in ("INPUT", "OUTPUT", "FORWARD"):
                    while run([tool, "-w", "-D", hook, "-j", CHAIN]).returncode == 0:
                        pass
                run([tool, "-w", "-F", CHAIN])
                run([tool, "-w", "-X", CHAIN])
            except FileNotFoundError:
                pass
    elif SYSTEM == "macos":
        _must(["pfctl", "-f", "/etc/pf.conf"])
    elif FW_BACKUP.exists():
        _must(["netsh", "advfirewall", "import", str(FW_BACKUP)])
        FW_BACKUP.unlink()


def is_isolated() -> bool:
    """Ask the firewall itself, so rules that someone removed by hand are put back."""
    if SYSTEM == "linux":
        try:
            return run(["iptables", "-w", "-C", "OUTPUT", "-j", CHAIN]).returncode == 0
        except FileNotFoundError:
            return False
    if SYSTEM == "macos":
        return "block drop all" in run(["pfctl", "-s", "rules"]).stdout
    return FW_BACKUP.exists() and "BlockOutbound" in run(["netsh", "advfirewall", "show", "allprofiles", "firewallpolicy"]).stdout


# ---------- hosts file ----------
def render_hosts(current: str, domains: list[str], pin: tuple[str, str] | None) -> str:
    """Our lines sit between two markers; everything else in the file is left as it was."""
    keep, inside = [], False
    for line in current.splitlines():
        if line.strip() == BEGIN:
            inside = True
        elif line.strip() == END:
            inside = False
        elif not inside:
            keep.append(line)
    ours = [f"{pin[0]} {pin[1]}"] if pin else []
    for d in sorted(set(domains)):
        for name in dict.fromkeys((d, f"www.{d}", f"m.{d}")):
            ours += [f"0.0.0.0 {name}", f":: {name}"]
    text = "\n".join(keep).rstrip("\n") + "\n"
    return text + "\n".join([BEGIN, *ours, END]) + "\n" if ours else text


def write_hosts(domains: list[str], pin: tuple[str, str] | None) -> bool:
    with open(HOSTS, encoding="utf-8", errors="surrogateescape", newline="") as f:
        current = f.read()
    new = render_hosts(current, domains, pin)
    if new.splitlines() == current.splitlines():
        return False
    # Rewritten in place, not replaced: the file keeps its owner and permissions.
    with open(HOSTS, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(new)
    if SYSTEM == "windows":
        run(["ipconfig", "/flushdns"])
    elif SYSTEM == "macos":
        run(["dscacheutil", "-flushcache"])
        run(["killall", "-HUP", "mDNSResponder"])
    return True


def resolve(host: str) -> str:
    return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]


# ---------- how much of the traffic goes to the internet ----------
def is_external(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return a.is_global and not a.is_multicast


class AttackWatch:
    """Looks at new outgoing connections (TCP SYN) in each three second sample. The limits are far above what a
    browser, a backup or a video call does, because a false alarm may cut someone off."""
    PORTS, HOSTS, FLOOD = 60, 80, 600

    def __init__(self, emit):
        self.emit = emit
        self.syns: dict[tuple[str, int], int] = {}
        self.told: dict[str, float] = {}
        self.expected: dict[int, float] = {}
        self.scanner: set[int] = set()  # on the computer of the server, which looks at the network itself

    def expect(self, port: int, seconds: float) -> None:
        """The agent itself is about to look for its server on this port."""
        self.expected[port] = time.time() + seconds

    def syn(self, dst: str, port: int) -> None:
        if port in self.scanner and not is_external(dst):
            return
        self.syns[(dst, port)] = self.syns.get((dst, port), 0) + 1

    def check(self) -> None:
        syns, self.syns = self.syns, {}
        ports, hosts = {}, {}
        for dst, port in syns:
            ports.setdefault(dst, set()).add(port)
            # Many web servers at once is ordinary browsing; many computers in the local network is not.
            if port not in (80, 443) or not is_external(dst):
                hosts.setdefault(port, set()).add(dst)
        for dst, p in ports.items():
            if len(p) >= self.PORTS:
                self._tell("port_scan", f"{len(p)} different ports on {dst} within 3 seconds")
        for port, h in hosts.items():
            if len(h) >= self.HOSTS and time.time() > self.expected.get(port, 0):
                self._tell("network_scan", f"Port {port} on {len(h)} different computers within 3 seconds")
        for (dst, port), n in syns.items():
            if n >= self.FLOOD:
                self._tell("flood", f"{n} new connections to {dst}:{port} within 3 seconds")

    def _tell(self, kind: str, detail: str) -> None:
        if time.time() - self.told.get(kind, 0) > 600:
            self.told[kind] = time.time()
            self.emit({"kind": "attack", "attack": kind, "detail": detail})


class ExternalShare:
    """Samples packet headers with scapy for 3 of every 10 seconds and returns the share of sent bytes that
    left for the internet. Python cannot keep up with every packet of a fast upload, so the kernel's
    counters give the total and this gives the proportion."""

    def __init__(self, watch: AttackWatch | None = None):
        self.watch = watch
        self.ext = self.total = 0
        self.working = False
        self.lock = threading.Lock()

    def count(self, src: str, dst: str, size: int, own: set[str]) -> None:
        if src in own:
            with self.lock:
                self.total += size
                if is_external(dst):
                    self.ext += size

    def take(self) -> float | None:
        """None: no measurement possible, count everything."""
        with self.lock:
            share = self.ext / self.total if self.total else (0.0 if self.working else None)
            self.ext = self.total = 0
            return share if self.working else None

    def loop(self, stop: threading.Event) -> None:
        try:
            logging.getLogger("scapy").setLevel(logging.ERROR)
            from scapy.all import IP, TCP, IPv6, conf, get_working_if, sniff
        except Exception as e:
            log.warning("scapy is not available: %s", e)
            return
        told = False
        while not stop.is_set():
            own = {a.address.split("%")[0] for addrs in psutil.net_if_addrs().values() for a in addrs if a.family in (socket.AF_INET, socket.AF_INET6)}

            def seen(p):
                layer = p.getlayer(IP) or p.getlayer(IPv6)
                if layer:
                    self.count(layer.src, layer.dst, len(p), own)
                    tcp = p.getlayer(TCP)
                    # SYN without ACK: this machine is opening a connection.
                    if self.watch and tcp and int(tcp.flags) & 0x12 == 0x02 and layer.src in own and layer.dst not in own:
                        self.watch.syn(layer.dst, tcp.dport)
            try:
                sniff(prn=seen, store=False, timeout=3)
                self.working = True
                if self.watch:
                    self.watch.check()
            except Exception as e:  # no permission, no Npcap on Windows, or the network card is gone after a move
                if self.working or not told:
                    log.warning("Packet capture is off: %s", e)
                self.working, told = False, True
                stop.wait(60)
                try:
                    conf.ifaces.reload()
                    conf.route.resync()
                    conf.iface = get_working_if()
                except Exception:
                    pass  # tried again in a minute
            stop.wait(7)
