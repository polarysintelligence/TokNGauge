# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Tests for model ids (backend.models) and event cost (backend.pricing)."""
from __future__ import annotations

import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import pricing
from backend.models import normalize_model

M = 1_000_000


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setattr(pricing, "_LEGACY_PATH", tmp_path / "no-legacy.json")
    monkeypatch.setattr(pricing, "_cache", None)


# ── normalize_model ────────────────────────────────────────────────


@pytest.mark.parametrize("raw, expected", [
    # Claude: separators, dates, aliases, suffixes
    ("claude-opus-5-6", "claude-opus-5-6"),
    ("claude-opus-5.6", "claude-opus-5-6"),
    ("claude-opus-5-6[1m]", "claude-opus-5-6"),
    ("claude-sonnet-4-6", "claude-sonnet-4-6"),
    ("claude-opus-4-20250514", "claude-opus-4"),
    ("claude-opus-4-0", "claude-opus-4"),
    ("claude-opus-4-1-20250805", "claude-opus-4-1"),
    ("claude-sonnet-4-5-20250929", "claude-sonnet-4-5"),
    ("claude-sonnet-4-5@20250929", "claude-sonnet-4-5"),
    ("claude-3-5-sonnet-20241022", "claude-sonnet-3-5"),
    ("claude-3-7-sonnet-latest", "claude-sonnet-3-7"),
    ("claude-3-haiku-20240307", "claude-haiku-3"),
    ("claude-4.5-sonnet-thinking", "claude-sonnet-4-5"),
    ("claude-4.6-opus-high-thinking", "claude-opus-4-6"),
    ("Claude Opus 5.6 (Preview)", "claude-opus-5-6"),
    ("opus-5.6", "claude-opus-5-6"),
    ("claude-fable-5.2", "claude-fable-5-2"),
    ("claude-opus-6", "claude-opus-6"),
    ("claude-opus-10-2", "claude-opus-10-2"),
    ("claude-opus-5-6-fast", "claude-opus-5-6-fast"),
    # Provider prefixes
    ("anthropic/claude-opus-4.6", "claude-opus-4-6"),
    ("copilot/claude-sonnet-5.6", "claude-sonnet-5-6"),
    ("us.anthropic.claude-opus-4-5-20251101-v1:0", "claude-opus-4-5"),
    ("anthropic.claude-3-5-sonnet-20241022-v2:0", "claude-sonnet-3-5"),
    ("arn:aws:bedrock:us-east-1:1:inference-profile/eu.anthropic.claude-haiku-4-5-20251001-v1:0",
     "claude-haiku-4-5"),
    # GPT
    ("gpt-6.2-sol", "gpt-6.2-sol"),
    ("gpt-6-2-sol", "gpt-6.2-sol"),
    ("openai/gpt-5.6-sol", "gpt-5.6-sol"),
    ("GPT-5.3-Codex", "gpt-5.3-codex"),
    ("gpt5-codex", "gpt-5-codex"),
    ("gpt-5.2-high", "gpt-5.2"),
    ("gpt-5.6-sol-high-fast", "gpt-5.6-sol-fast"),
    ("gpt-5.1-codex-max", "gpt-5.1-codex-max"),
    ("gpt-5.4-mini-2026-03-17", "gpt-5.4-mini"),
    ("gpt-4o-2024-08-06", "gpt-4o"),
    ("gpt-4-0613", "gpt-4"),
    ("gpt-4.1-mini", "gpt-4.1-mini"),
    ("o4-mini-high", "o4-mini"),
    ("chat-latest", "chat-latest"),
    ("codex-mini-latest", "codex-mini-latest"),
    # Gemini
    ("models/gemini-2.5-pro", "gemini-2.5-pro"),
    ("gemini-2.5-pro-preview-05-06", "gemini-2.5-pro"),
    ("gemini-2.5-flash-preview-09-2025", "gemini-2.5-flash"),
    ("gemini-3.1-pro-preview", "gemini-3.1-pro"),
    ("gemini-3.1-pro-preview-customtools", "gemini-3.1-pro"),
    ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
    ("gemini-2.0-flash-001", "gemini-2.0-flash"),
    ("Gemini 4 Carbon", "gemini-4-carbon"),
    ("gemini-helium", "gemini-helium"),
    # Not recognised: clean name, never "unknown"
    ("Mistral-Medium-3", "mistral-medium-3"),
    ("llama3:8b", "llama3:8b"),
    ("opus", "opus"),
    ("<synthetic>", "synthetic"),
    ("", "unknown"),
    ("   ", "unknown"),
    (None, "unknown"),
])
def test_normalize_model(raw, expected):
    assert normalize_model(raw) == expected
    assert normalize_model(expected) == expected, "must be idempotent"


def test_normalize_model_bounds_garbage():
    assert len(normalize_model("x" * 100_000)) <= 80


def test_table_ids_are_canonical():
    for name in pricing.PRICE_TABLE:
        assert normalize_model(name) == name


# ── Price per model ────────────────────────────────────────────────


@pytest.mark.parametrize("model, inp, read, out, write, write_long", [
    ("claude-fable-5-2", 8, 0.20, 40, 10, 16),
    ("claude-fable-5-1", 10, 0.25, 50, 12.5, 20),
    ("claude-fable-5", 10, 1, 50, 12.5, 20),
    ("claude-opus-5-6", 4, 0.20, 20, 5, 8),
    ("claude-opus-5-5", 4, 0.20, 20, 5, 8),
    ("claude-opus-5", 5, 0.50, 25, 6.25, 10),
    ("claude-opus-4-5", 5, 0.50, 25, 6.25, 10),
    ("claude-opus-4-1", 15, 1.50, 75, 18.75, 30),
    ("claude-opus-4", 15, 1.50, 75, 18.75, 30),
    ("claude-sonnet-5-6", 2, 0.10, 10, 2.5, 4),
    ("claude-sonnet-5", 2, 0.20, 10, 2.5, 4),
    ("claude-sonnet-4-6", 3, 0.30, 15, 3.75, 6),
    ("claude-sonnet-4-5", 3, 0.30, 15, 3.75, 6),
    ("claude-haiku-5-5", 0.10, 0.01, 0.50, 0.125, 0.20),
    ("claude-haiku-4-5", 1, 0.10, 5, 1.25, 2),
    ("gpt-6.3-astra", 8, 0.40, 40, 10, 20),
    ("gpt-6.2-sol", 2, 0.10, 10, 2.5, 5),
    ("gpt-6-sol", 2, 0.20, 10, 2.5, 5),
    ("gpt-6.1-terra", 1, 0.05, 5, 1.25, 2.5),
    ("gpt-6-luna", 0.10, 0.01, 0.50, 0.125, 0.25),
    ("gpt-5.6-sol", 5, 0.50, 30, 6.25, 12.5),
    ("gpt-5.4-mini", 0.75, 0.075, 4.5, 0.75, 0.75),
    ("gpt-5.3-codex", 1.75, 0.175, 14, 1.75, 1.75),
    ("gpt-5-codex", 1.25, 0.125, 10, 1.25, 1.25),
    ("gpt-4o", 2.5, 1.25, 10, 2.5, 2.5),
    ("gemini-3.1-pro-preview", 2, 0.20, 12, 2, 2),
    ("gemini-3.5-flash-lite", 0.30, 0.03, 2.5, 0.30, 0.30),
])
def test_price_per_model(model, inp, read, out, write, write_long):
    def cost(**tokens):
        return pricing.event_cost(model, when=date(2026, 12, 29), **tokens)

    assert pricing.is_priced(model)
    assert cost(input=M) == pytest.approx(inp)
    assert cost(cache_read=M) == pytest.approx(read)
    assert cost(output=M) == pytest.approx(out)
    assert cost(cache_write=M) == pytest.approx(write)
    assert cost(cache_write_long=M) == pytest.approx(write_long)
    assert cost(input=M, output=M, cache_read=M, cache_write=M, cache_write_long=M) == \
        pytest.approx(inp + read + out + write + write_long)


@pytest.mark.parametrize("model", [
    "claude-opus-6", "claude-opus-5-7", "claude-sonnet-3-5", "claude-opus-5-6-turbo",
    "gpt-7-sol", "gpt-5.7", "gemini-5-pro", "gemini-3-pro-preview", "mistral-large", "", "unknown",
])
def test_unrecognised_models_use_the_generic_rate(model):
    assert not pricing.is_priced(model)
    assert pricing.event_cost(model, input=M) == pytest.approx(3.0)
    assert pricing.event_cost(model, cache_read=M) == pytest.approx(0.30)
    assert pricing.get_model_price(model) == pricing.get_model_price("unknown")


# ── Fast ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("model, factor", [
    ("claude-opus-5-6", 2), ("claude-opus-5-5", 2), ("claude-opus-5", 2),
    ("claude-fable-5-2", 2), ("gpt-6.2-sol", 2), ("gpt-5.5", 2.5),
    ("claude-sonnet-5-6", 1), ("claude-fable-5-1", 1), ("claude-opus-4-8", 1),
])
def test_fast_multiplier(model, factor):
    tokens = dict(input=1000, output=500, cache_read=9000, cache_write=300, cache_write_long=200)
    normal = pricing.event_cost(model, **tokens)
    assert pricing.event_cost(model, fast=True, **tokens) == pytest.approx(normal * factor)


def test_fast_suffix_in_the_name():
    assert pricing.event_cost("claude-opus-5.6-fast", input=M) == pytest.approx(8.0)
    assert pricing.event_cost("claude-opus-5.6-fast", input=M, fast=True) == pytest.approx(8.0)
    assert pricing.is_priced("claude-opus-5.6-fast")
    # No published fast price: say so instead of undercharging.
    assert not pricing.is_priced("claude-sonnet-5.6-fast")


# ── Long-context tier ──────────────────────────────────────────────


@pytest.mark.parametrize("model, threshold, base, long", [
    ("claude-haiku-5-5", 100_000, (0.10, 0.01, 0.50, 0.125, 0.20), (0.50, 0.05, 2.50, 0.625, 1.0)),
    ("gpt-6.2-sol", 272_000, (2, 0.10, 10, 2.5, 5), (4, 0.20, 15, 5, 10)),
    ("gpt-5.4", 272_000, (2.5, 0.25, 15, 2.5, 2.5), (5, 0.50, 22.5, 5, 5)),
    ("gemini-3.1-pro", 200_000, (2, 0.20, 12, 2, 2), (4, 0.40, 18, 4, 4)),
])
def test_tier_starts_just_above_the_threshold(model, threshold, base, long):
    fields = ("input", "cache_read", "output", "cache_write", "cache_write_long")
    for context, prices in ((None, base), (threshold, base), (threshold + 1, long)):
        for field, price in zip(fields, prices):
            cost = pricing.event_cost(model, context_tokens=context, **{field: M})
            assert cost == pytest.approx(price), (context, field)


@pytest.mark.parametrize("model", ["claude-opus-5-6", "gpt-5.4-mini", "gpt-5.3-codex"])
def test_models_without_tier(model):
    assert pricing.event_cost(model, input=900_000, context_tokens=900_000) == \
        pricing.event_cost(model, input=900_000)


# ── Dated prices, local timezone ───────────────────────────────────


@pytest.mark.parametrize("model, day, price", [
    ("gemini-3.8-flash", date(2026, 12, 31), 0.75),
    ("gemini-3.8-flash", date(2027, 1, 1), 1.50),
    ("gemini-3.6-flash", date(2027, 1, 1), 1.50),
    ("gemini-2.5-pro", date(2026, 11, 30), 1.25),
    ("gemini-2.5-pro", date(2026, 12, 1), 0.75),
    ("gemini-2.5-pro", date(2027, 1, 1), 1.50),
])
def test_dated_input_price(model, day, price):
    assert pricing.event_cost(model, input=M, when=day) == pytest.approx(price)


def test_gemini_4_cache_writes_become_paid():
    cost = lambda day: pricing.event_cost("gemini-4-neon", cache_write=M, when=day)  # noqa: E731
    assert cost(date(2027, 1, 11)) == pytest.approx(3.0)
    assert cost(date(2027, 1, 12)) == pytest.approx(3.75)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs tzset")
@pytest.mark.parametrize("tz, utc_change", [
    ("Europe/Madrid", datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc)),
    ("America/New_York", datetime(2027, 1, 1, 5, 0, tzinfo=timezone.utc)),
])
def test_price_changes_at_local_midnight(monkeypatch, tz, utc_change):
    monkeypatch.setenv("TZ", tz)
    time.tzset()
    try:
        cost = lambda when: pricing.event_cost("gemini-3.8-flash", output=M, when=when)  # noqa: E731
        assert cost(utc_change - timedelta(seconds=1)) == pytest.approx(3.75)
        assert cost(utc_change) == pytest.approx(7.50)
        # Naive datetimes are already local.
        assert cost(datetime(2026, 12, 31, 23, 59, 59)) == pytest.approx(3.75)
        assert cost(datetime(2027, 1, 1)) == pytest.approx(7.50)
    finally:
        monkeypatch.undo()
        time.tzset()


# ── Copilot channel ────────────────────────────────────────────────

_FIELDS = ("input", "cache_read", "output", "cache_write")


@pytest.mark.parametrize("model, context, prices", [
    ("gpt-5.6-sol", None, (4, 0.40, 20, 5)),
    ("gpt-5.6-sol", 272_000, (4, 0.40, 20, 5)),
    ("gpt-5.6-sol", 272_001, (8, 0.80, 30, 10)),
    ("gpt-5.6-luna", 200_000, (0.20, 0.02, 1.20, 0.25)),
    ("gpt-5.6-luna", 200_001, (0.40, 0.04, 1.80, 0.50)),
])
def test_copilot_channel_uses_github_rates(model, context, prices):
    for field, price in zip(_FIELDS, prices):
        cost = pricing.event_cost(model, channel="copilot", context_tokens=context, **{field: M})
        assert cost == pytest.approx(price), field


def test_channel_leaves_everything_else_alone():
    assert pricing.event_cost("gpt-5.6-sol", input=M) == pytest.approx(5.0)
    assert pricing.event_cost("gpt-5.6-luna", input=M, context_tokens=200_001) == pytest.approx(0.20)
    for model in ("claude-opus-5-6", "gpt-6.2-sol", "some-new-model"):
        assert pricing.event_cost(model, input=M, channel="copilot") == \
            pricing.event_cost(model, input=M)
    assert pricing.event_cost("gpt-5.6-sol", input=M, channel="other") == pytest.approx(5.0)


def test_user_edits_win_in_the_copilot_channel():
    pricing.save({"models": {"gpt-5.6-sol": {"input": 1.0, "cacheWrite": 2.0}}})
    cost = lambda **kw: pricing.event_cost(  # noqa: E731
        "gpt-5.6-sol", channel="copilot", context_tokens=300_000, **kw)
    assert cost(input=M) == pytest.approx(1.0)
    assert cost(cache_write=M) == pytest.approx(2.0)
    assert cost(cache_write_long=M) == pytest.approx(4.0)
    assert cost(output=M) == pytest.approx(30.0)  # not edited: GitHub's long tier
