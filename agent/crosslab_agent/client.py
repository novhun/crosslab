"""Talks to the server. Trusts exactly one CA, pinned at enrollment, and presents this machine's certificate."""
from __future__ import annotations

import hashlib
import json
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


def enroll(server: str, token: str, ca_fingerprint: str, os_version: str, enforce: bool) -> dict:
    server = server.rstrip("/")
    if not server.startswith("https://"):
        raise SystemExit("The server address must start with https://")
    # Not verified yet, on purpose: the fingerprint from the enrollment command is what decides.
    pem = httpx.get(f"{server}/agent/v1/ca", verify=False, timeout=20).raise_for_status().text
    der = x509.load_pem_x509_certificate(pem.encode()).public_bytes(serialization.Encoding.DER)
    if hashlib.sha256(der).hexdigest() != ca_fingerprint.lower():
        raise SystemExit("The server's CA does not match --ca. Someone may be intercepting the connection; nothing was sent.")
    key = ec.generate_private_key(ec.SECP256R1())
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256())
    ctx = ssl.create_default_context(cadata=pem)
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


class Client:
    def __init__(self):
        self.state = read_json(STATE, None)
        if not self.state:
            raise SystemExit("This machine is not enrolled yet")
        self.server = self.state["server"]
        self.ssl = ssl.create_default_context(cafile=str(CA))
        self.ssl.load_cert_chain(str(CRT), str(KEY))
        self.headers = {"X-Device-Id": self.state["device_id"], "Authorization": f"Bearer {self.state['api_key']}", "User-Agent": f"crosslab-agent/{VERSION}"}
        self.http = httpx.Client(base_url=f"{self.server}/agent/v1", verify=self.ssl, headers=self.headers, timeout=30, trust_env=False)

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
        return connect(self.server.replace("https://", "wss://") + "/agent/v1" + path, ssl=self.ssl, additional_headers=self.headers, proxy=None, open_timeout=15)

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
