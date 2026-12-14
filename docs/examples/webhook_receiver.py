"""A receiver for WenQuest Ops event webhooks (docs/integration-api.md, chapter 2), with the Python standard library.

    WQO_WEBHOOK_SECRET=whsec_... python webhook_receiver.py 8080

It checks the signature and the time, takes each event once (by its id) and prints it. Replace ``handle``.
"""

import hashlib
import hmac
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.environ["WQO_WEBHOOK_SECRET"].encode()
SEEN: set[str] = set()          # keep this in your own database in real use


def signed(body: bytes, header: str) -> bool:
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        t = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs(time.time() - t) > 300:
        return False
    mac = hmac.new(SECRET, f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, parts.get("v1", ""))


def handle(event: dict) -> None:
    print(event["id"], event["kind"], event["ref"]["name"], event["data"])


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not signed(body, self.headers.get("X-WQO-Signature", "")):
            self.send_response(401)
            self.end_headers()
            return
        eid = self.headers.get("X-WQO-Event-Id", "")
        if eid not in SEEN:
            handle(json.loads(body))
            SEEN.add(eid)
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("", int(sys.argv[1]) if len(sys.argv) > 1 else 8080), Receiver).serve_forever()
