# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Host / Origin checks, response headers, and start-up behaviour."""
from __future__ import annotations

import http.server
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from backend import pricing as pricing_mod  # noqa: E402
from backend import security  # noqa: E402

BASE = "http://127.0.0.1:8770"
LAN = "192.168.1.20"


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("TOKNGAUGE_HOST", raising=False)
    monkeypatch.delenv("TOKNGAUGE_ALLOWED_HOSTS", raising=False)
    monkeypatch.setattr(pricing_mod, "_cache", None)

    def make(base=BASE, client="127.0.0.1"):
        return TestClient(server.app, base_url=base, client=(client, 50000))

    yield make
    pricing_mod._cache = None


@pytest.fixture
def client(make_client):
    return make_client()


# ── Host (DNS rebinding) ───────────────────────────────────────────


@pytest.mark.parametrize("host", ["127.0.0.1:8770", "localhost:8770", "LOCALHOST:8770", "[::1]:8770"])
def test_loopback_hosts_are_accepted(client, host):
    assert client.get("/api/config", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", [
    "evil.example:8770", "evil.example", "localhost.evil.example:8770", "127.0.0.1.nip.io:8770",
    "localhost:9999", "localhost", "192.168.1.20:8770", "evil@localhost:8770", "localhost:x", "",
])
@pytest.mark.parametrize("path", ["/", "/api/config", "/static/app.js"])
def test_foreign_hosts_are_refused(client, host, path):
    assert client.get(path, headers={"Host": host}).status_code == 421


def test_configured_and_allowed_hosts(client, monkeypatch):
    def status(host):
        return client.get("/api/config", headers={"Host": host}).status_code

    monkeypatch.setenv("TOKNGAUGE_HOST", "box.lan")
    monkeypatch.setenv("TOKNGAUGE_ALLOWED_HOSTS", "costs.example, proxy.example:444")
    assert status("box.lan:8770") == 200
    assert status("costs.example") == 200
    assert status("proxy.example:444") == 200
    assert status("proxy.example:445") == 421
    # A wildcard bind address is not a name to trust.
    monkeypatch.setenv("TOKNGAUGE_HOST", "0.0.0.0")
    assert status("0.0.0.0:8770") == 421


# ── Cross-site requests ────────────────────────────────────────────


def test_local_tools_without_origin_can_write(client):
    r = client.post("/api/config", json={"language": "en"})
    assert r.status_code == 200
    assert r.json()["language"] == "en"


def test_own_page_can_write(client):
    headers = {"Origin": BASE, "Sec-Fetch-Site": "same-origin"}
    assert client.post("/api/config", json={}, headers=headers).status_code == 200


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": "http://127.0.0.1:3000"},
    {"Origin": "http://localhost:8770"},  # not the Host the request used
    {"Origin": BASE + ".evil.example"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
    {"Origin": BASE, "Sec-Fetch-Site": "cross-site"},
])
def test_foreign_writes_are_refused(client, headers):
    before = client.get("/api/config").json()
    assert client.post("/api/config", json={"language": "en"}, headers=headers).status_code == 403
    h = {**headers, "Content-Type": "application/json"}
    assert client.delete("/api/pricing", headers=h).status_code == 403
    assert client.get("/api/config").json() == before


def test_foreign_pages_cannot_trigger_a_scan(client):
    r = client.get("/api/cost?refresh=1", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    # Following a link to the dashboard is fine.
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


@pytest.mark.parametrize("ctype", [
    None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data",
    "text/plain; application/json",
])
def test_writes_need_json(client, ctype):
    headers = {"Content-Type": ctype} if ctype else {}
    assert client.post("/api/config", content=b"{}", headers=headers).status_code == 415
    assert client.request("DELETE", "/api/pricing", headers=headers).status_code == 415


def test_body_size_limit(client):
    headers = {"Content-Type": "application/json"}
    big = b'{"x": "' + b"a" * security.MAX_BODY_BYTES + b'"}'
    assert client.post("/api/config", content=big, headers=headers).status_code == 413
    # Chunked: no Content-Length to trust.
    chunks = (big[i:i + 65536] for i in range(0, len(big), 65536))
    assert client.post("/api/config", content=chunks, headers=headers).status_code == 413
    small = (c for c in (b'{"language"', b': "en"}'))
    r = client.post("/api/config", content=small, headers=headers)
    assert r.status_code == 200
    assert r.json()["language"] == "en"


# ── Deliberately exposed ───────────────────────────────────────────


def test_network_clients_are_read_only(make_client, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_HOST", "0.0.0.0")
    remote = make_client(f"http://{LAN}:8770", client="192.168.1.77")
    assert remote.get("/").status_code == 200
    assert remote.get("/api/config").status_code == 200
    assert remote.post("/api/config", json={}).status_code == 403
    assert remote.get("/", headers={"Host": "evil.example:8770"}).status_code == 421


# ── Headers ────────────────────────────────────────────────────────


@pytest.mark.parametrize("path,cache", [
    ("/", "no-cache"), ("/static/app.js", "no-cache"), ("/api/config", "no-store"), ("/api/nope", "no-store"),
])
def test_security_headers(client, path, cache):
    h = client.get(path).headers
    csp = h["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "unsafe" not in csp
    assert "frame-ancestors 'none'" in csp
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer"
    assert h["cache-control"] == cache


def test_frontend_has_nothing_the_csp_blocks():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "onclick=" not in html + js
    assert "style=" not in html + js


# ── Start-up ───────────────────────────────────────────────────────


@pytest.fixture
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run_server(port, tmp_path, **env):
    full = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
            "TOKNGAUGE_PORT": str(port), "TOKNGAUGE_CONFIG": str(tmp_path / "c.json"),
            "TOKNGAUGE_PRICING": str(tmp_path / "p.json"), "PYTHONDONTWRITEBYTECODE": "1"}
    full.pop("TOKNGAUGE_HOST", None)
    full.update(env)
    return subprocess.run([sys.executable, str(ROOT / "server.py")], env=full, cwd=str(tmp_path),
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("headers,body,expected,code", [
    ({}, b"hello", "in use by another program", 1),
    ({}, b"<html><title>TokNGauge</title>", "older TokNGauge", 1),
    ({"X-TokNGauge": "1"}, b"", "already running", 0),
])
def test_busy_port_is_reported_and_left_alone(tmp_path, headers, body, expected, code):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    other = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        port = other.server_address[1]
        r = _run_server(port, tmp_path)
        assert r.returncode == code
        assert expected in r.stdout + r.stderr
        assert server.port_status("127.0.0.1", port) != "free"  # still serving
    finally:
        other.shutdown()
        other.server_close()


@pytest.mark.parametrize("host,shown", [
    (None, None), ("", None), ("localhost", None), ("0.0.0.0", "every network interface"),
    ("192.168.1.20", "192.168.1.20"),
])
def test_bind_address_and_warning(monkeypatch, capsys, free_port, host, shown):
    calls = []
    monkeypatch.setattr(server.uvicorn, "run", lambda *_a, **kw: calls.append(kw["host"]))
    monkeypatch.setattr(server, "port_status", lambda *_a: "free")
    monkeypatch.setenv("TOKNGAUGE_PORT", str(free_port))
    if host is None:
        monkeypatch.delenv("TOKNGAUGE_HOST", raising=False)
    else:
        monkeypatch.setenv("TOKNGAUGE_HOST", host)
    server.main()
    assert calls == [host or "127.0.0.1"]
    err = capsys.readouterr().err
    assert ("NO password" in err) == bool(shown)
    if shown:
        assert shown in err


def test_free_port_is_free(free_port):
    assert server.port_status("127.0.0.1", free_port) == "free"


@pytest.mark.parametrize("port", ["abc", "0", "70000", "-1"])
def test_invalid_port(monkeypatch, port):
    monkeypatch.setenv("TOKNGAUGE_PORT", port)
    with pytest.raises(SystemExit):
        server.read_port()


# ── Tray apps ──────────────────────────────────────────────────────


def test_tray_child_server_is_loopback_only(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "apps"))
    import _tray_app

    seen = {}
    monkeypatch.setenv("TOKNGAUGE_HOST", "0.0.0.0")
    monkeypatch.setattr(_tray_app.subprocess, "Popen", lambda *_a, **kw: seen.update(kw["env"]))
    _tray_app._spawn_server()
    assert seen["TOKNGAUGE_HOST"] == "127.0.0.1"


def test_in_process_server_restarts_on_the_same_port(monkeypatch, free_port):
    monkeypatch.syspath_prepend(str(ROOT / "apps"))
    monkeypatch.setenv("TOKNGAUGE_HOST", "0.0.0.0")  # ignored: always loopback
    import _server_runtime

    for _ in range(2):
        handle = _server_runtime.start_server(port=free_port)
        try:
            assert handle.config.host == "127.0.0.1"
            assert server.port_status("127.0.0.1", free_port) == "tokngauge"
        finally:
            _server_runtime.stop_server(handle)
        assert server.port_status("127.0.0.1", free_port) == "free"
