"""Makes the TLS client certificate visible to the app. uvicorn verifies it against our CA but does not
pass it on, so remember its fingerprint per connection."""
import hashlib

from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol

from .routers.agent import peer_certs


class CertProtocol(HttpToolsProtocol):
    def connection_made(self, transport):
        super().connection_made(transport)
        tls = transport.get_extra_info("ssl_object")
        der = tls.getpeercert(binary_form=True) if tls else None
        self._peer = tuple(self.client or ())
        # Always set or clear: a new connection must never inherit the entry of an old one on the same port.
        if der:
            peer_certs[self._peer] = hashlib.sha256(der).hexdigest()
        else:
            peer_certs.pop(self._peer, None)

    def connection_lost(self, exc):
        peer_certs.pop(self._peer, None)
        super().connection_lost(exc)
