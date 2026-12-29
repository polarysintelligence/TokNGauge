# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Tests for the pricing.json overrides file and config fxRates merge."""
from __future__ import annotations

import copy
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import config as cfg_mod
from backend import pricing as pricing_mod


@pytest.fixture
def isolated_pricing(tmp_path, monkeypatch):
    """Point pricing + config at a throwaway dir and reset module caches."""
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setattr(pricing_mod, "_LEGACY_PATH", tmp_path / "legacy.json")
    monkeypatch.setattr(pricing_mod, "_cache", None)
    return tmp_path


def _set_today(monkeypatch, year, month, day):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return cls(year, month, day)

    monkeypatch.setattr(pricing_mod, "date", FakeDate)


def _on_disk() -> dict:
    return json.loads(pricing_mod.pricing_path().read_text(encoding="utf-8"))


def _write(data) -> None:
    pricing_mod.pricing_path().write_text(json.dumps(data), encoding="utf-8")
    pricing_mod.reload()


def _ui_payload(snap: dict) -> dict:
    """What static/app.js posts: every visible row, whatever was edited."""
    eff = snap["effective"]
    return {
        "models": {name: {f: row[f] for f in ("input", "output", "cacheRead", "cacheWrite")}
                   for name, row in eff["models"].items()},
        "premium": {name: eff["premium"].get(name, 1) for name in eff["models"]},
    }


EMPTY = {"version": 2, "models": {}, "premium": {}}
NO_OVERRIDES = {"models": {}, "premium": {}}

# pricing.json exactly as version 1 wrote it on first run.
V1_FILE = {
    "models": {
        "claude-opus-4": {"input": 15.0, "output": 75.0, "cacheRead": 1.5, "cacheWrite": 18.75},
        "claude-sonnet-4": {"input": 3.0, "output": 15.0, "cacheRead": 0.3, "cacheWrite": 3.75},
        "claude-haiku": {"input": 0.25, "output": 1.25, "cacheRead": 0.03, "cacheWrite": 0.3},
        "gpt-4.1": {"input": 2.0, "output": 8.0, "cacheRead": 0.5, "cacheWrite": 0.0},
        "gpt-4o": {"input": 2.5, "output": 10.0, "cacheRead": 1.25, "cacheWrite": 0.0},
        "gpt-4o-mini": {"input": 0.15, "output": 0.6, "cacheRead": 0.075, "cacheWrite": 0.0},
        "gemini-2.5-pro": {"input": 1.25, "output": 10.0, "cacheRead": 0.3125, "cacheWrite": 0.0},
        "unknown": {"input": 3.0, "output": 15.0, "cacheRead": 0.0, "cacheWrite": 0.0},
    },
    "premium": {
        "claude-opus-4": 3.0, "claude-sonnet-4": 1.0, "claude-haiku": 0.33, "gpt-4.1": 0.0,
        "gpt-4o": 0.0, "gpt-4o-mini": 0.0, "gemini-2.5-pro": 1.0, "unknown": 1.0,
    },
}


# ── File and snapshot ──────────────────────────────────────────────


def test_bootstrap_writes_an_empty_overrides_file(isolated_pricing):
    snap = pricing_mod.snapshot()
    assert _on_disk() == EMPTY
    assert snap["exists"] is True
    assert snap["overrides"] == NO_OVERRIDES
    assert snap["effective"] == snap["defaults"]


def test_repo_file_has_no_overrides():
    """The tracked file must not freeze any price."""
    data = json.loads((Path(__file__).resolve().parents[1] / "pricing.json").read_text("utf-8"))
    if data.get("version") != 2 or data["models"] or data["premium"]:
        pytest.skip("pricing.json has local edits")


def test_snapshot_is_json_and_names_its_sources(isolated_pricing):
    snap = pricing_mod.snapshot()
    json.dumps(snap, allow_nan=False)
    assert snap["verifiedOn"] == "2026-12-29"
    assert all(url.startswith("https://") for url in snap["sources"].values())
    used = {entry["source"] for entry in snap["details"].values()}
    assert used - {"generic"} <= set(snap["sources"])
    assert snap["details"][snap["genericModel"]]["source"] == "generic"
    assert snap["effective"]["models"]["unknown"]["cacheRead"] > 0


# ── Migration from version 1 ───────────────────────────────────────


def test_v1_defaults_do_not_impose_old_prices(isolated_pricing):
    _write(V1_FILE)
    assert pricing_mod.snapshot()["overrides"] == NO_OVERRIDES
    assert pricing_mod.get_model_price("claude-haiku-4-5")["input"] == 1.0
    assert pricing_mod.get_model_price("unknown")["cacheRead"] == 0.3
    pricing_mod.save({})
    assert _on_disk() == EMPTY


def test_v1_user_edits_survive(isolated_pricing):
    data = copy.deepcopy(V1_FILE)
    data["models"]["gpt-4o"]["input"] = 2.0
    data["models"]["claude-sonnet-4.5"] = {"input": 1, "output": 2, "cacheRead": 0.1, "cacheWrite": 1}
    data["models"]["never-filled-in"] = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    data["premium"]["claude-opus-4"] = 10
    _write(data)
    expected = {
        "models": {
            "gpt-4o": {"input": 2.0},
            "claude-sonnet-4-5": {"input": 1.0, "output": 2.0, "cacheRead": 0.1, "cacheWrite": 1.0},
        },
        "premium": {"claude-opus-4": 10.0},
    }
    assert pricing_mod.snapshot()["overrides"] == expected
    pricing_mod.save({})
    assert _on_disk() == {"version": 2, **expected}
    assert pricing_mod.snapshot()["overrides"] == expected


def test_legacy_home_file_is_imported_once(isolated_pricing):
    data = copy.deepcopy(V1_FILE)
    data["models"]["gpt-4o"]["output"] = 9.0
    pricing_mod._LEGACY_PATH.write_text(json.dumps(data), encoding="utf-8")
    assert pricing_mod.snapshot()["overrides"]["models"] == {"gpt-4o": {"output": 9.0}}
    assert pricing_mod.reset()["overrides"] == NO_OVERRIDES
    assert pricing_mod.snapshot()["overrides"] == NO_OVERRIDES


# ── Saving from the UI ─────────────────────────────────────────────


def test_saving_without_changes_creates_nothing(isolated_pricing):
    for _ in range(2):
        snap = pricing_mod.save(_ui_payload(pricing_mod.snapshot()))
        assert snap["overrides"] == NO_OVERRIDES
    assert _on_disk() == EMPTY
    # Tiers, dates and 1 h cache writes are still there.
    cost = pricing_mod.event_cost
    assert cost("gpt-6.2-sol", input=1_000_000, context_tokens=300_000) == pytest.approx(4.0)
    assert cost("gemini-3.8-flash", input=1_000_000, when=date(2027, 1, 1)) == pytest.approx(1.5)
    assert cost("claude-opus-5-6", cache_write_long=1_000_000) == pytest.approx(8.0)


def test_saving_again_keeps_existing_edits(isolated_pricing):
    pricing_mod.save({"models": {"claude-opus-5-6": {"input": 3.0, "cacheWrite": 10.0},
                                 "my-model": {"input": 1, "output": 2, "cacheRead": 0, "cacheWrite": 0}},
                      "premium": {"gpt-5.5": 7}})
    before = pricing_mod.snapshot()["overrides"]
    assert before["models"]["claude-opus-5-6"] == {"input": 3.0, "cacheWrite": 10.0}
    assert pricing_mod.save(_ui_payload(pricing_mod.snapshot()))["overrides"] == before


def test_ui_edit_stores_only_the_changed_field(isolated_pricing):
    payload = _ui_payload(pricing_mod.snapshot())
    payload["models"]["claude-opus-5-6"]["input"] = 3.5
    payload["premium"]["claude-opus-4-8"] = 10
    snap = pricing_mod.save(payload)
    expected = {"models": {"claude-opus-5-6": {"input": 3.5}}, "premium": {"claude-opus-4-8": 10.0}}
    assert snap["overrides"] == expected
    assert _on_disk() == {"version": 2, **expected}
    assert snap["effective"]["models"]["claude-opus-5-6"]["output"] == 20.0
    # Typing the official values back removes the override.
    payload["models"]["claude-opus-5-6"]["input"] = 4.0
    payload["premium"]["claude-opus-4-8"] = 27
    assert pricing_mod.save(payload)["overrides"] == NO_OVERRIDES


def test_page_left_open_over_a_price_change(isolated_pricing, monkeypatch):
    _set_today(monkeypatch, 2026, 12, 31)
    payload = _ui_payload(pricing_mod.snapshot())
    assert payload["models"]["gemini-3.8-flash"]["input"] == 0.75
    _set_today(monkeypatch, 2027, 1, 1)
    assert pricing_mod.save(payload)["overrides"] == NO_OVERRIDES
    payload["models"]["gemini-3.8-flash"]["output"] = 5.0
    assert pricing_mod.save(payload)["overrides"]["models"] == {"gemini-3.8-flash": {"output": 5.0}}
    # Much later, the old price can only be a deliberate choice.
    pricing_mod.reset()
    _set_today(monkeypatch, 2027, 3, 1)
    row = payload["models"]["gemini-4-neon"]  # cacheWrite 3.0, as before 12 January
    saved = pricing_mod.save({"models": {"gemini-4-neon": row}})["overrides"]["models"]
    assert saved == {"gemini-4-neon": {"cacheWrite": 3.0}}


def test_edited_field_is_flat_and_the_rest_stays_official(isolated_pricing):
    pricing_mod.save({"models": {"gpt-6.2-sol": {"input": 1.0}, "gemini-3.8-flash": {"input": 0.5}}})
    cost = pricing_mod.event_cost
    long = {"context_tokens": 300_000}
    assert cost("gpt-6.2-sol", input=1_000_000, **long) == pytest.approx(1.0)
    assert cost("gpt-6.2-sol", output=1_000_000, **long) == pytest.approx(15.0)
    new_year = {"when": date(2027, 1, 1)}
    assert cost("gemini-3.8-flash", input=1_000_000, **new_year) == pytest.approx(0.5)
    assert cost("gemini-3.8-flash", output=1_000_000, **new_year) == pytest.approx(7.5)
    assert cost("gpt-6.2-sol", input=1_000_000, fast=True) == pytest.approx(2.0)


def test_long_cache_write_follows_an_edited_cache_write(isolated_pricing):
    snap = pricing_mod.save({"models": {"claude-opus-5-6": {"cacheWrite": 10.0}}})
    assert snap["effective"]["models"]["claude-opus-5-6"]["cacheWriteLong"] == 16.0
    snap = pricing_mod.save({"models": {"claude-opus-5-6": {"cacheWriteLong": 9.0}}})
    assert snap["effective"]["models"]["claude-opus-5-6"]["cacheWriteLong"] == 9.0


def test_custom_model(isolated_pricing):
    zeros = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    pricing_mod.save({"models": {"claude-opus-9": zeros}})
    assert "claude-opus-9" in pricing_mod.snapshot()["effective"]["models"]
    pricing_mod.save({"models": {"claude-opus-9": {**zeros, "input": 7, "output": 9}}})
    assert pricing_mod.is_priced("claude-opus-9")
    assert pricing_mod.event_cost("claude-opus-9", input=1_000_000) == pytest.approx(7.0)
    pricing_mod.save({"models": {"claude-opus-9": {}}})
    assert not pricing_mod.is_priced("claude-opus-9")


def test_add_button_does_not_zero_a_listed_model(isolated_pricing):
    zeros = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    assert pricing_mod.save({"models": {"claude-sonnet-4.5": zeros}})["overrides"] == NO_OVERRIDES
    # From the table, zero is a value like any other.
    payload = _ui_payload(pricing_mod.snapshot())
    payload["models"]["gpt-4o"] = zeros
    assert pricing_mod.save(payload)["effective"]["models"]["gpt-4o"]["output"] == 0.0


def test_editing_the_generic_rate(isolated_pricing):
    pricing_mod.save({"models": {"unknown": {"input": 1.0}}})
    assert pricing_mod.event_cost("some-new-model", input=1_000_000) == pytest.approx(1.0)
    assert not pricing_mod.is_priced("some-new-model")


def test_empty_dict_removes_overrides(isolated_pricing):
    pricing_mod.save({"models": {"gpt-4o": {"input": 1.0}}, "premium": {"gpt-4o": 2}})
    snap = pricing_mod.save({"models": {"gpt-4o": {}}, "premium": {"gpt-4o": None}})
    assert snap["overrides"] == NO_OVERRIDES


@pytest.mark.parametrize("bad", [
    float("nan"), float("inf"), float("-inf"), -1, "nan", "abc", None, True, [], 10 ** 400, 1e300,
])
def test_invalid_values_are_rejected(isolated_pricing, bad):
    snap = pricing_mod.save({"models": {"gpt-4o": {"input": bad}, "new-model": {"input": bad}},
                             "premium": {"gpt-4o": bad}})
    assert snap["overrides"] == NO_OVERRIDES
    # Same when they come from a file edited by hand.
    pricing_mod.pricing_path().write_text(
        '{"version": 2, "models": {"gpt-4o": {"input": NaN, "output": -5}}, '
        '"premium": {"gpt-4o": Infinity}}', encoding="utf-8")
    pricing_mod.reload()
    assert pricing_mod.snapshot()["overrides"] == NO_OVERRIDES


@pytest.mark.parametrize("name", ["", "   ", "x" * 81, "x" * 100_000, "???"])
def test_invalid_names_are_rejected(isolated_pricing, name):
    snap = pricing_mod.save({"models": {name: {"input": 1.0}}, "premium": {name: 5}})
    assert snap["overrides"] == NO_OVERRIDES


@pytest.mark.parametrize("payload", [None, [], "x", {"models": []}, {"premium": 3}, {"models": {"a": 1}}])
def test_malformed_payloads_are_ignored(isolated_pricing, payload):
    assert pricing_mod.save(payload)["overrides"] == NO_OVERRIDES


def test_unreadable_file_is_backed_up_before_saving(isolated_pricing):
    path = pricing_mod.pricing_path()
    path.write_text('{"models": {oops', encoding="utf-8")
    pricing_mod.reload()
    pricing_mod.save({"models": {"gpt-4o": {"input": 1.0}}})
    assert _on_disk()["models"] == {"gpt-4o": {"input": 1.0}}
    assert path.with_name("pricing.json.bak").read_text(encoding="utf-8") == '{"models": {oops'


def test_reset_keeps_an_empty_file(isolated_pricing):
    pricing_mod.save({"models": {"claude-opus-4": {"input": 1.0}}})
    snap = pricing_mod.reset()
    assert _on_disk() == EMPTY
    assert snap["overrides"] == NO_OVERRIDES
    assert snap["effective"]["models"]["claude-opus-4"]["input"] == 15.0


def test_premium_multipliers_are_kept(isolated_pricing):
    assert pricing_mod.get_premium("claude-opus-4.8") == 27.0
    assert pricing_mod.get_premium("claude-haiku-4.5") == 0.33
    assert pricing_mod.get_premium("some-new-model") == 1.0


# ── cost formula — README worked example ───────────────────────────


def test_readme_worked_example_claude_opus_4(isolated_pricing):
    """50K in + 8K out + 12K cacheR + 2K cacheW on claude-opus-4 → 1.4055 USD."""
    cost = pricing_mod.event_cost("claude-opus-4", input=50_000, output=8_000,
                                  cache_read=12_000, cache_write=2_000)
    assert cost == pytest.approx(1.4055)


# ── config.fxRates ─────────────────────────────────────────────────


def test_fx_rates_default(isolated_pricing):
    cfg = cfg_mod.load()
    assert cfg["fxRates"] == {"USD": 1.0, "EUR": 0.92, "GBP": 0.79}


def test_fx_rates_partial_merge_preserves_others(isolated_pricing):
    cfg_mod.save({"fxRates": {"EUR": 0.95}})
    cfg = cfg_mod.load()
    assert cfg["fxRates"]["EUR"] == 0.95
    assert cfg["fxRates"]["GBP"] == 0.79  # untouched
    assert cfg["fxRates"]["USD"] == 1.0   # always pinned


def test_fx_rates_rejects_invalid_entries(isolated_pricing):
    cfg_mod.save({"fxRates": {"XXX": 9.9, "EUR": -1, "GBP": "nope"}})
    cfg = cfg_mod.load()
    assert "XXX" not in cfg["fxRates"]
    assert cfg["fxRates"]["EUR"] == 0.92  # negative ignored
    assert cfg["fxRates"]["GBP"] == 0.79  # non-numeric ignored
    assert cfg["fxRates"]["USD"] == 1.0


def test_fx_rates_usd_cannot_be_overridden(isolated_pricing):
    cfg_mod.save({"fxRates": {"USD": 42.0}})
    cfg = cfg_mod.load()
    assert cfg["fxRates"]["USD"] == 1.0
