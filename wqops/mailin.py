"""Receives mail for the companies on this server and hands it to them (ADR-0062). ``python -m wqops.mailin``

It takes mail only for ``readings-<32 hex digits>@<company>.<WQO_MAIL_SUFFIX>``, posts it as it came to that company's
own system over HTTPS, and answers the sender with what that system said: an address that is not valid is refused, a
system that is down means "try again later", so the sending server keeps the mail. Nothing is stored, relayed or sent.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import signal
import ssl
import tempfile
import threading
from pathlib import Path

import httpx
from aiosmtpd.controller import Controller

MAX_BYTES = 10 * 1024 * 1024
WHO = re.compile(r"^readings-([0-9a-f]{32})@([a-z][a-z0-9-]{1,30})\.(.+)$")
log = logging.getLogger("mailin")


class Handler:
    def __init__(self, suffix: str, client: httpx.Client | None = None):
        self.suffix = suffix.strip().lower().lstrip(".")
        self.client = client or httpx.Client(timeout=60)

    def target(self, address: str) -> str | None:
        """Where a mail to this address goes, or None: not one of ours."""
        m = WHO.match(address.strip().lower())
        if not m or m.group(3) != self.suffix:
            return None
        return f"https://{m.group(2)}.{self.suffix}/api/integration/v1/environment/mail/{m.group(1)}"

    async def handle_RCPT(self, _server, _session, envelope, address, _options):
        if self.target(address) is None:
            return "550 5.1.1 No such address"
        if envelope.rcpt_tos:
            return "452 4.5.3 One recipient at a time"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, _session, envelope):
        return await server.loop.run_in_executor(None, self.hand_over, envelope.rcpt_tos[0], envelope.content)

    def hand_over(self, address: str, content: bytes) -> str:
        try:
            r = self.client.post(self.target(address), content=content, headers={"content-type": "message/rfc822"})
        except httpx.HTTPError as exc:
            log.warning("not handed over: %s", type(exc).__name__)
            return "451 4.3.0 Try again later"
        log.info("%d bytes: %d", len(content), r.status_code)            # never the address: it is a secret
        if r.status_code == 200:
            return "250 2.0.0 Read"
        return "550 5.1.1 No such address" if r.status_code in (401, 404, 413) else "451 4.3.0 Try again later"


def certificate(host: str) -> ssl.SSLContext:
    """A certificate of our own for STARTTLS: sending servers use it to encrypt, they do not check who signed it."""
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: PLC0415

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, host[:64])])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=3650)).sign(key, hashes.SHA256()))
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    with tempfile.TemporaryDirectory() as d:
        pem = Path(d) / "c.pem"
        pem.touch(mode=0o600)
        pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption())
                        + cert.public_bytes(serialization.Encoding.PEM))
        ctx.load_cert_chain(pem)
    return ctx


def controller(suffix: str, *, host: str = "0.0.0.0", port: int = 2525,  # noqa: S104 - it is a public mail server
               client: httpx.Client | None = None) -> Controller:
    return Controller(Handler(suffix, client), hostname=host, port=port, server_hostname=f"mail.{suffix}",
                      ident="ESMTP", data_size_limit=MAX_BYTES, tls_context=certificate(f"mail.{suffix}"),
                      timeout=60)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)                 # it would write the address
    logging.getLogger("mail.log").setLevel(logging.ERROR)
    suffix = os.environ.get("WQO_MAIL_SUFFIX", "").strip()
    if not suffix:
        raise SystemExit("WQO_MAIL_SUFFIX is not set, e.g. qms.example.com")
    c = controller(suffix, port=int(os.environ.get("WQO_MAIL_PORT", "2525")))
    c.start()
    log.info("receiving mail for *.%s", suffix)
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    stop.wait()
    c.stop()


if __name__ == "__main__":
    main()
