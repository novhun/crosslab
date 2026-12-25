"""A private CA: it signs the server certificate and one client certificate per device (mTLS)."""
import base64
import hashlib
import ipaddress
import socket
import threading
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from ..config import config, lan_ip
from ..security import write_private


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CrossLab"), x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def _usage(ca: bool) -> x509.KeyUsage:
    return x509.KeyUsage(digital_signature=True, key_cert_sign=ca, crl_sign=ca, content_commitment=False, key_encipherment=False,
                         data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False)


def _build(subject, issuer, public_key, days, ca=False):
    t = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public_key)
            .serial_number(x509.random_serial_number()).not_valid_before(t - timedelta(hours=1))
            .not_valid_after(t + timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
            .add_extension(_usage(ca), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False))


def ca():
    key_path, crt_path = config.path("pki", "ca.key"), config.path("pki", "ca.crt")
    if not key_path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        cert = _build(_name("CrossLab CA"), _name("CrossLab CA"), key.public_key(), 3650, ca=True).sign(key, hashes.SHA256())
        write_private(key_path, _pem(key))
        crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return (serialization.load_pem_private_key(key_path.read_bytes(), None), x509.load_pem_x509_certificate(crt_path.read_bytes()))


def ca_pem() -> str:
    ca()
    return config.path("pki", "ca.crt").read_text()


def fingerprint(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex()


def ca_fingerprint() -> str:
    return fingerprint(ca()[1])


def _with_aki(builder, ca_cert):
    return builder.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False)


_issuing = threading.Lock()


def server_cert() -> tuple[str, str]:
    """(cert path, key path). Reissued when the server's addresses change or expiry is near."""
    with _issuing:
        return _server_cert()


def _server_cert() -> tuple[str, str]:
    names = {"localhost", "127.0.0.1", lan_ip(), socket.gethostname()} | ({config.public_host} if config.public_host else set())
    crt_path, key_path = config.path("pki", "server.crt"), config.path("pki", "server.key")
    ca_key, ca_cert = ca()
    if crt_path.exists():
        cert = x509.load_pem_x509_certificate(crt_path.read_bytes())
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        have = set(san.get_values_for_type(x509.DNSName)) | {str(i) for i in san.get_values_for_type(x509.IPAddress)}
        if names <= have and cert.not_valid_after_utc > datetime.now(timezone.utc) + timedelta(days=30):
            return str(crt_path), str(key_path)
    entries = []
    for n in sorted(names):
        try:
            entries.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            entries.append(x509.DNSName(n))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (_with_aki(_build(_name("CrossLab Server"), ca_cert.subject, key.public_key(), 397), ca_cert)
            .add_extension(x509.SubjectAlternativeName(entries), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    write_private(key_path, _pem(key))
    crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return str(crt_path), str(key_path)


def server_pin() -> str:
    """For curl --pinnedpubkey: the installer talks to this server's key and no other."""
    cert = x509.load_pem_x509_certificate(open(server_cert()[0], "rb").read())
    spki = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return "sha256//" + base64.b64encode(hashlib.sha256(spki).digest()).decode()


def sign_device(csr_pem: str, device_id: str) -> tuple[str, str]:
    """Signs the device's own key. The subject is ours: nothing in the request but the key is trusted."""
    csr = x509.load_pem_x509_csr(csr_pem.encode())
    if not csr.is_signature_valid:
        raise ValueError("Bad certificate request")
    ca_key, ca_cert = ca()
    cert = (_with_aki(_build(_name(device_id), ca_cert.subject, csr.public_key(), 3650), ca_cert)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode(), fingerprint(cert)
