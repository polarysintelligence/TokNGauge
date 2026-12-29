# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Analysis over usage rows: forecast, comparisons, sessions, branches,
subagents, cache and export.

Everything here is pure: functions take the rows of
``cost_estimation.get_usage_rows`` (one dict per usage event, never modified)
and return plain data. No files, no network, no prompts or titles.

Costs are USD at API list prices. They are an equivalent, not an invoice.
"""
from __future__ import annotations

import calendar
import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator

from . import pricing as pricing_mod
from .providers._base import parse_timestamp

PERIODS = ("today", "7d", "30d", "month")

# Fewer elapsed days than this and the forecast is flagged as unreliable.
MIN_FORECAST_DAYS = 7

# A session is "expensive for its project" only when all three hold.
EXPENSIVE_FACTOR = 2.0        # times the project's average session
EXPENSIVE_MIN_SESSIONS = 5    # sessions the project needs for a fair average
EXPENSIVE_MIN_COST = 1.0      # USD

# Cache notices. They describe what was measured; they are not advice.
CACHE_LOW_HIT_RATE = 0.5
CACHE_LOW_HIT_MIN_TOKENS = 1_000_000
CACHE_UNUSED_MIN_WRITE = 100_000

MAX_BRANCHES = 25
MAX_MOVERS = 5

# Git and Claude Code report a detached checkout as "HEAD": not a branch.
NOT_A_BRANCH = ("", "HEAD")

_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_EPSILON = 1e-9


# ── Ranges and filters ────────────────────────────────────────────

def parse_day(value: str | None, name: str) -> date | None:
    """Strict ``YYYY-MM-DD``; ValueError with a readable message otherwise."""
    if value is None or value == "":
        return None
    if _DAY_RE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"'{name}' must be a valid date in YYYY-MM-DD format.")


def parse_range(start: str | None, end: str | None) -> tuple[date | None, date | None]:
    first, last = parse_day(start, "from"), parse_day(end, "to")
    if first and last and first > last:
        raise ValueError("'from' must not be later than 'to'.")
    return first, last


def select(rows: Iterable[dict], source: str = "all", project: str | None = None,
           start: date | None = None, end: date | None = None) -> list[dict]:
    """Rows matching the filters. Undated rows only match without a range."""
    lo = start.isoformat() if start else ""
    hi = end.isoformat() if end else "9999-99-99"
    ranged = bool(start or end)
    every = not source or source == "all"
    return [r for r in rows
            if (every or r["source"] == source)
            and (not project or r["project"] == project)
            and (not ranged or (r["day"] and lo <= r["day"] <= hi))]


def period_ranges(period: str, today: date) -> tuple[tuple[date, date], tuple[date, date]]:
    """``(current, previous)`` as inclusive day ranges.

    The current month is compared with the same days of the previous one; when
    that month is shorter, with the whole of it.
    """
    if period == "month":
        first = today.replace(day=1)
        prev_last = first - timedelta(days=1)
        prev_end = prev_last.replace(day=min(today.day, prev_last.day))
        return (first, today), (prev_last.replace(day=1), prev_end)
    days = {"today": 1, "7d": 7, "30d": 30}[period]
    start = today - timedelta(days=days - 1)
    return (start, today), (start - timedelta(days=days), start - timedelta(days=1))


# ── Small helpers ─────────────────────────────────────────────────

def row_tokens(r: dict) -> int:
    return r["input"] + r["output"] + r["cacheRead"] + r["cacheWrite"] + r["cacheWriteLong"]


def _session_key(r: dict) -> tuple[str, str]:
    return r["source"], r["sessionId"]


def _usd(value: float) -> float:
    return round(value, 6)


def _ratio(part: float, whole: float) -> float | None:
    """``part / whole``, or None when there is nothing to divide by."""
    return round(part / whole, 6) if whole > 0 else None


_ABSOLUTE_PATH = re.compile(r"(?:[/~\\]|[A-Za-z]:[\\/]|file:)")


def without_path(value: Any) -> str:
    """Absolute paths are cut to their last part; anything else is kept."""
    text = str(value or "")
    if _ABSOLUTE_PATH.match(text):
        return re.split(r"[\\/]", text.rstrip("\\/"))[-1] or "unknown"
    return text


def public_id(session_id: str) -> str:
    """Session id to show. A session without an id of its own is identified by
    its log file: keep the name, and a hash so that it stays unique."""
    name = without_path(session_id)
    if name == session_id:
        return name
    return f"{name}~{hashlib.sha256(session_id.encode('utf-8', 'replace')).hexdigest()[:8]}"


class _Total:
    """Running totals of a group of rows."""

    __slots__ = ("cost", "input", "output", "cacheRead", "cacheWrite", "sessions", "measured", "priced")

    def __init__(self) -> None:
        self.cost = 0.0
        self.input = self.output = self.cacheRead = self.cacheWrite = 0
        self.sessions: set[tuple[str, str]] = set()
        self.measured = self.priced = True

    def add(self, r: dict) -> None:
        self.cost += r["cost"]
        self.input += r["input"]
        self.output += r["output"]
        self.cacheRead += r["cacheRead"]
        self.cacheWrite += r["cacheWrite"] + r["cacheWriteLong"]
        self.sessions.add((r["source"], r["sessionId"]))
        if not r["measured"]:
            self.measured = False
        if not r["priced"]:
            self.priced = False

    @property
    def tokens(self) -> int:
        return self.input + self.output + self.cacheRead + self.cacheWrite

    def brief(self) -> dict[str, Any]:
        return {"cost": _usd(self.cost), "tokens": self.tokens, "sessions": len(self.sessions)}

    def full(self) -> dict[str, Any]:
        return {**self.brief(), "inputTokens": self.input, "outputTokens": self.output,
                "cacheReadTokens": self.cacheRead, "cacheWriteTokens": self.cacheWrite,
                "measured": self.measured, "priced": self.priced}


def _group(rows: Iterable[dict], key: Callable[[dict], Any]) -> dict[Any, _Total]:
    out: dict[Any, _Total] = {}
    for r in rows:
        k = key(r)
        total = out.get(k)
        if total is None:
            total = out[k] = _Total()
        total.add(r)
    return out


def _by_cost(groups: dict[Any, _Total]) -> list[tuple[Any, _Total]]:
    return sorted(groups.items(), key=lambda kv: (-kv[1].cost, -kv[1].tokens, str(kv[0])))


# ── 1. Month forecast ─────────────────────────────────────────────

def forecast(rows: Iterable[dict], today: date) -> dict[str, Any]:
    """Run rate: spend so far / elapsed days * days in the month.

    Today counts as a whole day although it is not over, so early in the month
    the figure tends to be low and swings a lot: ``reliable`` says when at
    least MIN_FORECAST_DAYS have elapsed.
    """
    first = today.replace(day=1)
    lo, hi = first.isoformat(), today.isoformat()
    spent = sum(r["cost"] for r in rows if lo <= r["day"] <= hi)
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    average = spent / today.day
    return {
        "month": today.strftime("%Y-%m"),
        "elapsedDays": today.day,
        "daysInMonth": days_in_month,
        "spentUSD": _usd(spent),
        "dailyAverageUSD": _usd(average),
        "forecastUSD": _usd(average * days_in_month),
        "reliable": today.day >= MIN_FORECAST_DAYS,
        "minReliableDays": MIN_FORECAST_DAYS,
    }


def budget_status(rows: Iterable[dict], today: date, budget: float) -> dict[str, Any]:
    """Status against the monthly budget: ``none``, ``on_track``,
    ``will_exceed`` or ``exceeded``. ``date`` is the day it is (or was) passed."""
    if not budget or budget <= 0:
        return {"budgetUSD": 0, "status": "none", "date": None, "usedRatio": None}
    rows = select(rows, start=today.replace(day=1), end=today)
    f = forecast(rows, today)
    spent = sum(r["cost"] for r in rows)
    average = spent / today.day
    status, when = "on_track", None
    if spent > budget:
        status = "exceeded"
        running = 0.0
        for day, total in sorted(_group(rows, lambda r: r["day"]).items()):
            running += total.cost
            if running > budget:
                when = day
                break
        when = when or today.isoformat()
    elif average * f["daysInMonth"] > budget and today.day < f["daysInMonth"]:
        status = "will_exceed"
        days = min(int((budget - spent) / average) + 1, f["daysInMonth"] - today.day)
        when = (today + timedelta(days=days)).isoformat()
    return {"budgetUSD": budget, "status": status, "date": when,
            "usedRatio": _ratio(spent, budget), "spentUSD": f["spentUSD"],
            "forecastUSD": f["forecastUSD"]}


def subscription_status(rows: Iterable[dict], today: date, monthly: float) -> dict[str, Any] | None:
    """API-price equivalent of this month as a multiple of the plan's fee."""
    if not monthly or monthly <= 0:
        return None
    f = forecast(rows, today)
    return {"monthlyUSD": monthly, "spentUSD": f["spentUSD"], "forecastUSD": f["forecastUSD"],
            "multiple": round(f["spentUSD"] / monthly, 2),
            "forecastMultiple": round(f["forecastUSD"] / monthly, 2)}


# ── 2. Period comparison ──────────────────────────────────────────

def _change(current: float | None, previous: float | None) -> dict[str, Any]:
    """``pct`` is None when there is no previous value to compare with."""
    if current is None or previous is None:
        return {"current": current, "previous": previous, "delta": None, "pct": None}
    return {"current": current, "previous": previous, "delta": round(current - previous, 6),
            "pct": _ratio(current - previous, previous)}


def _movers(current: list[dict], previous: list[dict], field: str) -> dict[str, list[dict]]:
    now, before = ({k: t.cost for k, t in _group(part, lambda r: r[field]).items()}
                   for part in (current, previous))
    items = [{"name": name, **_change(_usd(now.get(name, 0.0)), _usd(before.get(name, 0.0)))}
             for name in {*now, *before}]
    items.sort(key=lambda i: (-abs(i["delta"]), i["name"]))
    return {"up": [i for i in items if i["delta"] > _EPSILON][:MAX_MOVERS],
            "down": [i for i in items if i["delta"] < -_EPSILON][:MAX_MOVERS]}


def compare(rows: list[dict], period: str, today: date) -> dict[str, Any]:
    ranges = period_ranges(period, today)
    parts = [select(rows, start=a, end=b) for a, b in ranges]
    totals = []
    for part in parts:
        total = _Total()
        for r in part:
            total.add(r)
        totals.append(total)
    now, before = totals
    per_session = [_ratio(t.cost, len(t.sessions)) for t in totals]
    return {
        "period": period,
        "current": _range_info(ranges[0]),
        "previous": _range_info(ranges[1]),
        "cost": _change(_usd(now.cost), _usd(before.cost)),
        "tokens": _change(now.tokens, before.tokens),
        "sessions": _change(len(now.sessions), len(before.sessions)),
        "costPerSession": _change(*per_session),
        "models": _movers(parts[0], parts[1], "model"),
        "projects": _movers(parts[0], parts[1], "project"),
    }


def _range_info(days: tuple[date, date]) -> dict[str, Any]:
    return {"from": days[0].isoformat(), "to": days[1].isoformat(),
            "days": (days[1] - days[0]).days + 1}


# ── 3. Sessions ───────────────────────────────────────────────────

class _Session(_Total):
    __slots__ = ("source", "id", "project", "first", "last", "models", "subagentCost")

    def __init__(self, r: dict) -> None:
        super().__init__()
        self.source, self.id, self.project = r["source"], r["sessionId"], r["project"]
        self.first = self.last = r["ts"]
        self.models: dict[str, float] = {}
        self.subagentCost = 0.0

    def add(self, r: dict) -> None:
        super().add(r)
        ts = r["ts"]
        if ts:
            if not self.first or ts < self.first:
                self.first = ts
            if ts > self.last:
                self.last = ts
        self.models[r["model"]] = self.models.get(r["model"], 0.0) + r["cost"]
        if r["subagent"]:
            self.subagentCost += r["cost"]

    def summary(self) -> dict[str, Any]:
        out = {"id": public_id(self.id), "source": self.source, "project": self.project,
               "start": self.first, "lastActivity": self.last, **self.full(),
               "models": sorted(self.models, key=lambda m: (-self.models[m], m)),
               "subagentCost": _usd(self.subagentCost)}
        del out["sessions"]
        return out


def group_sessions(rows: Iterable[dict]) -> dict[tuple[str, str], _Session]:
    out: dict[tuple[str, str], _Session] = {}
    for r in rows:
        key = _session_key(r)
        s = out.get(key)
        if s is None:
            s = out[key] = _Session(r)
        s.add(r)
    return out


def expensive_sessions(rows: Iterable[dict]) -> dict[tuple[str, str], dict[str, float]]:
    """Sessions that cost over EXPENSIVE_FACTOR times their project's average.

    Meant for the whole history, so the mark belongs to the session and does
    not change with the range on screen.
    """
    costs: dict[tuple[str, str], float] = {}
    project_of: dict[tuple[str, str], str] = {}
    for r in rows:
        key = _session_key(r)
        costs[key] = costs.get(key, 0.0) + r["cost"]
        project_of.setdefault(key, r["project"])
    by_project: dict[str, list[float]] = {}
    for key, cost in costs.items():
        by_project.setdefault(project_of[key], []).append(cost)
    out = {}
    for key, cost in costs.items():
        group = by_project[project_of[key]]
        average = sum(group) / len(group)
        if (len(group) >= EXPENSIVE_MIN_SESSIONS and cost >= EXPENSIVE_MIN_COST
                and cost > EXPENSIVE_FACTOR * average):
            out[key] = {"cost": _usd(cost), "projectAverage": _usd(average),
                        "times": round(cost / average, 1)}
    return out


def _when(ts: str) -> float:
    dt = parse_timestamp(ts)
    return dt.timestamp() if dt else 0.0


SESSION_SORTS: dict[str, Callable[[_Session], Any]] = {
    "cost": lambda s: s.cost,
    "date": lambda s: _when(s.last),
    "tokens": lambda s: s.tokens,
}


def list_sessions(rows: list[dict], all_rows: list[dict], sort: str = "date", descending: bool = True,
                  page: int = 1, page_size: int = 25) -> dict[str, Any]:
    """One page of the sessions in ``rows``; ``all_rows`` (unfiltered) is what
    the "expensive" mark is measured against."""
    sessions = sorted(group_sessions(rows).values(), key=lambda s: (s.source, s.id))
    sessions.sort(key=SESSION_SORTS[sort], reverse=descending)
    pages = max(1, -(-len(sessions) // page_size))
    page = min(max(1, page), pages)
    marks = expensive_sessions(all_rows)
    shown = sessions[(page - 1) * page_size:page * page_size]
    return {
        "total": len(sessions),
        "totalCostUSD": _usd(sum(s.cost for s in sessions)),
        "page": page, "pages": pages, "pageSize": page_size,
        "sort": sort, "order": "desc" if descending else "asc",
        "expensiveRule": {"factor": EXPENSIVE_FACTOR, "minSessions": EXPENSIVE_MIN_SESSIONS,
                          "minCostUSD": EXPENSIVE_MIN_COST},
        "sessions": [{**s.summary(), "expensive": marks.get((s.source, s.id))} for s in shown],
    }


def session_detail(all_rows: list[dict], source: str, session_id: str) -> dict[str, Any] | None:
    """The whole session, whatever range is on screen."""
    found = {r["sessionId"] for r in all_rows if r["source"] == source}
    session_id = next((i for i in found if public_id(i) == session_id), "")
    rows = [r for r in all_rows if r["sessionId"] == session_id and r["source"] == source]
    if not rows:
        return None
    s = group_sessions(rows)[(source, session_id)]
    return {
        **s.summary(),
        "models": [{"model": m, **_no_sessions(t.full())}
                   for m, t in _by_cost(_group(rows, lambda r: r["model"]))],
        "days": [{"day": d, **_no_sessions(t.brief())}
                 for d, t in sorted(_group(rows, lambda r: r["day"]).items())],
        "branches": sorted({r["branch"] for r in rows if r["branch"] not in NOT_A_BRANCH}),
        "subagents": subagents(rows),
        "expensive": expensive_sessions(all_rows).get((source, session_id)),
    }


def _no_sessions(d: dict[str, Any]) -> dict[str, Any]:
    d.pop("sessions", None)
    return d


# ── 4. Branches ───────────────────────────────────────────────────

def branches(rows: list[dict], project: str | None = None) -> dict[str, Any]:
    """Cost per git branch inside one project, event by event.

    Without ``project``, the most expensive project that has branches.
    """
    projects = _by_cost(_group(rows, lambda r: r["project"]))
    if project is None:
        with_branch = {r["project"] for r in rows if r["branch"] not in NOT_A_BRANCH}
        project = next((p for p, _ in projects if p in with_branch),
                       projects[0][0] if projects else None)
    total, unassigned, others = _Total(), _Total(), _Total()
    mine = [r for r in rows if r["project"] == project]
    named = []
    for r in mine:
        total.add(r)
        if r["branch"] in NOT_A_BRANCH:
            unassigned.add(r)
        else:
            named.append(r)
    ranked = _by_cost(_group(named, lambda r: r["branch"]))
    rest = {name for name, _ in ranked[MAX_BRANCHES:]}
    if rest:
        for r in named:
            if r["branch"] in rest:
                others.add(r)

    def entry(t: _Total) -> dict[str, Any]:
        return {**t.brief(), "share": _ratio(t.cost, total.cost)}

    return {
        "project": project,
        "projects": [p for p, _ in projects],
        "total": total.brief(),
        "branches": [{"branch": name, **entry(t)} for name, t in ranked[:MAX_BRANCHES]],
        "others": {"count": len(rest), **entry(others)} if rest else None,
        "noBranch": entry(unassigned) if unassigned.sessions else None,
    }


# ── 5. Subagents ──────────────────────────────────────────────────

def subagents(rows: Iterable[dict]) -> dict[str, Any]:
    main, sub = _Total(), _Total()
    for r in rows:
        (sub if r["subagent"] else main).add(r)
    cost = main.cost + sub.cost
    return {"main": {**main.brief(), "share": _ratio(main.cost, cost)},
            "subagents": {**sub.brief(), "share": _ratio(sub.cost, cost)}}


# ── 6. Cache efficiency ───────────────────────────────────────────

def cache_efficiency(rows: Iterable[dict]) -> dict[str, Any]:
    """Share of the prompt served from cache, per provider and model.

    ``hitRate`` = read / (fresh input + read + written). Rows estimated from
    characters know nothing about the cache and are left out.
    """
    groups: dict[tuple[str, str], list[int]] = {}
    writes: dict[tuple[str, str, str], list[int]] = {}
    for r in rows:
        if not r["measured"]:
            continue
        g = groups.setdefault((r["source"], r["model"]), [0, 0, 0])
        g[0] += r["input"]
        g[1] += r["cacheRead"]
        g[2] += r["cacheWrite"] + r["cacheWriteLong"]
        if r["cacheWrite"] or r["cacheWriteLong"]:
            w = writes.setdefault((r["source"], r["model"], r["day"]), [0, 0])
            w[0] += r["cacheWrite"]
            w[1] += r["cacheWriteLong"]
    # Prices are linear, so one call per model and day is enough. The rows do
    # not say which requests used a fast or long-context rate: base price.
    write_cost: dict[tuple[str, str], float] = {}
    for (source, model, day), (short, long_) in writes.items():
        cost = pricing_mod.event_cost(
            model, cache_write=short, cache_write_long=long_,
            when=date.fromisoformat(day) if day else None,
            channel="copilot" if source.startswith("copilot-") else None)
        write_cost[(source, model)] = write_cost.get((source, model), 0.0) + cost

    items = []
    for (source, model), (fresh, read, written) in groups.items():
        prompt = fresh + read + written
        if not prompt:
            continue
        rate = read / prompt
        notices = []
        if read + written:  # otherwise the provider may just not report it
            if prompt >= CACHE_LOW_HIT_MIN_TOKENS and rate < CACHE_LOW_HIT_RATE:
                notices.append("low_hit_rate")
            if written >= CACHE_UNUSED_MIN_WRITE and written > read:
                notices.append("written_more_than_read")
        items.append({"source": source, "model": model, "inputTokens": fresh,
                      "cacheReadTokens": read, "cacheWriteTokens": written,
                      "hitRate": round(rate, 6), "writeCostUSD": _usd(write_cost.get((source, model), 0.0)),
                      "notices": notices})
    items.sort(key=lambda i: (-(i["inputTokens"] + i["cacheReadTokens"] + i["cacheWriteTokens"]),
                              i["source"], i["model"]))
    return {"models": items,
            "thresholds": {"lowHitRate": CACHE_LOW_HIT_RATE, "lowHitMinTokens": CACHE_LOW_HIT_MIN_TOKENS,
                           "unusedMinWriteTokens": CACHE_UNUSED_MIN_WRITE}}


# ── Analysis view ─────────────────────────────────────────────────

def analysis(all_rows: list[dict], cfg: dict[str, Any], today: date, period: str = "30d",
             source: str = "all", project: str | None = None,
             branch_project: str | None = None) -> dict[str, Any]:
    """Everything the analysis view shows. Branches, subagents and cache cover
    the current range of the comparison.

    Budget and plan are for all usage, so they ignore the filters.
    """
    rows = select(all_rows, source, project)
    start, end = period_ranges(period, today)[0]
    current = select(rows, start=start, end=end)
    return {
        "today": today.isoformat(),
        "forecast": forecast(rows, today),
        "budget": budget_status(all_rows, today, cfg.get("monthlyBudgetUSD") or 0),
        "subscription": subscription_status(all_rows, today, cfg.get("subscriptionMonthlyUSD") or 0),
        "comparison": compare(rows, period, today),
        "branches": branches(current, project or branch_project),
        "subagents": subagents(current),
        "cache": cache_efficiency(current),
    }


# ── 7. Export ─────────────────────────────────────────────────────

EXPORT_VERSION = 1
EXPORT_NOTICE = ("Costs are the equivalent at API list prices, in USD. They are not an invoice "
                 "nor what a subscription charges.")
EXPORT_SECTIONS = ("daily", "models", "projects", "sessions", "rows")
_CHUNK_ROWS = 1000
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")


def _token_columns(t: _Total) -> dict[str, Any]:
    return {"input_tokens": t.input, "output_tokens": t.output, "cache_read_tokens": t.cacheRead,
            "cache_write_tokens": t.cacheWrite, "total_tokens": t.tokens}


def _cost_columns(t: _Total) -> dict[str, Any]:
    return {"api_equivalent_cost_usd": _usd(t.cost), "fully_measured": t.measured, "fully_priced": t.priced}


_TOKENS = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "total_tokens"]
_COST = ["api_equivalent_cost_usd", "fully_measured", "fully_priced"]
EXPORT_COLUMNS: dict[str, list[str]] = {
    "daily": ["date", "source", "sessions", *_TOKENS, *_COST],
    "models": ["model", "source", "sessions", *_TOKENS, *_COST],
    "projects": ["project", "source", "sessions", *_TOKENS, *_COST],
    "sessions": ["session_id", "source", "project", "started_at", "last_activity_at", "models", *_TOKENS,
                 "subagent_cost_usd", *_COST],
    "rows": ["timestamp", "date", "source", "project", "branch", "session_id", "subagent", "model",
             "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_5m_tokens",
             "cache_write_1h_tokens", "total_tokens", "api_equivalent_cost_usd", "measured", "priced"],
}


def export_records(rows: list[dict], section: str) -> Iterator[dict[str, Any]]:
    """Records of one section, with the keys of EXPORT_COLUMNS in order."""
    if section == "rows":
        for r in rows:
            yield {"timestamp": r["ts"], "date": r["day"], "source": r["source"],
                   "project": without_path(r["project"]), "branch": r["branch"],
                   "session_id": public_id(r["sessionId"]), "subagent": r["subagent"], "model": r["model"],
                   "input_tokens": r["input"], "output_tokens": r["output"],
                   "cache_read_tokens": r["cacheRead"], "cache_write_5m_tokens": r["cacheWrite"],
                   "cache_write_1h_tokens": r["cacheWriteLong"], "total_tokens": row_tokens(r),
                   "api_equivalent_cost_usd": round(r["cost"], 9),
                   "measured": r["measured"], "priced": r["priced"]}
    elif section == "sessions":
        for s in sorted(group_sessions(rows).values(), key=lambda s: (-_when(s.last), s.source, s.id)):
            yield {"session_id": public_id(s.id), "source": s.source, "project": without_path(s.project),
                   "started_at": s.first, "last_activity_at": s.last,
                   "models": " ".join(sorted(s.models, key=lambda m: (-s.models[m], m))),
                   **_token_columns(s), "subagent_cost_usd": _usd(s.subagentCost), **_cost_columns(s)}
    else:
        name, field = {"daily": ("date", "day"), "models": ("model", "model"),
                       "projects": ("project", "project")}[section]
        groups = _group(rows, lambda r: (r[field], r["source"]))
        ordered = sorted(groups.items()) if section == "daily" else _by_cost(groups)
        for (value, source), t in ordered:
            yield {name: without_path(value), "source": source, "sessions": len(t.sessions),
                   **_token_columns(t), **_cost_columns(t)}


def csv_cell(value: Any) -> Any:
    """Text a spreadsheet could run as a formula gets a leading apostrophe."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        if value.startswith(_FORMULA_START) or value.lstrip().startswith(_FORMULA_START):
            return "'" + value
        return value
    if isinstance(value, float):
        return f"{value:.9f}".rstrip("0").rstrip(".")  # never 1e-07
    return value


def export_csv(rows: list[dict], section: str) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    buffer.write("\ufeff")  # so Excel reads it as UTF-8
    writer.writerow(EXPORT_COLUMNS[section])
    for n, record in enumerate(export_records(rows, section), 1):
        writer.writerow([csv_cell(v) for v in record.values()])
        if n % _CHUNK_ROWS == 0:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


def export_json(rows: list[dict], section: str, filters: dict[str, Any]) -> Iterator[str]:
    head = {"schema": "tokngauge.export", "schemaVersion": EXPORT_VERSION, "notice": EXPORT_NOTICE,
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "currency": "USD", "section": section, "filters": filters}
    parts = [json.dumps(head, ensure_ascii=False)[:-1] + ', "records": [']
    for n, record in enumerate(export_records(rows, section)):
        parts.append((",\n" if n else "\n") + json.dumps(record, ensure_ascii=False))
        if len(parts) >= _CHUNK_ROWS:
            yield "".join(parts)
            parts = []
    parts.append("\n]}\n")
    yield "".join(parts)


def export_filename(section: str, fmt: str, start: date | None, end: date | None) -> str:
    """Built only from validated values: nothing the user typed freely."""
    span = "all" if not (start or end) else f"{start or 'start'}_{end or 'today'}"
    return f"tokngauge-{section}-{span}.{fmt}"
