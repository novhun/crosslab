"""Talks to the server. Trusts exactly one CA, pinned at enrollment, and presents this machine's certificate."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import ssl
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import VERSION
from .store import DATA, OS_NAME, STATE, read_json, write

CA, CRT, KEY = DATA / "ca.crt", DATA / "device.crt", DATA / "device.key"


def trust(**ca) -> ssl.SSLContext:
    """Only a server certificate from our own CA is accepted. That CA makes one for the CrossLab server and nobody else (those of
    the machines are for clients only, which OpenSSL checks), so the address does not matter: it may change at any time."""
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, **ca)
    ctx.check_hostname = False
    return ctx


def enroll(server: str, token: str, ca_fingerprint: str, os_version: str, enforce: bool) -> dict:
    server = server.rstrip("/")
    if not server.startswith("https://"):
        raise SystemExit("The server address must start with https://")
    # Not verified yet, on purpose: the fingerprint from the enrollment command is what decides.
    pem = httpx.get(f"{server}/agent/v1/ca", verify=False, timeout=20).raise_for_status().text
    der = x509.load_pem_x509_certificate(pem.encode()).public_bytes(serialization.Encoding.DER)
    if hashlib.sha256(der).hexdigest() != ca_fingerprint.lower():
        raise SystemExit("The server's CA does not match --ca. Someone may be intercepting the connection; nothing was sent.")
    known = still_enrolled(server, pem)
    if known:  # installing over an older version: the same machine, not a second one
        known["enforce"] = enforce
        write(STATE, json.dumps(known))
        return known
    key = ec.generate_private_key(ec.SECP256R1())
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256())
    ctx = trust(cadata=pem)
    r = httpx.post(f"{server}/agent/v1/enroll", verify=ctx, timeout=30, json={
        "token": token, "csr": csr.public_bytes(serialization.Encoding.PEM).decode(), "hostname": socket.gethostname(), "os": OS_NAME, "os_version": os_version})
    if r.status_code != 200:
        raise SystemExit(f"Enrollment refused: {r.json().get('detail', r.status_code)}")
    d = r.json()
    write(KEY, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    write(CRT, d["cert"])
    write(CA, pem)
    state = {"server": server, "device_id": d["device_id"], "api_key": d["api_key"], "enforce": enforce}
    write(STATE, json.dumps(state))
    return state


def still_enrolled(server: str, pem: str) -> dict | None:
    state = read_json(STATE, None)
    try:
        if state and CA.read_text() == pem:
            state["server"] = server  # may have another address by now
            Client(state).get("/policy")
            return state
    except (httpx.HTTPError, OSError, KeyError, ssl.SSLError):
        pass  # removed or revoked on the server: enroll again
    return None


class Client:
    def __init__(self, state: dict | None = None):
        self.state = state or read_json(STATE, None)
        if not self.state:
            raise SystemExit("This machine is not enrolled yet")
        self.server = self.state["server"]
        self.ssl = trust(cafile=str(CA))
        self.ssl.load_cert_chain(str(CRT), str(KEY))
        self.headers = {"X-Device-Id": self.state["device_id"], "Authorization": f"Bearer {self.state['api_key']}", "User-Agent": f"crosslab-agent/{VERSION}"}
        self.http = httpx.Client(base_url=f"{self.server}/agent/v1", verify=self.ssl, headers=self.headers, timeout=httpx.Timeout(30, connect=8), trust_env=False)

    def answers(self, server: str) -> bool:
        """Is this our server? 401: yes, but this machine was deleted there, so it may ask to come back. The key is only sent after the certificate was accepted."""
        try:
            return httpx.get(f"{server}/agent/v1/policy", verify=self.ssl, headers=self.headers, timeout=5, trust_env=False).status_code in (200, 401)
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError):
            return False

    def ask_back(self, os_version: str) -> bool:
        """After an admin deleted this machine: it shows up on the dashboard, where an admin accepts or refuses it."""
        r = self.http.post("/rejoin", json={"hostname": os.environ.get("CROSSLAB_HOSTNAME") or socket.gethostname(), "os": OS_NAME, "os_version": os_version})
        return r.status_code == 200

    def move(self, server: str) -> None:
        """The same machine and the same server, at another address."""
        self.state = {**self.state, "server": server}
        write(STATE, json.dumps(self.state))
        self.http.base_url = f"{server}/agent/v1"
        self.server = server

    def get(self, path: str):
        return self.http.get(path).raise_for_status()

    def post(self, path: str, body: dict):
        return self.http.post(path, json=body).raise_for_status().json()

    def download(self, path: str, target, sha256: str) -> None:
        h = hashlib.sha256()
        with self.http.stream("GET", path, timeout=600) as r, open(target, "wb") as f:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 20):
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != sha256:
            raise RuntimeError("Checksum mismatch; the file was not used")

    def websocket(self, path: str = "/ws"):
        from websockets.sync.client import connect
        return connect(self.server.replace("https://", "wss://") + "/agent/v1" + path, ssl=self.ssl, additional_headers=self.headers, proxy=None, open_timeout=15, close_timeout=2)

    @property
    def endpoint(self) -> tuple[str, int]:
        u = urlsplit(self.server)
        return u.hostname, u.port or 443

    def local_ip(self) -> str:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect(self.endpoint)
                return s.getsockname()[0]
            except OSError:
                return ""
