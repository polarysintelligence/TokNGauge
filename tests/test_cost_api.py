# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""HTTP integration tests for the FastAPI routes in ``backend.cost_api``."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import pricing as pricing_mod  # noqa: E402
from backend.cost_api import router as cost_router  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    """TestClient with isolated pricing.json + config.json under tmp_path."""
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    importlib.reload(pricing_mod)
    app = FastAPI()
    app.include_router(cost_router)
    with TestClient(app) as c:
        yield c
    pricing_mod._cache = None


# ── /api/pricing ───────────────────────────────────────────────────


def test_get_pricing_shape(client):
    r = client.get("/api/pricing")
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) >= {"path", "exists", "defaults", "overrides", "effective"}
    assert body["exists"] is True  # snapshot bootstraps the file
    assert body["overrides"] == {"models": {}, "premium": {}}
    assert body["effective"]["models"]["claude-opus-4"]["input"] == 15.0


def test_post_pricing_partial_override(client):
    r = client.post(
        "/api/pricing",
        json={"models": {"claude-opus-4": {"input": 99.0}}, "premium": {"claude-opus-4": 5.0}},
    )
    assert r.status_code == 200
    body = r.json()
    # Override diff should contain only the changed fields.
    assert body["overrides"]["models"] == {"claude-opus-4": {"input": 99.0}}
    assert body["overrides"]["premium"] == {"claude-opus-4": 5.0}
    # Effective table reflects the change while keeping untouched fields.
    eff = body["effective"]["models"]["claude-opus-4"]
    assert eff["input"] == 99.0
    assert eff["output"] == 75.0  # untouched fallback
    assert body["effective"]["premium"]["claude-opus-4"] == 5.0


def test_post_pricing_empty_model_removes_it(client):
    # First set an override so there's something to remove.
    client.post("/api/pricing", json={"models": {"claude-opus-4": {"input": 99.0}}})
    # Empty {} for a model wipes its overrides.
    r = client.post("/api/pricing", json={"models": {"claude-opus-4": {}}})
    assert r.status_code == 200
    body = r.json()
    assert "claude-opus-4" not in body["overrides"]["models"]
    # The fallback value comes back through.
    assert body["effective"]["models"]["claude-opus-4"]["input"] == 15.0


def test_delete_pricing_resets_to_defaults(client):
    client.post("/api/pricing", json={"models": {"claude-opus-4": {"input": 1.0}}})
    r = client.delete("/api/pricing")
    assert r.status_code == 200
    body = r.json()
    assert body["overrides"] == {"models": {}, "premium": {}}
    assert body["effective"]["models"]["claude-opus-4"]["input"] == 15.0


def test_post_pricing_reload_picks_up_manual_edit(client, tmp_path):
    # Bootstrap file via a GET.
    client.get("/api/pricing")
    p = Path(tmp_path / "pricing.json")
    data = json.loads(p.read_text(encoding="utf-8"))
    data["models"].setdefault("claude-opus-4", {})["input"] = 42.0
    p.write_text(json.dumps(data), encoding="utf-8")

    r = client.post("/api/pricing/reload")
    assert r.status_code == 200
    assert r.json()["effective"]["models"]["claude-opus-4"]["input"] == 42.0


# ── /api/config ────────────────────────────────────────────────────


def test_get_config_returns_defaults_including_fx(client):
    r = client.get("/api/config")
    assert r.status_code == 200
    body = r.json()
    assert body["currency"] in {"EUR", "USD", "GBP"}
    assert body["fxRates"]["USD"] == 1.0
    assert "EUR" in body["fxRates"]
    assert "GBP" in body["fxRates"]


def test_post_config_fx_partial_merge(client):
    r = client.post("/api/config", json={"fxRates": {"EUR": 0.95}})
    assert r.status_code == 200
    fx = r.json()["fxRates"]
    assert fx["USD"] == 1.0
    assert fx["EUR"] == 0.95
    assert fx["GBP"] == 0.79  # untouched default preserved


def test_post_config_fx_rejects_invalid_entries(client):
    # USD must stay pinned to 1.0; unknown currencies dropped; non-positive rejected.
    r = client.post(
        "/api/config",
        json={"fxRates": {"USD": 42.0, "XXX": 9.0, "EUR": -1.0, "GBP": 0.81}},
    )
    assert r.status_code == 200
    fx = r.json()["fxRates"]
    assert fx["USD"] == 1.0
    assert "XXX" not in fx
    assert fx["EUR"] == 0.92  # invalid → kept previous value (default)
    assert fx["GBP"] == 0.81


# ── /api/providers ─────────────────────────────────────────────────


def test_get_providers_returns_list(client):
    r = client.get("/api/providers")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    assert any("id" in p for p in body)


# ── Validation ─────────────────────────────────────────────────────


@pytest.mark.parametrize("query", [
    "period=weekly", "period=", "days=0", "days=-1", "days=999999", "days=abc", "source=nope",
])
def test_cost_rejects_invalid_parameters(client, query):
    assert client.get(f"/api/cost?{query}").status_code == 422


@pytest.mark.parametrize("path", ["/api/config", "/api/pricing"])
@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", '"inf"', "1" + "0" * 400])
def test_writes_reject_non_finite_numbers(client, path, number):
    body = '{"models": {"m": {"input": %s}}, "fxRates": {"EUR": %s}}' % (number, number)
    r = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert client.get(path).status_code == 200


def test_post_config_drops_unknown_providers(client):
    r = client.post("/api/config", json={"enabledProviders": ["claude", "<script>", "claude", 3]})
    assert r.json()["enabledProviders"] == ["claude"]
    # Nothing valid in the list: keep what was there.
    r = client.post("/api/config", json={"enabledProviders": ["nope"]})
    assert r.json()["enabledProviders"] == ["claude"]
    # Disabling everything is a legitimate choice.
    r = client.post("/api/config", json={"enabledProviders": []})
    assert r.json()["enabledProviders"] == []


def test_post_config_ignores_wrong_types(client):
    before = client.get("/api/config").json()
    r = client.post("/api/config", json={
        "language": ["es"], "currency": {}, "charsPerToken": None, "inputMultiplier": True,
        "enabledProviders": "claude", "fxRates": [1], "surprise": 1,
    })
    assert r.status_code == 200
    assert r.json() == before


@pytest.mark.parametrize("content", [
    b"{broken", b"", b"[]", b"null", b"\xff\xfe\x00", b"[" * 100000,
    b'{"language": 1, "currency": [], "charsPerToken": "x", "inputMultiplier": NaN,'
    b' "enabledProviders": {"a": 1}, "fxRates": "EUR"}',
])
def test_damaged_config_file_falls_back_to_defaults(client, tmp_path, content):
    from backend import config

    (tmp_path / "config.json").write_bytes(content)
    r = client.get("/api/config")
    assert r.status_code == 200
    assert r.json() == config.DEFAULTS


def test_config_on_disk_is_clamped(client, tmp_path):
    (tmp_path / "config.json").write_text('{"charsPerToken": 0, "inputMultiplier": -3}')
    body = client.get("/api/config").json()
    assert body["charsPerToken"] == 1
    assert body["inputMultiplier"] == 0


def test_failed_config_write_keeps_the_old_file(client, tmp_path, monkeypatch):
    from backend import config

    client.post("/api/config", json={"language": "en"})
    before = (tmp_path / "config.json").read_bytes()

    def fail(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config.os, "replace", fail)
    assert client.post("/api/config", json={"language": "es"}).status_code == 500
    assert (tmp_path / "config.json").read_bytes() == before
    assert not list(tmp_path.glob(".config.json.*"))  # no temporary left behind


@pytest.mark.parametrize("key", ["monthlyBudgetUSD", "subscriptionMonthlyUSD"])
def test_monthly_amounts(client, key):
    assert client.get("/api/config").json()[key] == 0
    assert client.post("/api/config", json={key: 150.5}).json()[key] == 150.5
    for bad in (-1, 1_000_001, "x", None, True, [1]):
        assert client.post("/api/config", json={key: bad}).json()[key] == 150.5
    assert client.post("/api/config", json={key: 0}).json()[key] == 0
