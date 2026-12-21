#!/usr/bin/env python3
"""HTTPS proxy that only tunnels to allowed hosts.

Agent containers sit on an internal Docker network with no route out; this
proxy is their only exit. It accepts CONNECT requests (HTTPS tunnels) for
hosts in ALLOW and refuses everything else, logging each decision.

ALLOW is a comma-separated list. An entry starting with "." matches any
subdomain (".openai.com" matches "api.openai.com"); other entries match
exactly.

Usage: ALLOW=api.anthropic.com python3 allow_proxy.py 3128
"""

from __future__ import annotations

import os
import select
import socket
import socketserver
import sys
from datetime import datetime, timezone

ALLOW = [item.strip().lower() for item in os.environ.get("ALLOW", "").split(",") if item.strip()]


def allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host.endswith(entry) if entry.startswith(".") else host == entry for entry in ALLOW)


def log(message: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {message}", flush=True)


class Handler(socketserver.StreamRequestHandler):
    timeout = 900

    def handle(self) -> None:
        request = self.rfile.readline(65536).decode("latin-1").split()
        while self.rfile.readline(65536) not in (b"\r\n", b"\n", b""):
            pass
        if len(request) != 3 or request[0].upper() != "CONNECT":
            self.wfile.write(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            log(f"refused non-CONNECT {' '.join(request)[:120]}")
            return
        host, _, port = request[1].rpartition(":")
        if not allowed(host) or port != "443":
            self.wfile.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            log(f"refused {request[1]}")
            return
        try:
            upstream = socket.create_connection((host, 443), timeout=30)
        except OSError as exc:
            self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            log(f"failed {request[1]}: {exc}")
            return
        log(f"allowed {request[1]}")
        self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        self.wfile.flush()
        sockets = [self.connection, upstream]
        try:
            while True:
                ready, _, _ = select.select(sockets, [], [], self.timeout)
                if not ready:
                    return
                for sock in ready:
                    chunk = sock.recv(65536)
                    if not chunk:
                        return
                    (upstream if sock is self.connection else self.connection).sendall(chunk)
        except OSError:
            return
        finally:
            upstream.close()


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3128
    log(f"listening on {port}; allow {', '.join(ALLOW) or '(nothing)'}")
    Server(("0.0.0.0", port), Handler).serve_forever()
