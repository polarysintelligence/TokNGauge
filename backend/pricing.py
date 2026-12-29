# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Model pricing (USD per 1M tokens).

Official prices ship with the code, in :data:`PRICE_TABLE`, one entry per model
version. ``<project_root>/pricing.json`` holds **only what the user changed**,
so updating the app updates every price the user did not touch::

    {
      "version": 2,
      "models":  {"claude-opus-5-6": {"input": 3.5}},
      "premium": {"claude-opus-4-8": 10.0}
    }

Rules
-----
* **An edited field is flat.** It wins over everything the official table says
  about that field: long-context tier and dated changes included. Fields the
  user did not edit keep following the official table, tiers and dates too.
* **1 h cache writes** are not shown in the UI. If only ``cacheWrite`` was
  edited, ``cacheWriteLong`` moves in the same proportion.
* **Fast mode** is a multiplier over whatever price applies, edited or not. It
  is ignored for models with no published fast price.
* **Saving unchanged values is a no-op.** The UI posts every visible row;
  values equal to the ones it was showing create no override, including those
  shown before a dated price change up to a week old (a page left open).
  Setting a field back to its official value removes the override.
* **Adding a listed model does not zero it.** The "add model" button posts one
  all-zero row and no ``premium``; for a model with an official price that
  placeholder is ignored. Real zeros can be typed in the table afterwards.
* **Version 1 files** (no ``version`` key) stored the whole table, freezing old
  defaults. On read, values equal to the version 1 defaults are dropped and the
  rest are kept, each under its own model id only.
* **Reset** writes an empty overrides file rather than deleting it: the file is
  tracked by git, and a missing one would trigger the import of
  ``~/.tokngauge/pricing.json`` and bring the discarded prices back.
* Models absent from the table and from the user's file are charged at the
  generic ``unknown`` rate and reported by :func:`is_priced` as ``False``.
"""
from __future__ import annotations

import json
import math
import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .models import MAX_MODEL_NAME, UNKNOWN, normalize_model

SCHEMA_VERSION = 2
VERIFIED_ON = "2026-12-29"
SOURCES: dict[str, str] = {
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
    # Older models are only priced on their own page, .../models/<id>.
    "openai-models": "https://developers.openai.com/api/docs/models",
    "google": "https://ai.google.dev/gemini-api/docs/pricing",
    # Retired from the Gemini API page, still listed by Google Cloud.
    "google-cloud": "https://cloud.google.com/vertex-ai/generative-ai/pricing",
    "github": "https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing",
}

_UI_FIELDS = ("input", "output", "cacheRead", "cacheWrite")
_PRICE_FIELDS = _UI_FIELDS + ("cacheWriteLong",)
_STALE_PAGE = timedelta(days=7)  # how long a settings page may stay open
_MAX_PRICE = 1_000_000.0  # keeps typos from overflowing totals to infinity


# ── Official table ────────────────────────────────────────────────
def _prices(inp: float, cache_read: float | None, out: float,
            write: float = 1.0, write_long: float | None = None) -> dict[str, float]:
    """One price row. ``write`` / ``write_long`` multiply the input price; 1.0
    means there is no write surcharge: the tokens are billed as plain input.
    ``cache_read=None`` means no cached discount is published."""
    long_factor = write if write_long is None else write_long
    return {
        "input": inp,
        "output": out,
        "cacheRead": inp if cache_read is None else cache_read,
        "cacheWrite": round(inp * write, 6),
        "cacheWriteLong": round(inp * long_factor, 6),
    }


def _entry(source: str, prices: dict[str, float], *, long: dict[str, float] | None = None,
           threshold: int | None = None, fast: float | None = None,
           later: tuple[tuple[str, dict[str, float]], ...] = ()) -> dict[str, Any]:
    """Table entry. ``rates`` is ordered by start date; the tier in ``long``
    applies above ``threshold`` prompt tokens. Dated rates have no tier."""
    rates: list[dict[str, Any]] = [{"from": None, "prices": prices, "long": long}]
    rates += [{"from": start, "prices": p, "long": None} for start, p in later]
    return {"source": source, "rates": rates, "threshold": threshold, "fast": fast}


def _claude(inp: float, cache_read: float, out: float, fast: float | None = None) -> dict[str, Any]:
    return _entry("anthropic", _prices(inp, cache_read, out, 1.25, 2.0), fast=fast)


def _openai(inp: float, cache_read: float | None, out: float, *, fast: float | None = None,
            tiered: bool = False, paid_writes: bool = False,
            source: str = "openai") -> dict[str, Any]:
    """``tiered``: above 272K, input and cache cost x2 and output x1.5."""
    writes = (1.25, 2.5) if paid_writes else (1.0, None)
    long = None
    if tiered:
        long = _prices(inp * 2, None if cache_read is None else cache_read * 2, out * 1.5, *writes)
    return _entry(source, _prices(inp, cache_read, out, *writes), long=long,
                  threshold=272_000 if tiered else None, fast=fast)


def _openai_new(inp: float, cache_read: float, out: float) -> dict[str, Any]:
    """gpt-5.6 and later: tiered, paid cache writes, fast at x2."""
    return _openai(inp, cache_read, out, fast=2.0, tiered=True, paid_writes=True)


def _gemini4(inp: float, cache_read: float, out: float) -> dict[str, Any]:
    return _entry("google", _prices(inp, cache_read, out),
                  later=(("2027-01-12", _prices(inp, cache_read, out, 1.25)),))


_FLASH_2026 = _prices(0.75, 0.075, 3.75)
_FLASH_2027 = ("2027-01-01", _prices(1.50, 0.15, 7.50))

PRICE_TABLE: dict[str, dict[str, Any]] = {
    # ── Anthropic ──
    "claude-fable-5-2": _claude(8.0, 0.20, 40.0, fast=2.0),
    "claude-fable-5-1": _claude(10.0, 0.25, 50.0),
    "claude-fable-5": _claude(10.0, 1.0, 50.0),
    "claude-mythos-5-2": _claude(8.0, 0.20, 40.0, fast=2.0),
    "claude-mythos-5-1": _claude(10.0, 0.25, 50.0),
    "claude-mythos-5": _claude(10.0, 1.0, 50.0),
    "claude-opus-5-6": _claude(4.0, 0.20, 20.0, fast=2.0),
    "claude-opus-5-5": _claude(4.0, 0.20, 20.0, fast=2.0),
    "claude-opus-5": _claude(5.0, 0.50, 25.0, fast=2.0),
    "claude-opus-4-8": _claude(5.0, 0.50, 25.0),
    "claude-opus-4-7": _claude(5.0, 0.50, 25.0),
    "claude-opus-4-6": _claude(5.0, 0.50, 25.0),
    "claude-opus-4-5": _claude(5.0, 0.50, 25.0),
    "claude-opus-4-1": _claude(15.0, 1.50, 75.0),
    "claude-opus-4": _claude(15.0, 1.50, 75.0),
    "claude-sonnet-5-6": _claude(2.0, 0.10, 10.0),
    "claude-sonnet-5-5": _claude(2.0, 0.10, 10.0),
    "claude-sonnet-5": _claude(2.0, 0.20, 10.0),
    "claude-sonnet-4-6": _claude(3.0, 0.30, 15.0),
    "claude-sonnet-4-5": _claude(3.0, 0.30, 15.0),
    "claude-sonnet-4": _claude(3.0, 0.30, 15.0),
    "claude-haiku-5-5": _entry(
        "anthropic", _prices(0.10, 0.01, 0.50, 1.25, 2.0),
        long=_prices(0.50, 0.05, 2.50, 1.25, 2.0), threshold=100_000),
    "claude-haiku-4-5": _claude(1.0, 0.10, 5.0),

    # ── OpenAI ──
    "gpt-6.3-astra": _openai_new(8.0, 0.40, 40.0),
    "gpt-6.2-astra": _openai_new(8.0, 0.40, 40.0),
    "gpt-6.2-sol": _openai_new(2.0, 0.10, 10.0),
    "gpt-6.1-sol": _openai_new(2.0, 0.10, 10.0),
    "gpt-6.1-terra": _openai_new(1.0, 0.05, 5.0),
    "gpt-6-astra": _openai_new(10.0, 1.0, 50.0),
    "gpt-6-sol": _openai_new(2.0, 0.20, 10.0),
    "gpt-6-luna": _openai_new(0.10, 0.01, 0.50),
    "gpt-5.6-sol": _openai_new(5.0, 0.50, 30.0),
    "gpt-5.6-terra": _openai_new(2.0, 0.20, 12.0),
    "gpt-5.6-luna": _openai_new(0.20, 0.02, 1.20),
    "gpt-5.5": _openai(5.0, 0.50, 30.0, tiered=True, fast=2.5),
    "gpt-5.5-pro": _openai(30.0, None, 180.0, tiered=True),
    "gpt-5.4": _openai(2.50, 0.25, 15.0, tiered=True, fast=2.0),
    "gpt-5.4-pro": _openai(30.0, None, 180.0, tiered=True),
    "gpt-5.4-mini": _openai(0.75, 0.075, 4.50, fast=2.0),
    "gpt-5.4-nano": _openai(0.20, 0.02, 1.25),
    "gpt-5.3-codex": _openai(1.75, 0.175, 14.0, fast=2.0),
    "gpt-5.2": _openai(1.75, 0.175, 14.0, fast=2.0),
    "gpt-5.2-pro": _openai(21.0, None, 168.0),
    "gpt-5.1": _openai(1.25, 0.125, 10.0, fast=2.0),
    "gpt-4.1": _openai(2.0, 0.50, 8.0, fast=1.75),
    "gpt-4.1-mini": _openai(0.40, 0.10, 1.60, fast=1.75),
    "gpt-4o": _openai(2.50, 1.25, 10.0, fast=1.7),
    "gpt-4o-mini": _openai(0.15, 0.075, 0.60, fast=5 / 3),
    "chat-latest": _openai(5.0, 0.50, 30.0),
    # Priced on the page of each model only.
    "gpt-5.6": _openai(5.0, 0.50, 30.0, tiered=True, paid_writes=True, fast=2.0,
                       source="openai-models"),  # alias of gpt-5.6-sol
    "gpt-5.2-codex": _openai(1.75, 0.175, 14.0, source="openai-models"),
    "gpt-5.1-codex": _openai(1.25, 0.125, 10.0, source="openai-models"),
    "gpt-5.1-codex-max": _openai(1.25, 0.125, 10.0, source="openai-models"),
    "gpt-5.1-codex-mini": _openai(0.25, 0.025, 2.0, source="openai-models"),
    "gpt-5": _openai(1.25, 0.125, 10.0, source="openai-models"),
    "gpt-5-codex": _openai(1.25, 0.125, 10.0, source="openai-models"),
    "gpt-5-mini": _openai(0.25, 0.025, 2.0, source="openai-models"),
    "gpt-5-nano": _openai(0.05, 0.005, 0.40, source="openai-models"),
    "gpt-5-pro": _openai(15.0, None, 120.0, source="openai-models"),
    "gpt-4.1-nano": _openai(0.10, 0.025, 0.40, source="openai-models"),
    "o3": _openai(2.0, 0.50, 8.0, source="openai-models"),
    "o3-mini": _openai(1.10, 0.55, 4.40, source="openai-models"),
    "o4-mini": _openai(1.10, 0.275, 4.40, source="openai-models"),
    "o1": _openai(15.0, 7.50, 60.0, source="openai-models"),
    "codex-mini-latest": _openai(1.50, 0.375, 6.0, source="openai-models"),

    # ── Google (text prices; audio input and hourly cache storage excluded) ──
    "gemini-4-carbon": _gemini4(4.0, 0.20, 20.0),
    "gemini-4-neon": _gemini4(3.0, 0.15, 15.0),
    "gemini-4-hydrogen": _gemini4(1.50, 0.075, 7.50),
    "gemini-helium": _gemini4(1.50, 0.075, 7.50),
    "gemini-3.8-flash": _entry("google", _FLASH_2026, later=(_FLASH_2027,)),
    "gemini-3.7-flash": _entry("google-cloud", _FLASH_2026, later=(_FLASH_2027,)),
    "gemini-3.6-flash": _entry("google", _FLASH_2026, later=(_FLASH_2027,)),
    "gemini-3.5-flash": _entry("google-cloud", _prices(1.50, 0.15, 9.0)),
    "gemini-3.5-flash-lite": _entry("google", _prices(0.30, 0.03, 2.50)),
    "gemini-3.1-pro": _entry("google", _prices(2.0, 0.20, 12.0),
                             long=_prices(4.0, 0.40, 18.0), threshold=200_000),
    "gemini-3.1-flash-lite": _entry("google", _prices(0.25, 0.025, 1.50)),
    "gemini-3-flash": _entry("google", _prices(0.50, 0.05, 3.0)),
    # Served by Gemini 3.8 Flash, at its rates, since 2026-12-01.
    "gemini-2.5-pro": _entry("google-cloud", _prices(1.25, 0.125, 10.0),
                             long=_prices(2.50, 0.25, 15.0), threshold=200_000,
                             later=(("2026-12-01", _FLASH_2026), _FLASH_2027)),
    # Served by Gemini 3.5 Flash-Lite since 2026-12-01: same rates.
    "gemini-2.5-flash": _entry("google-cloud", _prices(0.30, 0.03, 2.50)),
    "gemini-2.5-flash-lite": _entry("google", _prices(0.10, 0.01, 0.40)),

    # ── Others, as billed by GitHub Copilot ──
    "grok-4.7": _entry("github", _prices(2.0, 0.50, 6.0),
                       long=_prices(4.0, 1.0, 12.0), threshold=200_000),
    "grok-4.5": _entry("github", _prices(2.0, 0.50, 6.0),
                       long=_prices(4.0, 1.0, 12.0), threshold=200_000),
    "kimi-k3.1-pro": _entry("github", _prices(2.0, 0.20, 10.0)),
    "mai-code-2": _entry("github", _prices(0.50, 0.025, 2.50),
                         later=(("2027-05-17", _prices(1.0, 0.05, 5.0)),)),
    "mai-code-2-flash": _entry("github", _prices(0.05, 0.005, 0.25),
                               later=(("2027-05-17", _prices(0.10, 0.01, 0.50)),)),

    # ── Generic rate for unrecognised models: a guess, not anyone's price ──
    UNKNOWN: _entry("generic", _prices(3.0, 0.30, 15.0, 1.25, 2.0)),
}

# Rates that differ from the vendor's when the model is billed by someone else.
# Only the differences; anything not listed here costs the same as above.
_GITHUB_SOL = _entry("github", _prices(4.0, 0.40, 20.0, 1.25, 2.5),
                     long=_prices(8.0, 0.80, 30.0, 1.25, 2.5), threshold=272_000)
CHANNEL_PRICES: dict[str, dict[str, dict[str, Any]]] = {
    "copilot": {
        "gpt-5.6-sol": _GITHUB_SOL,
        "gpt-5.6": _GITHUB_SOL,  # alias of gpt-5.6-sol
        # Same prices as OpenAI, but the long tier starts earlier.
        "gpt-5.6-luna": _entry("github", _prices(0.20, 0.02, 1.20, 1.25, 2.5),
                               long=_prices(0.40, 0.04, 1.80, 1.25, 2.5), threshold=200_000),
    },
}

# Copilot premium-request multipliers. Legacy: they only apply to annual plans
# bought before usage-based billing (June 2026). The first block is GitHub's
# current table; the second keeps what earlier versions of this app shipped.
DEFAULT_PREMIUM_MULTIPLIERS: dict[str, float] = {
    "claude-haiku-4-5": 0.33,
    "claude-opus-4-8": 27.0,
    "claude-sonnet-4-6": 9.0,
    "gpt-5.3-codex": 6.0,
    "mai-code-2": 1.0,
    "mai-code-2-flash": 0.33,

    "claude-opus-4": 3.0,
    "claude-sonnet-4": 1.0,
    "gpt-4.1": 0.0,
    "gpt-4o": 0.0,
    "gpt-4o-mini": 0.0,
    "gemini-2.5-pro": 1.0,
    UNKNOWN: 1.0,
}
_DEFAULT_PREMIUM = 1.0

# Defaults that version 1 copied into every pricing.json. Frozen: only used to
# tell the user's edits apart from them. Do not update.
_V1_MODELS: dict[str, dict[str, float]] = {
    "claude-opus-4": {"input": 15.0, "output": 75.0, "cacheRead": 1.5, "cacheWrite": 18.75},
    "claude-sonnet-4": {"input": 3.0, "output": 15.0, "cacheRead": 0.3, "cacheWrite": 3.75},
    "claude-haiku": {"input": 0.25, "output": 1.25, "cacheRead": 0.03, "cacheWrite": 0.30},
    "gpt-4.1": {"input": 2.0, "output": 8.0, "cacheRead": 0.5, "cacheWrite": 0.0},
    "gpt-4o": {"input": 2.5, "output": 10.0, "cacheRead": 1.25, "cacheWrite": 0.0},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60, "cacheRead": 0.075, "cacheWrite": 0.0},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.0, "cacheRead": 0.3125, "cacheWrite": 0.0},
    UNKNOWN: {"input": 3.0, "output": 15.0, "cacheRead": 0.0, "cacheWrite": 0.0},
}
_V1_PREMIUM: dict[str, float] = {
    "claude-opus-4": 3.0, "claude-sonnet-4": 1.0, "claude-haiku": 0.33,
    "gpt-4.1": 0.0, "gpt-4o": 0.0, "gpt-4o-mini": 0.0, "gemini-2.5-pro": 1.0,
    UNKNOWN: 1.0,
}


# ── Validation ────────────────────────────────────────────────────
def _number(value: Any) -> float | None:
    """``value`` as a usable price, or ``None`` (NaN, infinite, negative...)."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0.0 <= number <= _MAX_PRICE else None


def _name(value: Any) -> str | None:
    """Canonical id for a user-supplied model name, or ``None`` if unusable."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_MODEL_NAME:
        return None
    name = normalize_model(value)
    if name == UNKNOWN and value.strip().lower() != UNKNOWN:
        return None  # nothing but symbols: must not edit the generic rate
    return name


def _same(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def _clean_fields(fields: Any) -> dict[str, float]:
    if not isinstance(fields, dict):
        return {}
    numbers = {k: _number(fields[k]) for k in _PRICE_FIELDS if k in fields}
    return {k: v for k, v in numbers.items() if v is not None}


# ── Overrides file ────────────────────────────────────────────────
_cache: dict[str, Any] | None = None  # the user's overrides, already validated

_LEGACY_PATH = Path.home() / ".tokngauge" / "pricing.json"


def _project_root() -> Path:
    """Repository root (parent of the ``backend/`` package)."""
    return Path(__file__).resolve().parent.parent


def _write_overrides(p: Path, overrides: dict[str, Any]) -> None:
    data = {"version": SCHEMA_VERSION, "models": overrides["models"], "premium": overrides["premium"]}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _read_json(p: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _parse(data: dict[str, Any] | None) -> dict[str, Any]:
    """Validated overrides from the contents of a file of any version."""
    data = data or {}
    version = data.get("version")
    is_v1 = not (isinstance(version, int) and version >= 2)
    raw_models = data.get("models") if isinstance(data.get("models"), dict) else {}
    raw_premium = data.get("premium") if isinstance(data.get("premium"), dict) else {}

    models: dict[str, dict[str, float]] = {}
    for raw_name, raw_fields in raw_models.items():
        name, fields = _name(raw_name), _clean_fields(raw_fields)
        if is_v1:
            old = _V1_MODELS.get(raw_name)
            if old is not None:
                fields = {k: v for k, v in fields.items() if not _same(v, old.get(k))}
            elif not any(fields.values()):
                continue  # row added in the UI and never filled in
        if name and fields:
            models[name] = fields

    premium: dict[str, float] = {}
    for raw_name, raw_value in raw_premium.items():
        name, value = _name(raw_name), _number(raw_value)
        if name is None or value is None:
            continue
        if is_v1 and _same(value, _V1_PREMIUM.get(raw_name, _DEFAULT_PREMIUM)):
            continue
        premium[name] = value
    return {"models": models, "premium": premium}


def pricing_path() -> Path:
    override = os.environ.get("TOKNGAUGE_PRICING")
    p = Path(override) if override else _project_root() / "pricing.json"
    if not p.exists():
        # First run: import the edits from the old per-user location, if any.
        try:
            _write_overrides(p, _parse(_read_json(_LEGACY_PATH)))
        except OSError:
            pass
    return p


def _overrides() -> dict[str, Any]:
    global _cache
    current = _cache  # local copy: reload() may run in another thread
    if current is None:
        current = _cache = _parse(_read_json(pricing_path()))
    return current


def reload() -> dict[str, Any]:
    """Drop the in-memory cache and re-read overrides from disk."""
    global _cache
    _cache = None
    # Also bust the cost cache so prices apply on next request.
    try:
        from .cost_estimation import invalidate_cache
        invalidate_cache()
    except Exception:
        pass
    return _effective()


# ── Price resolution ──────────────────────────────────────────────
def _local_day(when: datetime | date | None) -> date:
    """Calendar day in this machine's timezone; naive datetimes are local."""
    if when is None:
        return date.today()
    if isinstance(when, datetime):
        return (when.astimezone() if when.tzinfo else when).date()
    return when


def _official(name: str, channel: str | None = None) -> dict[str, Any] | None:
    return CHANNEL_PRICES.get(channel or "", {}).get(name) or PRICE_TABLE.get(name)


def _rates_until(name: str, day: date, channel: str | None = None) -> list[dict[str, Any]]:
    """Official rates started by ``day``, oldest first; the last is in force."""
    entry = _official(name, channel)
    if entry is None:
        return []
    return [r for r in entry["rates"] if r["from"] is None or r["from"] <= day.isoformat()]


def _apply(official: dict[str, float] | None, edited: dict[str, float]) -> dict[str, float]:
    """Official prices with the user's edits on top (see the module rules)."""
    if official is None:
        # User-defined model: whatever is missing is billed as plain input.
        inp = edited.get("input", 0.0)
        official = {"input": inp, "output": 0.0, "cacheRead": inp,
                    "cacheWrite": inp, "cacheWriteLong": inp}
    row = {**official, **edited}
    if "cacheWrite" in edited and "cacheWriteLong" not in edited:
        base = official["cacheWrite"]
        ratio = official["cacheWriteLong"] / base if base else 1.0
        row["cacheWriteLong"] = round(edited["cacheWrite"] * ratio, 6)
    return row


def _row(name: str, day: date, context_tokens: int | None = None,
         channel: str | None = None) -> dict[str, float]:
    rates = _rates_until(name, day, channel)
    official = None
    if rates:
        official = rates[-1]["prices"]
        long, threshold = rates[-1]["long"], _official(name, channel)["threshold"]
        if long and context_tokens is not None and context_tokens > threshold:
            official = long
    return _apply(official, _overrides()["models"].get(name, {}))


def _resolve(model: str) -> tuple[str, bool]:
    """Pricing row for ``model`` and whether its name asks for fast mode."""
    name = normalize_model(model)
    known = _overrides()["models"]
    if name in PRICE_TABLE or name in known:
        return name, False
    if name.endswith("-fast"):
        base = name[: -len("-fast")]
        if base in PRICE_TABLE and PRICE_TABLE[base]["fast"]:
            return base, True
    return UNKNOWN, False


def is_priced(model: str) -> bool:
    """False when ``model`` is charged at the generic ``unknown`` rate."""
    return _resolve(model)[0] != UNKNOWN


def event_cost(model: str, *, input: int = 0, output: int = 0, cache_read: int = 0,
               cache_write: int = 0, cache_write_long: int = 0,
               when: datetime | date | None = None, fast: bool = False,
               context_tokens: int | None = None, channel: str | None = None) -> float:
    """Cost in USD of one request, or of an aggregate.

    ``input`` excludes cached tokens. ``when`` picks the price in force on that
    local day. ``context_tokens`` is the whole prompt of this single request;
    leave it as ``None`` for aggregates and no long-context tier is applied.
    ``channel="copilot"`` uses GitHub's rates where they differ from the
    vendor's; fields edited by the user win in every channel.
    """
    name, fast_name = _resolve(model)
    p = _row(name, _local_day(when), context_tokens, channel)
    cost = (
        input * p["input"]
        + output * p["output"]
        + cache_read * p["cacheRead"]
        + cache_write * p["cacheWrite"]
        + cache_write_long * p["cacheWriteLong"]
    ) / 1_000_000
    if fast or fast_name:
        cost *= PRICE_TABLE.get(name, {}).get("fast") or 1.0
    return cost


def _models_today(overrides: dict[str, Any]) -> dict[str, dict[str, float]]:
    today = date.today()
    names = list(PRICE_TABLE) + [n for n in overrides["models"] if n not in PRICE_TABLE]
    table = {}
    for name in names:
        rates = _rates_until(name, today)
        table[name] = _apply(rates[-1]["prices"] if rates else None,
                             overrides["models"].get(name, {}))
    return table


def _effective() -> dict[str, Any]:
    overrides = _overrides()
    return {
        "models": _models_today(overrides),
        "premium": {**DEFAULT_PREMIUM_MULTIPLIERS, **overrides["premium"]},
    }


def get_model_pricing() -> dict[str, dict[str, float]]:
    """Today's base price of every model (no long-context tier, no fast)."""
    return _models_today(_overrides())


def get_premium_multipliers() -> dict[str, float]:
    return _effective()["premium"]


def get_model_price(model: str) -> dict[str, float]:
    return _row(_resolve(model)[0], date.today())


def get_premium(model: str) -> float:
    name = normalize_model(model)
    default = DEFAULT_PREMIUM_MULTIPLIERS.get(name, _DEFAULT_PREMIUM)
    return _overrides()["premium"].get(name, default)


# ── Public API used by routes ─────────────────────────────────────
def snapshot() -> dict[str, Any]:
    """Everything the settings UI needs. ``defaults`` and ``effective`` are
    today's base prices; ``details`` has tiers, fast and dated changes."""
    path = pricing_path()
    overrides = _overrides()
    return {
        "path": str(path),
        "exists": path.exists(),
        "defaults": {
            "models": _models_today({"models": {}}),
            "premium": dict(DEFAULT_PREMIUM_MULTIPLIERS),
        },
        "overrides": {
            "models": {name: dict(fields) for name, fields in overrides["models"].items()},
            "premium": dict(overrides["premium"]),
        },
        "effective": _effective(),
        "details": PRICE_TABLE,
        "channelDetails": CHANNEL_PRICES,
        "genericModel": UNKNOWN,
        "verifiedOn": VERIFIED_ON,
        "sources": SOURCES,
    }


def _shown_row(name: str, sent: dict[str, float]) -> dict[str, float]:
    """The row the client was looking at when it sent ``sent``.

    Normally today's. If a price changed in the last few days and most fields
    match the previous rate instead, the page was loaded before the change.
    """
    edited = _overrides()["models"].get(name)
    today = date.today()
    rates = _rates_until(name, today)
    if not rates:
        return _apply(None, edited) if edited else {}

    def matches(row: dict[str, float]) -> int:
        return sum(_same(sent.get(k), row[k]) for k in _UI_FIELDS)

    best = _apply(rates[-1]["prices"], edited or {})
    if len(rates) > 1 and today - date.fromisoformat(rates[-1]["from"]) <= _STALE_PAGE:
        previous = _apply(rates[-2]["prices"], edited or {})
        if matches(previous) >= 3 and matches(previous) > matches(best):
            return previous
    return best


def save(payload: dict[str, Any]) -> dict[str, Any]:
    """Store the user's changes in ``payload`` and return :func:`snapshot`.

    ``payload`` is ``{"models": {...}, "premium": {...}}``; both are optional
    and may be partial. An empty dict (or ``None``) for a model removes its
    overrides, as does ``None`` for a premium multiplier. Invalid names and
    values are skipped.
    """
    payload = payload if isinstance(payload, dict) else {}
    in_models = payload.get("models") if isinstance(payload.get("models"), dict) else {}
    in_premium = payload.get("premium") if isinstance(payload.get("premium"), dict) else {}
    reload()  # start from the file: it may have been edited by hand
    current = _overrides()
    models = {name: dict(fields) for name, fields in current["models"].items()}
    premium = dict(current["premium"])
    official = _models_today({"models": {}})
    is_add_button = len(in_models) == 1 and not in_premium

    for raw_name, raw_fields in in_models.items():
        name = _name(raw_name)
        if name is None:
            continue
        if raw_fields is None or raw_fields == {}:
            models.pop(name, None)
            continue
        sent = _clean_fields(raw_fields)
        placeholder = all(sent.get(k) == 0.0 for k in _UI_FIELDS)
        if is_add_button and placeholder and name in official:
            continue
        shown = _shown_row(name, sent)
        edited = models.get(name, {})
        for field, value in sent.items():
            if _same(value, shown.get(field)):
                continue
            if _same(value, official.get(name, {}).get(field)):
                edited.pop(field, None)
            else:
                edited[field] = value
        if edited:
            models[name] = edited
        else:
            models.pop(name, None)

    for raw_name, raw_value in in_premium.items():
        name = _name(raw_name)
        if name is None:
            continue
        if raw_value is None:
            premium.pop(name, None)
            continue
        value = _number(raw_value)
        if value is None or _same(value, get_premium(name)):
            continue
        if _same(value, DEFAULT_PREMIUM_MULTIPLIERS.get(name, _DEFAULT_PREMIUM)):
            premium.pop(name, None)
        else:
            premium[name] = value

    path = pricing_path()
    if path.exists() and _read_json(path) is None:
        # Unreadable (a typo while editing by hand): keep a copy.
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    _write_overrides(path, {"models": models, "premium": premium})
    reload()
    return snapshot()


def reset() -> dict[str, Any]:
    """Discard every user override, leaving an empty file in place."""
    try:
        _write_overrides(pricing_path(), {"models": {}, "premium": {}})
    except OSError:
        pass
    reload()
    return snapshot()
