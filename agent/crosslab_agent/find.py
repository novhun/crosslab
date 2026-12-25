"""Finds the CrossLab server again after it, or this machine, got another address or moved to another network.

Three ways, all ending in the same check: the server must hold a certificate from the CA that was pinned at enrollment,
and answer as our server. Nothing is sent to anyone else.
1. The addresses the server told us about while we were connected.
2. A look at every address of the networks this machine is in, on the server's port only.
3. A signed call from the server ("here I am"), sent when somebody scans from the dashboard."""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import random
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import psutil
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from . import client, network
from .store import SYSTEM, run

log = logging.getLogger("agent.find")
PORT = network.CALL_PORT
VIRTUAL = ("docker", "br-", "veth", "virbr", "vboxnet", "vmnet", "vEthernet")


def own_networks() -> frozenset[tuple[str, str]]:
    """{(address, network)} of this machine. Of a very large network only the /24 around the address."""
    up = {n for n, s in psutil.net_if_stats().items() if s.isup}
    out = set()
    for name, addrs in psutil.net_if_addrs().items():
        if name not in up or name.startswith(VIRTUAL):
            continue
        for a in addrs:
            if a.family != socket.AF_INET or not a.netmask:
                continue
            i = ipaddress.ip_interface(f"{a.address}/{a.netmask}")
            if i.ip.is_private and not i.ip.is_loopback and not i.ip.is_link_local:
                net = i.network if i.network.prefixlen >= 22 else ipaddress.ip_network(f"{i.ip}/24", strict=False)
                out.add((str(i.ip), str(net)))
    return frozenset(out)


def candidates(networks, last_host: str) -> list[str]:
    """Every address worth a try. The old neighbourhood of the server too: it often only got a new number there."""
    nets = [ipaddress.ip_network(n) for _, n in sorted(networks)][:4]
    try:
        last = ipaddress.ip_address(last_host)
        if last.version == 4 and last.is_private and not last.is_loopback:
            nets.append(ipaddress.ip_network(f"{last}/24", strict=False))
    except ValueError:
        pass  # a name
    own = {ip for ip, _ in networks}
    return list(dict.fromkeys(str(ip) for n in nets for ip in n.hosts() if str(ip) not in own))


def listening(ips: list[str], port: int) -> list[str]:
    def knock(ip):
        try:
            with socket.create_connection((ip, port), timeout=0.8):
                return ip
        except OSError:
            return None
    with ThreadPoolExecutor(48, thread_name_prefix="find") as pool:
        return [ip for ip in pool.map(knock, ips) if ip]


def read_call(data: bytes, ca_pem: bytes) -> list[str]:
    """The addresses in a call from our own server; [] for anything else."""
    try:
        magic, body, signature = data.split(b"\n")
        if magic != b"CROSSLAB1":
            return []
        body = base64.b64decode(body, validate=True)
        x509.load_pem_x509_certificate(ca_pem).public_key().verify(base64.b64decode(signature, validate=True), b"crosslab-call:" + body, ec.ECDSA(hashes.SHA256()))
        return [s for s in json.loads(body)["servers"] if isinstance(s, str) and s.startswith("https://")][:16]
    except (ValueError, KeyError, TypeError, InvalidSignature):
        return []


class Finder:
    def __init__(self, agent):
        self.agent = agent
        self.called = threading.Event()
        self.servers: list[str] = []  # from the last call
        self.networks: frozenset | None = None
        self.next, self.delay = 0.0, 0.0

    def listen(self) -> None:
        if SYSTEM == "windows" and self.agent.enforce and run(["netsh", "advfirewall", "firewall", "show", "rule", "name=CrossLab call"]).returncode:
            run(["netsh", "advfirewall", "firewall", "add", "rule", "name=CrossLab call", "dir=in", "action=allow", "protocol=UDP", f"localport={PORT}"])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(5)
            s.bind(("", PORT))
            while not self.agent.stop.is_set():
                try:
                    data, _ = s.recvfrom(4096)
                except (TimeoutError, socket.timeout, ConnectionResetError):
                    continue
                servers = [] if self.called.is_set() else read_call(data, client.CA.read_bytes())
                if servers:
                    self.servers = servers
                    self.called.set()

    def loop(self) -> None:
        """One round. Repeated by the agent for as long as it runs."""
        called = self.called.wait(3)
        networks = own_networks()
        moved = self.networks is not None and networks != self.networks
        self.networks = networks
        lost = self.agent.failures >= 3
        due = lost and time.time() >= self.next
        if not (called or moved or due):
            if not lost:
                self.next = self.delay = 0.0
            return
        try:
            c = self.agent.client
            if moved:
                self.agent.stop.wait(3)  # the new network needs a moment
            if called and self.agent.unknown:
                self.agent.next_ask = 0.0  # an admin is looking right now
            if self._answers(c.server):
                self.agent.came_back()  # says hello from the new address at once
                return
            server = self._search(sweep=(moved or due) and not self.agent.policy.get("isolated"))
            if server:
                log.info("server found again at %s (was %s)", server, c.server)
                c.move(server)
                self.agent.came_back()
                return
            if moved or due:
                # The server may simply be switched off: look less and less often, and not all machines in the same second.
                self.delay = min(1800.0, max(60.0, self.delay * 2))
                self.next = time.time() + self.delay * random.uniform(0.8, 1.2)
                log.info("server not found; next search in about %d minutes", round(self.delay / 60))
        finally:
            self.called.clear()

    def _search(self, sweep: bool) -> str | None:
        c = self.agent.client
        told = [s for s in dict.fromkeys([*self.servers, *self.agent.policy.get("servers", [])]) if s != c.server]
        for s in told:
            if self._answers(s):
                return s
        if not sweep:
            return None
        host, port = c.endpoint
        ports = {port, *(urlsplit(s).port or 443 for s in told)} if told else {port}
        for p in sorted(ports)[:3]:
            self.agent.share.watch.expect(p, 60)  # or our own search would look like an attack
            for ip in listening(candidates(self.networks, host), p):
                if c.answers(f"https://{ip}:{p}"):
                    return f"https://{ip}:{p}"
        return None

    def _answers(self, server: str) -> bool:
        """An isolated machine reaches only one address, so the firewall has to follow while another one is tried."""
        a = self.agent
        if not (a.enforce and a.policy.get("isolated")) or server == a.client.server:
            return a.client.answers(server)
        with a.firewall:
            u = urlsplit(server)
            try:
                ip = network.resolve(u.hostname)
                network.isolate(ip, u.port or 443)
                if a.client.answers(server):
                    a.server_ip = ip
                    return True
            except OSError:
                pass  # a name, and there is no DNS while isolated
            host, port = a.client.endpoint
            try:
                network.isolate(a.server_ip or network.resolve(host), port)
            except OSError:
                pass  # the guard repeats it
            return False
