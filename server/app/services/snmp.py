"""Just enough SNMP v2c to read a router's list of neighbours. Nearly every business router and switch speaks it, whatever the
maker. Read only: nothing here can change a device. The community name travels unencrypted, as SNMP v2c always does."""
import secrets
import socket

NEIGHBOURS = (1, 3, 6, 1, 2, 1, 4, 22, 1, 2)  # ipNetToMediaPhysAddress: index = interface + IP address, value = MAC address
DESCRIPTION = (1, 3, 6, 1, 2, 1, 1, 1)
END = object()


class SnmpError(RuntimeError):
    pass


def _tlv(tag: int, body: bytes) -> bytes:
    n = len(body)
    size = bytes([n]) if n < 128 else bytes([0x80 | (n.bit_length() + 7) // 8]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + size + body


def _int(n: int) -> bytes:
    return _tlv(2, n.to_bytes(n.bit_length() // 8 + 1, "big", signed=True))


def _oid(oid: tuple) -> bytes:
    out = bytearray([oid[0] * 40 + oid[1]])
    for n in oid[2:]:
        part = [n & 127]
        while n := n >> 7:
            part.append(n & 127 | 128)
        out += bytes(reversed(part))
    return _tlv(6, bytes(out))


def _read(b: bytes, at: int = 0) -> tuple[int, bytes, int]:
    """(tag, contents, where the next one starts)"""
    tag, n, at = b[at], b[at + 1], at + 2
    if n & 128:
        size = n & 127
        n, at = int.from_bytes(b[at:at + size], "big"), at + size
    if at + n > len(b):
        raise IndexError
    return tag, b[at:at + n], at + n


def _items(b: bytes) -> list[tuple[int, bytes]]:
    out, at = [], 0
    while at < len(b):
        tag, body, at = _read(b, at)
        out.append((tag, body))
    return out


def _read_oid(b: bytes) -> tuple:
    out, n = [min(b[0] // 40, 2)], 0
    out.append(b[0] - out[0] * 40)
    for c in b[1:]:
        n = n << 7 | c & 127
        if not c & 128:
            out.append(n)
            n = 0
    return tuple(out)


def request(community: str, id: int, oid: tuple, many: int = 25) -> bytes:
    """GETBULK: the next `many` entries after oid."""
    names = _tlv(0x30, _tlv(0x30, _oid(oid) + _tlv(5, b"")))
    return _tlv(0x30, _int(1) + _tlv(4, community.encode()) + _tlv(0xA5, _int(id) + _int(0) + _int(many) + names))


def answer(data: bytes) -> tuple[int, int, list]:
    """(request id, error, [(oid, value)])"""
    _, _, (_, pdu) = _items(_read(data)[1])
    (_, id), (_, error), _, (_, rows) = _items(pdu)
    out = []
    for _, row in _items(rows):
        (_, name), (tag, value) = _items(row)
        out.append((_read_oid(name), END if tag in (0x80, 0x81, 0x82) else value))
    return int.from_bytes(id, "big", signed=True), int.from_bytes(error, "big"), out


def walk(host: str, port: int, community: str, root: tuple, limit: int = 5000) -> list[tuple[tuple, bytes]]:
    out, at = [], root
    try:
        family, _, _, _, address = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)[0]
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect(address)  # answers from anywhere else are ignored
            s.settimeout(2)
            while len(out) < limit:
                rows = _ask(s, community, at)
                for oid, value in rows:
                    if oid[:len(root)] != root or value is END or oid <= at:
                        return out
                    out.append((oid, value))
                    at = oid
                if not rows:
                    break
    except OSError as e:
        raise SnmpError(f"{type(e).__name__}: {e}")
    return out


def _ask(s: socket.socket, community: str, oid: tuple) -> list:
    id = secrets.randbelow(2**31 - 1) + 1
    for _ in range(3):
        s.send(request(community, id, oid))
        try:
            while True:
                try:
                    got, error, rows = answer(s.recv(65535))
                except (IndexError, ValueError):
                    continue
                if got == id:
                    if error:
                        raise SnmpError(f"error {error}")
                    return rows
        except TimeoutError:
            pass
    raise SnmpError("No answer. Is SNMP v2c switched on, is the community name right, and may this server ask?")


def neighbours(host: str, port: int, community: str) -> list[tuple[str, bytes]]:
    """[(ip, six bytes)]"""
    return [(".".join(map(str, oid[-4:])), v) for oid, v in walk(host, port, community, NEIGHBOURS) if len(v) == 6]


def description(host: str, port: int, community: str) -> str:
    rows = walk(host, port, community, DESCRIPTION, 1)
    return rows[0][1].decode(errors="replace").split("\n")[0].strip()[:200] if rows else "SNMP"
