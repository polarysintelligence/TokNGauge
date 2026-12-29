# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""
TokNGauge — Local cost dashboard for AI coding assistants.

Run:
    python server.py

Opens on http://localhost:8770 and is reachable from this machine only.

Environment:
    TOKNGAUGE_PORT           Port (default 8770).
    TOKNGAUGE_HOST           Address to listen on (default 127.0.0.1). Anything
                             else exposes the dashboard, without a password and
                             read-only, to whoever can reach that address.
    TOKNGAUGE_ALLOWED_HOSTS  Extra Host names to accept, comma separated
                             (reverse proxy, container, LAN name...).
"""
from __future__ import annotations

import http.client
import os
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from backend.cost_api import router as cost_router
from backend.security import WILDCARD_HOSTS, SecurityMiddleware, is_loopback

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8770

# The interactive docs load their scripts from a CDN, which the CSP forbids.
app = FastAPI(title="TokNGauge", version="1.3.0", docs_url=None, redoc_url=None)
app.add_middleware(SecurityMiddleware)

# API routes
app.include_router(cost_router)

try:
    from backend.insights_api import router as insights_router
except ModuleNotFoundError as e:
    # Optional module: the dashboard works without it. Its own errors do show.
    if e.name != "backend.insights_api":
        raise
else:
    app.include_router(insights_router)

# Serve static frontend
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


def read_port() -> int:
    raw = os.environ.get("TOKNGAUGE_PORT", "").strip() or str(DEFAULT_PORT)
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        sys.exit(f"TOKNGAUGE_PORT must be a number between 1 and 65535, not {raw!r}.")
    return int(raw)


def port_status(host: str, port: int) -> str:
    """Who answers on the port: ``free``, ``tokngauge``, ``outdated`` or ``other``."""
    target = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    conn = http.client.HTTPConnection(target, port, timeout=3)
    try:
        conn.connect()
    except OSError:
        return "free"  # Refused, or a bad address that uvicorn will report.
    try:
        conn.request("GET", "/")
        res = conn.getresponse()
        if res.getheader("x-tokngauge"):
            return "tokngauge"
        # Releases before the security headers listened on every interface.
        return "outdated" if b"<title>TokNGauge" in res.read(4096) else "other"
    except (OSError, http.client.HTTPException):
        return "other"
    finally:
        conn.close()


def main() -> None:
    host = os.environ.get("TOKNGAUGE_HOST", "").strip().strip("[]") or DEFAULT_HOST
    port = read_port()
    url = f"http://localhost:{port}"

    # Never kill whatever holds the port: it may not be ours.
    status = port_status(host, port)
    if status == "tokngauge":
        print(f"TokNGauge is already running: {url}")
        return
    if status == "outdated":
        sys.exit(f"An older TokNGauge is running on port {port}. Close it and start again.")
    if status == "other":
        sys.exit(f"Port {port} is in use by another program. Close it or choose another "
                 f"port, for example TOKNGAUGE_PORT={port + 1 if port < 65535 else DEFAULT_PORT}.")

    if not is_loopback(host):
        where = "every network interface" if host in WILDCARD_HOSTS else host
        print(f"WARNING: TOKNGAUGE_HOST exposes TokNGauge on {where} with NO password.\n"
              "         Anyone who can reach it sees your projects, sessions and costs.\n"
              "         Settings can only be changed from this machine.\n"
              "         Unset TOKNGAUGE_HOST to keep it private.", file=sys.stderr, flush=True)
    reload = os.environ.get("TOKNGAUGE_RELOAD", "0") == "1"
    uvicorn.run("server:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    main()
