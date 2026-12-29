# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Multi-provider cost estimation.

Every provider yields `SessionSummary`s with dated events. Each event becomes
one *usage row* with its own cost, and everything the API returns (totals,
days, projects, models) is a sum of those rows, so the figures always agree.

* Measured events carry the tokens reported by the source.
* Character events, for sources without usage, fall back to the heuristic
  `tokens = chars / charsPerToken` and `input ≈ output × inputMultiplier`.

Costs belong to the LOCAL day of each event, not to the day its session began:
a session that crosses midnight is active on both days but is one session.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from . import config as cfg_mod
from . import pricing as pricing_mod
from . import providers as providers_pkg
from .providers._base import TOOL, TURN, USER, CharEvent, SessionSummary, UsageEvent, parse_timestamp

# ── Pricing (USD per 1M tokens) ───────────────────────────────────
# Defaults + user overrides live in `backend/pricing.py`. These names are
# kept as thin proxies for backwards compatibility with tests/imports.

def _pricing_table() -> dict[str, dict[str, float]]:
    return pricing_mod.get_model_pricing()


def _premium_table() -> dict[str, float]:
    return pricing_mod.get_premium_multipliers()


class _LazyDict:
    """Read-only view that always reflects current pricing."""

    def __init__(self, getter):
        self._getter = getter

    def __getitem__(self, k):
        return self._getter()[k]

    def get(self, k, default=None):
        return self._getter().get(k, default)

    def __iter__(self):
        return iter(self._getter())

    def items(self):
        return self._getter().items()

    def keys(self):
        return self._getter().keys()

    def values(self):
        return self._getter().values()


MODEL_PRICING = _LazyDict(_pricing_table)
PREMIUM_MULTIPLIERS = _LazyDict(_premium_table)


COPILOT_CREDIT_USD = 0.01
_TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens")


def _local(ts: Any) -> datetime | None:
    return _to_local(ts, time.tzname)


@lru_cache(maxsize=1 << 18)
def _to_local(ts: Any, _zone: tuple) -> datetime | None:  # the zone is part of the cache key
    dt = parse_timestamp(ts)
    try:
        return dt.astimezone() if dt else None
    except (ValueError, OverflowError, OSError):
        return None


def _sort_key(ts: str) -> float:
    dt = parse_timestamp(ts)
    return dt.timestamp() if dt else 0.0


def _today() -> datetime:
    return datetime.now().astimezone()


def _day(dt: datetime | None) -> str:
    return dt.date().isoformat() if dt else ""


# ── Rows: one per event ───────────────────────────────────────────


def _events_of(s: SessionSummary) -> tuple[list[UsageEvent], list[CharEvent]]:
    """Events of a summary; one that only has totals becomes undated events."""
    if s.events or s.charEvents:
        return s.events, s.charEvents
    if s.modelTokens:
        return [UsageEvent("", m, **tk) for m, tk in s.modelTokens.items()], []
    if s.measuredInputTokens or s.measuredOutputTokens:
        return [UsageEvent("", "unknown", s.measuredInputTokens, s.measuredOutputTokens,
                           s.measuredCacheReadTokens, s.measuredCacheWriteTokens)], []
    if s.modelChars:
        return [], [CharEvent("", m, 0, chars) for m, chars in s.modelChars.items()]
    if s.outputChars:
        return [], [CharEvent("", "unknown", s.inputChars, s.outputChars)]
    return [], []


def _usage_rows(s: SessionSummary, chars_per_token: int, input_multiplier: float) -> list[dict[str, Any]]:
    measured, estimated = _events_of(s)
    channel = {"channel": "copilot"} if s.source.startswith("copilot-") else {}
    rows: list[dict[str, Any]] = []

    def add(ts: str, model: str, is_measured: bool, inp: int, out: int, read: int, write: int, long: int,
            fast: bool, context: int | None, branch: str, subagent: bool) -> None:
        if model.strip("<>") == "synthetic" or not (inp or out or read or write or long):
            return
        when = _local(ts) or _local(s.startTime)
        rows.append({
            "ts": when.isoformat() if when else "",
            "day": _day(when),
            "source": s.source,
            "project": s.project or "unknown",
            "branch": branch,
            "subagent": subagent,
            "sessionId": s.sessionId,
            "model": model,
            "input": inp,
            "output": out,
            "cacheRead": read,
            "cacheWrite": write,
            "cacheWriteLong": long,
            "cost": pricing_mod.event_cost(
                model, input=inp, output=out, cache_read=read, cache_write=write,
                cache_write_long=long, when=when, fast=fast, context_tokens=context, **channel),
            "priced": pricing_mod.is_priced(model),
            "measured": is_measured,
        })

    for ev in measured:
        add(ev.timestamp, ev.model, True, ev.input, ev.output, ev.cacheRead, ev.cacheWrite,
            ev.cacheWriteLong, ev.fast, ev.contextTokens, ev.branch, ev.subagent)
    for ch in estimated:
        out = ch.outputTokens or ch.outputChars // chars_per_token
        inp = max(ch.inputChars // chars_per_token, int(out * input_multiplier))
        add(ch.timestamp, ch.model, False, inp, out, 0, 0, 0, False, None, "", False)
    return rows


# ── Sessions: rows summed by day and model ────────────────────────


def _new_model_cell() -> dict[str, Any]:
    return {**dict.fromkeys(_TOKEN_KEYS, 0), "cost": 0.0, "estimated": 0.0,
            "premiumRequests": 0.0, "requests": 0, "priced": True}


def _new_day_cell() -> dict[str, Any]:
    return {TURN: 0, USER: 0, TOOL: 0, "models": defaultdict(_new_model_cell)}


def _day_cells(s: SessionSummary, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    days: dict[str, dict[str, Any]] = defaultdict(_new_day_cell)
    start_day = _day(_local(s.startTime))
    if s.activity:
        for ts, kind in s.activity:
            days[_day(_local(ts)) or start_day][kind] += 1
    else:
        days[start_day].update({TURN: s.turns, USER: s.userMessages, TOOL: s.toolCalls})
    for r in rows:
        c = days[r["day"]]["models"][r["model"]]
        c["inputTokens"] += r["input"]
        c["outputTokens"] += r["output"]
        c["cacheReadTokens"] += r["cacheRead"]
        c["cacheWriteTokens"] += r["cacheWrite"] + r["cacheWriteLong"]
        c["cost"] += r["cost"]
        c["estimated"] += 0.0 if r["measured"] else r["cost"]
        c["requests"] += 1
        c["priced"] = r["priced"]
    for d in days.values():
        # Each turn used one model: share the turns, do not repeat them per model.
        requests = sum(c["requests"] for c in d["models"].values())
        for model, c in d["models"].items():
            c["premiumRequests"] = (d[TURN] * c["requests"] / requests
                                    * PREMIUM_MULTIPLIERS.get(model, 1.0))
    return dict(days)


def _with_days(session: dict[str, Any], days: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The session's totals over ``days`` only."""
    models: dict[str, dict[str, Any]] = defaultdict(_new_model_cell)
    for d in days.values():
        for model, c in d["models"].items():
            m = models[model]
            for k, v in c.items():
                m[k] = v if k == "priced" else m[k] + v
    totals = {k: sum(m[k] for m in models.values()) for k in _TOKEN_KEYS}
    cost = sum(m["cost"] for m in models.values())
    estimated = sum(m["estimated"] for m in models.values())
    return {
        **session,
        "turns": sum(d[TURN] for d in days.values()),
        "userMessages": sum(d[USER] for d in days.values()),
        "toolCalls": sum(d[TOOL] for d in days.values()),
        **totals,
        "totalTokens": sum(totals.values()),
        "estimatedCostUSD": round(cost, 6),
        # True only if every token was reported by the source.
        "measured": bool(models) and not estimated,
        "models": [{
            "model": name,
            **{k: m[k] for k in _TOKEN_KEYS},
            "cost": m["cost"],
            "premiumRequests": round(m["premiumRequests"], 1),
        } for name, m in models.items()],
        "_days": days,
    }


def _billing(s: SessionSummary, rows: list[dict[str, Any]]) -> dict[str, Any]:
    texts = {s.startTime, s.lastActivity, *(ts for ts, _ in s.activity), *(r["ts"] for r in rows)}
    last = max((dt for ts in texts if (dt := _local(ts))), default=None)
    return _with_days({
        "sessionId": s.sessionId,
        "source": s.source,
        "file": s.file,
        "startTime": s.startTime,
        "lastActivity": last.isoformat() if last else "",
        "project": s.project or "unknown",
        "cwd": s.cwd,
    }, _day_cells(s, rows))


def summary_to_billing(s: SessionSummary, chars_per_token: int, input_multiplier: float) -> dict[str, Any]:
    """Convert a SessionSummary to a billing dict, using measured tokens when present."""
    return _billing(s, _usage_rows(s, chars_per_token, input_multiplier))


# ── Aggregation ───────────────────────────────────────────────────


def _new_bucket() -> dict[str, Any]:
    return {"cost": 0.0, "sessions": 0, "turns": 0, "toolCalls": 0,
            **dict.fromkeys(_TOKEN_KEYS, 0), "premiumRequests": 0.0}


def _add_day(bucket: dict[str, Any], day: dict[str, Any]) -> None:
    bucket["turns"] += day[TURN]
    bucket["toolCalls"] += day[TOOL]
    for c in day["models"].values():
        for k in _TOKEN_KEYS:
            bucket[k] += c[k]
        bucket["cost"] += c["cost"]
        bucket["premiumRequests"] += c["premiumRequests"]


def _rounded(bucket: dict[str, Any]) -> dict[str, Any]:
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in bucket.items()}


def _by_cost(buckets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {k: _rounded(b) for k, b in sorted(buckets.items(), key=lambda x: (-x[1]["cost"], x[0]))}


def _aggregate_period(sessions: list[dict], period: str) -> dict[str, dict]:
    length = {"daily": 10, "monthly": 7, "yearly": 4}.get(period, 10)  # of YYYY-MM-DD
    buckets: dict[str, dict[str, Any]] = {}
    for s in sessions:
        active: set[str] = set()
        for day, cell in s["_days"].items():
            if not day:
                continue
            key = day[:length]
            b = buckets.setdefault(key, {**_new_bucket(), "byProvider": defaultdict(float)})
            _add_day(b, cell)
            b["byProvider"][s["source"]] += sum(c["cost"] for c in cell["models"].values())
            active.add(key)
        for key in active:
            buckets[key]["sessions"] += 1
    return {k: {**_rounded(b), "byProvider": _rounded(b["byProvider"])} for k, b in sorted(buckets.items())}


def _aggregate_by(sessions: list[dict], key: str) -> dict[str, dict]:
    buckets: dict[str, dict[str, Any]] = defaultdict(_new_bucket)
    for s in sessions:
        b = buckets[s.get(key) or "unknown"]
        b["sessions"] += 1
        for cell in s["_days"].values():
            _add_day(b, cell)
    return _by_cost(buckets)


def _aggregate_by_model(sessions: list[dict]) -> dict[str, dict]:
    buckets: dict[str, dict[str, Any]] = {}
    for s in sessions:
        copilot = s["source"].startswith("copilot-")
        for cell in s["_days"].values():
            for model, c in cell["models"].items():
                b = buckets.setdefault(model, {
                    "cost": 0.0, **dict.fromkeys(_TOKEN_KEYS, 0),
                    "premiumRequests": 0.0, "turns": 0, "priced": c["priced"], "copilotCredits": 0.0})
                for k in _TOKEN_KEYS:
                    b[k] += c[k]
                b["cost"] += c["cost"]
                b["premiumRequests"] += c["premiumRequests"]
                b["turns"] += c["requests"]
                if copilot:
                    b["copilotCredits"] += c["cost"] / COPILOT_CREDIT_USD
    return _by_cost(buckets)


# ── In-memory cache (TTL) ──────────────────────────────────────
CACHE_TTL_SECONDS = 30
_scan_cache: dict[tuple, tuple[float, list[dict], list[dict]]] = {}
_response_cache: dict[str, tuple[float, dict]] = {}


def invalidate_cache() -> None:
    """Clear all cached billing and response data."""
    _scan_cache.clear()
    _response_cache.clear()


def _with_unique_ids(summaries: list[SessionSummary]) -> list[SessionSummary]:
    """Session ids that are neither empty nor repeated within a source."""
    out: list[SessionSummary] = []
    used: set[tuple[str, str]] = set()
    for s in summaries:
        base = s.sessionId or s.file or "session"
        sid, n = base, 1
        while (s.source, sid) in used:
            n += 1
            sid = f"{base}#{n}"
        used.add((s.source, sid))
        out.append(s if sid == s.sessionId else replace(s, sessionId=sid))
    return out


def _scan(cfg: dict) -> tuple[list[dict], list[dict]]:
    """(billing sessions, usage rows) for the given config, scanning at most every TTL."""
    enabled = tuple(sorted(cfg["enabledProviders"]))
    key = (enabled, cfg["charsPerToken"], cfg["inputMultiplier"])
    hit = _scan_cache.get(key)
    if hit and (time.time() - hit[0]) < CACHE_TTL_SECONDS:
        return hit[1], hit[2]
    sessions: list[dict] = []
    rows: list[dict] = []
    for s in _with_unique_ids(providers_pkg.scan_all(enabled=list(enabled))):
        own = _usage_rows(s, cfg["charsPerToken"], cfg["inputMultiplier"])
        sessions.append(_billing(s, own))
        rows.extend(own)
    rows.sort(key=lambda r: (r["day"], r["ts"]))
    _scan_cache.clear()  # only the current settings are worth the memory
    _scan_cache[key] = (time.time(), sessions, rows)
    return sessions, rows


def get_usage_rows(cfg: dict | None = None) -> list[dict]:
    """One row per event of the enabled providers, oldest first.

    ``/api/cost`` is computed from these same rows. ``input`` excludes cached
    tokens. The list is cached and shared: do not modify it.
    """
    return _scan(cfg or cfg_mod.load())[1]


def get_cost_data(
    source: str = "all",
    project: str | None = None,
    period: str = "daily",
    days: int | None = None,
) -> dict[str, Any]:
    """Aggregated costs. ``days=N`` means today and the N-1 days before it."""
    cfg = cfg_mod.load()
    today = _day(_today())
    cache_key = json.dumps({
        "s": source, "p": project, "pe": period, "d": days, "today": today, "cfg": cfg,
    }, sort_keys=True)
    now = time.time()
    cached = _response_cache.get(cache_key)
    if cached and (now - cached[0]) < CACHE_TTL_SECONDS:
        return cached[1]

    sessions = _scan(cfg)[0]
    if source and source != "all":
        sessions = [s for s in sessions if s["source"] == source]
    if project:
        sessions = [s for s in sessions if s["project"] == project]
    if days:
        first = _day(datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days - 1))
        sessions = [_with_days(s, kept) for s in sessions
                    if (kept := {d: c for d, c in s["_days"].items() if d >= first})]

    sessions = sorted(sessions, key=lambda s: (_sort_key(s["lastActivity"]), s["sessionId"]),
                      reverse=True)

    totals = {k: sum(s[k] for s in sessions) for k in _TOKEN_KEYS}
    cells = [(model, c) for s in sessions for d in s["_days"].values() for model, c in d["models"].items()]
    todays = [s["_days"][today] for s in sessions if today in s["_days"]]
    unpriced = [(model, c) for model, c in cells if not c["priced"]]

    by_provider_count: dict[str, int] = defaultdict(int)
    for s in sessions:
        by_provider_count[s["source"]] += 1

    result = {
        "summary": {
            "totalCostUSD": round(sum(c["cost"] for _, c in cells), 6),
            "todayCostUSD": round(sum(c["cost"] for d in todays for c in d["models"].values()), 6),
            "estimatedCostUSD": round(sum(c["estimated"] for _, c in cells), 6),
            "totalInputTokens": totals["inputTokens"],
            "totalOutputTokens": totals["outputTokens"],
            "totalCacheReadTokens": totals["cacheReadTokens"],
            "totalCacheWriteTokens": totals["cacheWriteTokens"],
            "totalTokens": sum(totals.values()),
            "unpricedTokens": sum(c[k] for _, c in unpriced for k in _TOKEN_KEYS),
            "unpricedModels": sorted({model for model, _ in unpriced}),
            "totalTurns": sum(s["turns"] for s in sessions),
            "totalToolCalls": sum(s["toolCalls"] for s in sessions),
            "sessionCount": len(sessions),
            "todaySessionCount": len(todays),
            "byProvider": dict(by_provider_count),
        },
        "timeSeries": _aggregate_period(sessions, period),
        "byProject": _aggregate_by(sessions, "project"),
        "byProvider": _aggregate_by(sessions, "source"),
        "byModel": _aggregate_by_model(sessions),
        "sessions": [{k: v for k, v in s.items() if k not in ("models", "_days")} for s in sessions[:100]],
        "config": cfg,
    }
    for k in [k for k, (at, _) in _response_cache.items() if now - at >= CACHE_TTL_SECONDS]:
        del _response_cache[k]
    _response_cache[cache_key] = (time.time(), result)
    return result


def get_projects_list() -> list[dict]:
    counts: dict[str, dict] = defaultdict(lambda: {"sessions": 0, "sources": set()})
    for s in _scan(cfg_mod.load())[0]:
        counts[s["project"]]["sessions"] += 1
        counts[s["project"]]["sources"].add(s["source"])
    return sorted(
        [{"name": k, "sessions": v["sessions"], "sources": sorted(v["sources"])}
         for k, v in counts.items()],
        key=lambda x: -x["sessions"],
    )
