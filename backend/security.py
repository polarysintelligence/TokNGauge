# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Request guard for a server that has no login.

TokNGauge listens on loopback, but any web page the user visits can still
make their browser send requests to it. This ASGI middleware closes that gap:

* **DNS rebinding** - the ``Host`` header must be a loopback name, the
  configured ``TOKNGAUGE_HOST``, the literal IP the connection arrived at, or
  an entry of ``TOKNGAUGE_ALLOWED_HOSTS`` (comma separated ``name`` or
  ``name:port``; without a port, any port is accepted).
* **CSRF** - writes need ``Content-Type: application/json`` and, when the
  client is a browser, a same-origin ``Origin`` / ``Sec-Fetch-Site``. Local
  tools that send neither header (curl, the tray) keep working.
* **Oversized bodies** are refused before they are parsed.
* **Response headers** - strict CSP, nosniff, no framing, no referrer.

When the server is deliberately opened to a network (``TOKNGAUGE_HOST``),
other machines can *read* the dashboard without a password but cannot change
settings or prices: writes are only accepted from this machine.
"""
from __future__ import annotations

import ipaddress
import json
import os
from typing import Any
from urllib.parse import urlsplit

MAX_BODY_BYTES = 256 * 1024
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
WILDCARD_HOSTS = {"0.0.0.0", "::"}

CSP = "; ".join((
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self'",
    "connect-src 'self'",
    "manifest-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
))

SECURITY_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
    # Lets the launcher tell a running TokNGauge from an unrelated program.
    "x-tokngauge": "1",
}


def _ip(value: str) -> Any:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def is_loopback(host: str) -> bool:
    """True for ``localhost`` and any loopback address literal."""
    if host.strip().lower() == "localhost":
        return True
    ip = _ip(host.strip().strip("[]"))
    return bool(ip and ip.is_loopback)


def split_host(value: str, default_port: int | None = None) -> tuple[str, int | None] | None:
    """Parse ``name[:port]`` / ``[v6]:port``; None when malformed."""
    if not value or any(c in value for c in "/@?#\\ \t"):
        return None
    try:
        parts = urlsplit("//" + value)
        name, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not name:
        return None
    return name.rstrip("."), port if port is not None else default_port


def _host_allowed(host: tuple[str, int | None], server: Any) -> bool:
    name, port = host
    for item in os.environ.get("TOKNGAUGE_ALLOWED_HOSTS", "").split(","):
        entry = split_host(item.strip().lower())
        if entry and entry[0] == name and entry[1] in (None, port):
            return True

    # Everything below refers to this very socket, so the port must match too.
    server_host, server_port = server if server else (None, None)
    if server_port is not None and port != server_port:
        return False
    if name in LOOPBACK_NAMES:
        return True
    configured = os.environ.get("TOKNGAUGE_HOST", "").strip().strip("[]").lower()
    if configured and configured not in WILDCARD_HOSTS and name == configured:
        return True
    # A rebinding attack always carries a DNS name, never the server's own IP.
    ip = _ip(name)
    return ip is not None and ip == _ip(str(server_host))


def _same_origin(origin: str, raw_host: str) -> bool:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    default_port = {"http": 80, "https": 443}.get(parts.scheme)
    if default_port is None:  # also covers the opaque "null" origin
        return False
    left = split_host(parts.netloc.lower(), default_port)
    return left is not None and left == split_host(raw_host.lower(), default_port)


def check_request(scope: dict[str, Any]) -> tuple[int, str] | None:
    """Return ``(status, reason)`` when the request must be refused."""
    raw: dict[str, list[str]] = {}
    for key, value in scope.get("headers") or []:
        raw.setdefault(key.decode("latin-1").lower(), []).append(value.decode("latin-1"))

    def header(name: str) -> str | None:
        values = raw.get(name)
        # Joining repeated headers makes them fail validation, as they should.
        return ",".join(values).strip() if values else None

    raw_host = header("host") or ""
    default_port = 443 if scope.get("scheme") == "https" else 80
    host = split_host(raw_host.lower(), default_port)
    if host is None or not _host_allowed(host, scope.get("server")):
        return 421, "Host not allowed. See TOKNGAUGE_ALLOWED_HOSTS."

    is_write = scope["method"] not in SAFE_METHODS
    if is_write or scope["path"].startswith("/api"):
        site = header("sec-fetch-site")
        if site is not None and site.lower() not in ("same-origin", "none"):
            return 403, "Cross-site request refused."
    if not is_write:
        return None

    origin = header("origin")
    if origin is not None and not _same_origin(origin, raw_host):
        return 403, "Cross-origin request refused."
    client = scope.get("client")
    if client and not is_loopback(str(client[0])):
        return 403, "Read-only over the network: change settings on the machine running TokNGauge."
    content_type = (header("content-type") or "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return 415, "Content-Type must be application/json."
    length = header("content-length")
    if length is not None:
        if not length.isdigit():
            return 400, "Invalid Content-Length."
        if int(length) > MAX_BODY_BYTES:
            return 413, "Request body too large."
    return None


class SecurityMiddleware:
    """Pure ASGI middleware, so responses are never buffered."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_api = scope["path"].startswith("/api")

        async def guarded_send(message: Any) -> None:
            if message["type"] == "http.response.start":
                extra = dict(SECURITY_HEADERS)
                # Static files revalidate, so an upgrade never mixes versions.
                extra["cache-control"] = "no-store" if is_api else "no-cache"
                names = {k.encode() for k in extra}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                headers += [(k.encode(), v.encode()) for k, v in extra.items()]
                message = {**message, "headers": headers}
            await send(message)

        refused = check_request(scope)
        if refused is None and scope["method"] not in SAFE_METHODS:
            # Chunked uploads carry no Content-Length: count while reading.
            body = b""
            more = True
            while more:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body += message.get("body", b"")
                more = message.get("more_body", False)
                if len(body) > MAX_BODY_BYTES:
                    refused = 413, "Request body too large."
                    break
            receive = _replay(body, receive)

        if refused is not None:
            await _send_error(guarded_send, *refused)
            return
        await self.app(scope, receive, guarded_send)


def _replay(body: bytes, receive: Any) -> Any:
    done = False

    async def replayed() -> Any:
        nonlocal done
        if done:
            return await receive()
        done = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replayed


async def _send_error(send: Any, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})
