"""What is that device? Names, makers' numbers and open services, asked of the device itself: no router and no agent needed.
It opens a few well-known ports and closes them again; it sends no password and tries nothing."""
import re
import secrets
import select
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor

PORTS = (22, 53, 80, 443, 445, 554, 631, 3389, 5000, 5900, 8009, 8291, 9100, 62078)


def _name(b: bytes, at: int) -> tuple[str, int]:
    """A DNS name, which may continue somewhere else in the packet."""
    parts, end = [], 0
    for _ in range(40):
        n = b[at]
        if n & 0xC0 == 0xC0:
            end, at = end or at + 2, (n & 0x3F) << 8 | b[at + 1]
        elif not n:
            return ".".join(parts), end or at + 1
        else:
            parts.append(b[at + 1:at + 1 + n].decode("utf-8", "replace"))
            at += n + 1
    raise ValueError


def netbios_question(id: int) -> bytes:
    return struct.pack("!6H", id, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack("!2H", 0x21, 1)


def netbios_answer(b: bytes) -> dict:
    """Windows, Samba, many printers: the computer's name and its MAC address."""
    _, at = _name(b, 12)
    at += 10  # type, class, time to live, length
    n, at, host = b[at], at + 1, ""
    for i in range(n):
        name, kind, flags = b[at:at + 15], b[at + 15], b[at + 16]
        if kind == 0 and not flags & 0x80 and not host:
            host = name.decode("cp437", "replace").strip(" \0")
        at += 18
    mac = b[at:at + 6]
    return {"hostname": host, **({"mac": mac.hex(":")} if len(mac) == 6 and any(mac) else {}), "netbios": True}


def mdns_question(id: int, ip: str) -> bytes:
    labels = [*reversed(ip.split(".")), "in-addr", "arpa"]
    return struct.pack("!6H", id, 0, 1, 0, 0, 0) + b"".join(bytes([len(x)]) + x.encode() for x in labels) + b"\0" + struct.pack("!2H", 12, 1)


def mdns_answer(b: bytes) -> dict:
    """Apple devices, Chromecast, printers, Linux: name.local"""
    questions, answers, at = *struct.unpack("!2H", b[4:8]), 12
    for _ in range(questions):
        at = _name(b, at)[1] + 4
    for _ in range(answers):
        _, at = _name(b, at)
        kind, _, _, size = struct.unpack("!2HIH", b[at:at + 10])
        if kind == 12:
            return {"hostname": _name(b, at + 10)[0].split(".")[0]}
        at += 10 + size
    return {}


def ask(ips: list[str]) -> dict[str, dict]:
    """{ip: {hostname, mac}} for those that answer."""
    out: dict[str, dict] = {}
    id = secrets.randbelow(65535) + 1
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as a, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b:
        kinds = {a: (137, lambda ip: netbios_question(id), netbios_answer), b: (5353, lambda ip: mdns_question(id, ip), mdns_answer)}
        for turn in range(2):
            for i, ip in enumerate(ips):
                for s, (port, question, _) in kinds.items():
                    try:
                        s.sendto(question(ip), (ip, port))
                    except OSError:
                        pass
                if i % 32 == 31:
                    time.sleep(0.02)
            end = time.time() + 1.2
            while (left := end - time.time()) > 0:
                for s in select.select([a, b], [], [], left)[0]:
                    try:
                        data, (ip, _) = s.recvfrom(4096)
                        if ip in ips and data[:2] == struct.pack("!H", id):
                            found = {k: v for k, v in kinds[s][2](data).items() if v}
                            out[ip] = {**found, **out.get(ip, {})} if s is b else {**out.get(ip, {}), **found}
                    except (OSError, ValueError, IndexError, struct.error):
                        pass
    return out


def _open(at: tuple[str, int]) -> bool:
    try:
        with socket.create_connection(at, timeout=0.8):
            return True
    except OSError:
        return False


def services(ips: list[str]) -> dict[str, list[int]]:
    # One port after the other over all machines, so that no machine gets them all at once.
    all = [(ip, p) for p in PORTS for ip in ips]
    out: dict[str, list[int]] = {ip: [] for ip in ips}
    with ThreadPoolExecutor(200, thread_name_prefix="ports") as pool:
        for (ip, p), there in zip(all, pool.map(_open, all)):
            if there:
                out[ip].append(p)
    return out


MAKERS = (("camera", r"hikvision|dahua|axis comm|uniview|ezviz|reolink"), ("printer", r"brother|epson|canon|lexmark|ricoh|kyocera|xerox|konica|zebra"), ("nas", r"synology|qnap"),
          ("router", r"mikrotik|routerboard|ubiquiti|tp-?link|cisco|meraki|ruijie|zyxel|d-link|tenda|netgear|aruba|fortinet|juniper"), ("tv", r"roku|chromecast|hisense|tcl king"))


def kind(ports: list[int], vendor: str, name: str, netbios=False, random_mac=False) -> str:
    """router, printer, camera, nas, tv, phone, computer, or "" when it does not show."""
    p, v, n = set(ports), vendor.lower(), name.lower()
    maker = next((k for k, x in MAKERS if re.search(x, v)), "")
    if 8291 in p or 53 in p and p & {80, 443}:
        return "router"
    if 62078 in p or re.search(r"iphone|ipad|android|galaxy|redmi|oppo|vivo|huawei-p|pixel", n):
        return "phone"
    if 9100 in p or 631 in p and not p & {22, 445, 3389}:
        return "printer"
    if 554 in p or maker == "camera":
        return "camera"
    if maker == "nas" or 5000 in p and 445 in p:
        return "nas"
    if 8009 in p or maker == "tv" or re.search(r"\btv\b|chromecast|bravia", n):
        return "tv"
    if p & {445, 3389, 5900} or netbios:
        return "computer"
    if maker:
        return maker
    if 22 in p:
        return "computer"
    return "phone" if random_mac and not p else ""


def system(kind: str, ports: list[int], vendor: str, name: str) -> str:
    """The operating system, as far as the name and the open services give it away; "" when they do not. A guess: only an agent knows."""
    p, v, n = set(ports), vendor.lower(), name.lower()
    if re.search(r"macbook|imac|mac-?(mini|pro|studio)", n):
        return "macOS"
    if 62078 in p or re.search(r"iphone|ipad", n):
        return "iOS"
    if re.search(r"android|galaxy|redmi|oppo|vivo|pixel", n):
        return "Android"
    if 8291 in p or re.search(r"mikrotik|routerboard", v):
        return "RouterOS"
    if kind != "computer":
        return ""
    if 3389 in p or re.match(r"(desktop|laptop|win)-", n):
        return "Windows"
    if 5900 in p or 5000 in p:  # screen sharing, AirPlay
        return "macOS"
    return "Linux" if 22 in p else "Windows" if 445 in p else ""
