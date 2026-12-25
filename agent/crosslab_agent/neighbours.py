"""Tells the server which devices this machine sees next to it (IP and MAC address). For a server that is in another network,
or on a system that hides this list. Only networks this machine is in itself, and only when a scan was asked for."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import time
from pathlib import Path

import psutil

from .store import run


def own_networks(asked: list[str]) -> list:
    mine = [ipaddress.ip_address(a.address) for addrs in psutil.net_if_addrs().values() for a in addrs if a.family == socket.AF_INET]
    nets = [ipaddress.ip_network(str(n)) for n in asked[:8]]
    return [n for n in nets if n.version == 4 and n.is_private and n.num_addresses <= 1024 and any(ip in n for ip in mine)]


def parse(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        ip = re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", line)
        mac = re.search(r"(?<![\w:-])[0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5}(?![\w:-])", line)
        if ip and mac:
            out[ip[0]] = mac[0]
    return out


def scan(p: dict) -> tuple[int, str]:
    nets = own_networks(p.get("networks", []))
    if not nets:
        return 1, "This machine is not in that network"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i, ip in enumerate(ip for n in nets for ip in n.hosts()):
            try:
                s.sendto(b"", (str(ip), 9))  # the system has to look up the MAC address first; that is all this is for
            except OSError:
                pass
            if i % 32 == 31:
                time.sleep(0.05)
    time.sleep(3)
    proc = Path("/proc/net/arp")
    table = parse(proc.read_text() if proc.exists() else run(["arp", "-a"], 30).stdout)
    return 0, json.dumps([[ip, mac] for ip, mac in table.items() if any(ipaddress.ip_address(ip) in n for n in nets)])
