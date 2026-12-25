import os
import tempfile

# CROSSLAB_DATABASE_URL may point at PostgreSQL or MySQL to run the same tests there.
os.environ["CROSSLAB_DATA_DIR"] = tempfile.mkdtemp(prefix="crosslab-test-")
os.environ["CROSSLAB_BACKGROUND_JOBS"] = "false"
os.environ["CROSSLAB_REQUIRE_MTLS"] = "false"

import pytest  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import agent_app, app  # noqa: E402
from app.routers import auth  # noqa: E402
from app.services import locate  # noqa: E402

locate.send = lambda ips, data: len(ips)  # tests must not send anything to the real network

PW = "test-only-password"
H = {"X-CrossLab": "1"}


@pytest.fixture
def server():
    """A running dashboard app on an empty database."""
    with TestClient(app, headers=H) as c:
        with engine.begin() as conn:
            for t in reversed(Base.metadata.sorted_tables):
                conn.execute(t.delete())
        from app.services.seed import seed
        with SessionLocal() as db:
            seed(db)
        auth._ip_fails.clear()
        yield c


@pytest.fixture
def admin(server):
    r = server.post("/api/setup", json={"code": auth.setup_code(), "username": "boss", "password": PW})
    assert r.status_code == 200, r.text
    return server


@pytest.fixture
def db(server):
    with SessionLocal() as s:
        yield s


def csr() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture
def enroll(admin):
    """enroll("PC-1") -> an HTTP client that is that machine."""
    def make(hostname, ip="192.168.1.50", department_id=None):
        token = admin.post("/api/enrollment-tokens", json={"department_id": department_id}).json()["token"]
        c = TestClient(agent_app)
        r = c.post("/agent/v1/enroll", json={"token": token, "csr": csr(), "hostname": hostname, "os": "Windows"})
        assert r.status_code == 200, r.text
        c.headers.update({"X-Device-Id": r.json()["device_id"], "Authorization": f"Bearer {r.json()['api_key']}"})
        c.id = r.json()["device_id"]
        c.beat = lambda **m: c.post("/agent/v1/heartbeat", json={"hostname": hostname, "ip": ip, "mac": "AA:BB:CC:DD:EE:FF", "agent_version": "1.0.0", "metrics": m or None})
        assert c.beat().status_code == 200
        return c
    return make
