#!/usr/bin/env python3
"""Relay to one API host that caps max_output_tokens on each request.

Codex has no setting for the output cap of a request. DeepSeek's own API stops
each response at 64K tokens, but DeepInfra lets a response run until the context
is full, so a model stuck repeating itself can end a run. This relay sits on the
provider's internal network (as ``relay``), takes plain HTTP from the agent
container, sets max_output_tokens to at most CAP in each JSON request body, and
forwards the request over HTTPS to UPSTREAM, streaming the response back.

Usage: UPSTREAM=api.deepinfra.com CAP=65536 python3 cap_relay.py 8080
"""

from __future__ import annotations

import http.client
import json
import os
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ["UPSTREAM"]
CAP = int(os.environ.get("CAP", "65536"))
FORWARD_HEADERS = ("authorization", "content-type", "accept", "user-agent", "openai-beta")


def log(message: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {message}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _relay(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        note = ""
        if body and "json" in (self.headers.get("Content-Type") or ""):
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            if isinstance(data, dict) and ("input" in data or "messages" in data):
                requested = data.get("max_output_tokens")
                if not isinstance(requested, int) or requested > CAP:
                    data["max_output_tokens"] = CAP
                    note = f" (max_output_tokens {requested} -> {CAP})"
                body = json.dumps(data).encode()
        headers = {k: v for k, v in self.headers.items() if k.lower() in FORWARD_HEADERS}
        headers["Content-Length"] = str(len(body))
        upstream = http.client.HTTPSConnection(UPSTREAM, timeout=900)
        try:
            upstream.request(self.command, self.path, body=body or None, headers=headers)
            response = upstream.getresponse()
            log(f"{self.command} {self.path} {response.status}{note}")
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = response.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError as exc:
            log(f"{self.command} {self.path} failed: {exc}")
        finally:
            upstream.close()
            self.close_connection = True

    do_GET = do_POST = _relay

    def log_message(self, *args) -> None:  # requests are logged in _relay
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    log(f"listening on {port}; relaying to {UPSTREAM} with max_output_tokens <= {CAP}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
